"""OpenAlex author refresh, DOI authorship resolution, candidate-only search.

Auth is a Bearer header; the key never appears in URLs, fixtures or logs.
Candidates are returned to the scorer, never linked or persisted by this module.
"""
import re
from urllib.parse import quote

from .registry import AdapterSpec, SourceError, credential

SPEC = AdapterSpec(
    name="openalex",
    identifier_kinds=("openalex_author", "doi", "name_institution", "people_search"),
    hosts=("api.openalex.org",), credential_env=("OPENALEX_API_KEY",),
    terms_url="https://help.openalex.org/access/pricing/",
    terms_reviewed_on="2026-11-11",
    rate_limit={"min_interval_seconds": 0.1, "requests_per_second_free_key": 30,
                "free_daily_budget_usd": 1.0, "costs_usd_per_call": {
                    "singleton": 0.0, "list_filter": 0.0001, "search": 0.001},
                "new_account_pace_usd_per_5min": 0.10, "per_page_max": 100},
    max_fact_bytes=1024,
    fact_kinds={"scholar_profile": "linked", "authorship_evidence": "linked"},
    max_unlinked_per_run=0,
)
AUTHOR = re.compile(r"(?:https://openalex\.org/)?A[0-9]{1,15}", re.IGNORECASE)
DOI = re.compile(r"10\.[0-9]{4,9}/[^\s?#]{1,200}", re.IGNORECASE)
SELECT_AUTHOR = ("id,display_name,orcid,works_count,cited_by_count,affiliations,"
                 "last_known_institutions")
SELECT_WORK = "id,doi,publication_year,authorships"
SELECT_AUTHOR_SEARCH = "id,display_name,orcid,works_count,last_known_institutions"


def _key():
    return "Bearer " + credential("OPENALEX_API_KEY")


def _ror_ids(institutions):
    result = []
    for row in institutions or []:
        ror = row.get("ror") if isinstance(row, dict) else None
        if isinstance(ror, str) and ror.startswith("https://ror.org/"):
            result.append(ror.rsplit("/", 1)[-1])
    return result[:5]


def _work_summary(row):
    work = {"openalex_work_id": str(row.get("id", "")).rsplit("/", 1)[-1],
            "publication_year": row.get("publication_year")}
    doi = row.get("doi")
    if isinstance(doi, str) and doi.startswith("https://doi.org/"):
        work["doi"] = doi.removeprefix("https://doi.org/").lower()
    return work


def _affiliations(rows):
    result = []
    for row in (rows or [])[:5]:
        if not isinstance(row, dict):
            continue
        entry = {"ror_id": (row.get("institution") or {}).get("ror", "").rsplit("/", 1)[-1] or None,
                 "years": [y for y in (row.get("years") or [])[:10] if isinstance(y, int)]}
        result.append(entry)
    return result


def collect(job, ctx):
    kind = job["identifier_kind"]
    headers = {"Authorization": _key()}
    if kind == "people_search":
        target = job["target"]
        if (not isinstance(target, dict) or set(target) - {"query", "ror_id"}
                or not isinstance(target.get("query"), str)
                or not 1 <= len(target["query"].strip()) <= 200):
            raise SourceError("invalid_candidate_query")
        ror_id = target.get("ror_id", "")
        if not isinstance(ror_id, str) or (ror_id and not re.fullmatch(r"0[a-z0-9]{8}", ror_id)):
            raise SourceError("invalid_candidate_query")
        filtered = "&filter=authorships.institutions.ror:https://ror.org/" + ror_id if ror_id else ""
        # A topic query searches works, never treats the topic as a person's name.
        payload = ctx.json("https://api.openalex.org/works?search=" + quote(target["query"].strip(), safe="")
                           + filtered + "&per_page=10&select=" + SELECT_WORK,
                           headers=headers, estimated_cost_usd=0.001)
        rows = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise SourceError("openalex_search_schema")
        ctx.returned(len(rows))
        candidates = {}
        for work in rows[:10]:
            if not isinstance(work, dict):
                raise SourceError("openalex_work_schema")
            work_id = str(work.get("id", ""))
            if not re.fullmatch(r"https://openalex\.org/W[0-9]+", work_id):
                raise SourceError("openalex_work_mismatch")
            authorships = work.get("authorships")
            if not isinstance(authorships, list):
                raise SourceError("openalex_work_schema")
            for row in authorships[:100]:
                if not isinstance(row, dict) or not isinstance(row.get("author"), dict):
                    continue
                author = row["author"]
                key = str(author.get("id") or "").rsplit("/", 1)[-1]
                if not AUTHOR.fullmatch(key):
                    continue
                institution_ids = _ror_ids(row.get("institutions"))
                if ror_id and ror_id not in institution_ids:
                    continue
                if key not in candidates and len(candidates) >= 5:
                    continue
                candidate = candidates.setdefault(key, {
                    "author": {"id": key, "display_name": author.get("display_name"), "orcid": author.get("orcid")},
                    "works": [], "affiliations": [], "coauthors": []})
                candidate["works"].append({**_work_summary(work),
                    "authorship_position": row.get("author_position"),
                    "institution_ror_ids": institution_ids})
                for rid in institution_ids:
                    if {"ror_id": rid} not in candidate["affiliations"] and len(candidate["affiliations"]) < 5:
                        candidate["affiliations"].append({"ror_id": rid})
        for candidate in candidates.values():
            ctx.propose(candidate)
        ctx.state["openalex_rate_headers"] = dict(ctx.last_response_headers)
        return
    if kind == "openalex_author":
        author_id = str(job["target"])
        if not AUTHOR.fullmatch(author_id):
            raise SourceError("invalid_openalex_author")
        author_id = author_id.rsplit("/", 1)[-1].upper()
        author = ctx.json(f"https://api.openalex.org/authors/{author_id}"
                          f"?select={SELECT_AUTHOR}", headers=headers,
                          estimated_cost_usd=0.0)
        if not isinstance(author, dict) or not str(author.get("id", "")).endswith(author_id):
            raise SourceError("openalex_author_mismatch")
        remaining = min(25, ctx.remaining_items)
        works = ctx.json("https://api.openalex.org/works?filter=authorships.author.id:"
                         f"{author_id}&sort=publication_date:desc&per_page={remaining}"
                         f"&select={SELECT_WORK}", headers=headers,
                         estimated_cost_usd=0.0001)
        rows = works.get("results") if isinstance(works, dict) else None
        if not isinstance(rows, list):
            raise SourceError("openalex_works_schema")
        ctx.returned(len(rows) + 1)
        meta = works.get("meta") if isinstance(works.get("meta"), dict) else {}
        meta_cost = meta.get("cost")
        if isinstance(meta_cost, (int, float)):
            ctx.state.setdefault("openalex_actual_cost_usd", 0.0)
            ctx.state["openalex_actual_cost_usd"] += meta_cost
        recent = []
        for row in rows[:3]:
            summary = _work_summary(row)
            recent.append(summary.get("doi") or summary["openalex_work_id"])
        data = {"openalex_author_id": author_id,
                "works_count": max(0, int(author.get("works_count", 0))),
                "cited_by_count": max(0, int(author.get("cited_by_count", 0))),
                "recent_work_ids": recent,
                "affiliations": _affiliations(author.get("affiliations"))}
        ctx.state["openalex_rate_headers"] = dict(ctx.last_response_headers)
        ctx.emit(f"author:{author_id}", author["id"], "scholar_profile", data)
        return
    if kind == "doi":
        doi = str(job["target"]).lower().removeprefix("https://doi.org/")
        if not DOI.fullmatch(doi):
            raise SourceError("invalid_doi")
        work = ctx.json(f"https://api.openalex.org/works/doi:{quote(doi, safe='')}?select={SELECT_WORK}",
                        headers=headers, estimated_cost_usd=0.0)
        if not isinstance(work, dict) or str(work.get("doi", "")).lower() != "https://doi.org/" + doi:
            raise SourceError("openalex_work_mismatch")
        authorships = work.get("authorships")
        if not isinstance(authorships, list):
            raise SourceError("openalex_work_schema")
        ctx.returned(1)
        work_id = str(work.get("id", ""))
        matched = []
        for row in authorships:
            if not isinstance(row, dict):
                continue
            author = row.get("author") or {}
            author_id = str(author.get("id", ""))
            expected = str(job.get("expected_author_id") or "").rsplit("/", 1)[-1].upper()
            if expected and author_id.rsplit("/", 1)[-1].upper() != expected:
                continue
            matched.append({"openalex_author_id": author_id.rsplit("/", 1)[-1],
                            "author_position": row.get("author_position"),
                            "institution_ror_ids": _ror_ids(row.get("institutions"))})
        if job.get("expected_author_id") and not matched:
            raise SourceError("expected_author_not_on_work")
        ctx.state["openalex_rate_headers"] = dict(ctx.last_response_headers)
        if not job.get("expected_author_id"):
            # A DOI proves a paper, not which author a person is. Return
            # alternatives for review, never linked authorship assertions.
            for row in authorships[:5]:
                author = row.get("author") or {}
                author_id = str(author.get("id") or "").rsplit("/", 1)[-1]
                if AUTHOR.fullmatch(author_id):
                    ctx.propose({"author": {"id": author_id,
                        "display_name": author.get("display_name"), "orcid": author.get("orcid")},
                        "works": [{**_work_summary(work), "authorship_position": row.get("author_position"),
                                   "institution_ror_ids": _ror_ids(row.get("institutions"))}],
                        "affiliations": [], "coauthors": []})
            return
        ctx.emit(f"doi:{doi}", work_id, "authorship_evidence",
                 {"doi": doi, "publication_year": work.get("publication_year"),
                  "authorships": matched[:5]})
        return
    if kind == "name_institution":
        target = job["target"]
        if not isinstance(target, dict) or set(target) - {"name", "ror_id"}:
            raise SourceError("invalid_candidate_query")
        name = str(target.get("name") or "").strip()
        ror_id = str(target.get("ror_id") or "").strip()
        if not name or len(name) > 200 or (ror_id and not re.fullmatch(r"0[a-z0-9]{8}", ror_id)):
            raise SourceError("invalid_candidate_query")
        filter_part = f",last_known_institutions.ror:https://ror.org/{ror_id}" if ror_id else ""
        url = ("https://api.openalex.org/authors?search=" + quote(name) +
               f"&filter=works_count:>0{filter_part}&per_page=5&select={SELECT_AUTHOR_SEARCH}")
        payload = ctx.json(url, headers=headers, estimated_cost_usd=0.001)
        rows = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise SourceError("openalex_search_schema")
        ctx.returned(len(rows))
        for row in rows[:5]:
            if not isinstance(row, dict):
                continue
            author_key = str(row.get("id", ""))
            works = ctx.json("https://api.openalex.org/works?filter=authorships.author.id:"
                             f"{author_key.rsplit('/', 1)[-1]}&sort=publication_date:desc"
                             f"&per_page=25&select={SELECT_WORK}", headers=headers,
                             estimated_cost_usd=0.0001)
            work_rows = works.get("results") if isinstance(works, dict) else None
            if not isinstance(work_rows, list):
                raise SourceError("openalex_works_schema")
            works_out, coauthors = [], []
            for work in work_rows[:25]:
                entry = _work_summary(work)
                position = None
                for authorship in work.get("authorships") or []:
                    author = authorship.get("author") or {}
                    if str(author.get("id", "")) == author_key:
                        position = authorship.get("author_position")
                        entry["institution_ror_ids"] = _ror_ids(authorship.get("institutions"))
                    elif len(coauthors) < 25:
                        other = str(author.get("id", "")).rsplit("/", 1)[-1]
                        if other and other not in coauthors:
                            coauthors.append(other)
                entry["authorship_position"] = position
                works_out.append(entry)
            affiliations = [{"ror_id": r.rsplit("/", 1)[-1]}
                            for r in [str(i.get("ror", ""))
                                      for i in (row.get("last_known_institutions") or [])
                                      if isinstance(i, dict)] if r]
            ctx.propose({"author": {"id": author_key.rsplit("/", 1)[-1],
                                    "display_name": row.get("display_name"),
                                    "orcid": row.get("orcid")},
                         "works": works_out, "affiliations": affiliations[:5],
                         "coauthors": coauthors[:25]})
        ctx.state["openalex_rate_headers"] = dict(ctx.last_response_headers)
        return
    raise SourceError("unsupported_identifier_kind")


def plan_jobs(record):
    jobs = []
    if isinstance(record.get("openalex_author_id"), str) and AUTHOR.fullmatch(record["openalex_author_id"]):
        jobs.append({"source": SPEC.name, "person_id": record.get("id"),
                     "identifier_kind": "openalex_author", "target": record["openalex_author_id"]})
    dois = [d for d in (record.get("dois") or []) if isinstance(d, str) and DOI.fullmatch(d)]
    for paper in record.get("papers") or []:
        if isinstance(paper, dict) and isinstance(paper.get("doi"), str) and DOI.fullmatch(paper["doi"]):
            dois.append(paper["doi"])
    for doi in list(dict.fromkeys(dois))[:3]:
        jobs.append({"source": SPEC.name, "person_id": record.get("id"),
                     "identifier_kind": "doi", "target": doi.lower(),
                     **({"expected_author_id": record["openalex_author_id"]}
                        if isinstance(record.get("openalex_author_id"), str)
                        and AUTHOR.fullmatch(record["openalex_author_id"]) else {})})
    return jobs

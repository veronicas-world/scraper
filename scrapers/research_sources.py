"""Explicit, stateless public research reads. No service, database or journal.

The existing automatic/lookup observation contracts are not changed. This
gateway uses their reviewed transport/parsers with a separate temporary sink.
OpenAlex uses anonymous public endpoints only, never an account-linked key.
"""
from __future__ import annotations

import ipaddress
import json
import math
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from importlib import import_module
from urllib.parse import quote, urlsplit

from scrapers import providers
from scrapers.research_freshness import (
    DEFAULT_BASES, build_freshness, normalize_policy, policy_for_query, source_date_observations,
)
from scrapers.sources import github_graphql, huggingface, legacy, openalex, ror
from scrapers.sources.registry import (
    AdapterSpec, SourceBudget, SourceContext, SourceError, _compact_fields,
)

SCHEMA = "stargate.source_evidence.v1"
MAX_RESEARCH_RECORD_BYTES = 4096
MAX_RESEARCH_CANDIDATE_BYTES = 16384
DEFAULT_BUDGET = {"max_requests": 4, "max_items": 10, "max_bytes_per_run": 16384,
                  "max_seconds": 30, "max_cost_usd": 0, "max_graphql_points": 100}
SOURCE_KINDS = {
    "openalex": ("openalex_author", "doi", "name_institution", "people_search"),
    "github": ("github_username", "github_repository"),
    "huggingface": ("hf_author", "hf_repo", "arxiv_id"),
    "ror": ("ror_id", "affiliation_string"),
    "crossref": ("doi",), "europe_pmc": ("doi",),
    "hn": ("hn_item_id",), "pypi": ("pypi_package",),
    "nih_reporter": ("nih_profile_id", "project_num", "pi_name_org", "org_recent_awards"),
    "nsf_awards": ("nsf_award_id", "nsf_pi_name", "nsf_org_program"),
    "arxiv": ("arxiv_id", "topic"), "semantic_scholar": ("paper_id", "topic"),
    "preprints": ("doi", "category_window"), "ioi_stats": ("ioi_person_id",),
    "imo_official": ("imo_year",), "icpc_world_finals": ("wf_results",),
    "program_cohorts": ("official_page",),
}
_SPECIALISTS = {
    "nih_reporter": ("nih_reporter", ()), "nsf_awards": ("nsf_awards", ()),
    "arxiv": ("arxiv", ()), "semantic_scholar": ("semantic_scholar", ("year",)),
    "preprints": ("preprints", ("server", "date_from", "date_to")),
    "ioi_stats": ("ioi", ("year",)),
    "imo_official": ("imo", ("contestant_id", "country_iso", "awards", "include_non_medalists")),
    "icpc_world_finals": ("icpc", ("year", "include_honors")),
    "program_cohorts": ("official_pages", ("match_terms",)),
}
HELD = {"sbir_sttr", "devpost", "product_hunt", "linkedin", "contact_harvesting"}
_DOCS = {
    "openalex": ("https://help.openalex.org/api/authentication/", "https://api.openalex.org", None),
    "github": ("https://docs.github.com/en/graphql/overview/rate-limits-and-query-limits-for-the-graphql-api",
               "https://api.github.com/graphql", None),
    "huggingface": ("https://huggingface.co/docs/hub/en/api", "https://huggingface.co/api", None),
    "ror": ("https://ror.readme.io/docs/rest-api", "https://api.ror.org/v2/organizations", "v2 / schema 2.1"),
    "crossref": ("https://www.crossref.org/documentation/retrieve-metadata/rest-api/",
                 "https://api.crossref.org/works", None),
    "europe_pmc": ("https://europepmc.org/RestfulWebService",
                   "https://www.ebi.ac.uk/europepmc/webservices/rest/search", None),
    "hn": ("https://github.com/HackerNews/API", "https://hacker-news.firebaseio.com/v0", "v0"),
    "pypi": ("https://docs.pypi.org/api/json/", "https://pypi.org/pypi", None),
    "nih_reporter": ("https://api.reporter.nih.gov/", "https://api.reporter.nih.gov/v2/projects/search", "v2"),
    "nsf_awards": ("https://resources.research.gov/common/webapi/awardapisearch-v1.htm",
                   "https://api.nsf.gov/services/v1/awards", "v1"),
    "arxiv": ("https://info.arxiv.org/help/api/user-manual.html", "https://export.arxiv.org/api/query", None),
    "semantic_scholar": ("https://api.semanticscholar.org/api-docs/graph",
                         "https://api.semanticscholar.org/graph/v1", "v1"),
    "preprints": ("https://api.biorxiv.org/", "https://api.biorxiv.org", None),
    "ioi_stats": ("https://stats.ioinformatics.org/", "https://stats.ioinformatics.org", None),
    "imo_official": ("https://www.imo-official.org/regulations/", "https://www.imo-official.org", None),
    "icpc_world_finals": ("https://icpc.global/worldfinals/results", "https://icpc.global", None),
    "program_cohorts": ("https://www.rssboard.org/rss-specification", None, None),
}
_EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
_PRIVATE_KEYS = {"person_id", "tracked_entity", "notes", "private_notes", "email",
                 "phone", "contacts", "password", "api_key", "access_token",
                 "authorization", "token", "secret"}


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode()


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _research_record(source, source_id, source_url, kind, data, retrieved_at):
    """One pure builder shared by research sizing and actual emission."""
    return {"source": source, "source_id": str(source_id), "url": source_url,
            "kind": kind, "data": data, "retrieved_at": retrieved_at,
            "identity_status": "source_record_not_person_identity"}


def _public_fields(value):
    _compact_fields(value)
    if isinstance(value, dict):
        if any(str(key).lower() in _PRIVATE_KEYS for key in value):
            raise SourceError("private_input_rejected")
        for item in value.values():
            _public_fields(item)
    elif isinstance(value, list):
        for item in value:
            _public_fields(item)
    elif isinstance(value, str):
        if (_EMAIL.search(value) or re.search(r"[\x00-\x1f\x7f]", value)
                or re.search(r"(?i)\bbearer\s+\S+|(?:api[_-]?key|password|secret|token)=", value)):
            raise SourceError("private_input_rejected")
        if value.startswith(("http://", "https://")):
            parsed = urlsplit(value)
            if (parsed.username or parsed.password or parsed.port not in (None, 80, 443)
                    or not parsed.hostname or parsed.hostname in {"localhost", "localhost.localdomain"}
                    or parsed.hostname.endswith((".local", ".internal"))):
                raise SourceError("unapproved_url")
            try:
                if not ipaddress.ip_address(parsed.hostname).is_global:
                    raise SourceError("unapproved_url")
            except ValueError:
                pass


def normalize_budget(values=None):
    """One pure home for safe defaults and partial caller overrides."""
    if values is None:
        values = {}
    if not isinstance(values, dict) or set(values) - DEFAULT_BUDGET.keys():
        raise SourceError("invalid_research_budget")
    values = {**DEFAULT_BUDGET, **values}
    caps = {"max_requests": 20, "max_items": 30, "max_bytes_per_run": 65536,
            "max_graphql_points": 1000}
    for key, maximum in caps.items():
        value = values.get(key, 100)
        if type(value) is not int or not 1 <= value <= maximum:
            raise SourceError("invalid_research_budget")
    seconds = values["max_seconds"]
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 120:
        raise SourceError("invalid_research_budget")
    # These endpoints must not incur paid spend. Provider free-credit usage is
    # reported separately when exposed; a zero here is not a quota entitlement.
    if type(values.get("max_cost_usd", 0)) not in (int, float) or values.get("max_cost_usd", 0) != 0:
        raise SourceError("paid_spend_not_authorized")
    return values


def _budget(values):
    values = normalize_budget(values)
    return SourceBudget(values["max_requests"], values["max_items"],
                        max_graphql_points=values.get("max_graphql_points", 100),
                        max_bytes_per_run=values["max_bytes_per_run"]), values["max_seconds"]


def _specialist(source):
    return import_module("scrapers.sources." + _SPECIALISTS[source][0])


def _query(source, query):
    if source in HELD:
        raise SourceError("source_permission_hold")
    if source not in SOURCE_KINDS:
        raise SourceError("unsupported_research_source")
    if source in _SPECIALISTS:
        extras = set(_SPECIALISTS[source][1])
        if (not isinstance(query, dict) or not {"identifier_kind", "target"} <= query.keys()
                or set(query) - {"identifier_kind", "target"} - extras
                or query["identifier_kind"] not in SOURCE_KINDS[source]):
            raise SourceError("unsupported_research_query")
        _public_fields(query)
        if len(_encoded(query)) > 4096:
            raise SourceError("research_query_too_large")
        query = dict(query)
        # Scholarly validators use the same approved fields inside targets.
        if source in {"semantic_scholar", "preprints"} and set(query) & extras:
            if isinstance(query["target"], dict):
                raise SourceError("unsupported_research_query")
            field = "query" if source == "semantic_scholar" else "doi" if query["identifier_kind"] == "doi" else "category"
            query["target"] = {field: query["target"],
                               **{key: query.pop(key) for key in tuple(extras) if key in query}}
        module = _specialist(source)
        prepare = getattr(module, "prepare_research_job", getattr(module, "research_job", None))
        if not callable(prepare):
            raise SourceError("research_route_not_implemented")
        prepared = prepare(query)
        if (not isinstance(prepared, dict) or prepared.get("person_id") is not None
                or prepared.get("tracked_entity") is not None
                or prepared.get("source", source) != source):
            raise SourceError("research_identity_link_rejected")
        prepared = {key: value for key, value in prepared.items() if key not in {"source", "person_id"}}
        _public_fields(prepared)
        return {**prepared, "source": source, "person_id": None}
    if (not isinstance(query, dict) or not {"identifier_kind", "target"} <= query.keys()
            or set(query) - {"identifier_kind", "target", "expected_author_id"}
            or query["identifier_kind"] not in SOURCE_KINDS[source]
            or ("expected_author_id" in query and
                (source != "openalex" or query["identifier_kind"] != "doi"))):
        raise SourceError("unsupported_research_query")
    _public_fields(query)
    if len(_encoded(query)) > 4096:
        raise SourceError("research_query_too_large")
    kind, target = query["identifier_kind"], query["target"]
    valid = True
    if kind == "doi":
        valid = isinstance(target, str) and bool(providers._doi(target))
        target = providers._doi(target) if valid else target
    elif kind == "openalex_author":
        valid = isinstance(target, str) and bool(openalex.AUTHOR.fullmatch(target))
    elif kind in {"name_institution", "people_search"}:
        field = "name" if kind == "name_institution" else "query"
        if isinstance(target, str):
            target = {field: target}
        valid = (isinstance(target, dict) and not set(target) - {field, "ror_id"}
                 and isinstance(target.get(field), str) and 1 <= len(target[field].strip()) <= 200
                 and isinstance(target.get("ror_id", ""), str)
                 and (not target.get("ror_id") or bool(ror.ROR_ID.fullmatch(target["ror_id"]))))
    elif kind == "github_username":
        valid = isinstance(target, str) and bool(github_graphql.LOGIN.fullmatch(target))
    elif kind == "github_repository":
        if isinstance(target, str):
            target = [target]
        valid = (isinstance(target, list) and 1 <= len(target) <= 2
                 and all(isinstance(repo, str) and github_graphql.REPO.fullmatch(repo)
                         and all(part not in {".", ".."} for part in repo.split("/")) for repo in target))
    elif kind == "hf_author":
        valid = isinstance(target, str) and huggingface._valid_name(target) and target.lower() not in huggingface._RESERVED
    elif kind == "hf_repo":
        parts = target.partition(":") if isinstance(target, str) else ("", "", "")
        valid = parts[0] in {"model", "dataset"} and huggingface._valid_repo(parts[2])
    elif kind == "arxiv_id":
        valid = isinstance(target, str) and bool(huggingface._ARXIV.fullmatch(target))
    elif kind == "ror_id":
        bare = target.removeprefix("https://ror.org/") if isinstance(target, str) else ""
        valid = bool(ror.ROR_ID.fullmatch(bare))
    elif kind == "affiliation_string":
        valid = isinstance(target, str) and 1 <= len(target.strip()) <= 300
    elif kind == "hn_item_id":
        valid = isinstance(target, str) and bool(re.fullmatch(r"[1-9][0-9]{0,11}", target))
    elif kind == "pypi_package":
        valid = isinstance(target, str) and len(target) <= 200 and bool(providers._PACKAGE.fullmatch(target))
        if valid:
            target = re.sub(r"[-_.]+", "-", target).lower()
    expected = query.get("expected_author_id")
    if expected is not None and (not isinstance(expected, str) or not openalex.AUTHOR.fullmatch(expected)):
        valid = False
    if not valid:
        raise SourceError("unsupported_research_query")
    return {"source": source, "person_id": None, **query, "target": target}


def _binding(source):
    if source in _SPECIALISTS:
        module = _specialist(source)
        return getattr(module, "RESEARCH_SPEC", module.SPEC), module.collect
    modules = {"github": github_graphql, "huggingface": huggingface,
               "ror": ror, "openalex": openalex}
    if source in modules:
        module = modules[source]
        return module.SPEC, _collect_openalex if source == "openalex" else module.collect
    row = next(row for row in providers.list_providers() if row["name"] == source)
    spec = AdapterSpec(
        name=source, identifier_kinds=(legacy.IDENTIFIERS[source],),
        hosts=(legacy.HOSTS[source],), terms_url=row["terms_url"],
        terms_reviewed_on=row["reviewed_on"],
        rate_limit={"min_interval_seconds": 1.0},
        fact_kinds=legacy.KINDS[source], max_fact_bytes=2048,
        max_unlinked_per_run=0,
    )
    return spec, legacy.collect


class ResearchContext(SourceContext):
    """Temporary sink, deliberately not an automatic observation envelope.

    The 4096-byte research-record cap includes provenance and data. It is
    separate from unchanged legacy stored-fact caps and run-level output
    budgets. Candidate records have their own explicit bounded cap.
    """

    persistence_mode = "research"
    max_record_bytes = MAX_RESEARCH_RECORD_BYTES

    def __init__(self, *args, freshness=None, **kwargs):
        super().__init__(*args, mode="lookup", **kwargs)
        self.evidence = []
        self.provider_usage = []
        self.freshness_policy = normalize_policy(freshness)
        self.record_http = {}

    def latest_data_response(self):
        return next((row for row in reversed(self.request_metrics)
                     if row.get("body_decoded") and 200 <= (row.get("http_status") or 0) < 300
                     and urlsplit(row["url"]).path != "/robots.txt"), None)

    def research_record_size(self, source_id, source_url, kind, data):
        # _stamp() always emits this exact-width UTC format. The same builder
        # and UTF-8 serializer are used at emit, so this is the record size,
        # not an estimate based on a legacy storage envelope.
        return len(_encoded(_research_record(
            self.spec.name, source_id, source_url, kind, data,
            "2000-01-01T00:00:00.000000+00:00")))

    def emit(self, source_id, source_url, kind, data, *, person_id=None):
        if person_id is not None or self.job.get("person_id") or self.job.get("tracked_entity"):
            raise SourceError("research_identity_link_rejected")
        if kind not in self.spec.fact_kinds and not (self.spec.name == "openalex" and kind == "publication"):
            raise SourceError("undeclared_research_kind")
        self._url(source_url, host_check=False)
        _public_fields(data)
        _public_fields(source_url)
        if not self._output_gate():
            return
        item = _research_record(self.spec.name, source_id, source_url, kind, data, _stamp())
        size = len(_encoded(item))
        if size > self.max_record_bytes:
            raise SourceError("research_item_too_large")
        if self.budget.bytes_emitted + self.state.get("candidate_bytes", 0) + size > self.budget.max_bytes_per_run:
            raise SourceError("byte_budget_exhausted")
        self.evidence.append(item)
        self.record_http[id(item)] = self.latest_data_response()
        self.budget.items_used += 1
        self.budget.bytes_emitted += size
        compaction = data.get("research_compaction")
        if isinstance(compaction, dict) and compaction.get("partial") is True:
            self.state["research_compacted"] = True

    def _append_candidate(self, candidate):
        _public_fields(candidate)
        if not self._output_gate():
            return
        author_id = (candidate.get("author") or {}).get("id")
        if self.spec.name != "openalex" or not openalex.AUTHOR.fullmatch(str(author_id)):
            raise SourceError("invalid_claim_proposal")
        item = {"source": "openalex", "url": "https://openalex.org/" + author_id,
                "retrieved_at": _stamp(), "identity_status": "unconfirmed_provider_candidate",
                "candidate": candidate}
        size = len(_encoded(item))
        if size > MAX_RESEARCH_CANDIDATE_BYTES:
            raise SourceError("research_item_too_large")
        if self.budget.bytes_emitted + self.state.get("candidate_bytes", 0) + size > self.budget.max_bytes_per_run:
            raise SourceError("byte_budget_exhausted")
        self.candidates.append(item)
        self.record_http[id(item)] = self.latest_data_response()
        self.state["candidate_bytes"] = self.state.get("candidate_bytes", 0) + size
        self.state["candidate_count"] = self.state.get("candidate_count", 0) + 1

    def propose_claim(self, *args, **kwargs):
        raise SourceError("research_identity_link_rejected")

    def json(self, url, **kwargs):
        if self.spec.name == "openalex" and (kwargs.get("headers") or kwargs.get("secret_query")):
            raise SourceError("account_linked_request_not_authorized")
        payload = super().json(url, **kwargs)
        if self.spec.name == "openalex" and isinstance(payload, dict):
            meta = payload.get("meta") or {}
            usage = {key: meta[key] for key in ("cost", "cost_usd")
                     if isinstance(meta, dict) and type(meta.get(key)) in (int, float)
                     and math.isfinite(meta[key]) and meta[key] >= 0}
            self.provider_usage.append(usage or None)
        return payload


def _work(row):
    if not isinstance(row, dict) or not re.fullmatch(r"https://openalex\.org/W[0-9]+", str(row.get("id", ""))):
        raise SourceError("openalex_work_schema")
    return {**openalex._work_summary(row),
            **{key: row[key] for key in ("publication_date", "updated_date") if isinstance(row.get(key), str)}}


def _collect_openalex(job, ctx):
    """Anonymous, bounded public records; original keyed adapter is unchanged."""
    kind, target = job["identifier_kind"], job["target"]
    if kind == "openalex_author":
        if not isinstance(target, str) or not openalex.AUTHOR.fullmatch(target):
            raise SourceError("invalid_openalex_author")
        author_id = target.rsplit("/", 1)[-1].upper()
        author = ctx.json("https://api.openalex.org/authors/" + author_id
                          + "?select=" + openalex.SELECT_AUTHOR)
        if not isinstance(author, dict) or author.get("id") != "https://openalex.org/" + author_id:
            raise SourceError("openalex_author_mismatch")
        ctx.returned(1)
        ctx.emit("author:" + author_id, author["id"], "scholar_profile", {
            "openalex_author_id": author_id, "display_name": author.get("display_name"),
            "works_count": author.get("works_count"), "cited_by_count": author.get("cited_by_count"),
            "affiliations": openalex._affiliations(author.get("affiliations")),
            "basis": "provider_author_record_not_verified_person_match",
        })
        return
    if kind == "doi":
        doi = providers._doi(target)
        if not doi:
            raise SourceError("invalid_doi")
        fields = openalex.SELECT_WORK + ",display_name,publication_date,updated_date,is_retracted"
        row = ctx.json("https://api.openalex.org/works/doi:" + quote(doi, safe="") + "?select=" + fields)
        summary = _work(row)
        if summary.get("doi") != doi:
            raise SourceError("openalex_work_mismatch")
        expected = job.get("expected_author_id")
        if expected is not None:
            if not isinstance(expected, str) or not openalex.AUTHOR.fullmatch(expected):
                raise SourceError("invalid_openalex_author")
            expected = expected.rsplit("/", 1)[-1].upper()
            ids = {str((a.get("author") or {}).get("id", "")).rsplit("/", 1)[-1].upper()
                   for a in row.get("authorships", []) if isinstance(a, dict)}
            if expected not in ids:
                raise SourceError("expected_author_not_on_work")
            summary["expected_author_id"] = expected
            summary["authorship_basis"] = "provider_asserted_not_person_identity"
        ctx.returned(1)
        summary.update(title=str(row.get("display_name") or "")[:300],
                       published_at=row.get("publication_date"), is_retracted=row.get("is_retracted"))
        ctx.emit("doi:" + doi, row["id"], "publication", summary)
        return
    if not isinstance(target, dict):
        raise SourceError("invalid_candidate_query")
    field = "name" if kind == "name_institution" else "query"
    if set(target) - {field, "ror_id"} or not isinstance(target.get(field), str) or not 1 <= len(target[field].strip()) <= 200:
        raise SourceError("invalid_candidate_query")
    rid = target.get("ror_id", "")
    if not isinstance(rid, str) or (rid and not ror.ROR_ID.fullmatch(rid)):
        raise SourceError("invalid_candidate_query")
    if kind == "name_institution":
        filtered = ",last_known_institutions.ror:https://ror.org/" + rid if rid else ""
        payload = ctx.json("https://api.openalex.org/authors?search=" + quote(target[field].strip(), safe="")
                           + "&filter=works_count:>0" + filtered + "&per_page=5&select=" + openalex.SELECT_AUTHOR_SEARCH)
        rows = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise SourceError("openalex_search_schema")
        ctx.returned(len(rows))
        for author in rows[:5]:
            aid = str(author.get("id", "")).rsplit("/", 1)[-1] if isinstance(author, dict) else ""
            if not openalex.AUTHOR.fullmatch(aid):
                raise SourceError("openalex_author_mismatch")
            ctx.propose({"author": {"id": aid, "display_name": author.get("display_name"), "orcid": author.get("orcid")},
                         "works": [], "affiliations": [
                             {"ror_id": value} for value in openalex._ror_ids(author.get("last_known_institutions"))],
                         "coauthors": []})
        return
    filters = ["authorships.institutions.ror:https://ror.org/" + rid] if rid else []
    policy = ctx.freshness_policy
    if policy["date_basis"] == "publication":
        for name, filter_field in (("since", "from_publication_date"), ("until", "to_publication_date")):
            if isinstance(policy[name], str) and re.match(r"^\d{4}-\d{2}-\d{2}(?:$|T)", policy[name]):
                filters.append(filter_field + ":" + policy[name][:10])
    filtered = "&filter=" + ",".join(filters) if filters else ""
    page_size = min(10, ctx.remaining_items)
    payload = ctx.json("https://api.openalex.org/works?search=" + quote(target[field].strip(), safe="")
                       + filtered + "&per_page=" + str(page_size) + "&sort=publication_date:desc&select="
                       + openalex.SELECT_WORK + ",publication_date,updated_date")
    rows = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise SourceError("openalex_search_schema")
    ctx.returned(len(rows))
    count = (payload.get("meta") or {}).get("count") if isinstance(payload.get("meta"), dict) else None
    if type(count) is int and count > len(rows):
        ctx.window_limited = True
    candidates = {}
    for row in rows[:page_size]:
        work = _work(row)
        if not isinstance(row.get("authorships"), list):
            raise SourceError("openalex_work_schema")
        for authorship in row["authorships"][:100]:
            if not isinstance(authorship, dict) or not isinstance(authorship.get("author"), dict):
                continue
            author = authorship["author"]
            aid = str(author.get("id", "")).rsplit("/", 1)[-1]
            rids = openalex._ror_ids(authorship.get("institutions"))
            if not openalex.AUTHOR.fullmatch(aid) or (rid and rid not in rids):
                continue
            if aid not in candidates and len(candidates) >= 5:
                continue
            candidate = candidates.setdefault(aid, {
                "author": {"id": aid, "display_name": author.get("display_name"), "orcid": author.get("orcid")},
                "works": [], "affiliations": [], "coauthors": []})
            candidate["works"].append({**work, "authorship_position": authorship.get("author_position"),
                                       "institution_ror_ids": rids})
    for candidate in candidates.values():
        ctx.propose(candidate)


def _http_metric(metric, source):
    result = {key: value for key, value in metric.items() if key != "response_headers"}
    hints = {}
    response_dates = {}
    for key, value in metric["response_headers"].items():
        if key in {"date", "last-modified"}:
            try:
                parsed = parsedate_to_datetime(value)
                if parsed.tzinfo is not None:
                    response_dates[key] = parsed.isoformat()
            except (ValueError, TypeError, OverflowError):
                pass
            continue
        if key == "age":
            if re.fullmatch(r"[0-9]{1,12}", value):
                response_dates["age_seconds"] = int(value)
            continue
        if re.fullmatch(r"[0-9]{1,12}", value):
            hints[key] = int(value)
        elif key in {"deprecation", "sunset"}:
            try:
                hints[key] = parsedate_to_datetime(value).isoformat()
            except (ValueError, TypeError, OverflowError):
                pass
        elif key == "x-rate-limit-interval" and re.fullmatch(r"[0-9]{1,6}(?:ms|s)", value):
            hints[key] = value
        elif key in {"ratelimit", "ratelimit-policy"}:
            for name, number in re.findall(r"(?:^|;)(r|t|q|w)=([0-9]{1,12})(?=;|$)", value):
                hints[key + "_" + name] = int(number)
    if source == "openalex" and "x-ratelimit-reset" in hints:
        hints["reset_basis"] = "seconds_until_reset"
    elif source == "github" and "x-ratelimit-reset" in hints:
        hints["reset_basis"] = "utc_epoch_seconds"
    result["quota_hints"] = hints
    result["http_observations"] = response_dates
    return result


def _attach_freshness(result, ctx, policy, *, fixture=False, collector_completed=False):
    """Execution and event dates stay outside the exact-sized evidence records."""
    records = result["evidence"] + result["candidates"]
    limitations = ["A current HTTP read is not proof of upstream currency, person identity or exhaustive coverage."]
    if policy["since"] is not None or policy["until"] is not None:
        limitations.append("A window match applies to the stated dates, not every linked entity or every fact.")
    coverage = ("truncated" if result["status"] in {"bounded", "partial"} else
                "bounded" if collector_completed else "unknown")
    last = ctx.request_metrics[-1] if ctx is not None and ctx.request_metrics else None
    data_response = ctx.latest_data_response() if ctx is not None else None
    checked = last.get("completed_at") if last and last.get("http_status") is not None else None
    if fixture and last:
        status, basis, retrieved = "fixture", "none", None
    elif records and any(ctx.record_http.get(id(item)) for item in records):
        status, basis = "retrieved_this_fetch", "gateway_http"
        retrieved = data_response["completed_at"]
    elif collector_completed and data_response is not None and not records:
        status, basis, retrieved = "checked_empty", "gateway_http", None
        limitations.append("This bounded empty response is not an absence or complete-coverage claim.")
    elif last:
        status, basis, retrieved = "attempt_failed", "gateway_http", None
    else:
        status, basis, retrieved = "not_executed", "none", None
    all_observations = []
    rows = []
    for item in records:
        observations = source_date_observations(result["source"], item.get("data", item.get("candidate")))
        all_observations.extend(row for row in observations if row not in all_observations)
        metric = ctx.record_http.get(id(item)) if ctx is not None else None
        record_status = "fixture" if fixture else "retrieved_this_fetch" if metric else "unverified"
        stamp = metric["completed_at"] if metric else None
        rows.append(build_freshness(
            retrieval_status=record_status, retrieval_basis="gateway_http" if metric and not fixture else "none",
            response_checked_at=stamp, content_retrieved_at=stamp if metric and not fixture else None,
            policy=policy, date_observations=observations, default_basis=DEFAULT_BASES.get(result["source"]),
            coverage=coverage, limitations=limitations))
    result["freshness"] = build_freshness(
        retrieval_status=status, retrieval_basis=basis, response_checked_at=checked,
        content_retrieved_at=retrieved, policy=policy, date_observations=all_observations[:100],
        default_basis=DEFAULT_BASES.get(result["source"]), coverage=coverage, limitations=limitations)
    result["record_freshness"] = rows


def fetch(source, query, *, budget=None, allow_network=False, transport=None, freshness=None):
    """Fetch one explicitly selected route; no input/output database linkage.

    A fixture transport is clearly marked and never constitutes live proof.
    max_cost_usd must be zero. Anonymous OpenAlex may consume provider free
    quota; no account/key fallback or entitlement assumption is permitted.
    """
    started, clock = _stamp(), time.monotonic()
    result = {"schema": SCHEMA, "source": source if isinstance(source, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", source) else "unknown",
              "persistence_mode": "research", "persistable": False, "status": "planned", "executed": False,
              "started_at": started, "checked_at": None, "finished_at": None,
              "evidence": [], "candidates": [], "errors": [],
              "verification_kind": "plan",
              "limitations": ["Bounded source metadata is not exhaustive coverage or verified person identity."],
              "metrics": {"requests_used": 0, "items_used": 0, "bytes_emitted": 0,
                          "elapsed_seconds": 0.0, "estimated_cost_usd": 0.0,
                          "paid_spend_usd": 0.0, "graphql_points": 0, "http": []}}
    ctx, collector_completed = None, False
    policy = normalize_policy()
    try:
        try:
            policy = policy_for_query(source, query, freshness)
        except (ValueError, TypeError):
            raise SourceError("invalid_freshness_policy") from None
        if type(allow_network) is not bool:
            raise SourceError("explicit_network_flag_required")
        if not isinstance(source, str):
            raise SourceError("unsupported_research_source")
        if source in {"web", "pubmed"}:
            _budget(budget)
            _public_fields(query)
            question = query.get("query") if isinstance(query, dict) and set(query) == {"query"} else query
            if (isinstance(query, dict) and set(query) == {"identifier_kind", "target"}
                    and query["identifier_kind"] in {"topic", "query"}):
                question = query["target"]  # Legacy CLI wrapper, not a local native identifier route.
            if not isinstance(question, str) or not 1 <= len(question.strip()) <= 1000:
                raise SourceError("invalid_native_query")
            result.update(status="requires_native_tools", tools=_native_route(source)["tools"])
            result["limitations"].append(
                "No native tool was executed. Use the named Factory tools with the public query; "
                "this local gateway does not proxy native tools.")
            return result
        if source not in SOURCE_KINDS and source not in HELD:
            pages = import_module("scrapers.sources.research_pages")
            if source in pages.ROUTE_KINDS:
                _budget(budget)
                _public_fields(query)
                if len(_encoded(query)) > 4096:
                    raise SourceError("research_query_too_large")
                plan = pages.research_plan(source, query, freshness=policy)
                _public_fields(plan)
                result.update(status=plan["status"], tools=["FetchUrl"], native_plan=plan)
                result["limitations"].extend(next(
                    row["limitations"] for row in pages.native_routes() if row["source"] == source))
                result["limitations"].append(
                    "No native page was read. Follow the permission decision and named native "
                    "steps; this local gateway does not proxy FetchUrl.")
                return result
        job = _query(source, query)
        limits, seconds = _budget(budget)
        spec, collector = _binding(source)
        if spec.access != "allowed_metadata":
            raise SourceError("source_permission_hold")
        if not allow_network:
            return result
        ctx = ResearchContext(spec, job, limits, allow_network=True, transport=transport,
                              freshness=policy,
                              deadline_at=datetime.now(timezone.utc) + timedelta(seconds=seconds))
        collector(job, ctx)
        ctx.check_deadline()
        collector_completed = True
        result["status"] = ("bounded" if ctx.window_limited else "partial" if ctx.state.get("research_compacted")
                            else "observed" if ctx.evidence or ctx.candidates else "empty")
    except SourceError as exc:
        result["errors"].append({"code": exc.code, **exc.metadata})
        if ctx is not None and ctx.spec.name == "openalex":
            # The old shared helper's reset spelling is epoch-based. OpenAlex's
            # documented value is relative; do not publish an incorrect date.
            result["errors"][-1].pop("rate_limit_reset_at", None)
        bounded = exc.code in {"request_budget_exhausted", "byte_budget_exhausted",
                               "item_budget_exhausted", "page_budget_exhausted", "deadline_reached"}
        has_output = ctx is not None and (ctx.evidence or ctx.candidates)
        result["status"] = "bounded" if bounded else "partial" if has_output else "unavailable"
    except Exception:
        result["errors"].append({"code": "source_response_invalid"})
        result["status"] = "partial" if ctx is not None and (ctx.evidence or ctx.candidates) else "unavailable"
    finally:
        if ctx is not None:
            result["evidence"], result["candidates"] = ctx.evidence, ctx.candidates
            result["metrics"].update(
                requests_used=ctx.budget.requests_used,
                items_used=ctx.budget.items_used + ctx.state.get("candidate_count", 0),
                bytes_emitted=ctx.budget.bytes_emitted + ctx.state.get("candidate_bytes", 0),
                graphql_points=ctx.budget.graphql_cost,
                http=[_http_metric(item, source) for item in ctx.request_metrics])
            result["metrics"]["provider_usage"] = ctx.provider_usage
            if ctx.state.get("research_compacted"):
                result["limitations"].append(
                    "Some metadata fields were omitted or shortened to fit the research record cap; "
                    "research_compaction identifies those fields.")
            if ctx.state.get("github_rate_limit"):
                result["metrics"]["github_rate_limit"] = ctx.state["github_rate_limit"]
            result["checked_at"] = _stamp() if ctx.budget.requests_used else None
            if ctx.budget.requests_used:
                result["verification_kind"] = "fixture" if transport is not None else "live"
                result["executed"] = transport is None
        result["finished_at"] = _stamp()
        result["metrics"]["elapsed_seconds"] = round(time.monotonic() - clock, 6)
        _attach_freshness(result, ctx, policy, fixture=transport is not None,
                          collector_completed=collector_completed)
    return result


def _native_route(source):
    tools = {"web": ["WebSearch", "FetchUrl"],
             "pubmed": ["pubmed__search_pubmed", "pubmed__fetch_articles"]}[source]
    return {"source": source, "execution": "native", "gateway_fetch": False,
            "identifier_kinds": [], "tools": tools, "query_fields": ["query"],
            "support_status": "supported", "readiness": "unverified",
            "limitations": ["Requires actual native tools; the local gateway returns an unexecuted handoff only."]}


def _structured_targets(source):
    return {
        "openalex": {
            "name_institution": {"required": ["name"], "optional": ["ror_id"]},
            "people_search": {"required": ["query"], "optional": ["ror_id"]},
        },
        "nih_reporter": {
            "pi_name_org": {"required": ["first_name", "last_name", "org"], "optional": ["fiscal_years"]},
            "org_recent_awards": {"required": ["org", "since_date"], "optional": []},
        },
        "nsf_awards": {
            "nsf_pi_name": {"required": ["name"], "optional": ["awardee", "date_start"], "string_also_allowed": True},
            "nsf_org_program": {"required": ["org", "program", "date_start"], "optional": []},
        },
        "semantic_scholar": {
            "topic": {"required": ["query"], "optional": ["year"], "string_also_allowed": True},
        },
        "preprints": {
            "doi": {"required": ["doi"], "optional": ["server"], "string_also_allowed": True},
            "category_window": {"required": ["category", "date_from", "date_to"], "optional": ["server"]},
        },
        "imo_official": {
            "imo_year": {"required": ["year"], "optional": [
                "contestant_id", "country_iso", "awards", "include_non_medalists"], "string_also_allowed": True},
        },
        "icpc_world_finals": {
            "wf_results": {"required": ["year"], "optional": ["include_honors"]},
        },
    }.get(source, {})


def list_routes():
    """Pure route inventory, never a declaration of current runtime health."""
    rows = [_native_route(source) for source in ("web", "pubmed")]
    rows.extend(import_module("scrapers.sources.research_pages").native_routes())
    for source, kinds in SOURCE_KINDS.items():
        docs, endpoint, version = _DOCS[source]
        rows.append({
            "source": source, "execution": "local", "gateway_fetch": True,
            "identifier_kinds": list(kinds),
            "query_fields": ["identifier_kind", "target"] + (
                ["expected_author_id"] if source == "openalex" else ["match_terms"] if source == "program_cohorts" else []),
            "structured_targets": _structured_targets(source),
            "official_docs_url": docs, "endpoint": endpoint, "api_version": version,
            "docs_checked_at": None if source in {"hn", "pypi", "program_cohorts"} else "2026-11-12", "support_status": "supported",
            "readiness": "unverified",
            "authentication": ("existing_bearer" if source == "github" else
                               "anonymous_or_existing_api_key_header" if source == "semantic_scholar" else "anonymous"),
            "limitations": ["Public source records only; no identity links, database writes or exhaustive coverage."],
        })
        if source in {"openalex", "arxiv", "semantic_scholar"}:
            rows[-1]["default_identifier_kind"] = "people_search" if source == "openalex" else "topic"
    rows.extend({"source": source, "execution": "local", "gateway_fetch": False,
                 "support_status": "unsupported", "readiness": "held",
                 "identifier_kinds": [], "query_fields": [], "limitations": ["Existing source permission/access hold."]}
                for source in sorted(HELD))
    return rows


def as_export_sources(result, *, start_index=1):
    """Pure mapping to research bundle source rows, never prose or a DB write.

    Only actual live gateway evidence can become export sources. Offline
    fixtures/plans cannot silently turn into evidence for a paper.
    """
    if type(start_index) is not int or start_index < 1:
        raise ValueError("Export source indexes must be positive integers.")
    if (not isinstance(result, dict) or result.get("schema") != SCHEMA
            or result.get("persistable") is not False
            or result.get("persistence_mode") != "research"):
        raise ValueError("Expected a stateless source-evidence result.")
    if result.get("verification_kind") != "live":
        if not result.get("evidence") and not result.get("candidates"):
            return []
        raise ValueError("Plans and fixtures are not live export evidence.")
    if not result.get("checked_at") or not result.get("metrics", {}).get("requests_used"):
        return []
    source = result["source"]
    docs, endpoint, version = _DOCS[source]
    exported = []
    for record_index, item in enumerate(result.get("evidence", []) + result.get("candidates", [])):
        data = item.get("data", item.get("candidate"))
        _public_fields(data)
        title = data.get("title") or data.get("display_name") or data.get("name")
        if not title and isinstance(data.get("author"), dict):
            title = "Unconfirmed author candidate: " + str(data["author"].get("display_name") or data["author"]["id"])
        if isinstance(title, list):
            title = title[0] if title else None
        title = str(title or source + " " + item.get("kind", "metadata"))[:500]
        published = next((value for key in ("published_at", "publication_date", "firstPublicationDate", "release_at", "modified")
                          if isinstance((value := data.get(key)), str)
                          and re.match(r"^\d{4}-\d{2}-\d{2}(?:$|T)", value)), None)
        stamp = item["retrieved_at"]
        exported.append({
            "id": "S" + str(len(exported) + start_index), "title": title, "url": item["url"],
            "status": "partial" if result["status"] in {"partial", "bounded"} else "metadata_only",
            "content_kind": "metadata", "evidence": _encoded(data).decode(),
            "checked_at": stamp, "published_at": published,
            "provenance": "Temporary public metadata through research_sources.fetch; "
                          "not a verified person identity, current membership or full-text reading.",
            "tool": {"name": "research_sources." + source, "version": None,
                     "status": "available", "checked_at": stamp,
                     "official_docs_url": docs, "endpoint": endpoint, "api_version": version,
                     "docs_checked_at": None if source in {"hn", "pypi", "program_cohorts"} else "2026-11-12",
                     "last_adapter_verified_at": stamp,
                     "verification_kind": "dated_live_adapter", "support_status": "supported"},
        })
        sidecars = result.get("record_freshness", [])
        if record_index < len(sidecars):
            exported[-1]["freshness"] = sidecars[record_index]
    return exported

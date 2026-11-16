"""Bounded Semantic Scholar Graph v1 bibliographic metadata, research only."""
import re
from urllib.parse import quote, urlencode

from ..research_freshness import window_bounds
from ._scholarly import (
    ARXIV_ID, DOI, emit_rows, names, public_text, research_only,
    research_query, target_fields, text,
)
from .registry import AdapterSpec, SourceError, credential

SPEC = AdapterSpec(
    name="semantic_scholar", identifier_kinds=("paper_id", "topic"),
    hosts=("api.semanticscholar.org",),
    terms_url="https://www.semanticscholar.org/product/api/license",
    terms_reviewed_on="2026-11-12", credential_env=("SEMANTIC_SCHOLAR_API_KEY",),
    rate_limit={"min_interval_seconds": 1.2, "documented_limit": "introductory API key 1 request/second"},
    max_fact_bytes=2048, fact_kinds={"publication_metadata": "linked_or_discovery"},
)
_BASE = "https://api.semanticscholar.org/graph/v1"
_FIELDS = "paperId,title,year,publicationDate,venue,citationCount,externalIds,authors.name"
_HASH = re.compile(r"[0-9a-fA-F]{40}")


def prepare_research_job(query):
    kind, target = research_query(query, SPEC.identifier_kinds)
    if kind == "topic" and isinstance(target, dict):
        fields = target_fields(target, required=("query",), optional=("year",))
        return {"identifier_kind": kind, "target": public_text(fields.pop("query")), **fields}
    return {"identifier_kind": kind, "target": public_text(target)}


research_job = prepare_research_job


def _paper_id(target):
    if _HASH.fullmatch(target):
        return True
    if target.startswith("DOI:"):
        return bool(DOI.fullmatch(target[4:]))
    if target.startswith("ARXIV:"):
        return bool(ARXIV_ID.fullmatch(target[6:]))
    return bool(re.fullmatch(r"(?:PMID|CorpusId):[0-9]{1,12}", target))


def collect(job, ctx):
    research_only(ctx)
    target = public_text(job.get("target"))
    kind = job.get("identifier_kind")
    if kind == "paper_id":
        if not _paper_id(target):
            raise SourceError("invalid_job")
        url = _BASE + "/paper/" + quote(target, safe="") + "?" + urlencode({"fields": _FIELDS})
    elif kind == "topic":
        params = {"query": target, "limit": min(10, max(1, ctx.remaining_items)),
                  "offset": 0, "fields": _FIELDS}
        year = job.get("year")
        if year is not None:
            if not isinstance(year, str) or not re.fullmatch(r"\d{4}(?:-\d{4})?", year):
                raise SourceError("invalid_job")
            params["year"] = year
        policy = getattr(ctx, "freshness_policy", {})
        if policy.get("date_basis") in (None, "publication"):
            years = year.split("-") if year is not None else []
            lower = int(years[0]) if years else None
            upper = int(years[-1]) if years else None
            since, until = window_bounds(policy)
            # The shared helper accounts for partial dates and UTC offsets.
            # Years remain only a coarse provider prefilter, not eligibility.
            if since is not None:
                lower = since.year if lower is None else max(lower, since.year)
            if until is not None:
                upper = until.year if upper is None else min(upper, until.year)
            if lower is not None and upper is not None:
                if lower > upper:
                    ctx.returned(0)
                    return
                params["year"] = f"{lower:04d}" if lower == upper else f"{lower:04d}-{upper:04d}"
        url = _BASE + "/paper/search?" + urlencode(params)
    else:
        raise SourceError("unsupported_identifier_kind")
    key = credential("SEMANTIC_SCHOLAR_API_KEY", required=False)
    # An existing key is always used. A rejection never triggers an anonymous
    # retry. Without a key, the documented public route remains rate limited.
    payload = ctx.json(url, headers={"x-api-key": key} if key else {})
    if not isinstance(payload, dict) or payload.get("error") or payload.get("message"):
        raise SourceError("provider_rejected")
    papers = payload.get("data") if kind == "topic" else [payload]
    if not isinstance(papers, list):
        raise SourceError("unexpected_response")
    if kind == "topic":
        total = payload.get("total")
        if type(total) is not int or total < 0:
            raise SourceError("unexpected_response")
        if payload.get("next") is not None or total > len(papers):
            ctx.window_limited = True
    rows = []
    seen = set()
    for paper in papers:
        if not isinstance(paper, dict) or not _HASH.fullmatch(str(paper.get("paperId") or "")):
            raise SourceError("unexpected_response")
        identifier = paper["paperId"].lower()
        if kind == "paper_id" and _HASH.fullmatch(target) and target.lower() != identifier:
            raise SourceError("identifier_mismatch")
        external = paper.get("externalIds") or {}
        if not isinstance(external, dict):
            raise SourceError("unexpected_response")
        if kind == "paper_id" and ":" in target:
            prefix, expected = target.split(":", 1)
            key_name = {"ARXIV": "ArXiv", "DOI": "DOI", "PMID": "PubMed", "CorpusId": "CorpusId"}[prefix]
            actual = str(external.get(key_name) or "")
            if actual.lower() != expected.lower():
                raise SourceError("identifier_mismatch")
        authors = paper.get("authors") or []
        if not isinstance(authors, list) or not text(paper.get("title")):
            raise SourceError("unexpected_response")
        data = {"paper_id": identifier, "title": text(paper["title"]),
                "year": paper.get("year"), "publication_date": paper.get("publicationDate"),
                "venue": text(paper.get("venue"), 100),
                "citation_count": paper.get("citationCount"),
                "external_ids": {k: text(v, 180) for k, v in external.items()
                                 if k in {"DOI", "ArXiv", "PubMed", "CorpusId"}},
                "attribution": "Semantic Scholar",
                **names([a.get("name") for a in authors if isinstance(a, dict)])}
        if identifier not in seen:
            rows.append((identifier, "https://www.semanticscholar.org/paper/" + identifier, data))
            seen.add(identifier)
    emit_rows(ctx, rows)

"""Read-only bioRxiv/medRxiv DOI and dated category metadata, one page."""
import re
from datetime import date
from urllib.parse import urlencode

from ..research_freshness import date_observation, window_bounds
from ._scholarly import (
    emit_rows, names, public_text, research_only, research_query, target_fields, text,
)
from .registry import AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="preprints", identifier_kinds=("doi", "category_window"),
    hosts=("api.biorxiv.org",), terms_url="https://api.biorxiv.org/",
    terms_reviewed_on="2026-11-12",
    rate_limit={"min_interval_seconds": 2.0, "documented_limit": "unspecified; conservative serial reads",
                "details_page_size": 30},
    max_fact_bytes=2048, fact_kinds={"publication_metadata": "linked_or_discovery"},
)
_BASE = "https://api.biorxiv.org/details"
# openRxiv switched new bioRxiv/medRxiv DOIs on 2025-12-01. Old DOIs remain
# valid: https://connect.biorxiv.org/news/2025/11/18/preprint_dois
_DOI = re.compile(r"10\.(?:1101|64898)/[0-9]+(?:\.[0-9]+)*", re.I)


def prepare_research_job(query):
    kind, target = research_query(query, SPEC.identifier_kinds)
    if kind == "doi" and isinstance(target, str):
        return {"identifier_kind": kind, "target": public_text(target)}
    field = "doi" if kind == "doi" else "category"
    required = (field,) if kind == "doi" else (field, "date_from", "date_to")
    fields = target_fields(target, required=required, optional=("server",))
    return {"identifier_kind": kind, "target": public_text(fields.pop(field)), **fields}


research_job = prepare_research_job


def collect(job, ctx):
    research_only(ctx)
    server = job.get("server", "biorxiv")
    if server not in {"biorxiv", "medrxiv"}:
        raise SourceError("invalid_job")
    target = public_text(job.get("target"))
    kind = job.get("identifier_kind")
    if kind == "doi":
        if not _DOI.fullmatch(target):
            raise SourceError("invalid_job")
        url = f"{_BASE}/{server}/{target}/na/json"
    elif kind == "category_window":
        if not re.fullmatch(r"[a-z][a-z_ ]{1,79}", target):
            raise SourceError("invalid_job")
        try:
            start = date.fromisoformat(job.get("date_from", ""))
            end = date.fromisoformat(job.get("date_to", ""))
        except (ValueError, TypeError):
            raise SourceError("invalid_job") from None
        if not 0 <= (end - start).days <= 31:
            raise SourceError("invalid_job")
        request_start, request_end = start, end
        policy = getattr(ctx, "freshness_policy", {})
        if policy.get("date_basis") in (None, "revision"):
            lower, upper = window_bounds(policy)
            if lower is not None:
                request_start = max(request_start, lower.date())
            if upper is not None:
                request_end = min(request_end, upper.date())
            if request_start > request_end:
                ctx.returned(0)
                return
        url = (f"{_BASE}/{server}/{request_start}/{request_end}/0/json?"
               + urlencode({"category": target}))
    else:
        raise SourceError("unsupported_identifier_kind")
    payload = ctx.json(url)
    if not isinstance(payload, dict) or not isinstance(payload.get("collection"), list):
        raise SourceError("unexpected_response")
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages or not isinstance(messages[0], dict):
        raise SourceError("unexpected_response")
    status = str(messages[0].get("status") or "").lower()
    collection = payload["collection"]
    if status != "ok":
        if status == "no papers found" and not collection:
            ctx.returned(0)
            return
        raise SourceError("provider_rejected")
    total = messages[0].get("total")
    if total is not None:
        if not str(total).isdigit():
            raise SourceError("unexpected_response")
        if int(total) > len(collection):
            ctx.window_limited = True
    rows = []
    seen = set()
    for paper in collection:
        if not isinstance(paper, dict) or not _DOI.fullmatch(str(paper.get("doi") or "")):
            raise SourceError("unexpected_response")
        doi = paper["doi"].lower()
        if kind == "doi" and doi != target.lower():
            raise SourceError("identifier_mismatch")
        if str(paper.get("server") or server).lower() != server:
            raise SourceError("identifier_mismatch")
        version = str(paper.get("version") or "")
        published_date = paper.get("date")
        posted = date_observation("revision", "version_posted_at", published_date)
        if published_date not in (None, "") and posted is None:
            raise SourceError("unexpected_response")
        if not version.isdigit() or not text(paper.get("title")):
            raise SourceError("unexpected_response")
        if kind == "category_window" and (
                (posted is not None and posted["precision"] == "day"
                 and not start <= date.fromisoformat(published_date) <= end)
                or str(paper.get("category") or "").replace("_", " ").lower() != target.replace("_", " ")):
            raise SourceError("query_result_mismatch")
        data = {"doi": doi, "title": text(paper["title"]), "server": server,
                "version": int(version), "publication_date": published_date,
                "version_posted_at": published_date,
                "publication_type": "preprint", "category": text(paper.get("category"), 80),
                "license": text(paper.get("license"), 80),
                **names(str(paper.get("authors") or "").split(";"))}
        published = str(paper.get("published") or "")
        if re.fullmatch(r"10\.[0-9]{4,9}/[^\s?#]{1,180}", published):
            data["published_doi"] = published
        identifier = f"{server}:{doi}:v{version}"
        if identifier not in seen:
            rows.append((identifier, f"https://www.{server}.org/content/{doi}v{version}", data))
            seen.add(identifier)
    # A revision's posting date is not the original manuscript's date. Only
    # an actual v1 in this response can establish that original date.
    original_dates = {data["doi"]: data["version_posted_at"] for _, _, data in rows
                      if data["version"] == 1 and data["version_posted_at"]}
    for _, _, data in rows:
        if data["doi"] in original_dates:
            data["original_posted_at"] = original_dates[data["doi"]]
    if kind == "doi" and rows:
        # The provider can return v1 first. Apply the output cap only after
        # ordering, so a one-item lookup never silently chooses an old version.
        rows.sort(key=lambda row: row[2]["version"], reverse=True)
        latest = rows[0][2]["version"]
        for _, _, data in rows:
            data["latest_version_in_response"] = latest
            data["is_latest_version_in_response"] = data["version"] == latest
    emit_rows(ctx, rows)

"""One-page arXiv Atom API research, never the legacy ingestion collector."""
import re
from datetime import timedelta
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree as ET

from ..research_freshness import date_observation, window_bounds
from ._scholarly import ARXIV_ID, emit_rows, names, public_text, research_only, research_query, text
from .registry import AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="arxiv", identifier_kinds=("arxiv_id", "topic"),
    hosts=("export.arxiv.org",), terms_url="https://info.arxiv.org/help/api/tou.html",
    terms_reviewed_on="2026-11-12",
    rate_limit={"min_interval_seconds": 3.1, "documented_limit": "one request per 3 seconds, one connection"},
    max_fact_bytes=2048, fact_kinds={"publication_metadata": "linked_or_discovery"},
)
_BASE = "https://export.arxiv.org/api/query"
_ATOM = "{http://www.w3.org/2005/Atom}"
_TOTAL = "{http://a9.com/-/spec/opensearch/1.1/}totalResults"


def _query_minute(value):
    return (f"{value.year:04d}{value.month:02d}{value.day:02d}"
            f"{value.hour:02d}{value.minute:02d}")


def prepare_research_job(query):
    kind, target = research_query(query, SPEC.identifier_kinds)
    return {"identifier_kind": kind, "target": public_text(target)}


research_job = prepare_research_job


def collect(job, ctx):
    research_only(ctx)
    kind = job.get("identifier_kind")
    target = public_text(job.get("target"))
    limit = min(10, max(1, ctx.remaining_items))
    if kind == "arxiv_id":
        if not ARXIV_ID.fullmatch(target):
            raise SourceError("invalid_job")
        params = {"id_list": target, "max_results": 1}
    elif kind == "topic":
        policy = getattr(ctx, "freshness_policy", {})
        params = {"search_query": "all:" + target, "start": 0, "max_results": limit,
                  "sortBy": ("lastUpdatedDate" if policy.get("date_basis") == "revision"
                             else "submittedDate"), "sortOrder": "descending"}
        lower, upper = window_bounds(policy)
        if policy.get("date_basis") in (None, "publication") and lower and upper:
            # The documented API takes GMT minutes. Round outward so the
            # last seconds of an inclusive day are not lost; the shared
            # assessment retains the requested full precision.
            if upper.second or upper.microsecond:
                try:
                    upper = upper.replace(second=0, microsecond=0) + timedelta(minutes=1)
                except OverflowError:
                    upper = None
            if upper is not None:
                params["search_query"] = (f"(all:{target}) AND submittedDate:"
                                          f"[{_query_minute(lower)} TO {_query_minute(upper)}]")
    else:
        raise SourceError("unsupported_identifier_kind")
    # This is an Atom API, not a website page; use the counted API transport,
    # not text(), whose site-page semantics require robots.txt.
    raw = ctx._request(_BASE + "?" + urlencode(params), response_type="text")
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, TypeError):
        raise SourceError("unexpected_response") from None
    if root.tag != _ATOM + "feed":
        raise SourceError("unexpected_response")
    entries = root.findall(_ATOM + "entry")
    total = root.findtext(_TOTAL)
    if total is not None and not total.isdigit():
        raise SourceError("unexpected_response")
    if total is not None and int(total) > len(entries):
        ctx.window_limited = True
    rows = []
    seen = set()
    for entry in entries:
        parsed = urlsplit(entry.findtext(_ATOM + "id") or "")
        identifier = parsed.path.removeprefix("/abs/")
        if (parsed.scheme not in {"http", "https"} or parsed.hostname != "arxiv.org"
                or not parsed.path.startswith("/abs/") or not ARXIV_ID.fullmatch(identifier)):
            raise SourceError("unexpected_response")
        if kind == "arxiv_id" and (
                re.sub(r"v[0-9]+$", "", identifier) != re.sub(r"v[0-9]+$", "", target)
                or ("v" in target and identifier != target)):
            raise SourceError("identifier_mismatch")
        title = text(entry.findtext(_ATOM + "title"))
        published = entry.findtext(_ATOM + "published") or ""
        updated = entry.findtext(_ATOM + "updated") or ""
        if not title or (published and date_observation("publication", "published_at", published) is None):
            raise SourceError("unexpected_response")
        data = {"arxiv_id": identifier, "title": title, "published_at": published,
                "updated_at": updated, "publication_type": "preprint",
                "categories": [text(tag.get("term"), 40) for tag in
                               entry.findall(_ATOM + "category")[:10]],
                **names([a.findtext(_ATOM + "name") for a in entry.findall(_ATOM + "author")])}
        if identifier not in seen:
            rows.append((identifier, "https://arxiv.org/abs/" + identifier, data))
            seen.add(identifier)
    emit_rows(ctx, rows)

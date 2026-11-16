"""Small metadata helpers for the explicitly temporary scholarly routes."""
import re

from ._facts import clean
from .registry import SourceError

ARXIV_ID = re.compile(r"(?:[0-9]{4}\.[0-9]{4,5}|[a-z-]+(?:\.[A-Z]{2})?/[0-9]{7})(?:v[1-9][0-9]*)?")
DOI = re.compile(r"10\.[0-9]{4,9}/[A-Za-z0-9._();:/-]{1,180}", re.I)


def research_only(ctx):
    if not hasattr(ctx, "persistence_mode") or ctx.persistence_mode != "research":
        raise SourceError("research_mode_required")


def research_query(query, kinds):
    """Validate the gateway's public query envelope before source expansion."""
    if (not isinstance(query, dict) or set(query) != {"identifier_kind", "target"}
            or query.get("identifier_kind") not in kinds):
        raise SourceError("unsupported_research_query")
    return query["identifier_kind"], query["target"]


def target_fields(target, *, required, optional=()):
    if (not isinstance(target, dict) or not set(required) <= target.keys()
            or set(target) - set(required) - set(optional)):
        raise SourceError("unsupported_research_query")
    return dict(target)


def public_text(value, maximum=200):
    if (not isinstance(value, str) or not value.strip()
            or len(value) > maximum or re.search(r"[\x00-\x1f@]", value)):
        raise SourceError("invalid_job")
    return value.strip()


def text(value, maximum=240):
    """UTF-8 byte bound, not a character bound; never output contact tokens."""
    return clean(re.sub(r"\S+@\S+", "", str(value or "")), maximum).encode(
        "utf-8")[:maximum].decode("utf-8", "ignore").rstrip()


def names(values):
    cleaned = [text(value, 80) for value in values if isinstance(value, str) and value.strip()]
    return {"authors": cleaned[:5], "author_count": len(cleaned),
            "authors_truncated": len(cleaned) > 5}


def emit_rows(ctx, rows):
    ctx.returned(len(rows))
    if len(rows) > ctx.remaining_items:
        ctx.window_limited = True
    for source_id, url, data in rows[:ctx.remaining_items]:
        ctx.emit(source_id, url, "publication_metadata", data)

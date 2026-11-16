"""Shared compaction helpers for grant/competition source adapters.

Sizing mirrors registry.SourceContext.emit: an observation that would exceed
spec.max_fact_bytes is shrunk by dropping optional keys, then truncating the
text key, before emit applies the authoritative cap.

Stateless research instead uses its sink's exact research-record measurement
and separate cap. That path never changes stored-fact limits or envelopes.
"""
from __future__ import annotations

import json
import re

from .registry import SourceError

_WS = re.compile(r"\s+")
# NUL makes the backend serializer refuse a whole commit and a lone surrogate
# cannot be encoded as UTF-8 at all, so one garbled provider string would
# otherwise cost every fact of its group.
_UNSTORABLE = re.compile(r"[\x00-\x08\x0e-\x1b\x7f\ud800-\udfff]")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+")
_OBSERVED_AT_PLACEHOLDER = "2000-01-01T00:00:00.000000+00:00"
# "institution" approved for the registry tracked-entity kinds; keeping it
# here early only makes size estimates conservative, never optimistic.
_TRACKED_KINDS = {"lab", "program", "company", "institution"}


def clean(value, limit=160):
    """Single-line text, hard-truncated; never carries markup into a fact."""
    text = _WS.sub(" ", _UNSTORABLE.sub("", str(value or ""))).strip()
    text = text.replace("<", "(").replace(">", ")")
    return text[:limit].rstrip()


def strip_email(value):
    """Remove embedded email tokens from a published name string."""
    return _WS.sub(" ", _EMAIL.sub("", str(value or ""))).strip(" ,;")


def date_only(value):
    text = str(value or "").strip()
    return text[:10] if re.match(r"\d{4}-\d{2}-\d{2}", text) else ""


def us_date(value):
    """mm/dd/yyyy -> yyyy-mm-dd; anything else becomes empty."""
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(value or "").strip())
    if not match:
        return ""
    month, day, year = (int(part) for part in match.groups())
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return ""
    return f"{year:04d}-{month:02d}-{day:02d}"


def as_int(value):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= 10**12 else None


def validators(job):
    """Optional stored etag/last_modified job fields for a conditional page read."""
    found = {}
    for key in ("etag", "last_modified"):
        value = job.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not re.fullmatch(r"[\x20-\x7e]{1,200}", value):
            raise SourceError("invalid_job")
        found[key] = value
    return found


def _observation_size(spec, job, source_id, source_url, kind, data, person_id):
    identifier = job.get("person_id") if person_id is None else person_id
    tracked = job.get("tracked_entity")
    linked = bool(identifier or (isinstance(tracked, dict) and
                  tracked.get("kind") in _TRACKED_KINDS and tracked.get("id")))
    observation = {
        "source": spec.name, "source_id": str(source_id), "source_url": source_url,
        "observed_at": _OBSERVED_AT_PLACEHOLDER, "person_id": identifier,
        "kind": kind, "data": data,
        "storage_class": "linked" if linked else "unlinked_discovery",
    }
    if linked and not identifier:
        observation["tracked_entity"] = tracked
    return len(json.dumps(observation, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False).encode())


def fit(ctx, source_id, source_url, kind, data, *, optional=(), text_key="title", person_id=None):
    """Drop empty values, then optional keys, then truncate to fit the byte cap."""
    data = {key: value for key, value in data.items() if value not in (None, "", [], {})}
    if getattr(ctx, "persistence_mode", None) == "research":
        return _fit_research(ctx, source_id, source_url, kind, data,
                             optional=optional, text_key=text_key, person_id=person_id)

    def size():
        return _observation_size(ctx.spec, ctx.job, source_id, source_url, kind, data, person_id)

    for key in optional:
        if size() <= ctx.spec.max_fact_bytes:
            return data
        data.pop(key, None)
    while text_key in data and size() > ctx.spec.max_fact_bytes and len(data[text_key]) > 48:
        data[text_key] = data[text_key][: max(48, len(data[text_key]) - 16)]
    return data


def _fit_research(ctx, source_id, source_url, kind, data, *, optional, text_key, person_id):
    """Keep fitting research text intact; disclose any necessary compaction."""
    if person_id is not None or ctx.job.get("person_id") or ctx.job.get("tracked_entity"):
        raise SourceError("research_identity_link_rejected")
    measure = getattr(ctx, "research_record_size", None)
    cap = getattr(ctx, "max_record_bytes", None)
    if not callable(measure) or type(cap) is not int or cap <= 0:
        raise SourceError("research_record_sizing_unavailable")

    def size():
        return measure(source_id, source_url, kind, data)

    if size() <= cap:
        return data
    change = {"partial": True, "omitted_fields": [], "truncated_fields": []}
    data["research_compaction"] = change
    for key in optional:
        if size() <= cap:
            return data
        if key in data and key != "research_compaction":
            del data[key]
            change["omitted_fields"].append(key)
    if size() <= cap:
        return data
    text = data.get(text_key)
    if isinstance(text, str) and text:
        change["truncated_fields"].append(text_key)
        low, high, kept = 1, len(text) - 1, 0
        while low <= high:
            middle = (low + high) // 2
            data[text_key] = text[:middle]
            if size() <= cap:
                kept, low = middle, middle + 1
            else:
                high = middle - 1
        if kept:
            data[text_key] = text[:kept]
            return data
    raise SourceError("research_item_too_large")


def result_claim(competition, result_id, name, year, *, award=None, country_code=None):
    """An identity_claim.v1 competition_result assertion for one person row."""
    claims = {"name": name, "competition": competition, "year": year, "result_id": result_id}
    if award:
        claims["award"] = award
    if country_code:
        claims["country_code"] = country_code
    return f"result:{competition}:{result_id}", claims


def emit_with_claims(ctx, rows):
    """Emit every fact, then offer review-only identity claims as an extra.

    rows: (source_id, source_url, kind, data, claim) with claim from
    result_claim() or None. Facts go first so a claim can never take a fact's
    place in the item, page or byte budget of the job, and a refused claim is
    dropped without touching its fact or the job's status.
    """
    pending = []
    try:
        for source_id, source_url, kind, data, claim in rows:
            ctx.emit(source_id, source_url, kind, data)
            if claim:
                pending.append((claim, source_url))
    finally:
        _propose(ctx, pending)


def _propose(ctx, pending):
    # The automatic lane refreshes facts of already linked people and has no
    # accounting or stable stored slot for candidates; a claim there would
    # hold back the whole group's facts. Identity review happens on lookups.
    if ctx.mode != "lookup":
        return
    seen = ctx.state.setdefault("claims_seen", set())
    person = ctx.job.get("person_id")
    for (subject_ref, claims), source_url in pending:
        # An already-linked person needs one name assertion per source, not
        # one per result row; every unlinked row is its own possible person.
        key = (ctx.spec.name, person) if person else (ctx.spec.name, subject_ref)
        if key in seen:
            continue
        # Candidates share the run's byte budget with facts of later jobs.
        if ctx.state.get("candidate_bytes", 0) >= ctx.budget.max_bytes_per_run // 8:
            return
        try:
            ctx.propose_claim("competition_result", subject_ref, claims,
                              evidence_url=source_url)
        except SourceError as exc:
            if exc.code.endswith("budget_exhausted"):
                return
            continue
        seen.add(key)

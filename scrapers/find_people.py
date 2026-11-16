"""Ephemeral, bounded lookup sessions. This module never accesses providers or SQL."""
from __future__ import annotations

import hashlib
import json
import os
import re
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

from scrapers.scouting_service import ServiceError, bounded, clean_output, person_id, public_url

MAX_LOOKUPS = 30
DEFAULT_LOOKUPS = 10
MAX_RESULTS = 50
MAX_FACT_BYTES = 2048
MAX_SESSION_BYTES = 256_000
SESSION_LIFETIME = timedelta(hours=24)
PERSON_FIELDS = frozenset({
    "id", "name", "university", "sector", "degree_level", "github_username",
    "openalex_author_id", "website_url", "observed_at", "source_url",
    "research_topics", "student_status", "evidence_date",
})
FACT_FIELDS = frozenset({
    "source", "source_id", "source_url", "observed_at", "person_id",
    "kind", "data", "storage_class", "tracked_entity", "entity_type", "entity_id",
})
INDEX_NAMESPACES = frozenset({"fact", "route", "resource", "catalog", "list", "map"})
ENTRY_FIELDS = frozenset({"key", "namespace", "revision", "value"})
ENTRY_VALUE_FIELDS = frozenset({
    "name", "kind", "person_id", "entity_id", "entity_kind", "source", "source_id",
    "source_url", "observed_at", "title", "summary", "identifier",
    "identifier_kind", "url", "ror_id",
})
STORED_ORIGINS = frozenset({"stored_person", "index_entry"})


def canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise ServiceError("invalid_input", "Lookup data must be finite UTF-8 JSON.") from None


def query_text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 500 or "\x00" in value:
        raise ServiceError("invalid_input", "Supply a nonempty people query of at most 500 characters.")
    cleaned = clean_output(value.strip())
    if cleaned != value.strip():
        raise ServiceError("invalid_input", "Queries must not contain contacts or credentials.")
    return cleaned


def _time(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError):
        raise ServiceError("invalid_input", "Lookup dates must include a timezone.") from None


def _now(now):
    if now is not None and not isinstance(now, datetime):
        raise ServiceError("invalid_input", "The lookup clock must be a timezone-aware datetime.")
    return _time(now.isoformat()) if now is not None else datetime.now(timezone.utc)


def _content_id(session_id, origin, content):
    return hashlib.sha256(canonical([session_id, origin, content])).hexdigest()


def _safe_fact(value):
    from scrapers.scouting_store import StoreError, _data
    if not isinstance(value, dict) or set(value) - FACT_FIELDS:
        raise ServiceError("invalid_input", "Lookup facts must use the compact adapter schema.")
    fact = clean_output(value)
    if fact != value or not all(fact.get(key) for key in
                                ("source", "source_id", "source_url", "observed_at", "kind")):
        raise ServiceError("invalid_input", "Lookup facts require safe source provenance.")
    public_url(fact["source_url"])
    _time(fact["observed_at"])
    if fact.get("person_id") is not None:
        fact["person_id"] = person_id(fact["person_id"])
    tracked = fact.pop("tracked_entity", None)
    if "tracked_entity" in value:
        if not isinstance(tracked, dict) or set(tracked) != {"kind", "id"}:
            raise ServiceError("invalid_input", "Known entity links require exactly kind and id.")
        if (("entity_type" in fact and fact["entity_type"] != tracked["kind"])
                or ("entity_id" in fact and fact["entity_id"] != tracked["id"])):
            raise ServiceError("invalid_input", "Conflicting known entity links cannot be kept.")
        # Normalize once, before display, result IDs and finish digests. This
        # projects an existing explicit link; catalog existence stays server-side.
        fact.update(entity_type=tracked["kind"], entity_id=tracked["id"])
    if "entity_type" in fact or "entity_id" in fact:
        identifier = fact.get("entity_id")
        if (fact.get("entity_type") not in {"lab", "program", "company", "institution"}
                or not isinstance(identifier, str) or not 1 <= len(identifier) <= 200
                or any(ord(char) < 32 for char in identifier)
                or fact.get("person_id") is not None
                or fact.get("storage_class") == "unlinked_discovery"):
            raise ServiceError("invalid_input", "Use one explicit valid known nonperson entity link.")
    try:
        _data(fact.get("data"))
        _safe_content(fact["data"])
    except StoreError:
        raise ServiceError("invalid_input", "Lookup facts cannot contain contacts or raw payloads.") from None
    if len(canonical(fact)) > MAX_FACT_BYTES:
        raise ServiceError("invalid_input", "A complete lookup fact exceeds 2048 bytes.")
    return fact


def _safe_content(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key.lower() in {"html", "raw_html", "body", "raw", "response", "snapshot",
                               "abstract", "full_text", "address", "contacts"}:
                raise ServiceError("invalid_input", "Raw content is not a compact lookup result.")
            _safe_content(item)
    elif isinstance(value, list):
        for item in value:
            _safe_content(item)
    elif isinstance(value, str) and re.search(r"<\s*(?:html|body|script|div|p)\b", value, re.I):
        raise ServiceError("invalid_input", "Raw HTML is not a lookup result.")


def _index_v1(index_result, query, now):
    """Timestamped bootstrap-style receipt with professional people fields only."""
    people = index_result.get("people")
    if not isinstance(people, list):
        raise ServiceError("invalid_input", "Supply the actual bounded index read before live lookup.")
    if len(people) > MAX_RESULTS:
        raise ServiceError("invalid_input", "The stored index page exceeds fifty people.")
    moment = _time(index_result.get("checked_at"))
    if index_result.get("query", query) != query:
        raise ServiceError("invalid_input", "The index receipt belongs to a different query.")
    if moment > now + timedelta(seconds=60):
        raise ServiceError("invalid_input", "The index receipt is dated in the future.")
    entries = []
    for value in people:
        if not isinstance(value, dict):
            raise ServiceError("invalid_input", "Index people must be structured records.")
        person = clean_output({key: item for key, item in value.items() if key in PERSON_FIELDS})
        person["id"] = person_id(person.get("id"))
        entries.append(("stored_person", person))
    return entries, {"checked_at": moment.isoformat(), "freshness": "timestamped",
                     "provider_requests": 0}


def _index_v2(response, now):
    """Locked 043 find_index receipt: one strict page, provably zero provider requests."""
    if (set(response) - {"results", "after", "truncated_scan", "provider_requests", "checked_at"}
            or not {"results", "after", "truncated_scan", "provider_requests"} <= response.keys()):
        raise ServiceError("invalid_input",
                           "Use the exact find_index receipt: results, after, truncated_scan, provider_requests.")
    results = response.get("results")
    if (not isinstance(results, list) or len(results) > 30
            or response.get("provider_requests") != 0
            or isinstance(response.get("provider_requests"), bool)
            or not isinstance(response.get("truncated_scan"), bool)):
        raise ServiceError("invalid_input",
                           "The index receipt must be one page of at most 30 entries with zero provider requests.")
    after = response.get("after")
    if after is not None and (not isinstance(after, str) or not 1 <= len(after) <= 700):
        raise ServiceError("invalid_input", "The continuation key must be the opaque 'after' string or null.")
    checked_at = response.get("checked_at")
    freshness = "receipt_untimestamped"
    if checked_at is not None:
        moment = _time(checked_at)
        if moment > now + timedelta(seconds=60):
            raise ServiceError("invalid_input", "The index receipt is dated in the future.")
        checked_at = moment.isoformat()
        freshness = "timestamped"
    entries = [("index_entry", _safe_entry(entry)) for entry in results]
    return entries, {"checked_at": checked_at, "freshness": freshness, "after": after,
                     "truncated_scan": response["truncated_scan"], "provider_requests": 0}


def _safe_entry(entry):
    if not isinstance(entry, dict) or set(entry) != ENTRY_FIELDS:
        raise ServiceError("invalid_input", "Index entries must be exactly key, namespace, revision and value.")
    key, namespace, revision, value = (entry["key"], entry["namespace"],
                                       entry["revision"], entry["value"])
    if (not isinstance(key, str) or not 1 <= len(key) <= 700
            or not isinstance(namespace, str) or namespace not in INDEX_NAMESPACES
            or "\x00" in key or clean_output(key) != key
            or isinstance(revision, bool) or not isinstance(revision, int) or revision < 0):
        raise ServiceError("invalid_input", "Index entries need a bounded key, known namespace and revision.")
    return {"key": key, "namespace": namespace, "revision": revision,
            "value": _project_entry(value)}


def _project_entry(value):
    """Compact public index value: never contacts, notes, credentials or raw payloads."""
    if not isinstance(value, dict):
        raise ServiceError("invalid_input", "Index entry values must be structured.")
    lowered = {str(key).lower() for key in value}
    if lowered & {"notes", "note", "email", "phone", "address", "contact", "contacts",
                  "outreach", "token", "secret", "password", "api_key"}:
        raise ServiceError("invalid_input", "Index entries must not carry contacts, notes or credentials.")
    if any(str(key).startswith("_") for key in value):
        raise ServiceError("invalid_input", "Raw payloads are not index values.")
    projected = {}
    for field, item in value.items():
        if field not in ENTRY_VALUE_FIELDS:
            continue
        if isinstance(item, str) and len(item) > 500:
            raise ServiceError("invalid_input", "Index entry text is too large.")
        projected[field] = item
    if projected.get("person_id") is not None:
        projected["person_id"] = person_id(projected["person_id"])
    for field in ("source_url", "url"):
        if projected.get(field) is not None:
            public_url(projected[field])
    _safe_content(projected)
    cleaned = clean_output(projected)
    if cleaned != projected:
        raise ServiceError("invalid_input", "Index entries must not contain contacts or credentials.")
    if len(canonical(cleaned)) > MAX_FACT_BYTES:
        raise ServiceError("invalid_input", "An index entry exceeds the compact fact cap.")
    return cleaned


def create_session(query, index_result, lookup_result=None, *, limit=10, now=None):
    """Index must be read first. Neither an envelope nor its results are persisted."""
    query = query_text(query)
    bounded(limit, maximum=MAX_RESULTS)
    if not isinstance(index_result, dict):
        raise ServiceError("invalid_input", "Supply the actual bounded index read before live lookup.")
    now = _now(now)
    if "results" in index_result:
        entries, index_meta = _index_v2(index_result, now)
    else:
        entries, index_meta = _index_v1(index_result, query, now)
    checked_at = index_meta["checked_at"]
    session_id = str(uuid4())
    rows, seen = [], set()

    def add(origin, content):
        identity = (origin, hashlib.sha256(canonical(content)).hexdigest())
        if identity in seen:
            return
        seen.add(identity)
        rows.append({"result_id": _content_id(session_id, origin, content),
                     "origin": origin, "content": content})

    for origin, content in entries:
        add(origin, content)
    usage = {"requests_used": 0, "graphql_points": 0, "cost_microdollars": 0}
    if lookup_result is not None:
        if (not isinstance(lookup_result, dict) or lookup_result.get("persistable") is not False or
                lookup_result.get("persistence_mode") != "lookup"):
            raise ServiceError("invalid_input", "Live results must be an explicitly nonpersistable lookup envelope.")
        facts = lookup_result.get("observations", [])
        candidates = lookup_result.get("candidates", [])
        if (not isinstance(facts, list) or not isinstance(candidates, list) or
                len(facts) + len(candidates) > MAX_RESULTS):
            raise ServiceError("invalid_input", "Lookup results exceed fifty entries.")
        usage["requests_used"] = bounded(lookup_result.get("requests_used", 0), maximum=MAX_LOOKUPS, minimum=0)
        telemetry = lookup_result.get("telemetry", {})
        if not isinstance(telemetry, dict):
            raise ServiceError("invalid_input", "Lookup telemetry must be structured.")
        usage["graphql_points"] = bounded(telemetry.get("graphql_cost", 0), maximum=100, minimum=0)
        try:
            cost = Decimal(str(telemetry.get("cost_usd", 0)))
            if not cost.is_finite() or not 0 <= cost <= 1:
                raise ValueError
            usage["cost_microdollars"] = int((cost * 1_000_000).to_integral_value(rounding=ROUND_CEILING))
        except (ValueError, InvalidOperation):
            raise ServiceError("invalid_input", "Lookup costs must stay within the free daily allowance.") from None
        for fact in facts:
            add("source_fact", _safe_fact(fact))
        for wrapper in candidates:
            if not isinstance(wrapper, dict) or not isinstance(wrapper.get("candidate"), dict):
                raise ServiceError("invalid_input", "Identity candidates must use the adapter schema.")
            candidate = clean_output(wrapper["candidate"])
            if candidate != wrapper["candidate"] or len(canonical(candidate)) > 16_384:
                raise ServiceError("invalid_input", "Identity candidate data is unsafe or too large.")
            _safe_content(candidate)
            identifier = wrapper.get("person_id")
            if identifier is not None:
                identifier = person_id(identifier)
            add("identity_candidate", {"person_id": identifier, "candidate": candidate})
    selected = rows[:limit]
    live_rows = [row for row in rows if row["origin"] not in STORED_ORIGINS]
    if live_rows and len(rows) > limit:
        stored = [row for row in rows if row["origin"] in STORED_ORIGINS]
        selected = stored[:limit // 2] + live_rows[:limit - min(len(stored), limit // 2)]
        selected += [row for row in stored if row not in selected][:limit - len(selected)]
    session = {"find_version": 1, "session_id": session_id, "query": query,
               "created_at": now.isoformat(), "expires_at": (now + SESSION_LIFETIME).isoformat(),
               "index_checked_at": checked_at,
               "index": {key: value for key, value in index_meta.items() if key != "checked_at"},
               "results": selected, "usage": usage,
               "results_truncated": len(rows) > limit, "persistable": False,
               "persistence_mode": "lookup", "writes": 0}
    if len(canonical(session)) > MAX_SESSION_BYTES:
        raise ServiceError("invalid_input", "Lookup session exceeds its 256 KB cap.")
    return session


def select_kept(session, result_ids, *, now=None):
    """Return only explicit selections, never a lookup envelope or an inferred link."""
    if not isinstance(session, dict) or session.get("find_version") != 1:
        raise ServiceError("invalid_input", "Supply an unexpired find session.")
    try:
        session_id = str(UUID(session["session_id"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ServiceError("invalid_input", "Invalid lookup session identifier.") from None
    now = _now(now)
    created, expires = _time(session.get("created_at")), _time(session.get("expires_at"))
    if (created > now or expires <= now or expires <= created
            or expires - created > SESSION_LIFETIME):
        raise ServiceError("lookup_expired", "This lookup session has expired or has invalid dates.")
    if (not isinstance(result_ids, list) or not 1 <= len(result_ids) <= MAX_RESULTS or
            any(not isinstance(item, str) for item in result_ids) or len(set(result_ids)) != len(result_ids)):
        raise ServiceError("invalid_input", "Explicitly select one to fifty unique result IDs.")
    rows = session.get("results")
    if not isinstance(rows, list) or len(rows) > MAX_RESULTS:
        raise ServiceError("invalid_input", "Invalid lookup result page.")
    by_id = {}
    for row in rows:
        if (not isinstance(row, dict) or row.get("origin") not in
                {"stored_person", "index_entry", "source_fact", "identity_candidate"} or
                row.get("result_id") != _content_id(session_id, row.get("origin"), row.get("content")) or
                row["result_id"] in by_id):
            raise ServiceError("invalid_input", "A lookup result changed or has a duplicate identity.")
        by_id[row["result_id"]] = row
    if any(item not in by_id for item in result_ids):
        raise ServiceError("invalid_input", "A selected result is not in this lookup session.")
    selected = [by_id[item] for item in result_ids]
    for row in selected:
        if row["origin"] == "source_fact":
            if _safe_fact(row["content"]) != row["content"]:
                raise ServiceError("invalid_input", "Rebuild the session so facts are canonical before selection.")
    return json.loads(canonical(selected))


def keep_digest(result_id, fact):
    """sha256 over the canonical 043 keep envelope; the server recomputes it identically."""
    if not isinstance(result_id, str) or not isinstance(fact, dict):
        raise ServiceError("invalid_input", "Kept results must be complete compact facts.")
    envelope = {"result_id": result_id, "kind": fact.get("kind"), "source": fact.get("source"),
                "source_url": fact.get("source_url"), "observed_at": fact.get("observed_at"),
                "fact": fact}
    return hashlib.sha256(canonical(envelope)).hexdigest()


def manifest_entry(row):
    """One bounded finish-manifest entry for a live fact row. Never raw payloads."""
    if (not isinstance(row, dict) or row.get("origin") != "source_fact"
            or not isinstance(row.get("content"), dict)):
        raise ServiceError("invalid_input", "Only live lookup facts enter the finish manifest.")
    result_id = row.get("result_id")
    fact = _safe_fact(row["content"])
    if fact != row["content"]:
        raise ServiceError("invalid_input", "Build the session before creating a canonical finish manifest.")
    if not isinstance(result_id, str) or not 1 <= len(result_id) <= 64:
        raise ServiceError("invalid_input", "Manifest result ids are bounded opaque session ids.")
    if fact.get("person_id") is not None:
        person_id(fact["person_id"])
    return {"result_id": result_id, "digest": keep_digest(result_id, fact),
            "kind": fact.get("kind"), "source": fact.get("source"),
            "source_url": fact.get("source_url"), "observed_at": fact.get("observed_at"),
            "person_id": fact.get("person_id")}


def save_session(filename, session):
    """Optional owner-only local handoff, exclusive create. No database persistence."""
    path = Path(filename)
    if not path.is_absolute() or not path.parent.is_dir() or len(canonical(session)) > MAX_SESSION_BYTES:
        raise ServiceError("invalid_input", "Use an absolute new session path under an existing directory.")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except OSError:
        raise ServiceError("invalid_input", "Cannot create the new owner-only lookup session file.") from None
    with os.fdopen(fd, "wb") as stream:
        stream.write(canonical(session) + b"\n")
    return str(path)


def consume_lookup(request_id, directory):
    """One local execution per claimed request, including crashes and copied receipts."""
    identifier = str(UUID(str(request_id)))
    directory = Path(directory)
    if not directory.is_absolute() or directory.is_symlink() or not directory.is_dir():
        raise ServiceError("invalid_input", "Lookup execution markers need an existing local directory.")
    marker = directory / ("macondo_lookup_executed_" + identifier + ".json")
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise ServiceError("lookup_already_executed",
                           "This claim was already consumed locally. Settle its saved result; do not repeat HTTP.") from None
    except OSError:
        raise ServiceError("lookup_execution_blocked", "Cannot create the one-shot lookup guard.") from None
    with os.fdopen(fd, "wb") as stream:
        stream.write(canonical({"request_id": identifier, "execution_consumed": True}) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    return str(marker)

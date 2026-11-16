"""Private, additive scouting documents with atomic optimistic commits.

No source is contacted here. Production requires a service-role credential and
migration 038. Explicit memory/SQLite backends support offline synthetic tests;
they are never a silent fallback for an unavailable production database.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import heapq
import json
import os
import re
import sqlite3
import threading
import unicodedata
from decimal import Decimal
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from scrapers.scouting_maintenance import MaintenanceStoreMixin


class StoreError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False)


def canonical_fingerprint(value):
    """SHA-256 over canonical finite JSON, compatible with the SQL bridge."""
    def canonical(item):
        if item is None or isinstance(item, (str, bool)):
            if isinstance(item, str):
                if any(ord(c) == 0 or 0xD800 <= ord(c) <= 0xDFFF for c in item):
                    raise StoreError("invalid_input", "JSON text cannot contain NUL or unpaired surrogates.")
            return _json(item)
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            number = Decimal(str(item))
            if not number.is_finite():
                raise StoreError("invalid_input", "Evidence must contain finite JSON values.")
            if number.is_zero():
                return "0"
            rendered = format(number, "f")
            return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered
        if isinstance(item, list):
            return "[" + ",".join(canonical(v) for v in item) + "]"
        if isinstance(item, dict) and all(isinstance(k, str) for k in item):
            return "{" + ",".join(canonical(k) + ":" + canonical(item[k]) for k in sorted(item)) + "}"
        raise StoreError("invalid_input", "Evidence must contain finite JSON values.")
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def normalize_list_name(name):
    """NFC, trim, ASCII case-insensitive; non-ASCII case stays distinct."""
    return unicodedata.normalize("NFC", _text(name, 120)).translate(
        str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"))


def _stamp(value=None):
    try:
        date = datetime.now(timezone.utc) if value is None else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return date.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, TypeError):
        raise StoreError("invalid_input", "Use an ISO date or timestamp.") from None


def _review_stamp(value=None):
    requested = _stamp(value)
    if requested > _stamp():
        raise StoreError("invalid_input", "Review checkpoints cannot be in the future.")
    return requested


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError):
        raise StoreError("invalid_input", "Person and lab identifiers must be UUIDs.") from None


def _text(value, maximum=500):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise StoreError("invalid_input", f"Expected nonempty text of at most {maximum} characters.")
    if any(ord(c) == 0 or 0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise StoreError("invalid_input", "Text cannot contain NUL or unpaired surrogates.")
    if re.search(r"\b(?:eyJ[\w-]+\.[\w-]+\.[\w-]+|gh[pousr]_[\w]{15,}|github_pat_[\w]+|sb_secret_[\w]+)\b", value):
        raise StoreError("invalid_input", "Do not store credentials.")
    return value.strip()


def _url(value):
    value = _text(value, 2000)
    u = urlsplit(value)
    if u.scheme not in ("https", "http") or not u.hostname or u.username or u.password:
        raise StoreError("invalid_input", "Evidence URLs must be public HTTP(S) links without credentials.")
    if re.search(r"(?i)(?:token|key|secret|password|signature)=", u.query):
        raise StoreError("invalid_input", "Evidence URLs must not contain credentials.")
    return value


def _limit(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 50:
        raise StoreError("invalid_input", "Limit must be between 1 and 50.")
    return value


def _data(value, maximum=20000):
    if not isinstance(value, dict):
        raise StoreError("invalid_input", "Evidence data must be an object.")
    def inspect(item):
        if isinstance(item, dict):
            for key, val in item.items():
                if not isinstance(key, str):
                    raise StoreError("invalid_input", "JSON object keys must be text.")
                _text(key, 500)
                if re.search(r"(?i)(email|phone|home_address|birthdate|date_of_birth|password|secret|token|api.?key|authorization|raw_payload)", key):
                    raise StoreError("invalid_input", "Do not store personal contacts, secrets, or raw provider payloads.")
                inspect(val)
        elif isinstance(item, list):
            for val in item:
                inspect(val)
        elif isinstance(item, str):
            _text(item, 20000) if item else None
    inspect(value)
    try:
        encoded = _json(value)
    except (TypeError, ValueError):
        raise StoreError("invalid_input", "Evidence must contain finite JSON values.") from None
    if len(encoded.encode()) > maximum:
        raise StoreError("invalid_input", f"Evidence exceeds the {maximum} byte per-record limit.")
    return copy.deepcopy(value)


def _merge_map_definition(previous, incoming):
    """Additive recursive merge; omitted resources are never removals."""
    if isinstance(incoming, dict):
        result = copy.deepcopy(previous) if isinstance(previous, dict) else {}
        for key, value in incoming.items():
            result[key] = _merge_map_definition(result.get(key), value)
        return result
    if isinstance(incoming, list):
        def identity(value):
            if isinstance(value, dict):
                for field in ("id", "catalog_id", "company_id", "entity_id", "lab_id", "program_id",
                              "name", "url", "website_url"):
                    if value.get(field) is not None:
                        return field + ":" + _json(value[field])
            return "value:" + canonical_fingerprint(value)
        result = copy.deepcopy(previous) if isinstance(previous, list) else []
        positions = {identity(value): i for i, value in enumerate(result)}
        incoming_values = {}
        for raw in incoming:
            # Validate/deduplicate nested arrays even for fresh resources.
            value = _merge_map_definition(None, raw)
            key = identity(value)
            if key in incoming_values and canonical_fingerprint(incoming_values[key]) != canonical_fingerprint(value):
                raise StoreError("invalid_input", "Conflicting duplicate resource identities in a map update.")
            incoming_values[key] = value
            if key in positions:
                position = positions[key]
                result[position] = _merge_map_definition(result[position], value)
            else:
                positions[key] = len(result)
                result.append(value)
        return result
    return copy.deepcopy(incoming)


class _MemoryBackend:
    def __init__(self):
        self.revision, self.docs = 0, {}
        self.lock = threading.Lock()
        self.record_revisions, self.namespace_counts = {}, {}

    def load_scope(self, keys):
        with self.lock:
            return {"revision": self.revision,
                    "documents": {k: copy.deepcopy(self.docs[k]) for k in keys if k in self.docs},
                    "record_revisions": {k: self.record_revisions.get(k, 0) for k in keys if k in self.docs},
                    "namespace_counts": dict(self.namespace_counts)}

    def load(self):
        with self.lock:
            return self.revision, copy.deepcopy(self.docs)

    def commit(self, revision, changes):
        with self.lock:
            if revision != self.revision:
                return False
            changed = {k: v for k, v in changes.items() if self.docs.get(k) != v}
            for key, value in changed.items():
                if key not in self.docs:
                    namespace = key.split(":", 1)[0]
                    self.namespace_counts[namespace] = self.namespace_counts.get(namespace, 0) + 1
                self.docs[key] = copy.deepcopy(value)
                self.record_revisions[key] = self.revision + 1
            if changed:
                self.revision += 1
            return True

    def query(self, **filters):
        with self.lock:
            return copy.deepcopy(_filter_documents(self.docs, **filters))

    def current(self, namespace, limit=20, active_only=False):
        values = (v for k, v in self.docs.items() if k.split(":", 1)[0] == namespace
                  and (not active_only or v.get("status") not in ("resolved", "closed")))
        return copy.deepcopy(heapq.nlargest(limit, values, key=lambda v: v.get("updated_at", "")))

    def due(self, namespace, after=None, limit=20):
        values = (v for k, v in self.docs.items() if k.split(":", 1)[0] == namespace)
        selected = heapq.nsmallest(limit, values, key=lambda v: (v["id"] <= (after or ""), v["id"]))
        return [{k: v.get(k) for k in ("id", "name", "last_reviewed_at", "last_refreshed_at")} for v in selected]

    def changes(self, since=None, list_key=None, map_id=None, limit=50):
        group, baseline, explicit = _change_baseline(self.docs, since, list_key, map_id)
        people, companies = _change_entities(self.docs, group, list_key, map_id)
        selected = (v for k, v in self.docs.items() if k.startswith("change:")
                    and (not explicit and group and "reviewed_through_revision" in group or v["changed_at"] >= baseline)
                    and (explicit or not _seen(v, self.record_revisions.get(k, 0), group))
                    and (people is None or v.get("person_id") in people or
                         (map_id is not None and (v.get("map_id") == map_id or v.get("company_id") in companies))))
        return copy.deepcopy(heapq.nsmallest(limit, selected, key=lambda v: (v["changed_at"], v["id"])))

    def progress(self, list_key):
        group = self.docs.get(list_key)
        if group is None:
            raise StoreError("not_found", "Named list does not exist.")
        members = [v for k, v in self.docs.items() if k.startswith("member:") and v["list_id"] == group["id"]]
        changed = sum(any(k.startswith("change:") and e.get("person_id") == m["person_id"]
                          and e["kind"] == "observation_added"
                          and not _seen(e, self.record_revisions.get(k, 0), m)
                          for k, e in self.docs.items()) for m in members)
        reviewed = sum(m.get("last_reviewed_at") is not None for m in members)
        return {"name": group["name"], "total": len(members), "reviewed": reviewed,
                "unreviewed": len(members) - reviewed, "with_unseen_changes": changed}


class _SQLiteBackend:
    def __init__(self, path):
        path = Path(path).expanduser().absolute()
        if path.is_symlink():
            raise StoreError("invalid_configuration", "Local store must not be a symlink.")
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        os.chmod(path, 0o600)
        self.path = str(path)
        with self._connection() as db:
            db.executescript("CREATE TABLE IF NOT EXISTS revision (id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL);"
                             "INSERT OR IGNORE INTO revision(id,version) VALUES(1,0);"
                             "CREATE TABLE IF NOT EXISTS records (key TEXT PRIMARY KEY,payload TEXT NOT NULL);")
            if "record_revision" not in {r[1] for r in db.execute("PRAGMA table_info(records)")}:
                db.execute("ALTER TABLE records ADD COLUMN record_revision INTEGER NOT NULL DEFAULT 0")
            if "namespace_counts" not in {r[1] for r in db.execute("PRAGMA table_info(revision)")}:
                db.execute("ALTER TABLE revision ADD COLUMN namespace_counts TEXT NOT NULL DEFAULT '{}'")
                counts = dict(db.execute("SELECT substr(key,1,instr(key,':')-1),count(*) FROM records GROUP BY 1"))
                db.execute("UPDATE revision SET namespace_counts=? WHERE id=1", (_json(counts),))
            db.executescript(
                "CREATE INDEX IF NOT EXISTS records_namespace_idx ON records(substr(key,1,instr(key,':')-1));"
                "CREATE INDEX IF NOT EXISTS records_person_idx ON records(json_extract(payload,'$.person_id'));"
                "CREATE INDEX IF NOT EXISTS records_list_idx ON records(json_extract(payload,'$.list_id'));"
                "CREATE INDEX IF NOT EXISTS records_map_idx ON records(json_extract(payload,'$.map_id'));"
                "CREATE INDEX IF NOT EXISTS records_change_idx ON records(json_extract(payload,'$.changed_at'),key)"
                " WHERE substr(key,1,instr(key,':')-1)='change';")

    def _connection(self):
        return sqlite3.connect(self.path, timeout=10)

    def load(self):
        with self._connection() as db:
            db.execute("BEGIN")
            revision = db.execute("SELECT version FROM revision WHERE id=1").fetchone()[0]
            docs = {key: json.loads(payload) for key, payload in db.execute("SELECT key,payload FROM records")}
            return revision, docs

    def load_scope(self, keys):
        keys = list(dict.fromkeys(keys))
        with self._connection() as db:
            db.execute("BEGIN")
            revision, counts = db.execute("SELECT version,namespace_counts FROM revision WHERE id=1").fetchone()
            rows = db.execute("SELECT key,payload,record_revision FROM records WHERE key IN (" +
                              ",".join("?" for _ in keys) + ")", keys).fetchall() if keys else []
        return {"revision": revision, "namespace_counts": json.loads(counts),
                "documents": {k: json.loads(v) for k, v, _ in rows},
                "record_revisions": {k: r for k, _, r in rows}}

    def commit(self, revision, changes):
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            current, counts = db.execute("SELECT version,namespace_counts FROM revision WHERE id=1").fetchone()
            if current != revision:
                return False
            counts, changed = json.loads(counts), False
            for key, value in changes.items():
                old = db.execute("SELECT payload FROM records WHERE key=?", (key,)).fetchone()
                if old and json.loads(old[0]) == value:
                    continue
                if old is None:
                    namespace = key.split(":", 1)[0]
                    counts[namespace] = counts.get(namespace, 0) + 1
                db.execute("INSERT INTO records(key,payload,record_revision) VALUES(?,?,?)"
                           " ON CONFLICT(key) DO UPDATE SET payload=excluded.payload,record_revision=excluded.record_revision",
                           (key, _json(value), revision + 1))
                changed = True
            if changed:
                db.execute("UPDATE revision SET version=version+1,namespace_counts=? WHERE id=1", (_json(counts),))
            return True

    def current(self, namespace, limit=20, active_only=False):
        query = "SELECT payload FROM records WHERE substr(key,1,instr(key,':')-1)=?"
        if active_only:
            query += " AND coalesce(json_extract(payload,'$.status'),'open') NOT IN ('resolved','closed')"
        query += " ORDER BY coalesce(json_extract(payload,'$.updated_at'),'') DESC,key LIMIT ?"
        with self._connection() as db:
            return [json.loads(row[0]) for row in db.execute(query, (namespace, limit))]

    def due(self, namespace, after=None, limit=20):
        with self._connection() as db:
            rows = db.execute("SELECT json_object('id',json_extract(payload,'$.id'),'name',json_extract(payload,'$.name'),"
                              "'last_reviewed_at',json_extract(payload,'$.last_reviewed_at'),"
                              "'last_refreshed_at',json_extract(payload,'$.last_refreshed_at'))"
                              " FROM records WHERE substr(key,1,instr(key,':')-1)=?"
                              " ORDER BY CASE WHEN json_extract(payload,'$.id')>? THEN 0 ELSE 1 END,"
                              "json_extract(payload,'$.id') LIMIT ?", (namespace, after or "", limit))
            return [json.loads(r[0]) for r in rows]

    def changes(self, since=None, list_key=None, map_id=None, limit=50):
        group_key = list_key or ("map:" + map_id if map_id else None)
        with self._connection() as db:
            row = db.execute("SELECT payload FROM records WHERE key=?", (group_key,)).fetchone() if group_key else None
            group, baseline, explicit = _change_baseline(
                {group_key: json.loads(row[0])} if row else {}, since, list_key, map_id)
            clauses = ["substr(c.key,1,instr(c.key,':')-1)='change'"]
            args = []
            if explicit or "reviewed_through_revision" not in (group or {}):
                clauses.append("json_extract(c.payload,'$.changed_at')>=?")
                args.append(baseline)
            if not explicit:
                clauses.append("NOT " + _sqlite_seen("c", "?"))
                args.extend([_json(group)] * 5)
            if list_key:
                clauses.append("EXISTS(SELECT 1 FROM records m WHERE substr(m.key,1,instr(m.key,':')-1)='member'"
                               " AND json_extract(m.payload,'$.list_id')=?"
                               " AND json_extract(m.payload,'$.person_id')=json_extract(c.payload,'$.person_id'))")
                args.append(group["id"])
            if map_id:
                clauses.append("(json_extract(c.payload,'$.map_id')=? OR EXISTS(SELECT 1 FROM records m"
                               " WHERE substr(m.key,1,instr(m.key,':')-1)='map_member'"
                               " AND json_extract(m.payload,'$.map_id')=?"
                               " AND ((json_extract(m.payload,'$.entity_type')='person' AND"
                               " json_extract(m.payload,'$.entity_id')=json_extract(c.payload,'$.person_id')) OR"
                               " (json_extract(m.payload,'$.entity_type')='company' AND"
                               " json_extract(m.payload,'$.entity_id')=json_extract(c.payload,'$.company_id')))))")
                args.extend([map_id, map_id])
            query = "SELECT c.payload FROM records c WHERE " + " AND ".join(clauses)
            query += " ORDER BY json_extract(c.payload,'$.changed_at'),json_extract(c.payload,'$.id') LIMIT ?"
            return [json.loads(r[0]) for r in db.execute(query, [*args, limit])]

    def progress(self, list_key):
        with self._connection() as db:
            row = db.execute("SELECT payload FROM records WHERE key=?", (list_key,)).fetchone()
            if row is None:
                raise StoreError("not_found", "Named list does not exist.")
            group = json.loads(row[0])
            total, reviewed, changed = db.execute(
                "SELECT count(*),coalesce(sum(json_extract(m.payload,'$.last_reviewed_at') IS NOT NULL),0),"
                "coalesce(sum(EXISTS(SELECT 1 FROM records c"
                " WHERE substr(c.key,1,instr(c.key,':')-1)='change'"
                " AND json_extract(c.payload,'$.person_id')=json_extract(m.payload,'$.person_id')"
                " AND json_extract(c.payload,'$.kind')='observation_added' AND NOT " + _sqlite_seen("c", "m.payload") + ")),0)"
                " FROM records m WHERE substr(m.key,1,instr(m.key,':')-1)='member'"
                " AND json_extract(m.payload,'$.list_id')=?", (group["id"],)).fetchone()
        return {"name": group["name"], "total": total, "reviewed": reviewed,
                "unreviewed": total - reviewed, "with_unseen_changes": changed}

    def query(self, **filters):
        clauses, params = [], []
        for field, expression in [
            ("namespaces", "substr(key,1,instr(key,':')-1)"),
            ("keys", "key"), ("person_ids", "json_extract(payload,'$.person_id')"),
        ]:
            values = filters.get(field)
            if values is not None:
                clauses.append(expression + " IN (" + ",".join("?" for _ in values) + ")" if values else "0")
                params.extend(values)
        for field in ("list_id", "map_id"):
            if filters.get(field) is not None:
                clauses.append("json_extract(payload,'$." + field + "')=?")
                params.append(filters[field])
        stamp = ("coalesce(json_extract(payload,'$.changed_at'),json_extract(payload,'$.recorded_at'),"
                 "json_extract(payload,'$.added_at'),json_extract(payload,'$.created_at'),'')")
        if filters.get("since") is not None:
            clauses.append(stamp + ">=?")
            params.append(filters["since"])
        limit = filters.get("limit", 1000)
        direction = "DESC" if filters.get("descending") else "ASC"
        query = "SELECT key,payload FROM records"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY " + stamp + " " + direction + ",key " + direction + " LIMIT ?"
        with self._connection() as db:
            rows = db.execute(query, [*params, limit + 1]).fetchall()
        if len(rows) > limit and limit == 1000:
            raise StoreError("store_capacity", "This scoped query exceeds 1000 records; use a narrower scope.")
        return {key: json.loads(payload) for key, payload in rows[:limit]}


def _seen(event, revision, checkpoint):
    if not checkpoint or not checkpoint.get("last_reviewed_at"):
        return False
    if "reviewed_through_revision" in checkpoint:
        return (event["changed_at"] <= checkpoint["last_reviewed_at"]
                and revision <= checkpoint["reviewed_through_revision"])
    return event["id"] in checkpoint.get("last_seen_change_ids", [])


def _sqlite_seen(event, checkpoint):
    return ("(CASE WHEN json_extract(" + checkpoint + ",'$.last_reviewed_at') IS NULL THEN 0"
            " WHEN json_extract(" + checkpoint + ",'$.reviewed_through_revision') IS NOT NULL THEN"
            " (json_extract(" + event + ".payload,'$.changed_at')<=json_extract(" + checkpoint + ",'$.last_reviewed_at')"
            " AND " + event + ".record_revision<=json_extract(" + checkpoint + ",'$.reviewed_through_revision'))"
            " ELSE EXISTS(SELECT 1 FROM json_each(coalesce(json_extract(" + checkpoint + ",'$.last_seen_change_ids'),'[]'))"
            " WHERE value=json_extract(" + event + ".payload,'$.id')) END)")


def _change_baseline(docs, since, list_key, map_id):
    key = list_key or ("map:" + map_id if map_id else None)
    group = docs.get(key) if key else None
    if key and group is None:
        raise StoreError("not_found", "The requested list or map does not exist.")
    explicit = since is not None
    if since is None:
        if not group or not group.get("last_reviewed_at"):
            raise StoreError("review_baseline_required", "Supply a date or an explicit review checkpoint.")
        since = group["last_reviewed_at"]
    return group, _stamp(since), explicit


def _change_entities(docs, group, list_key, map_id):
    if list_key:
        return {v["person_id"] for k, v in docs.items()
                if k.startswith("member:") and v.get("list_id") == group["id"]}, set()
    if map_id:
        members = [v for k, v in docs.items() if k.startswith("map_member:") and v.get("map_id") == map_id]
        return ({v["entity_id"] for v in members if v["entity_type"] == "person"},
                {v["entity_id"] for v in members if v["entity_type"] == "company"})
    return None, set()


def _filter_documents(docs, namespaces=None, keys=None, list_id=None, person_ids=None,
                      map_id=None, since=None, limit=1000, descending=False):
    namespaces = set(namespaces) if namespaces is not None else None
    keys = set(keys) if keys is not None else None
    people = set(person_ids) if person_ids is not None else None
    def candidates():
        for key, row in docs.items():
            if namespaces is not None and key.split(":", 1)[0] not in namespaces:
                continue
            if keys is not None and key not in keys:
                continue
            if list_id is not None and row.get("list_id") != list_id:
                continue
            if people is not None and row.get("person_id") not in people:
                continue
            if map_id is not None and row.get("map_id") != map_id:
                continue
            date = row.get("changed_at") or row.get("recorded_at") or row.get("added_at") or row.get("created_at") or ""
            if since is None or date >= since:
                yield date, key, row
    select = heapq.nlargest if descending else heapq.nsmallest
    selected = select(limit + 1, candidates(), key=lambda v: (v[0], v[1]))
    if len(selected) > limit and limit == 1000:
        raise StoreError("store_capacity", "This scoped query exceeds 1000 records; use a narrower scope.")
    return {key: row for _, key, row in selected[:limit]}


class _RemoteBackend:
    def __init__(self, url, key, opener=None):
        if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
            raise StoreError("invalid_configuration", "Supabase URL must use HTTPS.")
        self.url, self.key, self.opener = url.rstrip("/"), key, opener or urlopen

    def _rpc(self, name, payload):
        request = Request(self.url + "/rest/v1/rpc/" + name, data=_json(payload).encode(),
                          headers={"apikey": self.key, "Authorization": "Bearer " + self.key,
                                   "Content-Type": "application/json"}, method="POST")
        try:
            with self.opener(request, timeout=30) as response:
                body = response.read(16 * 1024 * 1024 + 1)
                if len(body) > 16 * 1024 * 1024:
                    raise StoreError("store_capacity", "Private snapshot exceeds the safety bound; archive/partition before continuing.")
                return json.loads(body)
        except HTTPError as error:
            status = "permission_denied" if error.code in (401, 403) else "migration_required" if error.code == 404 else "database_unavailable"
            raise StoreError(status, f"Private store request failed (HTTP {error.code}); remote details withheld.") from None
        except (URLError, OSError, TimeoutError, ValueError):
            raise StoreError("database_unavailable", "Private store unavailable; no local fallback or write occurred.") from None

    def load(self):
        result = self._rpc("macondo_store_snapshot", {})
        return result["revision"], result["documents"]

    def load_scope(self, keys):
        return self._rpc("macondo_store_scope", {"p_keys": list(keys)})

    def progress(self, list_key):
        return self._rpc("macondo_store_progress", {"p_list_key": list_key})

    def changes(self, since=None, list_key=None, map_id=None, limit=50):
        return self._rpc("macondo_store_changes", {"p_since": since, "p_list_key": list_key,
                                                  "p_map_id": map_id, "p_limit": limit})

    def bootstrap(self, include_candidates, candidate_limit):
        return self._rpc("macondo_bootstrap", {"p_include_candidates": include_candidates,
                                              "p_candidate_limit": candidate_limit})

    def due(self, namespace, after=None, limit=20):
        return self._rpc("macondo_store_due", {"p_namespace": namespace, "p_after": after, "p_limit": limit})

    def validate_people(self, people):
        return self._rpc("macondo_store_people", {"p_person_ids": people})

    def commit(self, revision, changes):
        return self._rpc("macondo_store_commit", {"expected_revision": revision, "documents": changes})["committed"]

    def query(self, **filters):
        parameters = {"p_" + key: value for key, value in filters.items()}
        result = self._rpc("macondo_store_query", parameters)
        if result.get("truncated") and filters.get("limit", 1000) == 1000:
            raise StoreError("store_capacity", "This scoped query exceeds 1000 records; use a narrower scope.")
        return result["documents"]


class _WorkingSet(dict):
    def __init__(self, docs, revision):
        super().__init__(docs)
        self.revision = revision


class ScoutingStore(MaintenanceStoreMixin):
    def __init__(self, backend):
        self.backend = backend

    @classmethod
    def memory(cls):
        return cls(_MemoryBackend())

    @classmethod
    def local(cls, path):
        """Explicit private local backend, not a production replica or fallback."""
        return cls(_SQLiteBackend(path))

    @classmethod
    def from_env(cls, config=None, opener=None):
        if config is None:
            from dotenv import dotenv_values
            config = {**dotenv_values(Path(__file__).resolve().parents[1] / ".env"), **os.environ}
        key = config.get("SUPABASE_SERVICE_ROLE_KEY") or config.get("SUPABASE_KEY") or ""
        role = None
        try:
            role = json.loads(base64.urlsafe_b64decode(key.split(".")[1] + "===")).get("role")
        except (ValueError, IndexError, TypeError):
            pass
        # Decoding is a fail-closed local classification, not signature verification.
        # Supabase verifies the actual credential before any database access.
        if role != "service_role" and not key.startswith("sb_secret_"):
            raise StoreError("privileged_credentials_required", "Private scouting writes require a service-role key; anonymous credentials are read-only.")
        return cls(_RemoteBackend(config.get("SUPABASE_URL", ""), key, opener))

    def _read(self):
        return self.backend.load()[1]

    def _query(self, **filters):
        return self.backend.query(**filters)

    def _mutate(self, callback, *, keys, extend=None):
        for _ in range(4):
            keys = list(dict.fromkeys(keys))
            batches = [keys[i:i + 100] for i in range(0, len(keys), 100)] or [[]]
            reads = [self.backend.load_scope(batch) for batch in batches]
            revision = reads[0]["revision"]
            if any(r["revision"] != revision for r in reads):
                continue
            original = {k: v for r in reads for k, v in r["documents"].items()}
            if extend:
                extra = list(dict.fromkeys(k for k in extend(original) if k not in original))
                reads = [self.backend.load_scope(extra[i:i + 100]) for i in range(0, len(extra), 100)]
                if any(r["revision"] != revision for r in reads):
                    continue
                original.update({k: v for r in reads for k, v in r["documents"].items()})
            docs = _WorkingSet(copy.deepcopy(original), revision)
            result = callback(docs)
            changes = {key: value for key, value in docs.items() if original.get(key) != value}
            if not changes or self.backend.commit(revision, changes):
                return copy.deepcopy(result)
        raise StoreError("write_conflict", "Concurrent updates prevented this write; retry safely.")

    @staticmethod
    def _list_key(name):
        return "list:" + normalize_list_name(name)

    def _member_scope(self, docs, name, person_id, note=""):
        group = self._require_list(docs, name)
        key = "member:" + group["id"] + ":" + person_id
        keys = [key]
        if note:
            keys.append("note:" + hashlib.sha256((key + "\0" + note).encode()).hexdigest())
        return keys

    @staticmethod
    def _event(docs, kind, *, person_id=None, **fields):
        event = {"id": str(uuid4()), "kind": kind, "person_id": person_id,
                 "changed_at": _stamp(), **fields}
        docs["change:" + event["id"]] = event

    def list_lists(self):
        return sorted(self._query(namespaces=["list"]).values(), key=lambda v: v["name"].casefold())

    def create_list(self, name, description=""):
        key = self._list_key(name)
        description = _text(description, 4000) if description else ""
        def apply(docs):
            if key not in docs:
                docs[key] = {"id": str(uuid4()), "name": unicodedata.normalize("NFC", name.strip()),
                             "description": description, "created_at": _stamp()}
            return docs[key]
        return self._mutate(apply, keys=[key])

    def get_list(self, name):
        key = self._list_key(name)
        return self._query(keys=[key]).get(key)

    def _require_list(self, docs, name):
        row = docs.get(self._list_key(name))
        if row is None:
            raise StoreError("not_found", "Named list does not exist.")
        return row

    def add_member(self, name, person_id, note="", added_at=None):
        person_id, added_at = _uuid(person_id), _stamp(added_at)
        note = _text(note, 4000) if note else ""
        def apply(docs):
            group = self._require_list(docs, name)
            key = "member:" + group["id"] + ":" + person_id
            if key not in docs:
                docs[key] = {"list_id": group["id"], "person_id": person_id, "added_at": added_at,
                             "last_reviewed_at": None, "last_seen_change_ids": []}
                self._event(docs, "list_member_added", person_id=person_id, list_id=group["id"])
            if note:
                # Repeated add with identical initial note must not append duplicates.
                note_key = "note:" + hashlib.sha256((key + "\0" + note).encode()).hexdigest()
                if note_key not in docs:
                    docs[note_key] = {"id": note_key[5:], "list_id": group["id"], "person_id": person_id,
                                      "note": note, "created_at": added_at}
                    self._event(docs, "list_note_added", person_id=person_id, list_id=group["id"], note_id=note_key[5:])
            return docs[key]
        return self._mutate(apply, keys=[self._list_key(name)],
                            extend=lambda docs: self._member_scope(docs, name, person_id, note))

    def add_note(self, name, person_id, note):
        person_id, note = _uuid(person_id), _text(note, 4000)
        def apply(docs):
            group = self._require_list(docs, name)
            if "member:" + group["id"] + ":" + person_id not in docs:
                raise StoreError("not_found", "Add the person to this list before adding notes.")
            row = {"id": str(uuid4()), "list_id": group["id"], "person_id": person_id, "note": note, "created_at": _stamp()}
            docs["note:" + row["id"]] = row
            self._event(docs, "list_note_added", person_id=person_id, list_id=group["id"], note_id=row["id"])
            return row
        return self._mutate(apply, keys=[self._list_key(name)],
                            extend=lambda docs: self._member_scope(docs, name, person_id))

    def list_members(self, name, limit=50):
        _limit(limit)
        group = self._require_list({self._list_key(name): self.get_list(name)}, name)
        docs = self._query(namespaces=["member"], list_id=group["id"], limit=limit)
        rows = [copy.deepcopy(v) for k, v in docs.items() if k.startswith("member:" + group["id"] + ":")]
        notes = self._query(namespaces=["note"], list_id=group["id"], person_ids=[row["person_id"] for row in rows])
        for row in rows:
            row["notes"] = sorted([v for k, v in notes.items() if k.startswith("note:") and
                                   v["list_id"] == group["id"] and v["person_id"] == row["person_id"]],
                                  key=lambda v: (v["created_at"], v["id"]))
        return sorted(rows, key=lambda v: (v["added_at"], v["person_id"]))[:limit]

    def mark_reviewed(self, name, person_id, reviewed_at=None):
        person_id, reviewed_at = _uuid(person_id), _review_stamp(reviewed_at)
        def apply(docs):
            group = self._require_list(docs, name)
            key = "member:" + group["id"] + ":" + person_id
            if key not in docs:
                raise StoreError("not_found", "Person is not a member of this list.")
            member = docs[key]
            member["last_reviewed_at"] = max(member.get("last_reviewed_at") or reviewed_at, reviewed_at)
            member["reviewed_through_revision"] = docs.revision
            member.pop("last_seen_change_ids", None)
            return member
        return self._mutate(apply, keys=[self._list_key(name)],
                            extend=lambda docs: self._member_scope(docs, name, person_id))

    def mark_list_reviewed(self, name, reviewed_at=None):
        reviewed_at = _review_stamp(reviewed_at)
        def apply(docs):
            group = self._require_list(docs, name)
            group["last_reviewed_at"] = max(group.get("last_reviewed_at") or reviewed_at, reviewed_at)
            group["reviewed_through_revision"] = docs.revision
            group.pop("last_seen_change_ids", None)
            return group
        return self._mutate(apply, keys=[self._list_key(name)])

    def mark_map_reviewed(self, map_id, reviewed_at=None):
        map_id, reviewed_at = _text(map_id, 180), _review_stamp(reviewed_at)
        def apply(docs):
            key = "map:" + map_id
            if key not in docs:
                raise StoreError("not_found", "Map does not exist.")
            row = docs[key]
            row["last_reviewed_at"] = max(row.get("last_reviewed_at") or reviewed_at, reviewed_at)
            row["reviewed_through_revision"] = docs.revision
            row.pop("last_seen_change_ids", None)
            return row
        return self._mutate(apply, keys=["map:" + map_id])

    @staticmethod
    def _map_entities(docs, map_id):
        members = [v for k, v in docs.items() if k.startswith("map_member:") and v.get("map_id") == map_id]
        return ({v["entity_id"] for v in members if v["entity_type"] == "person"},
                {v["entity_id"] for v in members if v["entity_type"] == "company"})

    def progress(self, name):
        return self.backend.progress(self._list_key(name))

    def sector_maps(self):
        return sorted(self._query(namespaces=["map"]).values(), key=lambda v: v["id"])

    def refresh_map(self, map_id, definition=None, members=None):
        map_id = _text(map_id, 180)
        definition = _data(definition) if definition is not None else None
        if members is not None and (not isinstance(members, list) or len(members) > 50):
            raise StoreError("invalid_input", "Submit at most 50 explicitly evidenced memberships.")
        normalized = []
        for member in members or []:
            row = _data(member)
            kind = row.get("entity_type", "person")
            if kind not in ("person", "lab", "company"):
                raise StoreError("invalid_input", "Map membership must reference a person, lab, or company.")
            row["entity_type"] = kind
            row["entity_id"] = _uuid(row["entity_id"]) if kind in ("person", "lab") else _text(row["entity_id"], 180)
            row["source_url"] = _url(row.get("source_url"))
            row["observed_at"] = _stamp(row.get("observed_at"))
            normalized.append(row)
        def apply(docs):
            key = "map:" + map_id
            prior = docs.get(key)
            if prior is None and definition is None:
                raise StoreError("not_found", "Supply a definition for a new map.")
            row = copy.deepcopy(prior) if prior else {"id": map_id, "created_at": _stamp(), "version": 0}
            merged = _merge_map_definition(row.get("definition", {}), definition or {})
            _data(merged)
            if definition is not None and row.get("definition") != merged:
                row.update(definition=merged, version=row["version"] + 1)
                docs["map_revision:" + map_id + ":" + str(row["version"])] = copy.deepcopy(row)
                self._event(docs, "map_definition_changed" if prior else "map_created",
                            map_id=map_id, version=row["version"])
            row["last_refreshed_at"] = _stamp()
            docs[key] = row
            for member in normalized:
                membership_key = "map_member:" + map_id + ":" + member["entity_type"] + ":" + member["entity_id"]
                history_key = "map_evidence:" + canonical_fingerprint([map_id, member])
                docs.setdefault(history_key, {"map_id": map_id, **member})
                previous = docs.get(membership_key)
                if previous is None or member["observed_at"] >= previous["observed_at"]:
                    docs[membership_key] = {"map_id": map_id, **member}
                    semantic = {k: v for k, v in member.items() if k != "observed_at"}
                    old_semantic = {k: v for k, v in (previous or {}).items() if k not in ("observed_at", "map_id")}
                    if semantic != old_semantic:
                        self._event(docs, "map_membership_evidence_added", map_id=map_id,
                                    person_id=member["entity_id"] if member["entity_type"] == "person" else None,
                                    entity_type=member["entity_type"], entity_id=member["entity_id"])
            return row
        keys = ["map:" + map_id]
        for member in normalized:
            keys.extend(["map_member:" + map_id + ":" + member["entity_type"] + ":" + member["entity_id"],
                         "map_evidence:" + canonical_fingerprint([map_id, member])])
        return self._mutate(apply, keys=keys)

    def map_members(self, map_id, limit=50):
        _limit(limit)
        map_id = _text(map_id, 180)
        docs = self._query(keys=["map:" + map_id])
        if "map:" + map_id not in docs:
            raise StoreError("not_found", "Map does not exist.")
        members = self._query(namespaces=["map_member"], map_id=map_id, limit=limit)
        return sorted(members.values(),
                      key=lambda v: (v["entity_type"], v["entity_id"]))[:limit]

    def import_catalog(self, entries, catalog_version=1):
        if not isinstance(entries, list) or len(entries) > 1000:
            raise StoreError("invalid_input", "Catalog import accepts up to 1000 definitions.")
        normalized = []
        for entry in entries:
            row = _data(entry)
            _text(row.get("id"), 180)
            if row.get("membership_claim") != "none":
                raise StoreError("invalid_input", "Catalog definitions cannot claim entity membership.")
            row["source_url"] = _url(row.get("source_url"))
            normalized.append(row)
        def apply(docs):
            changed = 0
            for entry in normalized:
                key = "catalog:" + entry["id"]
                row = {"catalog_version": catalog_version, **entry}
                if docs.get(key) != row:
                    docs[key] = row
                    changed += 1
                if entry.get("kind") in ("sector", "subsector", "problem"):
                    map_key = "map:" + entry["id"]
                    prior = docs.get(map_key, {"id": entry["id"], "created_at": _stamp(), "version": 0})
                    # Catalog import refreshes definition metadata, never erases
                    # richer researched subsectors/resources/company context.
                    definition = {**row, **prior.get("definition", {}), "catalog_entry": row}
                    _data(definition)
                    if prior.get("definition") != definition:
                        prior.update(definition=definition, version=prior["version"] + 1)
                        docs[map_key] = prior
                        docs["map_revision:" + entry["id"] + ":" + str(prior["version"])] = copy.deepcopy(prior)
            return {"imported": len(normalized), "changed": changed, "memberships_added": 0}
        keys = ["catalog:" + row["id"] for row in normalized]
        keys.extend("map:" + row["id"] for row in normalized if row.get("kind") in ("sector", "subsector", "problem"))
        return self._mutate(apply, keys=keys)

    def changes_since(self, since=None, list_name=None, map_id=None, limit=50):
        if isinstance(map_id, int) and not isinstance(map_id, bool) and limit == 50:
            limit, map_id = map_id, None  # Original third-positional limit.
        limit = _limit(limit)
        if list_name is not None and map_id is not None:
            raise StoreError("invalid_input", "Choose a named list or a map, not both.")
        if since is None and list_name is None and map_id is None:
            raise StoreError("invalid_input", "Supply a date or a reviewed named list.")
        return self.backend.changes(_stamp(since) if since is not None else None,
                    self._list_key(list_name) if list_name is not None else None,
                    _text(map_id, 180) if map_id is not None else None, limit)

    @staticmethod
    def _observation(person_id, source, observation, observed_at=None, source_url=None, external_id=None):
        person_id = _uuid(person_id) if person_id else None
        source = _text(source, 100)
        observation = _data(observation)
        row = {"person_id": person_id, "source": source, "data": observation,
               "source_url": _url(source_url), "source_id": _text(str(external_id), 500) if external_id is not None else None}
        fingerprint = canonical_fingerprint(row)
        return {"id": fingerprint, **row, "observed_at": _stamp(observed_at), "recorded_at": _stamp()}

    def _save_observation(self, docs, row):
        key = "observation:" + row["id"]
        if key not in docs:
            docs[key] = row
            self._event(docs, "observation_added", person_id=row["person_id"], observation_id=row["id"],
                        source=row["source"], source_url=row["source_url"], observed_at=row["observed_at"])
        return docs[key]

    def record_observation(self, person_id, source, observation, observed_at=None, source_url=None, external_id=None):
        row = self._observation(person_id, source, observation, observed_at, source_url, external_id)
        return self._mutate(lambda docs: self._save_observation(docs, row), keys=["observation:" + row["id"]])

    def observations(self, person_id=None, limit=50):
        limit = _limit(limit)
        person_id = _uuid(person_id) if person_id else None
        docs = self._query(namespaces=["observation"], person_ids=[person_id] if person_id else None,
                           limit=limit, descending=True)
        return sorted([v for k, v in docs.items() if k.startswith("observation:") and
                       (person_id is None or v.get("person_id") == person_id)],
                      key=lambda v: (v["recorded_at"], v["id"]), reverse=True)[:limit]

    def get_cursor(self, source, scope="default"):
        key = "cursor:" + _text(source, 100) + ":" + _text(scope, 180)
        return self._query(keys=[key]).get(key)

    @staticmethod
    def _cursor(docs, source, cursor, scope, expected_version=None):
        key = "cursor:" + source + ":" + scope
        version = docs.get(key, {}).get("version", 0)
        if expected_version is not None and expected_version != version:
            raise StoreError("cursor_conflict", "Provider cursor changed; stale results were not persisted.")
        row = {"source": source, "scope": scope, "cursor": cursor, "version": version + 1, "updated_at": _stamp()}
        docs[key] = row
        return row

    def set_cursor(self, source, cursor, scope="default", expected_version=None):
        source, scope, cursor = _text(source, 100), _text(scope, 180), _data(cursor)
        return self._mutate(lambda docs: self._cursor(docs, source, cursor, scope, expected_version),
                            keys=["cursor:" + source + ":" + scope])

    def start_refresh(self, source, scope="default", person_ids=None):
        if person_ids is not None and (not isinstance(person_ids, list) or len(person_ids) > 50):
            raise StoreError("invalid_input", "Refresh accepts a list of at most 50 people.")
        row = {"id": str(uuid4()), "source": _text(source, 100), "scope": _text(scope, 180),
               "person_ids": [_uuid(p) for p in person_ids or []], "status": "running", "started_at": _stamp()}
        if len(row["person_ids"]) > 50:
            raise StoreError("invalid_input", "Refresh accepts at most 50 people.")
        return self._mutate(lambda docs: docs.setdefault("refresh:" + row["id"], row),
                            keys=["refresh:" + row["id"]])

    def finish_refresh(self, run_id, status, counts=None, error_code=None):
        if status not in ("success", "failed", "partial", "blocked", "skipped"):
            raise StoreError("invalid_input", "Invalid terminal refresh status.")
        if error_code is not None and (not isinstance(error_code, str) or
                                      not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", error_code)):
            raise StoreError("invalid_input", "Use a fixed sanitized error code, not provider text.")
        def apply(docs):
            key = "refresh:" + str(run_id)
            if key not in docs:
                raise StoreError("not_found", "Refresh run does not exist.")
            row = docs[key]
            if row["status"] != "running":
                raise StoreError("refresh_finished", "A finished refresh cannot be rewritten.")
            row.update(status=status, counts=_data(counts or {}), error_code=error_code, finished_at=_stamp())
            return row
        return self._mutate(apply, keys=["refresh:" + str(run_id)])

    @staticmethod
    def _source_runs(result, source):
        entries = result.get("source_runs")
        if entries is None:
            entries = [{"source": source,
                   "status": result.get("provider_status") or result["status"],
                   "records_found": len(result.get("observations") or []),
                        "complete": bool(result.get("complete", result["status"] in ("success", "ok", "observed", "empty")))}]
        if not isinstance(entries, list) or len(entries) > 50:
            raise StoreError("invalid_input", "Provider telemetry must be bounded.")
        priority = {v: i for i, v in enumerate(("ok", "success", "observed", "empty", "planned",
                    "no_op", "skipped", "missing_identifier", "unknown_identifier", "blocked",
                    "permission_hold", "bounded", "partial", "failed"))}
        aggregate = {}
        for entry in entries:
            if not isinstance(entry, dict):
                raise StoreError("invalid_input", "Provider telemetry entries must be objects.")
            name, status = _text(entry.get("source"), 100), entry.get("status")
            count, complete = entry.get("records_found", 0), entry.get("complete", False)
            if (status not in priority or not isinstance(complete, bool) or isinstance(count, bool)
                    or not isinstance(count, int) or not 0 <= count <= 50):
                raise StoreError("invalid_input", "Provider telemetry uses fixed codes and bounded counters.")
            old = aggregate.setdefault(name, {"source": name, "status": status, "records_found": 0, "complete": True})
            old["status"] = max((old["status"], status), key=priority.get)
            old["records_found"] += count
            old["complete"] = old["complete"] and complete
        if len(aggregate) > 8 or sum(v["records_found"] for v in aggregate.values()) > 50:
            raise StoreError("invalid_input", "At most eight provider summaries are accepted.")
        return [aggregate[k] for k in sorted(aggregate)]

    @staticmethod
    def _health(summary, prior, result, identifier, finished_at):
        from datetime import timedelta
        row = {**summary, "last_run_id": identifier, "updated_at": finished_at}
        errors = result.get("errors") if isinstance(result.get("errors"), list) else []
        errors = [e for e in errors if isinstance(e, dict) and e.get("source") == summary["source"]]
        requested = result.get("requests_used", 0) > 0 and summary["status"] not in (
            "planned", "no_op", "skipped", "missing_identifier", "unknown_identifier", "blocked", "permission_hold")
        row["last_attempt_at"] = finished_at if requested else prior.get("last_attempt_at")
        healthy = requested and summary["complete"] and summary["status"] in ("observed", "empty", "success", "ok") and not errors
        row["last_success_at"] = finished_at if healthy else prior.get("last_success_at")
        if prior.get("backoff"):
            row["backoff"] = copy.deepcopy(prior["backoff"])
        if not requested:
            row.update(status="not_checked", complete=False)
            return row
        now = datetime.fromisoformat(finished_at)
        for error in errors:
            code = error.get("http_status")
            if isinstance(code, bool) or not isinstance(code, int) or not 100 <= code <= 599:
                continue
            row["last_http_status"] = code
            if code not in (401, 403, 429):
                continue
            deadlines, valid, invalid = [now + timedelta(seconds=60)], False, error.get("backoff_requires_review") is True
            if error.get("retry_after_seconds") is not None:
                delay = error["retry_after_seconds"]
                if isinstance(delay, int) and not isinstance(delay, bool) and 0 <= delay <= 604800:
                    deadlines.append(now + timedelta(seconds=delay))
                    valid = True
                else:
                    invalid = True
            if error.get("rate_limit_reset_at") is not None:
                reset = error["rate_limit_reset_at"]
                if isinstance(reset, int) and not isinstance(reset, bool) and 0 <= reset <= min(4102444800, int(now.timestamp()) + 604800):
                    deadlines.append(datetime.fromtimestamp(reset, timezone.utc))
                    valid = True
                else:
                    invalid = True
            previous = row.get("backoff") or {}
            until = max(_stamp(max(deadlines).isoformat()), previous.get("until", ""))
            row["backoff"] = {"until": until, "http_status": code,
                             "reason": "access_review" if code in (401, 403) else "rate_limited",
                             "requires_review": previous.get("requires_review") is True or invalid or not valid or code == 401}
        return row

    def persist_refresh(self, result, *, run_id=None, source=None, scope="default", expected_cursor_version=None):
        """Commit successful observations, journal and cursor together, or nothing."""
        if not isinstance(result, dict):
            raise StoreError("invalid_input", "Refresh result must be an object.")
        observations = result.get("observations") or []
        if not isinstance(observations, list) or len(observations) > 50:
            raise StoreError("invalid_input", "Refresh result exceeds 50 observations.")
        source = _text(source or (observations[0].get("source") if observations else "refresh"), 100)
        scope = _text(scope, 180)
        provider_status = result.get("provider_status") or result.get("status")
        allowed_statuses = {"observed", "bounded", "partial", "failed", "empty", "success",
                            "ok", "skipped", "planned", "no_op"}
        if not isinstance(provider_status, str) or provider_status not in allowed_statuses:
            raise StoreError("invalid_input", "Refresh provider status must be a fixed known code.")
        if result.get("status") not in allowed_statuses:
            raise StoreError("invalid_input", "Refresh status must be a fixed known code.")
        successful = result.get("status") in ("ok", "success", "observed", "empty") and not result.get("errors")
        partial = result.get("status") in ("partial", "bounded")
        rows = []
        if successful or partial:
            for item in observations:
                if "kind" in item["data"]:
                    raise StoreError("invalid_input", "Observation data cannot override its evidence kind.")
                row = self._observation(item.get("person_id"), item["source"],
                                        {"kind": _text(item["kind"], 100), **item["data"]}, item.get("observed_at"),
                                        item.get("source_url"), item.get("source_id"))
                rows.append(row)
        cursor = _data(result.get("cursor") or {})
        counts = {key: result.get(key, 0) for key in ("requests_used", "items_used")}
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in counts.values()):
            raise StoreError("invalid_input", "Refresh counters must be nonnegative integers.")
        if counts["requests_used"] > 20 or counts["items_used"] > 50:
            raise StoreError("invalid_input", "Refresh result exceeds request/item safety limits.")
        identifier = str(run_id or uuid4())
        source_runs = self._source_runs(result, source)
        def apply(docs):
            key = "refresh:" + identifier
            prior = docs.get(key)
            if prior and prior["status"] != "running":
                raise StoreError("refresh_finished", "A finished refresh cannot be rewritten.")
            if prior and (prior["source"] != source or prior["scope"] != scope):
                raise StoreError("invalid_input", "Refresh source/scope must match its running journal.")
            for row in rows:
                self._save_observation(docs, row)
            if successful and cursor:
                self._cursor(docs, source, cursor, scope, expected_cursor_version)
            journal = {**(prior or {"id": identifier, "source": source, "scope": scope, "started_at": _stamp()}),
                       "status": "success" if successful else "partial" if partial else "failed",
                       "provider_status": provider_status, "counts": counts,
                       "finished_at": _stamp(), "observation_ids": [row["id"] for row in rows],
                       "source_runs": source_runs,
                       "error_code": None if successful else "provider_refresh_failed"}
            docs[key] = journal
            for summary in source_runs:
                health_key = "health:" + summary["source"]
                previous = docs.get(health_key, {})
                docs[health_key] = self._health(summary, previous, result, identifier, journal["finished_at"])
            return journal
        return self._mutate(apply, keys=["refresh:" + identifier, "cursor:" + source + ":" + scope,
                    *["observation:" + row["id"] for row in rows],
                    *["health:" + row["source"] for row in source_runs]])

    def commit_refresh(self, run_id, observations, cursor=None, expected_cursor_version=None,
                       scope="default", status="success", counts=None):
        """Compatibility helper; only a complete success may advance a cursor."""
        run = self._query(keys=["refresh:" + str(run_id)]).get("refresh:" + str(run_id))
        if run is None:
            raise StoreError("not_found", "Refresh run does not exist.")
        if counts is not None and (not isinstance(counts, dict) or
                                  set(counts) - {"requests_used", "items_used"}):
            raise StoreError("invalid_input", "Commit counters accept only requests_used and items_used.")
        return self.persist_refresh({**(counts or {}), "status": status, "observations": observations, "cursor": cursor or {}},
                                    run_id=run_id, source=run["source"],
                                    scope=scope, expected_cursor_version=expected_cursor_version)

    def upsert_company(self, company_id, name, source_url, **fields):
        company_id, name, source_url = _text(company_id, 180), _text(name, 300), _url(source_url)
        fields = _data(fields)
        if {"id", "created_at", "updated_at"} & fields.keys():
            raise StoreError("invalid_input", "Stable company identity/timestamps cannot be overridden.")
        def apply(docs):
            key = "company:" + company_id
            prior = docs.get(key)
            proposed = {"id": company_id, "name": name, "source_url": source_url, **fields}
            if prior is None:
                docs[key] = {**proposed, "created_at": _stamp()}
            else:
                # Fill absent fields only. Conflicting claims remain dated evidence.
                for field, value in proposed.items():
                    if field not in prior or prior[field] in (None, ""):
                        prior[field] = value
            evidence = {"company_id": company_id, "claim": proposed}
            evidence_key = "company_evidence:" + canonical_fingerprint(evidence)
            if evidence_key not in docs:
                docs[evidence_key] = {**evidence, "recorded_at": _stamp()}
                self._event(docs, "company_claim_recorded", company_id=company_id, source_url=source_url,
                            company_evidence_id=evidence_key.split(":", 1)[1],
                            observed_at=fields.get("observed_at") or fields.get("as_of"))
            return docs[key]
        proposed = {"id": company_id, "name": name, "source_url": source_url, **fields}
        evidence_key = "company_evidence:" + canonical_fingerprint({"company_id": company_id, "claim": proposed})
        return self._mutate(apply, keys=["company:" + company_id, evidence_key])

    def link_company(self, person_id, company_id, role, source_url, observed_at=None):
        row = {"person_id": _uuid(person_id), "company_id": _text(company_id, 180),
               "role": _text(role, 120), "source_url": _url(source_url), "observed_at": _stamp(observed_at)}
        def apply(docs):
            if "company:" + row["company_id"] not in docs:
                raise StoreError("not_found", "Create the stable company entry first.")
            key = "company_link:" + canonical_fingerprint({k: v for k, v in row.items() if k != "observed_at"})
            if key not in docs:
                docs[key] = row
                self._event(docs, "company_role_linked", person_id=row["person_id"],
                            company_id=row["company_id"], source_url=row["source_url"], role=row["role"],
                            observed_at=row["observed_at"])
            return docs[key]
        key = "company_link:" + canonical_fingerprint({k: v for k, v in row.items() if k != "observed_at"})
        return self._mutate(apply, keys=["company:" + row["company_id"], key])


MANAGEMENT_OPERATIONS = frozenset({
    "list_lists", "create_list", "get_list", "add_member", "add_note", "list_members",
    "mark_reviewed", "mark_list_reviewed", "progress", "sector_maps", "refresh_map",
    "map_members", "changes_since", "record_observation", "get_cursor", "set_cursor",
    "start_refresh", "finish_refresh", "persist_refresh", "import_catalog",
    "upsert_company", "link_company", "person_add", "person_edit", "outreach_log",
    "observations",
    "mark_map_reviewed",
    "bootstrap", "install_mission", "maintenance_claim", "maintenance_commit", "record_automation_status",
    # Locked 043/044 dispatch names. A plan does not establish a live migration.
    "find_index", "lookup_claim", "lookup_finish", "lookup_keep",
    "maintenance_claim_v2", "maintenance_commit_v2", "route_identifier_put",
    "identity_proposal_create", "identity_proposal_accept", "identity_proposal_reject",
    "identity_link_undo", "resource_upsert", "install_mission_v2",
    "bootstrap_expansion", "maintenance_slot_status", "identity_proposals",
    "resources", "resource_get", "discovery_cursor_get", "changes_since_v2",
})


def management_plan(operation, arguments=None):
    """Return one validated RPC SELECT for Factory's connected management tool.

    This produces a plan only, never runs SQL or falls back to anonymous writes.
    The installed RPC performs authorization, field validation and atomic work.
    """
    import inspect
    if not isinstance(operation, str) or operation not in MANAGEMENT_OPERATIONS:
        raise StoreError("invalid_input", "Unsupported scouting operation.")
    arguments = {} if arguments is None else arguments
    if not isinstance(arguments, dict):
        raise StoreError("invalid_input", "Operation arguments must be an object.")
    if hasattr(ScoutingStore, operation):
        try:
            inspect.signature(getattr(ScoutingStore, operation)).bind(None, **arguments)
        except TypeError:
            raise StoreError("invalid_input", "Operation arguments do not match the store contract.") from None
    try:
        body = _json(arguments)
    except (ValueError, TypeError):
        raise StoreError("invalid_input", "Operation arguments must be finite JSON.") from None
    if len(body.encode()) > 4000000:
        raise StoreError("invalid_input", "Operation exceeds the batch safety limit.")
    tag = "$macondo_" + hashlib.sha256(body.encode()).hexdigest()[:16] + "$"
    while tag in body:
        tag = tag[:-1] + "x$"
    return {"operation": operation, "execution": "management_tool_required", "writes": 0,
            "sql": "SELECT public.macondo_chat_operation('" + operation + "'," + tag + body + tag + "::jsonb) AS result;"}

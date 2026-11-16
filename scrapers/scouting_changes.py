"""Pure dated observation comparison. No polling, persistence or cursor writes.

Missing old history is unknown, never an invented empty profile. Changes say
what was newly *observed*, not that a real-world event necessarily happened then.
The service/store commits observations, alert IDs and source cursors atomically.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections import defaultdict

from scrapers.scouting_ranker import _as_of, _citation, _iso, _time

FIELDS = ("roles", "projects", "lab_affiliations", "professional_activity")
SINGULAR = {"roles": "role", "projects": "project", "lab_affiliations": "lab_affiliation",
            "professional_activity": "professional_activity"}
KIND_FIELDS = {
    "role": "roles", "job": "roles", "employment": "roles",
    "project": "projects", "public_project": "projects", "repository": "projects",
    "project_launch": "projects", "software_repository": "projects",
    "lab_affiliation": "lab_affiliations",
    "professional_activity": "professional_activity", "package": "professional_activity",
    "package_release": "professional_activity", "discussion": "professional_activity",
    "publication": "professional_activity", "paper": "professional_activity",
    "hn_submission": "professional_activity", "hn_comment": "professional_activity",
    "public_artifact": "professional_activity", "software_release": "professional_activity",
}
ITEM_FIELDS = {
    "roles": {"id", "name", "title", "role", "organization", "organization_name", "company",
              "company_name", "url", "start_date", "end_date", "is_current"},
    "projects": {"id", "name", "title", "url", "repo_url", "description", "status",
                 "version", "release", "published_at", "created_at", "active",
                 "full_name", "pushed_at", "archived", "time"},
    "lab_affiliations": {"id", "name", "title", "organization", "organization_name",
                         "lab", "lab_name", "role", "url", "start_date", "end_date", "is_current"},
    "professional_activity": {"id", "name", "title", "url", "type", "kind", "version",
                              "release", "published_at", "occurred_at", "status",
                              "package", "release_at", "tag_name", "prerelease", "time"},
}


def _canonical(value):
    if isinstance(value, dict):
        return {key: _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return sorted((_canonical(item) for item in value), key=_dump)
    if isinstance(value, str):
        return " ".join(value.split())
    return value


def _dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _hash(value):
    return hashlib.sha256(_dump(_canonical(value)).encode()).hexdigest()


def _items(value, field):
    if not isinstance(value, list):
        if not isinstance(value, (dict, str)):
            return None
        value = [value]
    items = {}
    for item in value:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            return None
        clean = _canonical({key: val for key, val in item.items()
                            if key in ITEM_FIELDS[field] and val is not None})
        if not clean:
            return None
        identity = (clean.get("id") or clean.get("url") or clean.get("repo_url"))
        # Without a stable source ID, role/name + organization denotes an item.
        key = str(identity) if identity else _hash(clean)
        if key in items and items[key] != clean:
            return None
        items[key] = clean
    return items


def _payload(row):
    data = row.get("data") or row.get("observation") or {}
    if not isinstance(data, dict):
        return {}, set()
    if isinstance(data.get("data"), dict):
        data = {**data, **data["data"]}
    fields = {key: data.get(key, row.get(key)) for key in FIELDS
              if data.get(key, row.get(key)) is not None}
    kind = row.get("kind") or data.get("kind")
    field = KIND_FIELDS.get(kind)
    if field and field not in fields:
        item = {**data}
        if row.get("source_id") is not None:
            item.setdefault("id", row["source_id"])
        if row.get("source_url"):
            item.setdefault("url", row["source_url"])
        fields[field] = [item]
    complete = row.get("complete_fields", data.get("complete_fields", []))
    return fields, set(complete or []) & set(FIELDS)


def detect_changes(observations, *, since, as_of=None, seen_event_ids=()):
    """Compare source-specific fields from explicit dated snapshots/observations.

    Provider schema: {source, source_id, source_url, observed_at, person_id,
    kind, data}. Snapshot data can contain roles/projects/lab_affiliations/
    professional_activity lists. ``complete_fields`` alone authorizes removals.
    Partial snapshots union known items. Unknown/missing baselines yield no
    fabricated first-observation alert; later actually observed changes remain.
    """
    end = _as_of(as_of)
    start = _time(since)
    if start is None or start > end:
        raise ValueError("since must be an ISO date/timestamp no later than as_of")
    seen = set(seen_event_ids)
    groups = defaultdict(list)
    skipped = {"undated": 0, "future": 0, "unlinked": 0, "unsupported": 0,
               "unsuccessful": 0, "invalid": 0}
    rows = list(observations)
    for row in rows:
        status = row.get("refresh_status") or row.get("status")
        if status is not None and status not in ("success", "ok", "complete", "completed"):
            skipped["unsuccessful"] += 1
            continue
        identifier = row.get("person_id") or row.get("builder_id")
        if identifier is None:
            skipped["unlinked"] += 1
            continue
        stamp = _time(row.get("observed_at") or row.get("snapshot_at") or row.get("observed_on"))
        if stamp is None:
            skipped["undated"] += 1
            continue
        if stamp > end:
            skipped["future"] += 1
            continue
        fields, complete = _payload(row)
        if not fields:
            skipped["unsupported"] += 1
        source = str(row.get("source_platform") or row.get("source") or "unspecified")
        for field, value in fields.items():
            items = _items(value, field)
            if items is None:
                skipped["invalid"] += 1
                continue
            citation = _citation({**row, "observed_at": _iso(stamp)})
            groups[(str(identifier), source, field)].append({
                "stamp": stamp, "items": items,
                "complete": field in complete, "citation": citation,
            })
    changes = []
    unknown = []
    conflicts = []
    baseline_count = 0
    suppressed = 0
    for (identifier, source, field), observations in sorted(groups.items()):
        timestamps = defaultdict(list)
        for observation in observations:
            timestamps[observation["stamp"]].append(observation)
        sequence = []
        for stamp, simultaneous in sorted(timestamps.items()):
            full = [item for item in simultaneous if item["complete"]]
            merged = {}
            item_citations = defaultdict(list)
            conflict = len({_dump(item["items"]) for item in full}) > 1
            for item in simultaneous:
                for key, value in item["items"].items():
                    if key in merged and merged[key] != value:
                        conflict = True
                    if full and (key not in full[0]["items"] or full[0]["items"][key] != value):
                        conflict = True
                    merged[key] = value
                    item_citations[key].append(item["citation"])
            if conflict:
                # Never invent an ordering for conflicting overlapping refreshes.
                conflicts.append({"person_id": identifier, "source": source,
                                  "field": field, "observed_at": _iso(stamp)})
                continue
            sequence.append({
                "stamp": stamp, "items": merged, "complete": bool(full),
                "citation": sorted(simultaneous, key=lambda item: _dump(item["citation"]))[0]["citation"],
                "item_citations": {key: sorted({_dump(c): c for c in values}.values(), key=_dump)
                                   for key, values in item_citations.items()},
            })
        state = {}
        state_citations = {}
        previous_at = None
        known = False
        baseline_known = False
        for observation in sequence:
            stamp = observation["stamp"]
            current = observation["items"]
            complete = observation["complete"]
            next_state = current if complete else {**state, **current}
            next_citations = (dict(observation["item_citations"]) if complete else
                              {**state_citations, **observation["item_citations"]})
            if stamp <= start:
                state = next_state
                state_citations = next_citations
                known = known or complete or bool(current)
                baseline_known = known
                previous_at = stamp
                continue
            if not known:
                unknown.append({"person_id": identifier, "source": source, "field": field,
                                "first_observed_at": _iso(stamp)})
            else:
                for key in sorted(set(state) | set(next_state)):
                    before = state.get(key)
                    after = next_state.get(key)
                    if before == after:
                        continue
                    operation = "added" if before is None else "removed" if after is None else "updated"
                    identity = [identifier, source, field, operation, before, after, _iso(stamp)]
                    event_id = _hash(identity)
                    if event_id in seen:
                        suppressed += 1
                        continue
                    seen.add(event_id)
                    citations = (state_citations.get(key, []) +
                                 next_citations.get(key, []))
                    if after is None:
                        citations.append(observation["citation"])
                    changes.append({
                        "event_id": event_id, "person_id": identifier,
                        "change_type": SINGULAR[field] + "_" + operation, "field": field,
                        "before": copy.deepcopy(before), "after": copy.deepcopy(after),
                        "observed_at": _iso(stamp), "baseline_at": _iso(previous_at),
                        "citations": copy.deepcopy(citations),
                        "temporal_basis": "newly_observed",
                        "explanation": "Observed " + SINGULAR[field].replace("_", " ") + " "
                                       + operation + "; real-world event date is not inferred.",
                    })
            state = next_state
            state_citations = next_citations
            known = known or complete or bool(current)
            previous_at = stamp
        baseline_count += int(baseline_known)
    changes.sort(key=lambda item: (item["observed_at"], item["person_id"], item["event_id"]))
    return {
        "changes": changes, "as_of": _iso(end), "since": _iso(start),
        "coverage": {
            "observation_count": len(rows), "source_field_groups": len(groups),
            "groups_with_selected_baseline": baseline_count,
            "unknown_baselines": unknown, "ambiguous_intervals": conflicts,
            "skipped": skipped, "suppressed_seen_events": suppressed,
            "complete": False,
            "note": "Only supplied source observations were compared. Missing history/fields are "
                    "unknown; partial snapshots do not establish removals. Event dates are not inferred.",
        },
    }

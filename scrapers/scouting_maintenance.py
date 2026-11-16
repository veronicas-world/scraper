"""Bounded private mission and maintenance state, never provider transport."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone


def _store():
    from scrapers import scouting_store
    return scouting_store


def weekly_slot(now):
    """Most recent Monday 18:00 UTC, never a backlog of historical slots."""
    now = now.astimezone(timezone.utc)
    slot = now.replace(hour=18, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
    if slot > now:
        slot -= timedelta(days=7)
    return slot.isoformat(timespec="microseconds")


def _version(value):
    s = _store()
    value = s._text(value, 80)
    try:
        day, number = value.rsplit(".", 1)
        return datetime.strptime(day, "%Y-%m-%d"), int(number)
    except (ValueError, TypeError):
        raise s.StoreError("invalid_input", "Use a dated mission version.") from None


def _integer(value, maximum, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise _store().StoreError("invalid_input", "Invalid maintenance bound.")
    return value


def _initial_scheduler():
    return {"cursor": {"after_person_id": None, "source_phase": 0, "sequence": 0,
                       "list_after": None, "map_after": None},
            "version": 0, "last_run_id": None, "last_completed_slot": None,
            "next_due_at": None}


class MaintenanceStoreMixin:
    def install_mission(self, seed, expected_version=None):
        s = _store()
        seed = s._data(seed)
        if seed.get("schema_version") != 1:
            raise s.StoreError("invalid_input", "Unsupported mission seed schema.")
        version = s._text(seed.get("mission_version"), 80)
        _version(version)
        key = "mission_version:" + version
        fingerprint = s.canonical_fingerprint(seed)

        def apply(docs):
            prior = docs.get("mission:macondo")
            old = docs.get(key)
            if old and old["fingerprint"] != fingerprint:
                raise s.StoreError("version_conflict", "Mission versions are immutable.")
            if prior and prior["mission_version"] == version:
                return prior
            if prior and (expected_version != prior["mission_version"] or
                          _version(version) <= _version(prior["mission_version"])):
                raise s.StoreError("version_conflict", "Read the current mission version before updating.")
            row = {"mission_version": version, "fingerprint": fingerprint,
                   "seed": seed, "installed_at": s._stamp()}
            s._data(row)
            docs[key] = copy.deepcopy(row)
            docs["mission:macondo"] = row
            return row
        return self._mutate(apply, keys=["mission:macondo", key])

    def bootstrap(self, include_candidates=False, candidate_limit=20):
        if not isinstance(include_candidates, bool):
            raise _store().StoreError("invalid_input", "Candidate selection must be explicit.")
        _integer(candidate_limit, 50, 1)
        if hasattr(self.backend, "bootstrap"):
            return self.backend.bootstrap(include_candidates, candidate_limit)
        s = _store()
        snapshot = self.backend.load_scope(["mission:macondo", "maintenance:state"])
        seed = snapshot["documents"].get("mission:macondo", {}).get("seed", {})
        scheduler = snapshot["documents"].get("maintenance:state", _initial_scheduler())
        gaps = self.backend.current("gap", 20, active_only=True)
        if not seed:
            gaps = [{"scope": "mission", "status": "open", "evidence": "mission_missing",
                     "recommendation": "Install the versioned mission seed.", "approval_required": False}, *gaps]
        due_lists = [{"id": r["id"], "name": r.get("name"),
                      "last_reviewed_at": r.get("last_reviewed_at")}
                     for r in self.backend.due("list", scheduler["cursor"].get("list_after"), 20)]
        due_maps = [{"id": r["id"], "last_refreshed_at": r.get("last_refreshed_at")}
                    for r in self.backend.due("map", scheduler["cursor"].get("map_after"), 20)]
        slot = weekly_slot(datetime.now(timezone.utc))
        automation = {**seed.get("automation", {}), **scheduler.get("automation", {}),
                      "slot_id": slot, "last_completed_slot": scheduler.get("last_completed_slot"),
                      "next_due_at": scheduler.get("next_due_at") or slot,
                      "maintenance_due": (scheduler.get("last_completed_slot") or "") < slot}
        from scrapers.providers import list_providers
        health = list(self._query(keys=["health:" + row["name"] for row in list_providers()], limit=8).values())
        return {"schema_version": 1, "checked_at": s._stamp(),
                "mission": seed.get("mission", {}), "policy": seed.get("policy", {}),
                "runtime": {"private_schema_ready": True, "revision": snapshot["revision"],
                            "candidate_directory_available": False,
                            "source_health": health,
                            "known_limits": {"max_requests": 20, "max_items": 50,
                                             "working_set": "scoped_keys", "commit_bytes": 4000000}},
                "coverage": {"private_counts": snapshot["namespace_counts"]},
                "maintenance": {"scheduler": {k: scheduler.get(k) for k in
                                ("cursor", "version", "last_run_id", "last_completed_slot", "next_due_at")},
                                "candidates": [], "due_lists": due_lists, "due_maps": due_maps},
                "gaps": gaps[:20], "automation": automation,
                "next_actions": [g["recommendation"] for g in gaps[:5] if g.get("recommendation")]}

    def record_automation_status(self, automation_id, status, schedule, execution_location, delivery_session_id):
        s = _store()
        automation_id, schedule = s._text(automation_id, 180), s._text(schedule, 100)
        delivery_session_id = s._uuid(delivery_session_id)
        if status not in ("paused", "active", "failed", "missing", "unreachable") or execution_location not in ("local", "cloud"):
            raise s.StoreError("invalid_input", "Use the actual Factory readback state.")
        def apply(docs):
            state = docs.setdefault("maintenance:state", _initial_scheduler())
            row = {"automation_id": automation_id, "status": status, "schedule": schedule,
                   "execution_location": execution_location, "delivery_session_id": delivery_session_id,
                   "verification_source": "factory_readback", "verified_at": s._stamp()}
            state["automation"] = row
            return row
        return self._mutate(apply, keys=["maintenance:state"])

    def maintenance_claim(self, run_id, expected_scheduler_version, person_ids, sources, scope,
                          max_requests=20, max_items=50, lease_seconds=900):
        s = _store()
        run_id, scope = s._uuid(run_id), s._text(scope, 180)
        _integer(expected_scheduler_version, 2**63 - 1)
        _integer(max_requests, 20)
        _integer(max_items, 50, 1)
        _integer(lease_seconds, 1800, 60)
        if not isinstance(person_ids, list) or len(person_ids) > min(50, max_items):
            raise s.StoreError("invalid_input", "Use at most fifty selected existing people.")
        people = [s._uuid(p) for p in person_ids]
        if len(set(people)) != len(people) or not isinstance(sources, list) or not 1 <= len(sources) <= 8:
            raise s.StoreError("invalid_input", "Use unique people and one to eight named sources.")
        sources = sorted(set(s._text(v, 100) for v in sources))
        from scrapers.providers import list_providers
        registry = {r["name"]: r for r in list_providers()}
        if any(v not in registry for v in sources):
            raise s.StoreError("invalid_input", "Unknown provider.")
        allowed = [v for v in sources if registry[v]["query_enabled"] and registry[v]["permission_status"] == "allowed_metadata"]
        if hasattr(self.backend, "validate_people") and not self.backend.validate_people(people):
            raise s.StoreError("not_found", "A selected person does not exist.")
        now = datetime.now(timezone.utc)
        day, slot = now.date().isoformat(), weekly_slot(now)
        day_key, run_key = "maintenance:day:" + day, "maintenance_run:" + run_id
        source = "+".join(sources)
        cursor_key = "cursor:" + source + ":" + scope
        arguments = {"run_id": run_id, "expected_scheduler_version": expected_scheduler_version,
                     "person_ids": people, "sources": sources, "scope": scope,
                     "max_requests": max_requests, "max_items": max_items, "lease_seconds": lease_seconds}
        fingerprint = s.canonical_fingerprint(arguments)

        def extend(docs):
            active = docs.get("maintenance:state", {}).get("active")
            return ["maintenance_run:" + active["run_id"], "refresh:" + active["run_id"]] if active else []

        def apply(docs):
            existing = docs.get(run_key)
            if existing:
                if existing["claim_fingerprint"] != fingerprint:
                    raise s.StoreError("run_conflict", "Run identity is already reserved.")
                return {**existing["claim_receipt"], "status": "already_claimed",
                        "execute_provider_reads": False}
            if (now + timedelta(seconds=lease_seconds)).date() != now.date():
                raise s.StoreError("day_boundary_hold", "Retry after UTC midnight; automatic leases cannot cross a daily reservation boundary.")
            state = copy.deepcopy(docs.get("maintenance:state", _initial_scheduler()))
            active = state.get("active")
            if active and active["expires_at"] > s._stamp(now.isoformat()):
                raise s.StoreError("maintenance_busy", "Another maintenance lease is active.")
            if state["version"] != expected_scheduler_version:
                raise s.StoreError("scheduler_conflict", "Scheduler changed; read bootstrap again.")
            automation = state.get("automation", {})
            if automation.get("status") != "active":
                raise s.StoreError("automation_paused", "Verify the Factory job is active before claiming work.")
            if automation.get("verified_at", "") < s._stamp((now - timedelta(minutes=15)).isoformat()):
                raise s.StoreError("automation_verification_stale", "Read back the Factory job before external requests.")
            if state.get("last_completed_slot") and state["last_completed_slot"] >= slot:
                raise s.StoreError("slot_completed", "The current weekly slot is already complete.")
            active_allowed, blocked = [], []
            for provider in sources:
                health = docs.get("health:" + provider, {})
                hold = health.get("backoff") or {}
                held = False
                if hold:
                    try:
                        deadline = datetime.fromisoformat(hold["until"].replace("Z", "+00:00"))
                        held = (not isinstance(hold.get("requires_review"), bool) or
                                hold["requires_review"] or deadline.tzinfo is None or deadline > now)
                    except (AttributeError, KeyError, TypeError, ValueError):
                        held = True
                if provider in allowed and not held:
                    active_allowed.append(provider)
                else:
                    blocked.append({"source": provider, "reason": "backoff" if held else "permission_hold"})
            daily = copy.deepcopy(docs.get(day_key, {"day": day, "reserved_requests": 0,
                                        "reserved_items": 0, "reserved_person_ids": [], "finished_run_id": None}))
            if daily.get("finished_run_id"):
                raise s.StoreError("daily_run_complete", "An automatic run already finished in this UTC day.")
            if daily["reserved_requests"] + max_requests > 20 or daily["reserved_items"] + max_items > 50:
                raise s.StoreError("daily_budget_exhausted", "The automatic UTC-day budget is already reserved.")
            if set(people) & set(daily["reserved_person_ids"]):
                raise s.StoreError("targets_reserved", "Earlier unknown usage prevents a same-day automatic retry.")
            if active:
                previous = docs.get("maintenance_run:" + active["run_id"])
                if previous:
                    previous.update(status="expired", usage_known=False)
                journal = docs.get("refresh:" + active["run_id"])
                if journal and journal["status"] == "running":
                    journal.update(status="failed", error_code="lease_expired", finished_at=s._stamp())
            version = state["version"] + 1
            expires = s._stamp((now + timedelta(seconds=lease_seconds)).isoformat())
            receipt = {"status": "claimed", "run_id": run_id, "claim_version": version,
                       "person_ids": people,
                       "lease_expires_at": expires,
                       "budget": {"max_requests": max_requests, "max_items": max_items},
                       "allowed_sources": active_allowed, "blocked_sources": blocked,
                       "expected_cursor_version": docs.get(cursor_key, {}).get("version", 0),
                       "execute_provider_reads": bool(active_allowed and max_requests)}
            selected_lists = [r["id"] for r in self.backend.due("list", state["cursor"].get("list_after"), 1)]
            selected_maps = [r["id"] for r in self.backend.due("map", state["cursor"].get("map_after"), 1)]
            target_sequences = {p: docs.get("maintenance_target:" + p, {}).get("sequence", 0) for p in people}
            receipt.update(target_sequences=target_sequences, selected_list_ids=selected_lists,
                           selected_map_ids=selected_maps)
            docs[run_key] = {"id": run_id, "status": "claimed", "claim_fingerprint": fingerprint,
                            "claim_receipt": receipt, "person_ids": people, "sources": sources,
                            "allowed_sources": active_allowed, "source": source, "scope": scope,
                            "day": day, "slot_id": slot, "source_phase": state["cursor"].get("source_phase", 0),
                            "source_count": len([r for r in registry.values() if r["query_enabled"]]),
                            "target_sequences": target_sequences,
                            "selected_list_ids": selected_lists, "selected_map_ids": selected_maps,
                            "expected_cursor_version": receipt["expected_cursor_version"],
                            "budget": receipt["budget"]}
            state.update(version=version, active={"run_id": run_id, "expires_at": expires})
            docs["maintenance:state"] = state
            daily["reserved_requests"] += max_requests
            daily["reserved_items"] += max_items
            daily["reserved_person_ids"].extend(people)
            docs[day_key] = daily
            docs["refresh:" + run_id] = {"id": run_id, "source": source, "scope": scope,
                                       "person_ids": people, "status": "running", "started_at": s._stamp()}
            return receipt
        return self._mutate(apply, keys=["mission:macondo", "maintenance:state", day_key,
                                        run_key, "refresh:" + run_id, cursor_key,
                                        *["maintenance_target:" + p for p in people],
                                        *["health:" + source for source in sources]], extend=extend)

    def maintenance_commit(self, run_id, claim_version, result, visited_person_ids, gap_updates=None):
        s = _store()
        run_id = s._uuid(run_id)
        _integer(claim_version, 2**63 - 1, 1)
        if not isinstance(result, dict) or not isinstance(visited_person_ids, list) or len(visited_person_ids) > 50:
            raise s.StoreError("invalid_input", "Use a bounded maintenance result and visited prefix.")
        observations = result.get("observations") or []
        if not isinstance(observations, list) or len(observations) > 50:
            raise s.StoreError("invalid_input", "Use at most fifty structured observations.")
        visited = [s._uuid(p) for p in visited_person_ids]
        gap_updates = [] if gap_updates is None else gap_updates
        if not isinstance(gap_updates, list) or len(gap_updates) > 20:
            raise s.StoreError("invalid_input", "At most twenty current gap updates are accepted.")
        gaps = [s._data(g) for g in gap_updates]
        fingerprint = s.canonical_fingerprint({"run_id": run_id, "claim_version": claim_version,
                                               "result": result, "visited_person_ids": visited, "gap_updates": gaps})
        key = "maintenance_run:" + run_id

        def extend(docs):
            run = docs.get(key)
            if not run:
                return []
            keys = ["refresh:" + run_id, "maintenance:day:" + run["day"],
                    "cursor:" + run["source"] + ":" + run["scope"]]
            for item in result.get("observations") or []:
                row = s.ScoutingStore._observation(item.get("person_id"), item["source"],
                       {"kind": item["kind"], **item["data"]}, item.get("observed_at"),
                       item.get("source_url"), item.get("source_id"))
                keys.append("observation:" + row["id"])
            keys.extend("health:" + v for v in run["sources"])
            keys.extend("maintenance_target:" + p for p in visited)
            keys.extend("gap:" + s.canonical_fingerprint([g.get("scope"), g.get("code")]) for g in gaps)
            return keys

        def apply(docs):
            run = docs.get(key)
            if not run:
                raise s.StoreError("not_found", "Maintenance run does not exist.")
            if run["status"] == "committed":
                if run["commit_fingerprint"] != fingerprint:
                    raise s.StoreError("run_conflict", "A committed run cannot change.")
                return run["receipt"]
            state = docs.get("maintenance:state", {})
            active = state.get("active") or {}
            if run["status"] != "claimed" or active.get("run_id") != run_id or state.get("version") != claim_version or active.get("expires_at", "") <= s._stamp():
                raise s.StoreError("lease_conflict", "Maintenance lease expired or changed.")
            if visited != run["person_ids"][:len(visited)]:
                raise s.StoreError("invalid_input", "Visited people must be the ordered claimed prefix.")
            counts = {k: result.get(k, 0) for k in ("requests_used", "items_used")}
            _integer(counts["requests_used"], run["budget"]["max_requests"])
            _integer(counts["items_used"], run["budget"]["max_items"])
            if len(observations) > run["budget"]["max_items"] or counts["items_used"] < len(observations):
                raise s.StoreError("invalid_input", "Observation counts exceed the reserved or reported fact budget.")
            if run["budget"]["max_requests"] == 0 and (observations or counts["items_used"]):
                raise s.StoreError("invalid_input", "A metadata-only claim cannot report provider facts or item usage.")
            # Only an allowed provider's explicit telemetry can update health.
            # Do not infer provider authority from an aggregate run source or
            # an unattributed global error.
            telemetry = {**result, "source_runs": result.get("source_runs") if result.get("source_runs") is not None else []}
            source_runs = self._source_runs(telemetry, run["source"])
            if any(row["source"] not in run["allowed_sources"] for row in source_runs):
                raise s.StoreError("invalid_input", "Provider telemetry must belong to the allowed claim sources.")
            errors = result.get("errors") or []
            if not isinstance(errors, list) or any(isinstance(error, dict) and "source" in error
                    and error["source"] not in run["allowed_sources"] for error in errors):
                raise s.StoreError("invalid_input", "Source-tagged errors must belong to the allowed claim sources.")
            for item in result.get("observations") or []:
                if item.get("person_id") not in visited or item.get("source") not in run["allowed_sources"]:
                    raise s.StoreError("invalid_input", "Evidence must belong to the visited authorized selection.")
            temporary = s.ScoutingStore.memory()
            temporary.backend.docs = copy.deepcopy(dict(docs))
            temporary.backend.revision = docs.revision
            normalized = {**result, "source_runs": source_runs}
            if result.get("status") in ("success", "ok", "observed", "empty") and result.get("complete") is not True:
                normalized = {**normalized, "status": "partial"}
            if not counts["requests_used"] and not observations:
                normalized = {**normalized, "status": "skipped", "complete": False, "cursor": {}}
            journal = temporary.persist_refresh(normalized, run_id=run_id, source=run["source"],
                        scope=run["scope"], expected_cursor_version=run["expected_cursor_version"])
            if not counts["requests_used"] and not (result.get("observations") or []):
                journal["status"] = "skipped"
                temporary.backend.docs["refresh:" + run_id] = journal
            docs.update(temporary.backend.docs)
            cursor = copy.deepcopy(state["cursor"])
            cursor["after_person_id"] = visited[-1] if visited else cursor.get("after_person_id")
            cursor["source_phase"] = (run["source_phase"] + 1) % max(1, run["source_count"])
            cursor["sequence"] = cursor.get("sequence", 0) + 1
            cursor["list_after"] = (run["selected_list_ids"] or [cursor.get("list_after")])[-1]
            cursor["map_after"] = (run["selected_map_ids"] or [cursor.get("map_after")])[-1]
            advisory = result.get("maintenance") or {}
            for name, expected in (("next_scheduler_cursor", cursor),
                                   ("selected_lists", run["selected_list_ids"]),
                                   ("selected_maps", run["selected_map_ids"])):
                if name in advisory and advisory[name] != expected:
                    raise s.StoreError("invalid_input", "Client rotation metadata differs from the server claim.")
            for gap in gaps:
                if not all(k in gap for k in ("scope", "status", "evidence", "recommendation", "approval_required")) or not isinstance(gap["approval_required"], bool):
                    raise s.StoreError("invalid_input", "Use structured current gap evidence.")
                gap_key = "gap:" + s.canonical_fingerprint([gap["scope"], gap.get("code")])
                docs[gap_key] = {**gap, "updated_at": s._stamp()}
            target_sequences = {}
            for person in visited:
                target_key = "maintenance_target:" + person
                sequence = docs.get(target_key, {}).get("sequence", 0)
                if sequence != run["target_sequences"][person]:
                    raise s.StoreError("concurrent_change", "A selected target counter changed.")
                target_sequences[person] = sequence + 1
                docs[target_key] = {"person_id": person, "sequence": sequence + 1, "last_attempt_at": s._stamp()}
            receipt = {"status": journal["status"], "run_id": run_id, "journal_id": run_id,
                       "counts": {**counts, "observations": len(journal.get("observation_ids", []))},
                       "scheduler": {"cursor": cursor, "version": claim_version + 1, "last_run_id": run_id},
                       "source_cursor_advanced": journal["status"] == "success" and bool(result.get("cursor")),
                       "gaps_updated": len(gaps), "target_sequences": target_sequences}
            state = {**state, **receipt["scheduler"], "active": None,
                     "last_completed_slot": run["slot_id"],
                     "next_due_at": s._stamp((datetime.fromisoformat(run["slot_id"]) + timedelta(days=7)).isoformat())}
            docs["maintenance:state"] = state
            daily = docs["maintenance:day:" + run["day"]]
            daily.update(finished_run_id=run_id, used_requests=counts["requests_used"], used_items=counts["items_used"])
            run.update(status="committed", commit_fingerprint=fingerprint, receipt=receipt)
            docs[key] = run
            return receipt
        return self._mutate(apply, keys=[key, "maintenance:state"], extend=extend)

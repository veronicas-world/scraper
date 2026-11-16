"""Fair, bounded maintenance of existing linked artifacts. No implicit I/O."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import copy
import hashlib
import os
from math import ceil, isfinite
from pathlib import Path
from uuid import UUID, uuid4

from scrapers.providers import execute_refresh, list_providers, plan_refresh


def weekly_status(last_completed_slot=None, *, now=None):
    """One current Monday-18:00-UTC slot, never a backlog of old weeks."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Weekly scheduling requires a timezone-aware clock.")
    now = now.astimezone(timezone.utc)
    slot = now.replace(hour=18, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
    if slot > now:
        slot -= timedelta(days=7)
    stamp = slot.isoformat().replace("+00:00", "Z")
    completed = str(last_completed_slot or "").removeprefix("weekly:")
    if completed:
        try:
            completed = datetime.fromisoformat(completed.replace("Z", "+00:00")).astimezone(
                timezone.utc).isoformat().replace("+00:00", "Z")
        except (ValueError, TypeError):
            raise ValueError("The last completed weekly slot must be an ISO timestamp.") from None
    return {"slot_id": stamp, "scope": "weekly:" + stamp, "maintenance_due": completed != stamp,
            "next_due_at": (slot + timedelta(days=7)).isoformat().replace("+00:00", "Z"),
            "catchup": "current_weekly_slot_only", "cron": "0 18 * * 1", "timezone": "UTC"}


def weekly_capacity(known_people, *, max_requests=20, selection_limit=20):
    """Honest lower bounds, not a promise that every source is complete."""
    if isinstance(known_people, bool) or not isinstance(known_people, int) or known_people < 0:
        raise ValueError("Coverage counts must be nonnegative integers.")
    _bounded(max_requests, 20, minimum=0)
    _bounded(selection_limit, 50)
    ideal = min(selection_limit, max_requests)
    two_calls = min(selection_limit, max_requests // 2)
    return {"known_people": known_people, "cadence": "weekly",
            "ideal_one_request_per_person_weeks": ceil(known_people / ideal) if ideal else None,
            "two_requests_per_person_weeks": ceil(known_people / two_calls) if two_calls else None,
            "complete_coverage_claim": False,
            "caveat": "Lower bounds only; fact caps, failures, source gaps, and partial windows can lengthen rotation."}


def consume_execution(run_id, directory):
    """Local one-shot guard for a remotely reserved run, before any HTTP.

    A crash leaves the marker in place intentionally. Recover/commit the run
    rather than spending its request allocation again with the same receipt.
    """
    identifier = str(UUID(str(run_id)))
    directory = Path(directory)
    if not directory.is_absolute() or directory.is_symlink() or not directory.is_dir():
        raise ValueError("Execution markers need an existing absolute local directory.")
    path = directory / ("macondo_maintenance_executed_" + identifier + ".json")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump({"run_id": identifier, "started_at": datetime.now(timezone.utc).isoformat(),
                   "meaning": "local_execution_consumed_not_database_commit"}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    return str(path)


def _bounded(value, maximum, minimum=1):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"Expected an integer between {minimum} and {maximum}.")
    return value


def fair_window(rows, after=None, *, key="id", limit=20):
    """Stable keyset rotation, including deleted bookmarks and wraparound."""
    _bounded(limit, 50)
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("Candidate windows must contain at most 100 records.")
    if any(not isinstance(row, dict) or not isinstance(row.get(key), str) or not row[key]
           for row in rows):
        raise ValueError("Each candidate requires a stable text key.")
    indexed = {row[key]: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError("Candidate keys must be unique.")
    keys = sorted(indexed)
    after = after or ""
    if not isinstance(after, str):
        raise ValueError("The rotation bookmark must be text.")
    ordered = [item for item in keys if item > after] + [item for item in keys if item <= after]
    return [indexed[item] for item in ordered[:limit]]


def _rotate(values, offset):
    if not values:
        return []
    offset %= len(values)
    return values[offset:] + values[:offset]


def _future(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc) > datetime.now(timezone.utc)
    except (ValueError, TypeError):
        return True  # Invalid backoff state must not silently enable a source.


def _held(backoff):
    return bool(backoff and (backoff.get("requires_review") is True or _future(backoff.get("until"))))


def _artifact_person(person):
    """Only stored artifact links and an already known GitHub identity."""
    from scrapers.scouting_service import public_url
    identifier = str(UUID(str(person["id"])))
    links, rejected = [], 0
    candidates = list(person.get("source_urls") or [])[:20]
    candidates += [person.get("website_url")] if person.get("website_url") else []
    for project in (person.get("projects") or [])[:10]:
        if isinstance(project, dict):
            candidates += [project.get("url"), project.get("repo_url")]
    for link in candidates:
        if not link:
            continue
        try:
            links.append(public_url(link))
        except Exception:
            rejected += 1
    safe = {"id": identifier, "source_urls": sorted(set(links)),
            "dois": (person.get("dois") or [])[:10],
            "papers": [{"doi": row.get("doi")} for row in (person.get("papers") or [])[:10]
                       if isinstance(row, dict) and row.get("doi")]}
    login = person.get("github_username")
    if isinstance(login, str):
        from scrapers.scouting_service import validate_person_fields
        try:
            safe["github_username"] = validate_person_fields({"github_username": login})["github_username"]
        except Exception:
            rejected += 1
    return safe, rejected


def context_from_bootstrap(snapshot):
    """Use the private bootstrap v1 contract, never a public manifest."""
    if not isinstance(snapshot, dict) or snapshot.get("schema_version") != 1:
        raise ValueError("A private bootstrap schema-version-1 response is required.")
    maintenance = snapshot.get("maintenance")
    if not isinstance(maintenance, dict) or "candidates" not in maintenance:
        raise ValueError("Request bootstrap with include_candidates=true before maintenance.")
    scheduler = maintenance.get("scheduler")
    if not isinstance(scheduler, dict) or not isinstance(scheduler.get("cursor", {}), dict):
        raise ValueError("The bootstrap scheduler state is missing or malformed.")
    automation = snapshot.get("automation") or {}
    last = scheduler.get("last_completed_slot") or scheduler.get("cursor", {}).get(
        "last_completed_slot") or automation.get("last_completed_slot")
    canonical = scheduler.get("cursor", {})
    local = {**canonical, "people_after": canonical.get("after_person_id"),
             "lists_after": canonical.get("list_after"), "maps_after": canonical.get("map_after"),
             "sequence": canonical.get("sequence", scheduler.get("version", 0) // 2)}
    runtime = snapshot.get("runtime") or {}
    rows = runtime.get("source_health")
    states = {}
    if rows is not None:
        if not isinstance(rows, list) or len(rows) > 64:
            raise ValueError("Live source-health rows must be a bounded list.")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("source"), str):
                raise ValueError("Source health requires a source name.")
            if row.get("backoff") is not None and not isinstance(row["backoff"], dict):
                raise ValueError("Source backoff must be structured data.")
            states[row["source"]] = row
    return {"people": maintenance["candidates"], "lists": maintenance.get("due_lists", []),
            "maps": maintenance.get("due_maps", []), "scheduler": {**scheduler, "cursor": local},
            "schedule": weekly_status(last), "coverage": snapshot.get("coverage") or {},
            "source_states": states, "source_health_available": rows is not None,
            "server_selected_due": True}


def plan_maintenance(context, *, max_requests=20, max_items=50, adapter_mode=False,
                     max_bytes_per_run=16384, max_cost_usd=0.0):
    """Plan from a bounded database context; scheduling is not a review."""
    _bounded(max_requests, 20, minimum=0)
    _bounded(max_items, 50)
    if not isinstance(context, dict):
        raise ValueError("Maintenance needs a database context object.")
    if adapter_mode:
        return _plan_adapter_maintenance(context, max_requests=max_requests, max_items=max_items,
                                         max_bytes_per_run=max_bytes_per_run, max_cost_usd=max_cost_usd)
    state = context.get("scheduler") or {}
    cursor = state.get("cursor") or {}
    version = state.get("version", 0)
    sequence = cursor.get("sequence", 0)
    for value in (version, sequence):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("Scheduler versions and sequence must be nonnegative integers.")
    people = fair_window(context.get("people", []), cursor.get("people_after"), limit=min(20, max_items))
    if context.get("server_selected_due"):
        # The server already rotated these ID-keyed namespaces. Preserve its
        # first selected entry rather than sorting list names against UUIDs.
        lists, maps = context.get("lists", [])[:1], context.get("maps", [])[:1]
    else:
        lists = fair_window(context.get("lists", []), cursor.get("lists_after"), key="name", limit=5)
        maps = fair_window(context.get("maps", []), cursor.get("maps_after"), limit=5)
    registry = {row["name"]: row for row in list_providers()}
    sources = context.get("sources") or ["github", "crossref", "europe_pmc", "hn", "pypi"]
    if not isinstance(sources, list) or len(sources) > 8 or any(not isinstance(x, str) for x in sources):
        raise ValueError("Choose at most eight named sources.")
    sources = sorted(set(sources))
    states = context.get("source_states") or {}
    gaps = [{"kind": "resource_discovery_not_configured",
             "next_action": "Review free official program/lab/funding feeds and reuse permission; do not claim new resources from static definitions.",
             "cost_status": "unknown"}]
    if context.get("source_health_available") is False:
        gaps.append({"kind": "source_health_unavailable",
                     "next_action": "Load live source-health rows; do not label a source healthy from its adapter being enabled. The database claim remains authoritative."})
    coverage = context.get("coverage") or {}
    if isinstance(coverage.get("known_github_people"), int):
        gaps.append({"kind": "weekly_capacity_limit",
                     "evidence": weekly_capacity(coverage["known_github_people"], max_requests=max_requests),
                     "next_action": "Prioritize active lists and measure coverage; changing budgets or adding paid APIs needs approval."})
    allowed = []
    for source in sources:
        registered = registry.get(source)
        state = states.get(source) or {}
        backoff = state.get("backoff") or (cursor.get("source_backoff") or {}).get(source) or {}
        permitted = (registered and registered.get("query_enabled") and
                     registered.get("permission_status") == "allowed_metadata" and
                     state.get("permission_status", "allowed_metadata") == "allowed_metadata" and
                     state.get("cost_status") not in {"paid", "unknown", "requires_review"} and
                     state.get("status") not in {"permission_hold", "blocked", "review_required"} and
                     not _held(backoff) and state.get("backoff_requires_review") is not True)
        if not permitted:
            gaps.append({"kind": "source_blocked", "source": source,
                         "evidence": state.get("terms_url") or (registered or {}).get("terms_url"),
                         "reason": ("A recorded access/rate-limit backoff is still active." if
                                    _held(backoff) else state.get("reason")) or
                                   (registered or {}).get("reason") or
                                   "No approved public metadata adapter exists.",
                         "cost_status": state.get("cost_status", "unknown" if not registered else "not_enabled"),
                         "next_action": "Review access, reuse permission, and cost; do not buy or enable automatically."})
        else:
            allowed.append(source)
    ordered_sources = _rotate(allowed, cursor.get("source_phase", sequence))
    person_jobs, selected, identities, target_sequences = [], [], {}, {}
    for person_index, person in enumerate(people):
        safe, rejected = _artifact_person(person)
        selected.append(safe["id"])
        if safe.get("github_username"):
            identities[safe["id"]] = safe["github_username"]
        if rejected:
            gaps.append({"kind": "unsafe_stored_link", "person_id": safe["id"], "links_skipped": rejected,
                         "next_action": "Replace unsafe or credentialed links with cited public artifact URLs."})
        target_sequence = person.get("maintenance_target_sequence")
        if target_sequence is not None and (isinstance(target_sequence, bool) or
                                           not isinstance(target_sequence, int) or target_sequence < 0):
            raise ValueError("Per-person target sequences must be nonnegative integers.")
        if target_sequence is not None:
            target_sequences[safe["id"]] = target_sequence
        groups = []
        source_order = allowed if target_sequence is not None else _rotate(ordered_sources, person_index)
        for source in source_order:
            planned = plan_refresh([safe], [source], max_requests=max_requests, max_items=50)
            jobs = [job for job in planned["jobs"]
                    if not job["target"].startswith("org:")]
            if source == "github" and safe.get("github_username"):
                identity_job = {"source": source, "person_id": safe["id"],
                                "target": "user:" + safe["github_username"]}
                if identity_job not in jobs:
                    jobs.insert(0, identity_job)
            if target_sequence is None:
                groups.append(_rotate(jobs, sequence // max(1, len(allowed))))
            elif jobs:
                groups.append(jobs)
        if target_sequence is not None and groups:
            # Per-person state avoids aliases between cohort size, global
            # source phase, and target count. A UUID offset spreads first visits.
            groups = [_rotate(group, target_sequence // len(groups)) for group in groups]
            groups = _rotate(groups, int(UUID(safe["id"])) + target_sequence)
        jobs = []
        for depth in range(max((len(group) for group in groups), default=0)):
            jobs.extend(group[depth] for group in groups if depth < len(group))
        person_jobs.append(jobs)
        if not jobs:
            gaps.append({"kind": "missing_artifact_identifiers", "person_id": safe["id"],
                         "next_action": "Find a cited existing repository, DOI, package, or launch link; no name search."})
    # Give each person one job before anybody receives a second job.
    jobs = []
    for depth in range(max((len(group) for group in person_jobs), default=0)):
        jobs.extend(group[depth] for group in person_jobs if depth < len(group))
    for kind, rows, key in [("list", lists, "name"), ("map", maps, "id")]:
        for row in rows:
            if not row.get("last_reviewed_at"):
                gaps.append({"kind": "review_baseline_missing", "entity_type": kind, "entity_id": row[key],
                             "next_action": "Review explicitly before using a last-reviewed change baseline."})
    if not people:
        gaps.append({"kind": "no_people_candidates",
                     "next_action": "Check stale-candidate coverage and database access; do not invent people."})
    return {
        "status": "planned", "dry_run": True, "scheduler_version": version,
        "schedule": context.get("schedule") or weekly_status(),
        "previous_cursor": cursor, "selected_person_ids": selected,
        "known_github_identities": identities,
        "target_sequences": target_sequences,
        "selected_lists": [row["name"] for row in lists],
        "selected_maps": [row["id"] for row in maps],
        "people_with_jobs": [group[0]["person_id"] for group in person_jobs if group],
        "provider_plan": {"schema_version": 1, "status": "planned", "jobs": jobs[:50],
                          "jobs_total": len(jobs), "jobs_truncated": len(jobs) > 50,
                          "sources": allowed, "skipped": [], "cursor": {"next_job": 0},
                          "max_requests": max_requests if jobs else 0, "max_items": max_items},
        "requested_sources": [source for source in sources if source in registry],
        "gaps": gaps[:50], "gaps_truncated": len(gaps) > 50,
        "new_resources": [], "resource_discovery_status": "not_configured",
        "membership_claim": "none", "automatic_review": False,
        "source_health_available": context.get("source_health_available"),
        "provider_requests": 0, "database_requests": 0, "writes": 0,
    }


def _plan_adapter_maintenance(context, *, max_requests, max_items,
                              max_bytes_per_run, max_cost_usd):
    """Opt-in provider side only; no schema or automation activation implied."""
    registry = {row["name"]: row for row in list_providers(include_adapters=True)}
    requested = context.get("sources") or ["github", "crossref", "europe_pmc", "hn", "pypi"]
    if (not isinstance(requested, list) or len(requested) > 8
            or any(not isinstance(source, str) for source in requested)):
        raise ValueError("Choose at most eight named sources.")
    # Retain baseline selection/list/map/gap semantics. Its provider plan is
    # replaced below, never executed; new sources have their own explicit gate.
    baseline_sources = [source for source in requested
                        if source in {row["name"] for row in list_providers()}]
    baseline = plan_maintenance({**context, "sources": baseline_sources or ["github"]},
                                max_requests=max_requests, max_items=max_items)
    states = context.get("source_states") or {}
    cursor = baseline["previous_cursor"]
    allowed, blocked = [], []
    for source in dict.fromkeys(requested):
        spec = registry.get(source) or {}
        state = states.get(source) or {}
        backoff = state.get("backoff") or (cursor.get("source_backoff") or {}).get(source) or {}
        if (spec.get("query_enabled") and spec.get("permission_status") == "allowed_metadata"
                and state.get("permission_status", "allowed_metadata") == "allowed_metadata"
                and state.get("cost_status") not in {"paid", "unknown", "requires_review"}
                and state.get("status") not in {"permission_hold", "blocked", "review_required"}
                and not _held(backoff) and state.get("backoff_requires_review") is not True):
            allowed.append(source)
        else:
            blocked.append({"kind": "source_blocked", "source": source,
                            "next_action": "Honor access, cost and backoff gates; review before retrying."})
    records = []
    selected = set(baseline["selected_person_ids"])
    for person in context.get("people", []):
        if person["id"] not in selected:
            continue
        safe, _ = _artifact_person(person)
        # Identifier-only planner inputs. No names, private notes or contacts.
        for key in ("openalex_author_id", "ror_id", "institution_ror_id",
                    "huggingface_username", "huggingface_org", "arxiv_ids",
                    "huggingface_repos", "nih_profile_ids", "nih_project_nums",
                    "nsf_award_ids", "ioi_person_id", "imo_contestant_id", "imo_years"):
            if key in person:
                safe[key] = person[key]
        records.append(safe)
    # Preserve the fair selection order, not the input's incidental ordering.
    indexed = {record["id"]: record for record in records}
    records = [indexed[identifier] for identifier in baseline["selected_person_ids"]]
    provider = plan_refresh(records, allowed, max_requests=max_requests, max_items=max_items,
                            adapter_mode=True, max_bytes_per_run=max_bytes_per_run,
                            max_cost_usd=max_cost_usd, persistence_mode="automatic")
    has_jobs = set()
    for job in provider["jobs"]:
        if job["identifier_kind"] == "github_batch":
            has_jobs.update(entry["person_id"] for entry in job["target"])
        elif job.get("person_id"):
            has_jobs.add(job["person_id"])
    gaps = [gap for gap in baseline["gaps"]
            if gap["kind"] not in {"source_blocked", "missing_artifact_identifiers"}]
    gaps.extend(blocked)
    for identifier in baseline["selected_person_ids"]:
        if identifier not in has_jobs:
            gaps.append({"kind": "missing_artifact_identifiers", "person_id": identifier,
                         "next_action": "Keep this coverage unknown; use a cited existing identifier, never a name-only automatic link."})
    return {**baseline, "provider_plan": provider, "requested_sources": requested,
            "people_with_jobs": [identifier for identifier in baseline["selected_person_ids"] if identifier in has_jobs],
            "gaps": gaps[:50], "gaps_truncated": len(gaps) > 50,
            "adapter_contract_version": provider["adapter_contract_version"],
            "persistence_status": "requires_v2_bridge",
            "note": "Opt-in compact provider plan only. Do not commit through the baseline database contract."}


def current_gap_updates(gaps):
    """The private store's structured, stable-key current-gap contract."""
    updates = []
    for gap in gaps[:20]:
        scope = ("person:" + gap["person_id"] if gap.get("person_id") else
                 gap.get("entity_type", "source") + ":" + gap["entity_id"] if gap.get("entity_id") else
                 "source:" + gap["source"] if gap.get("source") else "maintenance")
        updates.append({
            "scope": scope, "code": gap["kind"], "status": "open",
            "evidence": gap.get("evidence") or {key: value for key, value in gap.items()
                                                if key not in {"next_action", "kind"}},
            "recommendation": gap["next_action"],
            "approval_required": bool(gap.get("approval_required")) or gap["kind"] in {
                "source_blocked", "resource_discovery_not_configured", "weekly_capacity_limit"},
        })
    return updates


def execute_maintenance(plan, *, allow_network=False, runner=None, deadline_at=None):
    """One shared provider budget, including failed calls, for the whole run."""
    if not allow_network:
        return plan
    provider = plan.get("provider_plan") or {}
    _bounded(provider.get("max_requests"), 20, minimum=0)
    _bounded(provider.get("max_items"), 50)
    selected = plan.get("selected_person_ids", [])
    jobs = provider.get("jobs", [])
    for job in jobs:
        if provider.get("adapter_contract_version"):
            entries = job["target"] if job.get("identifier_kind") == "github_batch" else [job]
            if not isinstance(entries, list) or not entries:
                raise ValueError("Invalid compact maintenance job.")
            for entry in entries:
                identifier = entry.get("person_id")
                kind = entry.get("kind", entry.get("identifier_kind"))
                if (identifier not in selected or
                        (kind == "github_username" and entry.get("target") !=
                         plan.get("known_github_identities", {}).get(identifier)) or
                        kind in {"people_search", "name_institution", "affiliation_string"}):
                    raise ValueError("Automatic maintenance requires selected, stored identifiers.")
            continue
        target = str(job.get("target", ""))
        if (job.get("person_id") not in selected or target.startswith("org:") or
                (target.startswith("user:") and target !=
                 "user:" + plan.get("known_github_identities", {}).get(job.get("person_id"), ""))):
            raise ValueError("Maintenance may only enrich selected artifacts and stored GitHub identities.")
    if not jobs:
        # A held/identifier-less cohort still needs an atomic metadata commit
        # to advance its considered prefix. Never call any provider for it.
        raw = {"status": "no_op", "observations": [], "requests_used": 0, "items_used": 0,
               "cursor": {}, "errors": [], "source_runs": [], "complete": False}
    else:
        options = {"allow_network": True}
        if deadline_at is not None:
            options["deadline_at"] = deadline_at
        raw = (runner or execute_refresh)(provider, **options)
    result = {**raw}
    provider_status = raw.get("status")
    if provider_status == "observed":
        result.update(provider_status=provider_status, status="success")
    elif provider_status == "bounded":
        result.update(provider_status=provider_status, status="partial")
    elif provider_status == "empty" and raw.get("requests_used", 0) and not raw.get("errors"):
        result.update(provider_status=provider_status, status="success", outcome="success_empty")
    attempted_count = len(raw.get("source_runs", []))
    if provider.get("adapter_contract_version"):
        attempted = set()
        for job, source_run in zip(jobs, raw.get("source_runs", [])):
            if "person_ids" in source_run:
                attempted.update(source_run["person_ids"])
            elif job.get("person_id"):
                attempted.add(job["person_id"])
    else:
        attempted = {job["person_id"] for job in jobs[:attempted_count]}
    has_jobs = set(plan.get("people_with_jobs", []))
    visited = []
    for identifier in selected:
        if identifier in has_jobs and identifier not in attempted:
            break
        visited.append(identifier)
    cursor = {**plan.get("previous_cursor", {})}
    cursor["sequence"] = cursor.get("sequence", 0) + 1
    if visited:
        cursor["people_after"] = visited[-1]
    if plan.get("selected_lists"):
        cursor["lists_after"] = plan["selected_lists"][-1]
    if plan.get("selected_maps"):
        cursor["maps_after"] = plan["selected_maps"][-1]
    cursor["last_attempted_at"] = datetime.now(timezone.utc).isoformat()
    backoff = {source: value for source, value in (cursor.get("source_backoff") or {}).items()
               if isinstance(value, dict) and _held(value)}
    for error in raw.get("errors", []):
        code = error.get("http_status")
        if code in {401, 403, 429}:
            now = datetime.now(timezone.utc)
            deadlines = [now + timedelta(seconds=60)]
            valid_timing = False
            invalid_timing = error.get("backoff_requires_review") is True
            delay = error.get("retry_after_seconds")
            if delay is not None:
                if isinstance(delay, int) and not isinstance(delay, bool) and 0 <= delay <= 604800:
                    deadlines.append(now + timedelta(seconds=delay))
                    valid_timing = True
                else:
                    invalid_timing = True
            reset = error.get("rate_limit_reset_at")
            if reset is not None:
                if (isinstance(reset, int) and not isinstance(reset, bool) and
                        0 <= reset <= min(4102444800, int(now.timestamp()) + 604800)):
                    deadlines.append(datetime.fromtimestamp(reset, timezone.utc))
                    valid_timing = True
                else:
                    invalid_timing = True
            backoff[error["source"]] = {
                "until": max(deadlines).isoformat(),
                "http_status": code, "reason": "access_review" if code in {401, 403} else "rate_limited",
                "requires_review": invalid_timing or not valid_timing or code == 401,
            }
    cursor["source_backoff"] = backoff
    runtime_gaps = []
    for error in raw.get("errors", []):
        evidence = {key: error[key] for key in ("http_status", "retry_after_seconds",
                    "rate_limit_reset_at", "rate_limit_remaining", "backoff_requires_review", "type")
                    if key in error}
        hold = backoff.get(error.get("source"), {})
        runtime_gaps.append({
            "kind": "provider_request_failed", "source": error.get("source", "unknown"),
            "evidence": evidence, "approval_required": hold.get("requires_review") is True,
            "next_action": "Retain valid partial facts and honor source health/backoff; review unknown deadlines or access before retrying.",
        })
    gaps = runtime_gaps + plan.get("gaps", [])
    return {**plan, "status": result.get("outcome", result.get("status")), "dry_run": False,
            "refresh": result, "next_scheduler_cursor": cursor,
            "visited_person_ids": visited, "provider_requests": raw.get("requests_used", 0),
            "gaps": gaps[:50], "gaps_truncated": len(gaps) > 50 or plan.get("gaps_truncated", False),
            "persistence_status": "not_executed", "writes": 0}


_V2_ROUTES = {
    "github": "github_graphql", "crossref": "doi", "europe_pmc": "doi",
    "hn": "known_item", "pypi": "known_package", "openalex": "openalex",
    # Independent competition sources need distinct route kinds: the slot
    # reservation key is (slot, lane, route, target), so a shared kind lets
    # the first committed source starve the others for the same person.
    "ror": "ror", "huggingface": "hf", "ioi_stats": "ioi_official_result",
    "imo_official": "imo_official_result", "icpc_world_finals": "official_result",
    "program_cohorts": "official_page",
}
# Only existing linked grant identifiers are automatic people routes. These
# exact reviewed SQL kinds must also be declared by the actual adapter SPEC.
_PEOPLE_GRANT_SQL_ROUTES = {
    "nih_reporter": {"nih_profile_id", "project_num"},
    "nsf_awards": {"nsf_award_id"},
}
_V2_DIMS = ("requests", "items", "bytes", "github_points",
            "openalex_microdollars", "ror_requests")


def _github_query_point_bound(entries):
    """Reserve against the same normalized query builder collect executes."""
    from scrapers.sources.github_graphql import build_query
    from scrapers.sources.registry import SourceError
    normalized = [{"person_id": entry.get("person_id"),
                   "kind": entry.get("kind", entry.get("identifier_kind")),
                   "target": entry.get("target")} for entry in entries]
    try:
        return build_query(normalized)["point_upper_bound"]
    except SourceError as error:
        raise ValueError("The GitHub query has no reviewed cost bound.") from error


_RESOURCE_GROUP_CAPS = {"program_cohorts": 6, "ror": 1, "nih_reporter": 3,
                        "nsf_awards": 3, "huggingface": 3}
_RESOURCE_REQUEST_CAPS = {"program_cohorts": 2, "ror": 1, "nih_reporter": 3,
                          "nsf_awards": 3, "huggingface": 3}
# Exact reviewed SQL registry routes, not the legacy people aliases above.
# A route must also be declared by its real adapter SPEC. Name-search routes
# are not permission to expand an automatic resource job.
_RESOURCE_SQL_ROUTES = {
    "program_cohorts": {"official_page"},
    "ror": {"ror", "ror_id", "affiliation_string"},
    "huggingface": {"hf", "hf_author", "hf_repo", "arxiv_id"},
    "nih_reporter": {"org_recent_awards", "project_num"},
    "nsf_awards": {"nsf_award_id"},
}
_RESOURCE_FIELDS = (
    "official_pages", "match_terms", "page_state", "ror_id", "institution_ror_id",
    "nih_profile_ids", "nih_project_nums", "nih_org_exact", "since_date", "last_checked",
    "nsf_award_ids", "huggingface_org", "huggingface_repos",
)


def _resource_entity(value):
    if (not isinstance(value, dict) or set(value) != {"kind", "id"}
            or value.get("kind") not in {"lab", "program", "company", "institution"}
            or not isinstance(value.get("id"), str) or not 1 <= len(value["id"]) <= 200
            or any(ord(char) < 32 for char in value["id"])):
        raise ValueError("Resource links require an explicit tracked catalog entity.")
    return copy.deepcopy(value)


def _resource_job_descriptor(job):
    """The exact public identifier-only claim descriptor, without private data."""
    return {"source": job["source"], "identifier_kind": job["identifier_kind"],
            "target": copy.deepcopy(job["target"]),
            "tracked_entity": _resource_entity(job["tracked_entity"])}


def _resource_target_id(job):
    """Mirror SQL canonical UTF-8 [source, identifier kind, target, entity]."""
    descriptor = _resource_job_descriptor(job)
    preimage = json.dumps([
        descriptor["source"], descriptor["identifier_kind"],
        descriptor["target"], descriptor["tracked_entity"]],
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return descriptor["source"] + ":" + hashlib.sha256(preimage).hexdigest()


def plan_resource_maintenance(context, *, max_requests=10, max_items=20,
                              max_bytes_per_run=20000):
    """Pure opt-in plan from explicit private catalog/entity context.

    The caller supplies bounded ``resources`` rows with ``tracked_entity`` and
    identifier fields. A definition, title or domain never establishes a link;
    the database revalidates the entity at commit. No person ID is fabricated.
    """
    _bounded(max_requests, 10, minimum=0)
    _bounded(max_items, 20)
    _bounded(max_bytes_per_run, 20000)
    if not isinstance(context, dict):
        raise ValueError("Resource maintenance requires a private context object.")
    records, sources = context.get("resources", []), context.get("sources", [])
    if (not isinstance(records, list) or len(records) > 20
            or not isinstance(sources, list) or len(sources) > 5
            or any(source not in _RESOURCE_GROUP_CAPS for source in sources)):
        raise ValueError("Use bounded explicitly supported resource sources and entities.")
    jobs, entities, skipped = [], {}, []
    states = context.get("source_states") or {}
    for record in records:
        if not isinstance(record, dict) or record.get("person_id") or record.get("id"):
            raise ValueError("Resource records cannot carry a person identifier.")
        entity = _resource_entity(record.get("tracked_entity"))
        safe = {key: copy.deepcopy(record[key]) for key in _RESOURCE_FIELDS if key in record}
        safe["tracked_entity"] = entity
        for source in dict.fromkeys(sources):
            state = states.get(source) or {}
            if (state.get("permission_status", "allowed_metadata") != "allowed_metadata"
                    or state.get("cost_status") in {"paid", "unknown", "requires_review"}
                    or state.get("status") in {"permission_hold", "blocked", "review_required"}
                    or _held(state.get("backoff")) or state.get("backoff_requires_review") is True):
                skipped.append({"source": source, "status": "permission_hold"})
                continue
            planned = plan_refresh([safe], [source], adapter_mode=True,
                persistence_mode="automatic", max_requests=max_requests, max_items=max_items,
                max_bytes_per_run=max_bytes_per_run)
            skipped.extend(planned["skipped"])
            for job in planned["jobs"]:
                if job.get("person_id") or job.get("tracked_entity", entity) != entity:
                    raise ValueError("The resource planner must preserve explicit entity linkage.")
                job = {**job, "tracked_entity": entity}
                target = _resource_target_id(job)
                if target not in entities:
                    jobs.append({**job, "resource_target_id": target})
                    entities[target] = entity
    provider = {
        "schema_version": 2, "adapter_contract_version": 3, "status": "planned",
        "sources": list(dict.fromkeys(sources)), "jobs": jobs, "jobs_total": len(jobs),
        "jobs_truncated": False, "skipped": skipped, "cursor": {"next_job": 0},
        "persistence_mode": "automatic", "max_requests": max_requests,
        "max_items": max_items, "max_bytes_per_run": max_bytes_per_run,
        "max_graphql_points": 0, "max_cost_usd": 0.0,
    }
    return {
        "status": "planned", "dry_run": True, "lane": "resources",
        "provider_plan": provider, "resource_entities": entities,
        "selected_resource_ids": list(entities), "selected_person_ids": [],
        "scheduler_version": (context.get("scheduler") or {}).get("version", 0),
        "batch_sequence": context.get("batch_sequence", 0),
        "schedule": context.get("schedule") or weekly_status(),
        "v2_budget": {"requests": max_requests, "items": max_items,
            "bytes": max_bytes_per_run, "github_points": 0,
            "openalex_microdollars": 0, "ror_requests": max_requests if "ror" in sources else 0},
        "automatic_review": False, "membership_claim": "none",
        "provider_requests": 0, "database_requests": 0, "writes": 0,
    }


def materialize_resource_facts(result, *, source, tracked_entity, max_fact_bytes=2048):
    """Convert the entire linked group to strict resource_upsert grammar or fail."""
    from scrapers.expansion_planner import canonical_bytes
    entity = _resource_entity(tracked_entity)
    if (not isinstance(result, dict) or result.get("persistable") is not True
            or result.get("persistence_mode") != "automatic"
            or not isinstance(result.get("observations"), list) or result.get("candidates")):
        raise ValueError("Only complete automatic linked fact groups can become resources.")
    resources = []
    for fact in result["observations"]:
        if (not isinstance(fact, dict) or fact.get("person_id") is not None
                or fact.get("source") != source or fact.get("tracked_entity") != entity
                or fact.get("storage_class") != "linked"
                or not isinstance(fact.get("source_id"), str) or not fact["source_id"]
                or not isinstance(fact.get("kind"), str) or not 1 <= len(fact["kind"]) <= 100
                or not isinstance(fact.get("data"), dict)):
            raise ValueError("Every resource fact must retain the exact planned entity association.")
        identifier = source + ":" + fact["source_id"]
        if len(identifier) > 200:
            identifier = source + ":sha256:" + hashlib.sha256(fact["source_id"].encode()).hexdigest()
        resource = {
            "resource_id": identifier, "kind": fact["kind"], "source": source,
            "data": copy.deepcopy(fact["data"]), "source_url": fact["source_url"],
            "observed_at": fact["observed_at"],
            "links": [{"entity_type": entity["kind"], "entity_id": entity["id"]}],
        }
        if canonical_bytes(resource) > min(2048, max_fact_bytes):
            raise ValueError("The complete resource exceeds its reserved fact bound.")
        resources.append(resource)
    return resources


def _resource_fact_bound(spec, entity):
    """Exact canonical envelope delta, including namespaced ID and entity link.

    Data, kind, URL, timestamp and source-id escaping are identical on both
    sides and cancel. Hashing long IDs only shortens the converted envelope.
    Extra adapter fields, if any, can only increase the original fact size.
    """
    from scrapers.expansion_planner import canonical_bytes
    original = {
        "source": spec.name, "source_id": "", "source_url": "",
        "observed_at": "", "person_id": None, "kind": "", "data": {},
        "storage_class": "linked", "tracked_entity": entity,
    }
    converted = {
        "source": spec.name, "resource_id": spec.name + ":", "source_url": "",
        "observed_at": "", "kind": "", "data": {},
        "links": [{"entity_type": entity["kind"], "entity_id": entity["id"]}],
    }
    return min(2048, spec.max_fact_bytes + max(
        0, canonical_bytes(converted) - canonical_bytes(original)))


def _resource_budget_receipt(value):
    fields = {"ceiling_bytes", "used_bytes", "reserved_bytes", "remaining_bytes"}
    if (not isinstance(value, dict) or set(value) != fields
            or any(type(item) is not int or item < 0 for item in value.values())
            or value["ceiling_bytes"] != 20000
            or value["used_bytes"] + value["reserved_bytes"] > 20000
            or value["remaining_bytes"] !=
                20000 - value["used_bytes"] - value["reserved_bytes"]):
        raise ValueError("A consistent authoritative resource storage receipt is required.")
    return copy.deepcopy(value)


def _claim_byte_charge(claim, budget):
    storage = claim["bytes"]
    if not isinstance(storage, dict):
        raise ValueError("Claim storage must be structured.")
    fields = ("charged_growth_bytes", "reserved_bytes", "remaining_reserved_bytes")
    if (any(type(storage.get(key)) is not int or storage[key] < 0 for key in fields)
            or storage["reserved_bytes"] != budget["bytes"]
            or storage["remaining_reserved_bytes"] != budget["bytes"] - storage["charged_growth_bytes"]):
        raise ValueError("Claim storage components must cover the existing reservation.")
    return storage["charged_growth_bytes"]


def _closing_limits_receipt(claim, arguments):
    limits = claim["closing_limits"]
    resource = arguments["lane"] == "resources"
    scan = arguments.get("scan_only") is True
    items = arguments["budget"]["items"]
    ror = resource and arguments["resource_job"]["source"] == "ror"
    expected = {
        "max_resources": min(1, items) if ror else items if resource else 0,
        "max_routes": 0 if resource else len(arguments["targets"]) * len(arguments["route_kinds"]),
        "max_proposals": 0 if resource else items,
        "max_gap_updates": 0 if scan else 1 if resource else 20,
        "max_gap_payload_bytes": 0 if scan else 1024 if resource else 10240,
        "max_status_payload_bytes": 64, "max_route_payload_bytes": 8192,
    }
    if (not isinstance(limits, dict)
            or any(type(limits.get(key)) is not int or limits[key] != value
                   for key, value in expected.items())
            or limits.get("resource_gap_requires_empty_resources") is not ror
            or type(limits.get("commit_bound_bytes")) is not int
            or not 0 < limits["commit_bound_bytes"] <= claim["bytes"]["remaining_reserved_bytes"]):
        raise ValueError("The claim must publish its full approved closing limits.")
    return copy.deepcopy(limits)


def _check_closing_output(arguments, limits):
    from scrapers.expansion_planner import canonical_bytes
    result, gaps = arguments["result"], arguments["gap_updates"]
    if (len(result["resources"]) > limits["max_resources"]
            or len(result["routes"]) > limits["max_routes"]
            or len(result["proposals"]) > limits["max_proposals"]
            or len(gaps) > limits["max_gap_updates"]
            or sum(canonical_bytes(gap) for gap in gaps) > limits["max_gap_payload_bytes"]
            or canonical_bytes(result["status"]) > limits["max_status_payload_bytes"]
            or any(canonical_bytes(route) > limits["max_route_payload_bytes"] for route in result["routes"])
            or (limits["resource_gap_requires_empty_resources"] and result["resources"] and gaps)):
        raise ValueError("The complete result exceeds its original closing contract.")


def run_maintenance_v2(plan, *, operation=None, automation_status=None,
                       allow_network=False, runner=None, now=None, run_id_factory=uuid4):
    """Claim -> one atomic provider group -> strict commit, with injected bridge.

    Offline by default. No connector or credentials are discovered here.
    ``automation_status`` is a callable doing the actual Factory status read,
    not the database's cached automation field. The caller must supply explicit
    slot budgets in plan.v2_budget from the approved live policy. Unexpected
    transport/settlement failures retain the original group, never reread HTTP
    or invent a zero-HTTP cross-claim settlement.
    """
    from scrapers.expansion_planner import preflight_v2_claim, pack_v2_commit, canonical_bytes
    from scrapers.scouting_service import factory_sql_plan
    if not isinstance(plan, dict):
        raise ValueError("A v2 maintenance plan is required.")
    provider = plan.get("provider_plan") or {}
    if provider.get("adapter_contract_version") != 3:
        raise ValueError("V2 maintenance requires an explicit contract-v3 provider plan.")
    if not allow_network:
        return {"status": "planned", "plan": copy.deepcopy(plan), "provider_requests": 0,
                "database_requests": 0, "writes": 0, "batches": []}
    if not callable(operation) or not callable(automation_status):
        raise ValueError("Explicit administrative bridge and actual automation reader are required.")
    limits = plan.get("v2_budget")
    if (not isinstance(limits, dict) or set(limits) != set(_V2_DIMS)
            or any(type(value) is not int or value < 0 for value in limits.values())):
        raise ValueError("Supply the six explicit approved slot budget dimensions.")
    clock = now or (lambda: datetime.now(timezone.utc))
    jobs = copy.deepcopy(provider.get("jobs", []))
    if not isinstance(jobs, list) or len(jobs) > 1000:
        raise ValueError("Invalid v2 provider jobs.")
    version = plan.get("scheduler_version", 0)
    sequence = plan.get("batch_sequence", 0)
    if type(version) is not int or version < 0 or type(sequence) is not int or sequence < 0:
        raise ValueError("Invalid scheduler version or batch sequence.")
    selected = plan.get("selected_person_ids", [])
    lane = plan.get("lane", "people")
    if lane not in {"people", "resources"}:
        raise ValueError("Unknown maintenance lane.")
    if lane == "resources":
        if (limits["requests"] > 10 or limits["items"] > 20 or limits["bytes"] > 20000
                or limits["github_points"] or limits["openalex_microdollars"]):
            raise ValueError("Resource maintenance cannot exceed its separate slot ceilings.")
        selected = plan.get("selected_resource_ids", [])
    report = {"status": "partial", "batches": [], "provider_requests": 0,
              "database_requests": 0, "writes": 0, "deferred_jobs": [],
              "coverage_gaps": [],
              "unsettled": None, "next_scheduler_version": version,
              "next_batch_sequence": sequence}
    remaining = dict(limits)
    invocation_storage_used = 0
    reserved_targets = set()

    def consume_refusal_storage(receipt):
        nonlocal invocation_storage_used
        storage = receipt.get("bytes") if isinstance(receipt, dict) else None
        if not isinstance(storage, dict) or "control_charged_growth_bytes" not in storage:
            return True
        charge = storage["control_charged_growth_bytes"]
        if type(charge) is not int or not 0 <= charge <= 2048:
            return False
        budget_receipt = None
        if lane == "resources":
            try:
                budget_receipt = _resource_budget_receipt(receipt.get("resource_budget"))
                if budget_receipt["used_bytes"] < charge:
                    raise ValueError
            except (TypeError, ValueError):
                return False
        invocation_storage_used += charge
        remaining["bytes"] = max(0, limits["bytes"] - invocation_storage_used)
        if budget_receipt is not None:
            remaining["bytes"] = min(remaining["bytes"], budget_receipt["remaining_bytes"])
            report["resource_budget"] = budget_receipt
        report["control_charged_growth_bytes"] = report.get("control_charged_growth_bytes", 0) + charge
        report["remaining_budget"] = copy.deepcopy(remaining)
        return True
    scan_order = (plan.get("planning_inputs") or {}).get("original_ordered_ids")
    if scan_order is not None:
        if (lane != "people" or not isinstance(scan_order, list)
                or not 1 <= len(scan_order) <= 40
                or any(not isinstance(identifier, str) for identifier in scan_order)
                or len(set(scan_order)) != len(scan_order)):
            raise ValueError("A scan window must contain one to forty ordered original people.")
        try:
            if any(str(UUID(identifier)) != identifier for identifier in scan_order):
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise ValueError("Scan people must be canonical original UUIDs.") from None
        scan_order = list(scan_order)
    job_ids = list(range(len(jobs)))
    required_pairs, settled_pairs = set(), set()
    if scan_order is not None:
        for index, entry in enumerate(jobs):
            people = ([row.get("person_id") for row in entry.get("target", [])]
                      if entry.get("identifier_kind") == "github_batch" else [entry.get("person_id")])
            if any(person not in scan_order for person in people):
                raise ValueError("Every required provider job must belong to the original scan window.")
            required_pairs.update((index, person) for person in people)
    scan_attempted = False

    def pause(reason, *, unsettled=None, scan=True):
        report.update(status=reason, deferred_jobs=copy.deepcopy(jobs),
                      unsettled=copy.deepcopy(unsettled),
                      remaining_budget=copy.deepcopy(remaining))
        if (scan and scan_order is not None and not scan_attempted and unsettled is None
                and reason in {"partial", "completed", "bounded", "provider_group_incomplete",
                               "slot_budget_exhausted", "storage_reservation_shortfall"}):
            return settle_scan(reason)
        return report

    def settle_scan(reason):
        nonlocal scan_attempted, version, sequence, invocation_storage_used
        # Original order, not job/source execution order, defines the frontier.
        pending = {person for index, person in required_pairs - settled_pairs}
        prefix = []
        if not provider.get("jobs_truncated"):
            for person in scan_order:
                if person in pending:
                    break
                prefix.append(person)
        if not prefix:
            return report
        scan_attempted = True  # At most one metadata scan claim per invocation.
        if not remaining["bytes"]:
            return report
        identifier = str(run_id_factory())
        stamp, active = clock(), automation_status()
        if not isinstance(stamp, datetime) or stamp.utcoffset() != timezone.utc.utcoffset(stamp):
            raise ValueError("The maintenance clock must be aware UTC.")
        if not isinstance(active, dict) or active.get("status") != "active":
            return pause("automation_not_active", scan=False)
        budget = {key: 0 for key in _V2_DIMS}
        budget["bytes"] = min(64000, remaining["bytes"])
        claim_args = {"run_id": identifier, "batch_sequence": sequence,
            "expected_scheduler_version": version, "lane": "people", "scan_only": True,
            "targets": prefix, "route_kinds": [], "scope": "bounded-v2-maintenance",
            "budget": budget}
        slot = (plan.get("schedule") or {}).get("slot_id")
        if slot:
            claim_args["slot_id"] = slot
        typed = factory_sql_plan("maintenance_claim_v2", claim_args)
        if len(typed["sql"].encode()) > 48000:
            return pause("scan_exceeds_transport", scan=False)
        try:
            claim = operation("maintenance_claim_v2", copy.deepcopy(claim_args))
        except Exception:
            return pause("claim_outcome_unknown", unsettled={"claim_arguments": claim_args}, scan=False)
        report["database_requests"] += 1
        if not isinstance(claim, dict) or claim.get("status") != "claimed":
            report["last_claim_receipt"] = copy.deepcopy(claim)
            if not consume_refusal_storage(claim):
                return pause("storage_receipt_required", unsettled={"receipt": claim}, scan=False)
            return pause("claim_replay_requires_settlement" if isinstance(claim, dict)
                         and claim.get("status") == "already_claimed" else
                         claim.get("status", "invalid_claim_receipt") if isinstance(claim, dict)
                         else "invalid_claim_receipt", scan=False)
        recovery = {"claim": claim, "claim_arguments": claim_args}
        if (claim.get("run_id") != identifier or claim.get("targets") != prefix
                or claim.get("scan_only") is not True
                or claim.get("execute_provider_reads") is not False
                or claim.get("budget") != budget
                or type(claim.get("claim_version")) is not int or claim["claim_version"] < 1):
            return pause("invalid_scan_claim_receipt", unsettled=recovery, scan=False)
        try:
            claim_charge = _claim_byte_charge(claim, budget)
        except (KeyError, TypeError, ValueError):
            return pause("storage_receipt_required", unsettled=recovery, scan=False)
        try:
            closing_limits = _closing_limits_receipt(claim, claim_args)
        except (KeyError, TypeError, ValueError):
            return pause("closing_limits_required", unsettled=recovery, scan=False)
        report["writes"] += 1
        try:
            expires = datetime.fromisoformat(claim["lease_expires_at"].replace("Z", "+00:00"))
            if expires.utcoffset() != timezone.utc.utcoffset(expires) or expires <= stamp:
                raise ValueError
        except (KeyError, AttributeError, ValueError, TypeError):
            return pause("invalid_claim_lease", unsettled=recovery, scan=False)
        active = automation_status()
        scanned = isinstance(active, dict) and active.get("status") == "active"
        args = {"run_id": identifier, "claim_version": claim["claim_version"],
            "visited_target_ids": [], "gap_updates": [], "slot_final": False,
            "result": {"status": "scanned" if scanned else "no_op", "complete": False,
                "requests_used": 0, "items_used": 0, "observations": [], "resources": [],
                "routes": [], "proposals": [], "source_runs": [], "errors": [], "cursor": {},
                "usage": {"github_points": 0, "openalex_microdollars": 0, "ror_requests": 0}}}
        recovery["commit_arguments"] = args
        try:
            _check_closing_output(args, closing_limits)
        except ValueError:
            return pause("closing_limits_exceeded", unsettled=recovery, scan=False)
        packed = pack_v2_commit(args, execution_groups=[], lane="people")
        if not packed.get("commit_plan") or packed.get("deferred"):
            return pause("scan_exceeds_transport", unsettled=recovery, scan=False)
        commit_plan = packed["commit_plan"]
        try:
            receipt = operation("maintenance_commit_v2", copy.deepcopy(commit_plan["arguments"]))
        except Exception:
            return pause("commit_outcome_unknown", unsettled=recovery, scan=False)
        report["database_requests"] += 1
        if (not isinstance(receipt, dict) or receipt.get("scan_only") is not True
                or receipt.get("status") != args["result"]["status"]
                or receipt.get("run_id") != identifier or receipt.get("batch_sequence") != sequence):
            return pause("invalid_commit_receipt", unsettled={**recovery, "receipt": receipt}, scan=False)
        next_version = (receipt.get("scheduler") or {}).get("version")
        next_sequence = receipt.get("next_batch_sequence")
        if (type(next_version) is not int or next_version <= version
                or type(next_sequence) is not int or next_sequence != sequence + 1):
            return pause("scheduler_read_required", unsettled={"receipt": receipt}, scan=False)
        returned_cursor = (receipt.get("scheduler") or {}).get("cursor")
        if scanned and isinstance(returned_cursor, dict) and returned_cursor.get("after_person_id") != prefix[-1]:
            return pause("invalid_scan_commit_receipt", unsettled={"receipt": receipt}, scan=False)
        try:
            storage = receipt["bytes"]
            charged = storage.get("total_charged_growth_bytes")
            commit_charge = storage.get("charged_growth_bytes")
            control_charge = storage.get("control_charged_growth_bytes", 0)
            if (any(type(value) is not int or value < 0 for value in (
                    charged, claim_charge, commit_charge, control_charge))
                    or charged != claim_charge + commit_charge + control_charge
                    or charged > budget["bytes"]
                    or storage.get("claim_charged_growth_bytes") != claim_charge
                    or storage.get("reserved_bytes") != budget["bytes"]
                    or storage.get("fact_payload_bytes") != 0
                    or storage.get("resource_payload_bytes") != 0):
                raise ValueError
        except (KeyError, AttributeError, TypeError, ValueError):
            return pause("storage_receipt_required", unsettled={"receipt": receipt}, scan=False)
        remaining["bytes"] -= charged
        invocation_storage_used += charged
        version, sequence = next_version, next_sequence
        report["writes"] += 1
        report["batches"].append({"claim": claim, "receipt": receipt, "scan_only": True,
            "scan_target_ids": list(prefix), "target_ids": [], "claimed_target_ids": list(prefix),
            "requests_used": 0, "items_used": 0, "fact_payload_bytes": 0,
            "resource_payload_bytes": 0, "total_charged_growth_bytes": charged,
            "sql_bytes": len(commit_plan["sql"].encode()), "wire_upper_bound": 48000})
        report.update(next_scheduler_version=version, next_batch_sequence=sequence,
            remaining_budget=copy.deepcopy(remaining), scan_target_ids=list(prefix),
            scan_cursor_advanced=scanned, complete=False)
        return pause("scanned" if scanned and reason in {"partial", "completed"} else
                     reason if scanned else "automation_not_active", scan=False)

    while jobs:
        job = copy.deepcopy(jobs[0])
        source = job.get("source")
        if ("entry_offset" in job and
                (type(job["entry_offset"]) is not int or job["entry_offset"] < 0)):
            return pause("invalid_group_cursor")
        route = (job.get("identifier_kind") if source in _PEOPLE_GRANT_SQL_ROUTES
                 else _V2_ROUTES.get(source))
        if not route or source == "sbir_sttr":
            return pause("unsupported_or_held_group")
        if job.get("identifier_kind") in {"people_search", "name_institution", "affiliation_string"}:
            return pause("search_not_automatic")
        resource = lane == "resources"
        fact_bound = 2048
        if resource:
            entity = (plan.get("resource_entities") or {}).get(job.get("resource_target_id"))
            if (source not in _RESOURCE_GROUP_CAPS or not entity
                    or job.get("tracked_entity") != entity or job.get("person_id")):
                return pause("invalid_resource_group")
            try:
                _resource_entity(entity)
                if _resource_target_id(job) != job["resource_target_id"]:
                    raise ValueError("The resource job descriptor changed after selection.")
            except (KeyError, TypeError, ValueError):
                return pause("invalid_resource_group")
            from scrapers.sources import get_adapter, register_builtin_adapters
            register_builtin_adapters()
            spec, _, _ = get_adapter(source)
            route = job.get("identifier_kind")
            if (spec.access != "allowed_metadata" or route not in spec.identifier_kinds
                    or route not in _RESOURCE_SQL_ROUTES.get(source, set())):
                return pause("unsupported_resource_route")
            # Converting provenance/linkage is bounded separately from the
            # adapter's complete fact. Every converted resource rechecks this.
            fact_bound = _resource_fact_bound(spec, entity)
            entries = [job]
            targets = [job["resource_target_id"]]
        elif job.get("tracked_entity") or not (job.get("person_id") or
                                               job.get("identifier_kind") == "github_batch"):
            # Resource target association needs its own approved planner; never
            # silently drop the job or pretend it belongs to a person.
            return pause("resource_lane_requires_explicit_planner")
        else:
            entries = job["target"] if job.get("identifier_kind") == "github_batch" else [job]
            targets = [entry.get("person_id") for entry in entries]
            from scrapers.sources import get_adapter, register_builtin_adapters
            register_builtin_adapters()
            spec, _, _ = get_adapter(source)
            if source in _PEOPLE_GRANT_SQL_ROUTES and (
                    spec.access != "allowed_metadata" or route not in spec.identifier_kinds
                    or route not in _PEOPLE_GRANT_SQL_ROUTES[source]):
                return pause("unsupported_people_route")
            fact_bound = spec.max_fact_bytes
        if (not targets or any(target not in selected for target in targets)
                or len(set(targets)) != len(targets)):
            return pause("invalid_group_targets")
        if any((target, route) in reserved_targets for target in targets):
            return pause("target_route_already_considered")
        if not remaining["items"] or not remaining["requests"]:
            return pause("slot_budget_exhausted")
        group_items = (_RESOURCE_GROUP_CAPS[source] if resource else
                       min(3, remaining["items"]) if source == "github" else
                       min(50, remaining["items"], remaining["bytes"] // fact_bound))
        if not group_items:
            return pause("storage_reservation_shortfall")
        if group_items > remaining["items"]:
            return pause("resource_group_reservation_shortfall")
        if resource and remaining["bytes"] < group_items * fact_bound:
            return pause("storage_reservation_shortfall")
        request_cap = min(_RESOURCE_REQUEST_CAPS[source] if resource else 3,
                          remaining["requests"])
        if resource and request_cap < _RESOURCE_REQUEST_CAPS[source]:
            return pause("slot_budget_exhausted")
        if source == "github":
            request_cap = 1
            try:
                github_point_bound = _github_query_point_bound(entries[:group_items])
            except (TypeError, ValueError):
                return pause("unsupported_github_cost_model")
            if remaining["github_points"] < github_point_bound:
                return pause("github_point_reservation_shortfall")
        dimensions = {
            "requests": request_cap, "items": group_items,
            # Reserve the existing byte envelope, not a cheap control guess.
            # Actual receipts release unused bytes; provider units do not refund.
            "bytes": remaining["bytes"] if resource else min(
                64000, remaining["bytes"]),
            "github_points": github_point_bound if source == "github" else 0,
            "openalex_microdollars": min(remaining["openalex_microdollars"], 2000) if source == "openalex" else 0,
            "ror_requests": min(remaining["ror_requests"], request_cap) if source == "ror" else 0,
        }
        if not dimensions["bytes"]:
            return pause("storage_reservation_shortfall")
        run_id = str(run_id_factory())
        claim_args = {
            "run_id": run_id, "batch_sequence": sequence,
            "expected_scheduler_version": version, "lane": lane,
            "targets": targets, "route_kinds": [route], "scope": "bounded-v2-maintenance",
            "budget": dimensions,
        }
        slot = (plan.get("schedule") or {}).get("slot_id")
        if slot:
            claim_args["slot_id"] = slot
        if resource:
            claim_args["max_resource_payload_bytes"] = group_items * fact_bound
            claim_args["resource_job"] = _resource_job_descriptor(job)
        if not resource and source != "github":
            # Bound the actual adapter's complete emitted facts, not a
            # universal 2048-byte/three-item assumption. Reduce only BEFORE
            # claim/HTTP until the full capped group fits the real serializer.
            for capacity in range(group_items, 0, -1):
                dimensions["items"] = capacity
                dimensions["bytes"] = min(64000, remaining["bytes"])
                preflight = preflight_v2_claim(claim_args,
                    facts_per_target=capacity, fact_bytes=fact_bound)
                if preflight.get("claim_plan") is not None:
                    group_items = capacity
                    break
        else:
            preflight = preflight_v2_claim(claim_args,
                facts_per_target=1 if source == "github" else group_items, fact_bytes=fact_bound)
        if preflight.get("claim_plan") is None:
            return pause("group_exceeds_transport")
        chosen = preflight["selected_target_ids"]
        if source == "github":
            job["target"] = entries[:len(chosen)]
            dimensions["items"] = len(chosen)
            dimensions["github_points"] = _github_query_point_bound(entries[:len(chosen)])
            preflight["claim_plan"]["arguments"]["budget"].update(
                items=len(chosen), github_points=dimensions["github_points"])
            claim_args = preflight["claim_plan"]["arguments"]
        elif chosen != targets:
            return pause("atomic_group_exceeds_transport")
        else:
            claim_args = preflight["claim_plan"]["arguments"]
        stamp = clock()
        active = automation_status()
        if not isinstance(stamp, datetime) or stamp.utcoffset() != timezone.utc.utcoffset(stamp):
            raise ValueError("The maintenance clock must be aware UTC.")
        if not isinstance(active, dict) or active.get("status") != "active":
            return pause("automation_not_active")
        # The read happens now, not from a cached database status. A caller may
        # include checked_at for audit; status unknown/paused always stops.
        while True:
            factory_sql_plan("maintenance_claim_v2", claim_args)
            try:
                claim = operation("maintenance_claim_v2", copy.deepcopy(claim_args))
            except Exception:
                return pause("claim_outcome_unknown", unsettled={"claim_arguments": claim_args})
            report["database_requests"] += 1
            if (not resource and source == "github" and len(chosen) > 1
                    and isinstance(claim, dict)
                    and claim.get("status") == "storage_budget_insufficient"
                    and claim.get("execute_provider_reads") is False
                    and not any(key in claim for key in ("run_id", "claim_version", "lease_expires_at"))
                    and isinstance(claim.get("bytes"), dict)
                    and type(claim["bytes"].get("required_bytes")) is int
                    and claim["bytes"]["required_bytes"] > dimensions["bytes"]
                    and claim["bytes"].get("reserved_bytes") == dimensions["bytes"]):
                # This specific authority-free refusal wrote/reserved nothing.
                # Shrink the selected people BEFORE any shared HTTP execution.
                report.setdefault("claim_refusals", []).append(copy.deepcopy(claim))
                chosen = chosen[:-1]
                job["target"] = entries[:len(chosen)]
                dimensions["items"] = len(chosen)
                dimensions["github_points"] = _github_query_point_bound(entries[:len(chosen)])
                run_id = str(run_id_factory())
                claim_args = {**claim_args, "run_id": run_id,
                              "targets": list(chosen), "budget": copy.deepcopy(dimensions)}
                preflight = preflight_v2_claim(claim_args, facts_per_target=1,
                                               fact_bytes=fact_bound)
                if preflight.get("claim_plan") is None:
                    return pause("group_exceeds_transport")
                claim_args = preflight["claim_plan"]["arguments"]
                stamp, active = clock(), automation_status()
                if not isinstance(stamp, datetime) or stamp.utcoffset() != timezone.utc.utcoffset(stamp):
                    raise ValueError("The maintenance clock must be aware UTC.")
                if not isinstance(active, dict) or active.get("status") != "active":
                    return pause("automation_not_active")
                continue
            break
        if not isinstance(claim, dict) or claim.get("status") not in {"claimed", "already_claimed"}:
            report["last_claim_receipt"] = copy.deepcopy(claim)
            if not consume_refusal_storage(claim):
                return pause("storage_receipt_required", unsettled={"receipt": claim})
            return pause((claim or {}).get("status", "claim_refused") if isinstance(claim, dict) else "invalid_claim_receipt")
        if claim.get("status") == "already_claimed":
            return pause("claim_replay_requires_settlement")
        report["writes"] += 1
        if (claim.get("run_id") != run_id or claim.get("targets") != chosen
                or type(claim.get("claim_version")) is not int
                or claim.get("claim_version") < 1):
            return pause("invalid_claim_receipt", unsettled={"claim": claim})
        claimed_budget = claim.get("budget")
        if (not isinstance(claimed_budget, dict) or set(claimed_budget) != set(_V2_DIMS)
                or any(type(value) is not int or value < 0 or value > dimensions[key]
                       for key, value in claimed_budget.items())
                or (source == "github"
                    and claimed_budget["github_points"] < dimensions["github_points"])):
            return pause("invalid_claim_budget", unsettled={"claim": claim})
        try:
            claim_charge = _claim_byte_charge(claim, claimed_budget)
        except (KeyError, TypeError, ValueError):
            return pause("storage_receipt_required", unsettled={"claim": claim, "provider_job": job})
        try:
            closing_limits = _closing_limits_receipt(claim, claim_args)
        except (KeyError, TypeError, ValueError):
            return pause("closing_limits_required", unsettled={"claim": claim, "provider_job": job})
        if resource:
            claim_bytes = claim.get("bytes") or {}
            try:
                resource_budget = _resource_budget_receipt(claim.get("resource_budget"))
                claim_charge = claim_bytes["charged_growth_bytes"]
                if (type(claim_charge) is not int or claim_charge < 0
                        or claim_bytes.get("reserved_bytes") != claimed_budget["bytes"]
                        or claim_bytes.get("remaining_reserved_bytes") != claimed_budget["bytes"] - claim_charge
                        or claim_bytes["remaining_reserved_bytes"] < claim_args["max_resource_payload_bytes"]
                        or resource_budget["used_bytes"] < claim_charge
                        or resource_budget["reserved_bytes"] < claim_bytes["remaining_reserved_bytes"]):
                    raise ValueError("The claim does not reserve its complete resource group.")
            except (KeyError, TypeError, ValueError):
                return pause("storage_receipt_required", unsettled={"claim": claim, "provider_job": job})
            report["resource_budget"] = resource_budget
        allowed = claim.get("allowed_sources", [])
        expires = claim.get("lease_expires_at")
        try:
            deadline = datetime.fromisoformat(expires.replace("Z", "+00:00")) - timedelta(seconds=60)
            if deadline.utcoffset() != timezone.utc.utcoffset(deadline) or deadline <= stamp:
                raise ValueError
        except (AttributeError, TypeError, ValueError):
            return pause("invalid_claim_lease", unsettled={"claim": claim})
        active_before_http = automation_status()
        paused = not isinstance(active_before_http, dict) or active_before_http.get("status") != "active"
        if paused or source not in allowed or claim.get("execute_provider_reads") is not True:
            raw = {"status": "no_op", "complete": False, "requests_used": 0, "items_used": 0,
                   "observations": [], "source_runs": [], "errors": [], "cursor": {},
                   "telemetry": {}}
        else:
            bounded_plan = {
                **provider, "jobs": [job], "cursor": {"next_job": 0}, "skipped": [],
                "jobs_truncated": False, "max_requests": claimed_budget["requests"],
                "max_items": claimed_budget["items"],
                "max_bytes_per_run": claimed_budget["items"] * spec.max_fact_bytes,
                "max_graphql_points": claimed_budget["github_points"],
                "max_cost_usd": claimed_budget["openalex_microdollars"] / 1_000_000,
                "persistence_mode": "automatic",
            }
            try:
                raw = (runner or execute_refresh)(bounded_plan, allow_network=True, deadline_at=deadline)
            except Exception:
                return pause("provider_outcome_unknown", unsettled={"claim": claim, "provider_job": job})
        recovery = {"claim": claim, "provider_result": raw, "provider_job": job}
        if (not isinstance(raw, dict)
                or any(type(raw.get(key)) is not int or raw[key] < 0
                       for key in ("requests_used", "items_used"))
                or any(not isinstance(raw.get(key, []), list) or
                       any(not isinstance(row, dict) for row in raw.get(key, []))
                       for key in ("observations", "source_runs", "errors"))
                or not isinstance(raw.get("telemetry", {}), dict)):
            return pause("invalid_provider_result", unsettled=recovery)
        if raw["requests_used"] == 0 and (raw["observations"] or raw["source_runs"]):
            # Locked zero-HTTP ruling: a quiet settlement carries no advancing
            # payload. Never let nonsense reach the atomic commit writer.
            return pause("invalid_provider_result", unsettled=recovery)
        if any(isinstance(error.get("source"), str) and error["source"] not in allowed
               for error in raw["errors"]):
            # The writer rejects forged per-source errors atomically; catch the
            # provider inconsistency before any settlement attempt. Source-less
            # global errors remain valid.
            return pause("invalid_provider_result", unsettled=recovery)
        report["provider_requests"] += raw["requests_used"]
        telemetry = raw.get("telemetry") or {}
        if (type(telemetry.get("graphql_cost", 0)) is not int
                or telemetry.get("graphql_cost", 0) < 0
                or type(telemetry.get("cost_usd", 0)) not in (int, float)
                or not isfinite(telemetry.get("cost_usd", 0))
                or telemetry.get("cost_usd", 0) < 0):
            return pause("provider_usage_unknown", unsettled=recovery)
        if telemetry.get("graphql_cost_unknown"):
            return pause("provider_usage_unknown", unsettled=recovery)
        observations, resources = [], []
        if resource and raw.get("observations"):
            try:
                resources = materialize_resource_facts(raw, source=source,
                    tracked_entity=entity, max_fact_bytes=fact_bound)
            except (ValueError, KeyError, TypeError):
                return pause("group_fact_association_failed", unsettled=recovery)
        elif not resource:
            for fact in raw.get("observations", []):
                if fact.get("person_id") not in chosen or fact.get("source") != source:
                    return pause("group_fact_association_failed", unsettled=recovery)
                observations.append({key: fact[key] for key in (
                    "person_id", "source", "kind", "source_id", "data", "source_url", "observed_at") if key in fact})
        if raw.get("items_used") != len(observations) + len(resources) or raw.get("candidates"):
            return pause("group_item_accounting_failed", unsettled=recovery)
        runs = raw.get("source_runs", []) if raw.get("requests_used", 0) else []
        visited = chosen if raw["requests_used"] else []
        # No source-health advance on a metadata-only/zero-HTTP settlement.
        runs = [row for row in runs if row.get("source") == source and row.get("requests_used", raw["requests_used"]) > 0]
        history_limited = bool(visited) and not raw.get("complete") and (
            raw.get("window_limited") is True or raw.get("bound_code") in {
                "item_budget_exhausted", "page_budget_exhausted", "byte_budget_exhausted"})
        history_gaps = current_gap_updates([{
            "kind": "history_window_limited", "source": source,
            **({"entity_type": entity["kind"], "entity_id": entity["id"]} if resource
               else {"person_id": chosen[0]}),
            "evidence": {"source": source, "items_emitted": raw["items_used"],
                         "automatic_item_cap": claimed_budget["items"], "complete": False},
            "next_action": ("Automatic coverage is a compact history window, not a full archive. "
                            "Use an explicit on-demand lookup with a larger bounded max_items "
                            "for older results; no automatic backfill is queued."),
        }]) if history_limited else []
        args = {
            "run_id": run_id, "claim_version": claim["claim_version"],
            "visited_target_ids": visited, "gap_updates": history_gaps,
            "slot_final": (scan_order is None and bool(visited) and len(jobs) == 1
                           and chosen == targets and raw.get("complete") is True),
            "result": {
                "status": raw.get("status", "failed"), "complete": bool(visited) and raw.get("complete") is True,
                "requests_used": raw.get("requests_used", 0), "items_used": raw.get("items_used", 0),
                "observations": observations, "resources": resources, "routes": [], "proposals": [],
                "source_runs": runs, "errors": raw.get("errors", []),
                "cursor": raw.get("cursor", {}) if visited else {},
                "usage": {"github_points": telemetry.get("graphql_cost", 0),
                          "openalex_microdollars": int(ceil(telemetry.get("cost_usd", 0) * 1_000_000 - 1e-9)),
                          "ror_requests": raw.get("requests_used", 0) if source == "ror" else 0},
            },
        }
        recovery["commit_arguments"] = args
        try:
            _check_closing_output(args, closing_limits)
        except ValueError:
            return pause("closing_limits_exceeded", unsettled=recovery)
        # All output and shared HTTP telemetry are indivisible. The defensive
        # packer may diagnose a prefix, but this runner never executes it.
        try:
            packed = pack_v2_commit(args,
                execution_groups=raw.get("execution_groups") if visited else [], lane=lane)
        except Exception:
            return pause("settlement_validation_failed", unsettled=recovery)
        commit_plan = packed.get("commit_plan")
        if (not commit_plan or packed.get("deferred")
                or commit_plan["arguments"]["visited_target_ids"] != visited
                or len(commit_plan["sql"].encode()) > 48000):
            recovery["packing"] = packed
            return pause("settlement_exceeds_transport", unsettled=recovery)
        actual = commit_plan["arguments"]["result"]
        resource_payload_bytes = sum(canonical_bytes(item) for item in resources)
        # The caller cannot know which submitted facts are semantically
        # unchanged in the database. This is only the complete submitted
        # input sum: the server's authoritative changed-fact bound.
        submitted_fact_payload_bytes = sum(canonical_bytes(fact) for fact in observations)
        if (actual["requests_used"] > claimed_budget["requests"]
                or actual["items_used"] > claimed_budget["items"]
                or any(actual["usage"][key] > claimed_budget[key] for key in actual["usage"])
                or (resource and resource_payload_bytes > claim_args["max_resource_payload_bytes"])):
            return pause("claim_budget_exceeded", unsettled=recovery)
        try:
            receipt = operation("maintenance_commit_v2", copy.deepcopy(commit_plan["arguments"]))
        except Exception:
            return pause("commit_outcome_unknown", unsettled=recovery)
        report["database_requests"] += 1
        expected_status = ("skipped" if actual["requests_used"] == 0
                           and not actual["observations"] and not actual["resources"]
                           else actual.get("status") or "observed")
        if (not isinstance(receipt, dict) or receipt.get("status") != expected_status
                or receipt.get("scan_only") is True or receipt.get("run_id") != run_id
                or receipt.get("batch_sequence") != sequence):
            return pause("invalid_commit_receipt", unsettled=recovery)
        report["writes"] += 1
        report["batches"].append({
            "claim": claim, "receipt": receipt, "target_ids": visited,
            "claimed_target_ids": chosen,
            "requests_used": raw.get("requests_used", 0), "items_used": len(observations) + len(resources),
            "sql_bytes": len(commit_plan["sql"].encode()),
            "submitted_fact_payload_bytes": submitted_fact_payload_bytes,
            "resource_payload_bytes": resource_payload_bytes,
            "wire_upper_bound": preflight["wire_upper_bound"],
        })
        if resource:
            try:
                storage = receipt["bytes"]
                charged = storage["total_charged_growth_bytes"]
                commit_charge = storage["charged_growth_bytes"]
                control_charge = storage.get("control_charged_growth_bytes", 0)
                resource_budget = _resource_budget_receipt(receipt.get("resource_budget"))
                if (type(charged) is not int or type(commit_charge) is not int
                        or type(control_charge) is not int or control_charge < 0
                        or commit_charge < 0 or charged != claim_charge + commit_charge + control_charge
                        or charged > claimed_budget["bytes"]
                        or storage.get("claim_charged_growth_bytes") != claim_charge
                        or storage.get("reserved_bytes") != claimed_budget["bytes"]
                        or storage.get("fact_payload_bytes") != 0
                        or storage.get("resource_payload_bytes") != resource_payload_bytes
                        or resource_budget["used_bytes"] < charged):
                    raise ValueError("The storage receipt components are inconsistent.")
            except (KeyError, TypeError, ValueError):
                return pause("storage_receipt_required", unsettled={"receipt": receipt})
            # Only unused byte reservations are released after settlement.
            # Other policy reservations do not acquire a local refund.
            spent = {**claimed_budget, "bytes": charged}
            invocation_storage_used += charged
            report["resource_budget"] = resource_budget
            report["batches"][-1].update(
                fact_payload_bytes=storage["fact_payload_bytes"],
                claim_charged_growth_bytes=claim_charge,
                commit_charged_growth_bytes=commit_charge,
                total_charged_growth_bytes=charged)
        elif claim.get("bytes") is not None:
            try:
                storage = receipt["bytes"]
                charged = storage["total_charged_growth_bytes"]
                commit_charge = storage["charged_growth_bytes"]
                control_charge = storage.get("control_charged_growth_bytes", 0)
                # Server-authoritative changed-fact metric: complete new or
                # changed facts only, so an all-unchanged weekly refresh
                # legitimately reports zero after real HTTP. The client only
                # bounds it by the complete submitted input sum and never
                # submits or demands its own whole-input measurement.
                receipt_fact_bytes = storage["fact_payload_bytes"]
                if (any(type(value) is not int or value < 0 for value in (
                        charged, commit_charge, control_charge))
                        or charged != claim_charge + commit_charge + control_charge
                        or charged > claimed_budget["bytes"]
                        or storage.get("claim_charged_growth_bytes") != claim_charge
                        or storage.get("reserved_bytes") != claimed_budget["bytes"]
                        or type(receipt_fact_bytes) is not int
                        or not 0 <= receipt_fact_bytes <= submitted_fact_payload_bytes
                        or storage.get("resource_payload_bytes") != 0):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                return pause("storage_receipt_required", unsettled={"receipt": receipt})
            spent = {**claimed_budget, "bytes": charged}
            invocation_storage_used += charged
            report["batches"][-1].update(fact_payload_bytes=receipt_fact_bytes,
                claim_charged_growth_bytes=claim_charge,
                commit_charged_growth_bytes=commit_charge, total_charged_growth_bytes=charged)
        else:
            spent = claimed_budget
        for key in _V2_DIMS:
            remaining[key] -= spent[key]
        if resource:
            # The server remainder already includes the claim and commit.
            # Retain any smaller explicit per-invocation caller ceiling too.
            remaining["bytes"] = min(limits["bytes"] - invocation_storage_used,
                                     resource_budget["remaining_bytes"])
        reserved_targets.update((target, route) for target in visited)
        next_version = (receipt.get("scheduler") or {}).get("version")
        next_sequence = receipt.get("next_batch_sequence")
        if (type(next_version) is not int or next_version <= version
                or type(next_sequence) is not int or next_sequence != sequence + 1):
            return pause("scheduler_read_required", unsettled={"receipt": receipt})
        version, sequence = next_version, next_sequence
        report.update(next_scheduler_version=version, next_batch_sequence=sequence)
        report["coverage_gaps"].extend(copy.deepcopy(history_gaps))
        if not visited:
            return pause("provider_group_incomplete", unsettled=None)
        if scan_order is not None:
            settled_pairs.update((job_ids[0], person) for person in visited)
        if raw.get("status") in {"failed", "partial", "bounded"} or not raw.get("complete"):
            if scan_order is not None:
                # G0 stores a compact automatic attempt, not an archive backfill.
                # HTTP + known commit of ALL emitted facts settles this attempt;
                # preserve partial evidence without calling the source fresh.
                report.setdefault("diagnostic_deferred", []).append({
                    "provider_job": copy.deepcopy(job), "provider_result": copy.deepcopy(raw)})
                report.update(complete=False, automatic_backfill_queued=False)
                if source == "github" and len(chosen) < len(targets):
                    jobs[0]["target"] = entries[len(chosen):]
                else:
                    jobs.pop(0)
                    job_ids.pop(0)
                continue
            # An unfinished job is not a completed queue entry. Carry only a
            # native adapter resume position, never infer one from fact counts.
            cursor = raw.get("cursor") or {}
            offset = cursor.get("entry_offset") if isinstance(cursor, dict) else None
            progress = (isinstance(cursor, dict) and cursor.get("next_job") == 0
                        and type(offset) is int
                        and offset > job.get("entry_offset", 0))
            if progress:
                jobs[0]["entry_offset"] = offset
            report.update(provider_cursor=copy.deepcopy(cursor), resume_supported=progress,
                          remaining_budget=copy.deepcopy(remaining))
            if history_limited:
                report.update(complete=False, automatic_backfill_queued=False)
                return pause("bounded", unsettled=None)
            return pause("provider_group_incomplete", unsettled=None)
        if source == "github" and len(chosen) < len(targets):
            jobs[0]["target"] = entries[len(chosen):]
        else:
            jobs.pop(0)
            job_ids.pop(0)
    report.update(status="completed" if report["batches"] and
                  report["batches"][-1]["receipt"].get("slot_final") is True else "partial",
                  remaining_budget=remaining)
    return pause(report["status"])

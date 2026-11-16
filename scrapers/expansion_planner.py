"""Pre-HTTP bounded v2 groups and indivisible executed-result SQL sizing.

Server charged storage growth is independent of the 48,000-byte wire bound.
Preflight may select a smaller target prefix before HTTP; after HTTP, emit
the complete executed group or retain it intact without an executable plan.
The legacy prefix measurement helper below is non-executable reference only.
"""
import copy
import hashlib
import json

from scrapers.scouting_service import ServiceError, factory_sql_plan
from scrapers.scouting_service import clean_output, person_id

SQL_CAP = 48_000
PAYLOAD_CAP = 64_000
V2_RESULT_FIELDS = frozenset({
    "status", "complete", "requests_used", "items_used", "observations", "resources",
    "routes", "proposals", "source_runs", "errors", "usage", "cursor",
})
V2_USAGE_FIELDS = frozenset({"github_points", "openalex_microdollars", "ror_requests"})
V2_GROUPS = ("observations", "routes", "proposals")


def _resource_target(value):
    return (isinstance(value, str) and 1 <= len(value) <= 200
            and not any(ord(char) < 32 for char in value) and clean_output(value) == value)


def _safe_resource(resource):
    from scrapers.scouting_service import public_url
    from scrapers.find_people import _safe_content, _time
    from scrapers.scouting_store import StoreError, _data
    if set(resource) - {"resource_id", "kind", "source", "data", "source_url", "observed_at",
                         "event_date", "links", "relevance_rule_id", "role_context", "funding_kind"}:
        raise ServiceError("invalid_input", "Use the locked resource_upsert fields.")
    if (not _resource_target(resource.get("resource_id"))
            or any(not isinstance(resource.get(key), str) or not 1 <= len(resource[key]) <= 100
                   for key in ("kind", "source"))
            or canonical_bytes(resource) > 2048):
        raise ServiceError("invalid_input", "Resources require bounded ids, source/kind and a complete 2048-byte object.")
    public_url(resource.get("source_url"))
    _time(resource.get("observed_at"))
    try:
        _data(resource.get("data"))
        _safe_content(resource)
    except StoreError:
        raise ServiceError("invalid_input", "Resources cannot carry contacts or raw payloads.") from None
    links = resource.get("links")
    if links is not None and (not isinstance(links, list) or any(not isinstance(link, dict) for link in links)):
        raise ServiceError("invalid_input", "Resource links must be explicit tracked-entity reference objects.")


def _v2_arguments(arguments, *, lane="people"):
    """Locked people/resources envelopes; preserve the complete executed group."""
    if lane not in {"people", "resources"}:
        raise ServiceError("invalid_input", "Use an explicit people or resources lane.")
    if (not isinstance(arguments, dict) or set(arguments) - {
            "run_id", "claim_version", "result", "visited_target_ids", "gap_updates",
            "slot_final", "fact_payload_bytes"}):
        raise ServiceError("invalid_input", "Use the locked maintenance_commit_v2 envelope.")
    args = copy.deepcopy(arguments)
    args["run_id"] = person_id(args.get("run_id"))
    version = args.get("claim_version")
    if type(version) is not int or version < 1:
        raise ServiceError("invalid_input", "A positive claim_version is required.")
    targets = args.get("visited_target_ids")
    if (not isinstance(targets, list) or len(targets) > (40 if lane == "people" else 20)
            or any(not isinstance(target, str) for target in targets)
            or len(set(targets)) != len(targets)):
        raise ServiceError("invalid_input", "Use a bounded ordered list of unique lane targets.")
    if lane == "people" and any(person_id(target) != target for target in targets):
        raise ServiceError("invalid_input", "People targets must use canonical UUIDs.")
    if lane == "resources" and any(not _resource_target(target) for target in targets):
        raise ServiceError("invalid_input", "Resource target ids must be safe strings of at most 200 characters.")
    result = args.get("result")
    if not isinstance(result, dict) or set(result) - V2_RESULT_FIELDS:
        raise ServiceError("invalid_input", "Use the locked v2 result fields.")
    for key in ("requests_used", "items_used"):
        if type(result.get(key)) is not int or result[key] < 0:
            raise ServiceError("invalid_input", "Provider counters must be nonnegative integers.")
    if result["items_used"] > 50 or not isinstance(result.get("complete"), bool):
        raise ServiceError("invalid_input", "The result must respect the fifty-item bound.")
    if lane == "resources" and (result["items_used"] > 20 or result["requests_used"] > 10):
        raise ServiceError("invalid_input", "Resource work must respect ten requests and twenty items per slot.")
    if not isinstance(result.get("status"), str) or not result["status"]:
        raise ServiceError("invalid_input", "The provider result needs its explicit status.")
    usage = result.get("usage") or {}
    if (not isinstance(usage, dict) or set(usage) - V2_USAGE_FIELDS
            or any(type(value) is not int or value < 0 for value in usage.values())):
        raise ServiceError("invalid_input", "Use the three locked v2 usage dimensions.")
    result["usage"] = {key: usage.get(key, 0) for key in sorted(V2_USAGE_FIELDS)}
    for key in (*V2_GROUPS, "resources", "source_runs", "errors"):
        rows = result.get(key)
        if rows is None:
            rows = []
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ServiceError("invalid_input", "V2 result arrays must contain structured records.")
        result[key] = rows
    if lane == "people" and result["resources"]:
        raise ServiceError("unsupported_lane", "Use the explicit resources lane for resource results.")
    if lane == "resources" and any(result[key] for key in V2_GROUPS):
        raise ServiceError("unsupported_lane", "Mixed person/resource writes need explicit target association.")
    if len(result["resources"]) > 20:
        raise ServiceError("invalid_input", "The resource group exceeds twenty compact resources.")
    for resource in result["resources"]:
        _safe_resource(resource)
    known = set(targets)
    for key in V2_GROUPS:
        if any(row.get("person_id") not in known for row in result[key]):
            raise ServiceError("invalid_input", "All grouped writes must belong to an ordered visited target.")
    from scrapers.find_people import _safe_fact
    for fact in result["observations"]:
        if set(fact) - {"person_id", "source", "kind", "source_id", "data", "source_url", "observed_at"}:
            raise ServiceError("invalid_input", "V2 observations must use the locked compact schema.")
        _safe_fact(fact)
    for proposal in result["proposals"]:
        if canonical_bytes(proposal.get("proposal")) > 1024:
            raise ServiceError("invalid_input", "A v2 identity proposal exceeds 1024 bytes.")
    gaps = args.get("gap_updates")
    args["gap_updates"] = gaps = [] if gaps is None else gaps
    if not isinstance(gaps, list) or len(gaps) > 20 or any(not isinstance(gap, dict) for gap in gaps):
        raise ServiceError("invalid_input", "Use at most twenty structured gap updates.")
    for gap in gaps:
        target = _gap_target(gap)
        if target is not None and target not in known:
            raise ServiceError("invalid_input", "A person gap is outside the claimed target order.")
    if "slot_final" in args and type(args["slot_final"]) is not bool:
        raise ServiceError("invalid_input", "slot_final must be boolean.")
    if clean_output(args) != args:
        raise ServiceError("invalid_input", "Compact v2 results cannot carry contacts or credentials.")
    # This optional metric covers server-normalized changed facts, not wire
    # bytes. Do not carry a stale whole-result metric onto a prefix commit.
    args.pop("fact_payload_bytes", None)
    return args


def _gap_target(gap):
    scope = gap.get("scope")
    return scope[7:] if isinstance(scope, str) and scope.startswith("person:") else None


def preflight_v2_claim(claim_arguments, *, facts_per_target=None, fact_bytes=2048,
                       metadata_sql_bytes=8192, max_sql_bytes=SQL_CAP):
    """Select a worst-case-safe target prefix BEFORE claim or provider HTTP.

    The caller must supply a valid adapter-derived maximum fact count per
    target and bound any other writes/telemetry by metadata_sql_bytes. Shared
    HTTP/cost reservations are left intact, never allocated proportionally.
    Resource cumulative budgets remain the caller/server's responsibility:
    each claim must already fit the remaining 10-request/20-item/20k-byte
    resource slot allowance. Cross-claim settlement is never inferred.
    """
    if not isinstance(claim_arguments, dict) or claim_arguments.get("lane") not in {"people", "resources"}:
        raise ServiceError("unsupported_lane", "Use an explicit people or resources claim.")
    lane = claim_arguments["lane"]
    if (type(facts_per_target) is not int or not 1 <= facts_per_target <= 50
            or type(fact_bytes) is not int or not 1 <= fact_bytes <= 2048
            or type(metadata_sql_bytes) is not int or not 0 <= metadata_sql_bytes <= SQL_CAP
            or type(max_sql_bytes) is not int or not 1 <= max_sql_bytes <= SQL_CAP):
        raise ServiceError("invalid_input", "Supply adapter-derived fact and metadata bounds within the hard caps.")
    args = copy.deepcopy(claim_arguments)
    targets = args.get("targets")
    budget = args.get("budget")
    if (not isinstance(targets, list) or not 1 <= len(targets) <= (40 if lane == "people" else 20)
            or any(not isinstance(target, str) for target in targets)
            or len(set(targets)) != len(targets)
            or (lane == "people" and any(person_id(target) != target for target in targets))
            or (lane == "resources" and any(not _resource_target(target) for target in targets))
            or not isinstance(budget, dict) or type(budget.get("items")) is not int
            or not 1 <= budget["items"] <= 50):
        raise ServiceError("invalid_input", "Use ordered unique people targets and a bounded item reservation.")
    if lane == "resources" and (
            type(budget.get("requests")) is not int or not 0 <= budget["requests"] <= 10
            or budget["items"] > 20 or type(budget.get("bytes")) is not int
            or not 0 <= budget["bytes"] <= 20000):
        raise ServiceError("invalid_input", "Resource reservations must fit the remaining 10/20/20,000 slot caps.")
    if lane == "resources":
        job = args.get("resource_job")
        entity = job.get("tracked_entity") if isinstance(job, dict) else None
        if (not isinstance(job, dict) or set(job) != {"source", "identifier_kind", "target", "tracked_entity"}
                or not isinstance(entity, dict) or set(entity) != {"kind", "id"}
                or entity.get("kind") not in {"lab", "program", "company", "institution"}
                or any(not isinstance(value, str) or not 1 <= len(value) <= cap
                       or any(ord(char) < 32 for char in value)
                       for value, cap in ((job.get("source"), 100), (job.get("identifier_kind"), 40),
                                          (job.get("target"), 500), (entity.get("id"), 200)))
                or clean_output(job) != job or canonical_bytes(job) > 2048
                or args.get("route_kinds") != [job["identifier_kind"]]
                or (job["source"] == "program_cohorts" and
                    (job["identifier_kind"] != "official_page" or job["target"] not in {
                        "program:cdl", "program:nyu_launchpad", "program:usc_garage"}))):
            raise ServiceError("invalid_input", "Use one exact professional resource-job descriptor and approved route.")
        preimage = json.dumps([job["source"], job["identifier_kind"], job["target"], entity],
                             ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        target = job["source"] + ":" + hashlib.sha256(preimage).hexdigest()
        if targets != [target]:
            raise ServiceError("invalid_input", "The single resource target must match the canonical descriptor hash.")
    elif "resource_job" in args:
        raise ServiceError("invalid_input", "People claims cannot carry a resource-job descriptor.")
    if "max_resource_payload_bytes" in args and (
            lane != "resources" or type(args["max_resource_payload_bytes"]) is not int
            or not 0 <= args["max_resource_payload_bytes"] <= budget["items"] * 2048):
        raise ServiceError("invalid_input", "The resource-only bound covers all complete converted resource objects.")
    run_id = person_id(args.get("run_id"))
    scheduler_version = args.get("expected_scheduler_version")
    if type(scheduler_version) is not int or scheduler_version < 0:
        raise ServiceError("invalid_input", "A nonnegative scheduler version is required.")
    prefix, upper = [], None
    for count in range(1, len(targets) + 1):
        facts = count * facts_per_target
        if facts > budget["items"]:
            break
        # Per UTF-8 byte, ensure_ascii expands astral scalars by at most 3x.
        # Default JSON separator spaces add at most one more canonical byte
        # per byte. 4x is a conservative bound, then actual base64 expansion.
        fact_wire_bound = ((facts * (4 * fact_bytes + 2) + 2) // 3) * 4
        prototype = {
            # Sizing only: real execution must use the actual claim receipt,
            # never infer a claim version from a scheduler version.
            "run_id": run_id, "claim_version": 9223372036854775807,
            "visited_target_ids": targets[:count], "slot_final": False,
            "gap_updates": [], "result": {
                "status": "partial", "complete": False, "requests_used": budget.get("requests", 0),
                "items_used": facts, "observations": [], "resources": [], "routes": [],
                "proposals": [], "source_runs": [], "errors": [], "cursor": {},
                "usage": {key: budget.get(key, 0) for key in sorted(V2_USAGE_FIELDS)}}}
        measured_base = len(factory_sql_plan("maintenance_commit_v2", prototype)["sql"].encode("utf-8"))
        bound = measured_base + metadata_sql_bytes + fact_wire_bound
        if bound <= max_sql_bytes:
            prefix, upper = targets[:count], bound
    if not prefix:
        return {"status": "person_exceeds_transport", "claim_plan": None,
                "selected_target_ids": [], "deferred_target_ids": targets,
                "provider_requests": 0, "writes": 0}
    args["targets"] = prefix
    return {"status": "planned", "claim_plan": factory_sql_plan("maintenance_claim_v2", args),
            "selected_target_ids": prefix, "deferred_target_ids": targets[len(prefix):],
            "wire_upper_bound": upper, "max_sql_bytes": max_sql_bytes,
            "fact_bounds": {"facts_per_target": facts_per_target, "bytes_per_fact": fact_bytes},
            "metadata_sql_bytes": metadata_sql_bytes, "provider_requests": 0, "writes": 0,
            "next_step": "Re-plan provider jobs for only this selected prefix, then execute its valid claim before HTTP."}


def pack_v2_commit(arguments, *, max_sql_bytes=SQL_CAP, execution_groups=None, lane="people"):
    """An executed provider job/shared HTTP group is indivisible.

    Emit one complete plan or retain the whole result without executable SQL.
    Preflight smaller target groups before HTTP, never divide shared request
    costs or manufacture zero-HTTP source health after execution.
    """
    if type(max_sql_bytes) is not int or not 1 <= max_sql_bytes <= SQL_CAP:
        raise ServiceError("invalid_input", "The SQL wire cap cannot exceed 48,000 bytes.")
    args = _v2_arguments(arguments, lane=lane)
    targets = args["visited_target_ids"]
    groups = [] if execution_groups is None else copy.deepcopy(execution_groups)
    if not isinstance(groups, list) or any(not isinstance(group, dict) for group in groups):
        raise ServiceError("invalid_input", "Execution groups must be structured local metadata.")
    for group in groups:
        start, end = group.get("observation_start"), group.get("observation_end")
        if (type(start) is not int or type(end) is not int
                or not 0 <= start <= end <= len(args["result"]["observations"]) + len(args["result"]["resources"])
                or not isinstance(group.get("target_ids"), list)
                or any(target not in targets for target in group["target_ids"])):
            raise ServiceError("invalid_input", "Execution-group target ids and observation ranges must match the result.")
    plan = factory_sql_plan("maintenance_commit_v2", args)
    sql_bytes = len(plan["sql"].encode("utf-8"))
    fits = sql_bytes <= max_sql_bytes
    deferred = None if fits else {
        "deferred_version": 2, "original_arguments": copy.deepcopy(arguments),
        "lane": lane,
        "visited_target_ids": list(targets), "result": copy.deepcopy(args["result"]),
        "execution_groups": groups, "may_repeat_http": False,
        "settlement_status": "unsettled_transport_hold"}
    return {"status": "planned" if fits else "executed_group_exceeds_transport",
            "commit_plan": plan if fits else None, "deferred": deferred,
            "execution_groups": groups,
            "measurements": {
                "lane": lane,
                "sql_bytes": sql_bytes,
                "sql_cap": max_sql_bytes,
                "visited_targets": len(targets) if fits else 0,
                "deferred_targets": len(targets) if deferred else 0,
                "visited_people": len(targets) if fits and lane == "people" else 0,
                "deferred_people": len(targets) if deferred and lane == "people" else 0,
                "charged_growth_bytes": None,
                "storage_authority": "server reservation and charged_growth_bytes only"},
            "writes": 0, "provider_requests": 0}


def resume_v2_deferred(deferred, claim_receipt, *, prior_commit_receipt,
                       slot_final=False, max_sql_bytes=SQL_CAP):
    """Cross-claim authority is deliberately not inferred from a local file."""
    raise ServiceError("settlement_contract_pending",
                       "Retain the deferred facts and original usage. Cross-claim zero-HTTP settlement "
                       "is not yet approved; no executable plan or provider retry was produced.")


def canonical_bytes(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                          sort_keys=True, allow_nan=False).encode("utf-8"))


def _fits(plan, sql_cap, payload_cap) -> bool:
    return (canonical_bytes(plan["arguments"]) <= payload_cap
            and len(plan["sql"].encode("utf-8")) <= sql_cap)


def split_commit_arguments(arguments, *, operation="maintenance_commit",
                           sql_cap=SQL_CAP, payload_cap=PAYLOAD_CAP) -> dict:
    """Measure candidate prefixes, not multiple commits under one legacy claim.

    Each batch keeps a strict prefix of the remaining visited order. A person
    is atomic: if one person's facts alone exceed either cap, that person and
    everyone after them are deferred (gap-classified by the caller), so the
    prefix contract is never violated and no fetched fact is lost.
    """
    if (isinstance(sql_cap, bool) or not isinstance(sql_cap, int) or not 1 <= sql_cap <= 1_000_000
            or isinstance(payload_cap, bool) or not isinstance(payload_cap, int)
            or not 1 <= payload_cap <= 1_000_000):
        raise ServiceError("invalid_input", "Batch caps must be positive integers.")
    if not isinstance(arguments, dict):
        raise ServiceError("invalid_input", "Commit arguments must be one object.")
    visited = arguments.get("visited_person_ids")
    result = arguments.get("result")
    if (not isinstance(visited, list)
            or any(not isinstance(person, str) for person in visited)
            or len(visited) != len(set(visited))):
        raise ServiceError("invalid_input", "Visited people must be an ordered list of unique ids.")
    if not isinstance(result, dict) or not isinstance(result.get("observations"), list):
        raise ServiceError("invalid_input", "Commit result observations must be a list.")
    gaps = arguments.get("gap_updates") or []
    if not isinstance(gaps, list):
        raise ServiceError("invalid_input", "Commit gap updates must be a list.")
    claimed = set(visited)
    if any(isinstance(gap, dict) and gap.get("person_id") is not None
           and gap["person_id"] not in claimed for gap in gaps):
        raise ServiceError("invalid_input", "Every person gap must belong to the visited order.")
    by_person = {}
    for row in result["observations"]:
        person = row.get("person_id") if isinstance(row, dict) else None
        if person not in claimed:
            raise ServiceError("invalid_input", "Every observation must belong to a visited person.")
        by_person.setdefault(person, []).append(row)

    def owned_gap(row):
        return isinstance(row, dict) and isinstance(row.get("person_id"), str)

    def slice_arguments(people, first):
        args = copy.deepcopy(arguments)
        chosen = set(people)
        args["visited_person_ids"] = list(people)
        args["gap_updates"] = [gap for gap in gaps
                               if (owned_gap(gap) and gap["person_id"] in chosen)
                               or (first and not owned_gap(gap))]
        args["result"] = {**args["result"],
                          "observations": [copy.deepcopy(row) for person in people
                                           for row in by_person.get(person, [])]}
        return args

    batches, deferred, reason = [], [], None
    people, index = [], 0
    while index < len(visited):
        candidate = people + [visited[index]]
        plan = factory_sql_plan(operation, slice_arguments(candidate, not batches))
        if _fits(plan, sql_cap, payload_cap):
            people, index = candidate, index + 1
        elif people:
            batches.append(people)
            people = []
        else:
            reason = "single_person_exceeds_cap"
            deferred = visited[index:]
            break
    if people:
        batches.append(people)
    if not batches and not deferred:
        plan = factory_sql_plan(operation, slice_arguments([], True))
        if not _fits(plan, sql_cap, payload_cap):
            raise ServiceError("oversized_arguments", "Even an empty commit exceeds the wire bound.")
        batches = [[]]
    deferred_set = set(deferred)
    deferred_gaps = [gap for gap in gaps
                     if (owned_gap(gap) and gap["person_id"] in deferred_set)
                     or (not batches and not owned_gap(gap))]
    out = []
    last = len(batches) - 1
    for position, batch_people in enumerate(batches):
        final = position == last and not deferred
        args = slice_arguments(batch_people, position == 0)
        plan = factory_sql_plan(operation, args)
        out.append({"index": position, "final": final,
                    "visited_person_ids": list(batch_people),
                    "observation_count": len(args["result"]["observations"]),
                    "arguments": args, "executable": False,
                    "canonical_payload_bytes": canonical_bytes(plan["arguments"]),
                    "sql_bytes": len(plan["sql"].encode("utf-8"))})
    return {"operation": operation, "contract_status": "pending_044_multi_batch",
            "measurement_only": True,
            "batches": out, "deferred_person_ids": list(deferred),
            "deferred_observations": [copy.deepcopy(row) for person in deferred
                                      for row in by_person.get(person, [])],
            "deferred_gap_updates": deferred_gaps, "deferred_reason": reason,
            "total_observations": sum(batch["observation_count"] for batch in out),
            "caps": {"sql_bytes": sql_cap, "canonical_payload_bytes": payload_cap},
            "unsettled_result": copy.deepcopy(result),
            "telemetry_rule": ("Original usage is preserved separately and is not apportioned. "
                               "Do not execute these candidate slices under a legacy claim. "
                               "Final v2 claims and accounting must be supplied by the caller.")}

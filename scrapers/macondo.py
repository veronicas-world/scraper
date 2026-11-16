"""Stargate CLI implementation, retained at the legacy import path for compatibility."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from scrapers.scouting_service import ScoutingService, ServiceError, clean_output


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="python3 -m scrapers.stargate",
        description="Stargate: on-demand research and a read-first people/resource directory. No default scrape or paid API.",
        epilog="Add --json anywhere for machine-readable output. Lists and edits require privileged chat credentials.",
    )
    root.add_argument("--json", action="store_true", help="Machine-readable output (also accepted after subcommands)")
    root.add_argument("--via-factory", "--sql-plan", action="store_true",
                      help="Prepare a validated privileged RPC plan; never claim it was executed")
    commands = root.add_subparsers(dest="command")
    status = commands.add_parser("status", help="Configuration, paused schedules, source health")
    status.add_argument("--offline", action="store_true", help="Only inspect local configuration; no database request")
    bootstrap = commands.add_parser("bootstrap", help="Load the database mission, freshness, source policy, and gaps")
    bootstrap.add_argument("--include-candidates", action="store_true",
                           help="Include a bounded private maintenance candidate window")
    bootstrap.add_argument("--limit", type=int, default=20)
    maintain = commands.add_parser("maintain", help="Plan or run one fair, bounded maintenance cycle")
    maintain.add_argument("--v2", action="store_true", help="Opt-in storage-bounded v2 groups; offline by default")
    maintain.add_argument("--build-plan", action="store_true",
                          help="Build a v2 people plan from actual private bootstrap and installed expansion receipts")
    maintain.add_argument("--expansion-file", help="Owner-only actual bootstrap_expansion receipt, not a local policy seed")
    maintain.add_argument("--directory-file", help="Optional owner-only {people:[{id,openalex_author_id}]} exact-cohort read receipt")
    maintain.add_argument("--input-file", help="Absolute owner-only JSON bootstrap response")
    maintain.add_argument("--claim-file", help="Absolute owner-only receipt from the executed database claim")
    maintain.add_argument("--stage", choices=("prepare", "execute", "advance"),
                          help="V2 native-tool handoff: prepare claim, execute once, or advance actual commit")
    maintain.add_argument("--commit-file", help="Absolute owner-only actual v2 commit receipt")
    maintain.add_argument("--automation-file", help="Fresh owner-only full native ReadAutomation response and metadata")
    maintain.add_argument("--output-file", help="New absolute owner-only resumable v2 state, never overwritten")
    maintain.add_argument("--max-requests", type=int, default=20)
    maintain.add_argument("--max-items", type=int, default=50)
    maintain_mode = maintain.add_mutually_exclusive_group()
    maintain_mode.add_argument("--apply", action="store_true", help="Run only after the database reserves this run")
    maintain_mode.add_argument("--dry-run", action="store_true", help="Zero-network planning, the default")
    find_cmd = commands.add_parser("find", help="Find people: private index first, then an explicitly claimed bounded live lookup; unkept results are never stored")
    find_cmd.add_argument("--query")
    find_cmd.add_argument("--limit", type=int, default=10)
    find_cmd.add_argument("--after", help="Opaque continuation key from a prior index page")
    find_cmd.add_argument("--namespace", action="append", dest="namespaces", help="Index namespace filter; repeatable")
    find_cmd.add_argument("--kind", action="append", dest="kinds", help="Payload kind filter; repeatable")
    find_cmd.add_argument("--person-id", help="Restrict the index read to one person")
    find_cmd.add_argument("--source", help="Restrict the index read to one source")
    find_cmd.add_argument("--index-file", help="Absolute owner-only find_index receipt")
    find_mode = find_cmd.add_mutually_exclusive_group()
    find_mode.add_argument("--claim", action="store_true", help="Plan the interactive UTC-day lookup reservation")
    find_cmd.add_argument("--max-lookups", type=int, default=10)
    find_cmd.add_argument("--lease-seconds", type=int, default=900)
    find_mode.add_argument("--live", action="store_true", help="Run the claimed bounded OpenAlex people search")
    find_cmd.add_argument("--lookup-receipt", help="Absolute owner-only lookup_claim receipt")
    find_cmd.add_argument("--ror-id", help="Optional OpenAlex institution filter")
    find_cmd.add_argument("--session-file", help="Absolute new owner-only path for the ephemeral session")
    find_mode.add_argument("--keep", help="Comma-separated result ids to persist explicitly")
    find_cmd.add_argument("--finish-receipt", help="Absolute owner-only lookup_finish receipt for keep binding")
    research = commands.add_parser("research", help="Offline research plan/export, or an explicit bounded temporary source fetch; no database writes")
    research.add_argument("--query", help="Public research question; returns an offline UNEXECUTED current-check plan")
    research.add_argument("--source", action="append", dest="sources",
                          help="Source ID from the research gateway catalog; repeatable for a plan, exactly one for --fetch")
    research.add_argument("--identifier-kind", help="Explicit supported adapter identifier kind; not general name search")
    research.add_argument("--identifier", help="Known public identifier for the selected enrichment source")
    research.add_argument("--max-actions", type=int, help="Optional question-specific native tool action budget, not HTTP telemetry")
    research_mode = research.add_mutually_exclusive_group()
    research_mode.add_argument("--export", action="store_true", help="Export supplied evidence/prose offline; unmarked old bundles are archive/as-of, never refreshed")
    research_mode.add_argument("--fetch", action="store_true", help="Explicitly fetch one permitted source into temporary evidence; native tools remain chat handoffs")
    research.add_argument("--input-file", help="Owner-only JSON: paper bundle for --export, or {source,query,freshness?} public input for --fetch")
    research.add_argument("--output-file", help="New absolute owner-only .md paper or explicit .json temporary fetch output")
    research.add_argument("--names-file", help="Optional explicit separate .csv export of selected public professional names")
    research.add_argument("--max-requests", type=int, help="Fetch HTTP budget, including failed requests and pages")
    research.add_argument("--max-items", type=int, help="Fetch result budget")
    research.add_argument("--max-bytes", type=int, help="Fetch emitted-evidence byte budget")
    research.add_argument("--max-seconds", type=float, help="Fetch wall-clock budget")
    research.add_argument("--max-graphql-points", type=int, help="Fetch GraphQL point budget; never a paid-spend authorization")
    search = commands.add_parser("search", help="Bounded search of existing people and evidence")
    search.add_argument("query", nargs="?", default="")
    _filters(search)
    search.add_argument("--lane", choices=["people", "talent", "research", "formation"], default="people")
    search.add_argument("--sort", choices=["evidence", "review_priority"], default="evidence")
    search.add_argument("--full-evidence", action="store_true",
                        help="Return full candidate fields and ranking explanations; default is a compact shortlist")
    search.add_argument("--degree", choices=["undergraduate", "masters", "phd"])

    person = commands.add_parser("person", help="Read a profile, or explicitly add/edit a person")
    person.add_argument("identifier", help="Person UUID, or 'add'/'edit' for an explicit mutation")
    person.add_argument("--id", dest="edit_id", help="UUID for person edit")
    person.add_argument("--lane", choices=["people", "talent", "research", "formation"], default="people")
    for flag in ["name", "school", "bio", "github", "website", "sector", "degree"]:
        person.add_argument("--" + flag)
    person.add_argument("--student-status", choices=["verified", "unverified", "alumni"])
    person.add_argument("--source-url", help="Public evidence URL, required for mutations")
    person.add_argument("--observed-at", help="Evidence date/timestamp, required for mutations")
    person.add_argument("--expected-updated-at", help="Previously read profile timestamp; required for Factory edits")

    evidence = commands.add_parser("evidence", help="Read newly recorded private professional evidence")
    evidence.add_argument("person_id")
    evidence.add_argument("--limit", type=int, default=20)
    rank = commands.add_parser("rank", help="Rank a private evidence bundle offline, without editing people")
    rank.add_argument("--input-file", required=True, help="Absolute owner-only JSON file: {people,observations,signals?}")
    rank.add_argument("--lane", choices=["people", "talent", "research", "affiliation", "formation"], default="people")

    lists = commands.add_parser("lists", help="Private named people lists, notes, and review progression")
    list_commands = lists.add_subparsers(dest="action")
    list_commands.add_parser("list", help="Show private lists")
    create = list_commands.add_parser("create", help="Create a named list")
    create.add_argument("name")
    create.add_argument("--description", default="")
    for action in ["show", "members", "review", "progress"]:
        command = list_commands.add_parser(action)
        command.add_argument("name")
        if action == "members":
            command.add_argument("--limit", type=int, default=20)
        if action == "review":
            command.add_argument("--person", help="Omit only to explicitly mark the whole list reviewed")
    add = list_commands.add_parser("add", help="Add an existing person, without copying their profile")
    add.add_argument("name")
    add.add_argument("--person", required=True)
    add.add_argument("--note", default="")
    note = list_commands.add_parser("note", help="Append a list or member note")
    note.add_argument("name")
    note.add_argument("text")
    note.add_argument("--person", required=True)
    maps = commands.add_parser("maps", help="Sector definitions, stored members, and bounded membership refresh")
    map_commands = maps.add_subparsers(dest="action")
    map_commands.add_parser("list")
    for action in ["show", "members", "refresh"]:
        command = map_commands.add_parser(action)
        command.add_argument("slug")
        command.add_argument("--limit", type=int, default=20)
        if action == "refresh":
            command.add_argument("--apply", action="store_true", help="Persist bounded membership decisions")
    define = map_commands.add_parser("define", help="Save a source-linked sector-map definition")
    define.add_argument("slug")
    define.add_argument("--name", required=True)
    define.add_argument("--description", default="")
    define.add_argument("--sector", required=True)
    define.add_argument("--source-url", required=True)
    attach = map_commands.add_parser("add", help="Attach one explicitly evidenced person, lab, or company")
    attach.add_argument("slug")
    attach.add_argument("--entity-type", choices=["person", "lab", "company"], default="person")
    attach.add_argument("--entity-id", required=True)
    attach.add_argument("--source-url", required=True)
    attach.add_argument("--observed-at", required=True)
    attach.add_argument("--reason", required=True)
    map_review = map_commands.add_parser("review", help="Explicitly mark a whole sector map reviewed")
    map_review.add_argument("slug")
    map_review.add_argument("--reviewed-at", help="Past ISO review timestamp; defaults to now")

    news = commands.add_parser("whats-new", help="Evidence changes since an explicit date or a list's last review")
    since = news.add_mutually_exclusive_group(required=True)
    since.add_argument("--since")
    since.add_argument("--list", dest="list_name")
    since.add_argument("--map", dest="map_id")
    news.add_argument("--limit", type=int, default=20)
    news.add_argument("--input-file", help="Compare a private observation bundle offline; requires --since")

    refresh = commands.add_parser("refresh", help="Plan selected profile refreshes. Default is zero-network dry-run")
    refresh.add_argument("--person", action="append", required=True, dest="people")
    refresh.add_argument("--source", action="append", required=True, dest="sources")
    refresh.add_argument("--max-requests", type=int, default=5)
    refresh.add_argument("--max-items", type=int, default=10)
    refresh_mode = refresh.add_mutually_exclusive_group()
    refresh_mode.add_argument("--apply", action="store_true", help="Explicitly run selected, capped public-source requests")
    refresh_mode.add_argument("--dry-run", action="store_true", help="Explicit zero-network plan (the default)")
    refresh.add_argument("--known-url", action="append", default=[],
                         help="Restrict to these exact public artifact URLs, for a single selected person")

    for kind in ["labs", "resources", "spinouts"]:
        command = commands.add_parser(kind, help=f"Read the stored {kind} catalog")
        _filters(command, sector=False)

    catalog = commands.add_parser("catalog", help="Read local ecosystem/sector definitions; no membership claims")
    catalog.add_argument("--kind", choices=["school", "program", "lab", "fellowship", "community",
                                           "sector", "subsector", "problem"])
    catalog.add_argument("--sector")
    catalog.add_argument("--limit", type=int, default=20)
    catalog.add_argument("--import", dest="import_catalog", action="store_true",
                         help="Explicitly import definitions only; never infer memberships")

    outreach = commands.add_parser("outreach", help="Log an outreach event. Does not send a message")
    outreach.add_argument("--person", required=True)
    outreach.add_argument("--status", required=True)
    outreach.add_argument("--note", required=True)
    outreach.add_argument("--occurred-at", required=True)
    return root


def _filters(command, *, sector=True):
    command.add_argument("--school")
    if sector:
        command.add_argument("--sector")
    command.add_argument("--limit", type=int, default=10)


def dispatch(args, service: ScoutingService):
    if args.command == "research":
        from scrapers.research import export_research, fetch_research, plan_research
        fetch_budget = {key: value for key, value in {
            "max_requests": args.max_requests, "max_items": args.max_items,
            "max_bytes_per_run": args.max_bytes, "max_seconds": args.max_seconds,
            "max_graphql_points": args.max_graphql_points,
        }.items() if value is not None}
        if args.fetch:
            if args.names_file or args.max_actions is not None:
                raise ServiceError("invalid_input", "Fetch never saves names; --max-actions applies to native-tool planning, not HTTP telemetry.")
            return fetch_research(sources=args.sources, identifier_kind=args.identifier_kind,
                                  identifier=args.identifier, question=args.query,
                                  input_file=args.input_file, output_file=args.output_file,
                                  budget=fetch_budget)
        if fetch_budget:
            raise ServiceError("invalid_input", "Source request/item/byte/time/GraphQL budgets require explicit research --fetch.")
        if args.export:
            if (not args.input_file or not args.output_file or args.query or args.sources
                    or args.identifier_kind or args.identifier or args.max_actions is not None):
                raise ServiceError("invalid_input", "Research --export requires only --input-file, --output-file and optional --names-file.")
            return export_research(args.input_file, args.output_file, names_file=args.names_file)
        if args.input_file or args.output_file or args.names_file:
            raise ServiceError("invalid_input", "Research input/output files require --export or explicit --fetch.")
        return plan_research(args.query, sources=args.sources, identifier_kind=args.identifier_kind,
                             identifier=args.identifier, max_actions=args.max_actions)
    if args.command == "status":
        return service.status(live=not args.offline)
    if args.command == "bootstrap":
        return service.bootstrap(include_candidates=args.include_candidates, candidate_limit=args.limit)
    if args.command == "maintain":
        if args.build_plan:
            if (not args.v2 or args.stage or args.apply or args.claim_file or args.commit_file
                    or args.automation_file or args.max_requests != 20 or args.max_items != 50):
                raise ServiceError("invalid_input", "Plan building is a separate read-only --v2 step.")
            return service.maintain_v2_build_plan(input_file=args.input_file,
                expansion_file=args.expansion_file, directory_file=args.directory_file,
                output_file=args.output_file)
        if args.expansion_file or args.directory_file:
            raise ServiceError("invalid_input", "Expansion and directory receipts require --build-plan.")
        if args.stage:
            if not args.v2 or args.max_requests != 20 or args.max_items != 50:
                raise ServiceError("invalid_input", "Staged maintenance requires --v2 and the plan's explicit budget.")
            return service.maintain_v2_stage(stage=args.stage, input_file=args.input_file,
                claim_file=args.claim_file, commit_file=args.commit_file,
                automation_file=args.automation_file, output_file=args.output_file,
                apply=args.apply, via_factory=args.via_factory)
        if args.commit_file or args.automation_file or args.output_file:
            raise ServiceError("invalid_input", "Receipt, automation and output files require an explicit --stage.")
        if args.v2:
            if args.claim_file or args.max_requests != 20 or args.max_items != 50:
                raise ServiceError("invalid_input",
                                   "V2 uses its explicit six-dimension v2_budget and administrative claim flow, "
                                   "not legacy --claim-file/--max-requests/--max-items overrides.")
            return service.maintain_v2(input_file=args.input_file, apply=args.apply,
                                       via_factory=args.via_factory)
        return service.maintain(input_file=args.input_file, claim_file=args.claim_file,
                                apply=args.apply, via_factory=args.via_factory,
                                max_requests=args.max_requests, max_items=args.max_items)
    if args.command == "search":
        return service.search(args.query, school=args.school, sector=args.sector,
                              degree=args.degree, lane=args.lane, limit=args.limit, sort=args.sort,
                              full_evidence=args.full_evidence)
    if args.command == "person":
        if args.identifier in {"add", "edit"}:
            fields = {key: getattr(args, flag) for flag, key in [
                ("name", "name"), ("school", "university"), ("bio", "bio"),
                ("github", "github_username"), ("website", "website_url"),
                ("sector", "sector"), ("degree", "degree_level"), ("student_status", "student_status"),
            ] if getattr(args, flag) is not None}
            return service.mutate_person(args.identifier, args.edit_id, fields,
                                         source_url=args.source_url, observed_at=args.observed_at,
                                         expected_updated_at=args.expected_updated_at)
        return service.person(args.identifier, lane=args.lane)
    if args.command == "evidence":
        return service.evidence(args.person_id, limit=args.limit)
    if args.command == "rank":
        return service.rank_snapshot(args.input_file, lane=args.lane)
    if args.command == "lists":
        return service.lists(args.action or "list", **{
            key: value for key, value in vars(args).items() if key not in {"command", "action", "json"}
        })
    if args.command == "maps":
        return service.maps(args.action or "list", **{
            key: value for key, value in vars(args).items() if key not in {"command", "action", "json"}
        })
    if args.command == "whats-new":
        return service.whats_new(since=args.since, list_name=args.list_name, limit=args.limit,
                                 map_id=args.map_id, input_file=args.input_file)
    if args.command == "refresh":
        return service.refresh(args.people, args.sources, apply=args.apply,
                               max_requests=args.max_requests, max_items=args.max_items,
                               known_urls=args.known_url, via_factory=args.via_factory)
    if args.command in {"labs", "resources", "spinouts"}:
        return service.catalog(args.command, school=args.school, limit=args.limit)
    if args.command == "catalog":
        return service.definitions(kind=args.kind, sector=args.sector, limit=args.limit,
                                   import_catalog=args.import_catalog)
    if args.command == "outreach":
        return service.log_outreach(args.person, args.status, args.note, args.occurred_at)
    if args.command == "find":
        if args.keep:
            ids = [part.strip() for part in args.keep.split(",") if part.strip()]
            return service.find_keep(args.session_file, ids, finish_receipt_file=args.finish_receipt)
        if args.claim:
            return service.find_claim_step(max_lookups=args.max_lookups,
                                           lease_seconds=args.lease_seconds)
        if not args.index_file:
            filters = {key: value for key, value in
                       [("namespaces", args.namespaces), ("kinds", args.kinds),
                        ("person_id", args.person_id), ("source", args.source)] if value is not None}
            return service.find_index_step(args.query, limit=args.limit, after=args.after,
                                           filters=filters or None)
        return service.find(args.query, index_file=args.index_file, ror_id=args.ror_id,
                            live=args.live, lookup_receipt_file=args.lookup_receipt,
                            max_lookups=args.max_lookups, limit=args.limit,
                            session_file=args.session_file)
    raise ServiceError("invalid_input", "Choose a Stargate command.")


def render(value, indent=0) -> str:
    """Plain text preserves all returned evidence rather than hiding caveats."""
    prefix = " " * indent
    if isinstance(value, dict):
        lines = []
        for key, item in value.items():
            label = key.replace("_", " ")
            if isinstance(item, (dict, list)) and item:
                lines.append(prefix + label + ":")
                lines.append(render(item, indent + 2))
            else:
                lines.append(prefix + label + ": " + ("unknown" if item is None else str(item)))
        return "\n".join(lines)
    if isinstance(value, list):
        return "\n".join(prefix + f"[{i}]\n" + render(item, indent + 2)
                         for i, item in enumerate(value, 1)) or prefix + "(none)"
    return prefix + str(value)


def main(argv=None, *, service=None, stdout=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    stdout = stdout or sys.stdout
    as_json = "--json" in argv
    via_factory = "--via-factory" in argv or "--sql-plan" in argv
    argv = [arg for arg in argv if arg not in {"--json", "--via-factory", "--sql-plan"}]
    command_parser = parser()
    args = command_parser.parse_args(argv)
    args.via_factory = via_factory
    if args.command is None:
        command_parser.print_help(file=stdout)
        return 0
    code = 0
    try:
        active_service = None if args.command == "research" else (service or ScoutingService())
        result = (active_service.factory_plan(args)
                  if via_factory and args.command not in {"refresh", "maintain", "find", "research"}
                  else dispatch(args, active_service))
        if result.get("status") in {"credentials_not_configured", "permission_denied", "blocked", "error",
                                    "partial", "failed", "budget_exhausted", "permission_hold"}:
            code = 1
        if (args.command == "research" and args.fetch
                and result.get("status") in {"unavailable", "bounded", "unsupported", "held", "not_permitted"}):
            code = 1
        if (args.command == "research" and args.fetch
                and result.get("status") == "requires_native_tools"):
            code = 2  # An honest unexecuted handoff, not a completed source fetch.
        if (args.command == "maintain" and args.v2
                and result.get("status") not in {"planned", "completed", "requires_factory_execution"}):
            code = 1
    except ServiceError as error:
        result = {"status": error.status, "message": str(error)}
        code = 2
    except ImportError:
        result = {"status": "module_unavailable", "message": "A required Stargate module or dependency is unavailable."}
        code = 2
    except Exception:
        # Remote SDK exception strings can carry keys, URLs, or personal data.
        result = {"status": "operation_failed",
                  "message": "The operation failed safely. Check configuration, schema health, and bounded inputs."}
        code = 2
    # Keep the existing transport identifier; product branding is not an RPC or schema migration.
    result = clean_output({"schema_version": "macondo.v1", "project": "Stargate",
                           "generated_at": datetime.now(timezone.utc).isoformat(), **result})
    print(json.dumps(result, separators=(",", ":"), default=str) if as_json else render(result), file=stdout)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

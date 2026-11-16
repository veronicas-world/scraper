"""SessionStart policy plus one bounded, anonymous-safe public manifest read."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import yaml


ROOT = Path(__file__).resolve().parents[1]
MISSION_PATH = ROOT / "scrapers" / "config" / "macondo_mission.yaml"
MARKER = "STARGATE_SESSIONSTART_V1"
MAX_INPUT_BYTES = 16_384
MAX_MISSION_BYTES = 32_768
MAX_MANIFEST_BYTES = 16_384
MANIFEST_TIMEOUT_SECONDS = 2.0
SOURCES = {"startup", "resume", "clear", "compact"}
# The unchanged database RPC still identifies itself as Macondo.
PUBLIC_MANIFEST_STATIC = {
    "schema_version": 1,
    "product": "Macondo",
    "purpose": "People tracker and talent/research/resource directory.",
    "principles": ["company_formation_additive", "nonfounders_valuable",
                   "dated_source_evidence", "missing_coverage_unknown"],
    "source_eligibility": {
        "bounded_public_metadata": True,
        "contact_harvesting": False,
        "held_sources": ["devpost", "product_hunt"],
    },
}


def validate_public_manifest(value) -> dict:
    """Fail closed on unknown fields or non-generic purpose/policy values."""
    if (not isinstance(value, dict)
            or set(value) != set(PUBLIC_MANIFEST_STATIC) | {"readiness"}
            or type(value.get("schema_version")) is not int):
        raise ValueError("Unsupported public manifest")
    for field, expected in PUBLIC_MANIFEST_STATIC.items():
        if value.get(field) != expected:
            raise ValueError("Unexpected non-generic public manifest field")
    eligibility = value["source_eligibility"]
    if (type(eligibility.get("bounded_public_metadata")) is not bool
            or type(eligibility.get("contact_harvesting")) is not bool):
        raise ValueError("Invalid public eligibility")
    readiness = value.get("readiness")
    if (not isinstance(readiness, dict) or set(readiness) != {"manifest", "private_bootstrap"}
            or any(type(item) is not bool for item in readiness.values())):
        raise ValueError("Unexpected public readiness")
    return value


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _read_json(raw):
    return json.loads(raw, object_pairs_hook=_json_object,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON")))


def _public_credentials() -> tuple[str, str]:
    """Use existing public credentials only; never select a service-role key."""
    from dotenv import dotenv_values

    path = ROOT / ".env"
    config = {}
    if path.is_file() and not path.is_symlink() and path.stat().st_size <= 65_536:
        config = dotenv_values(path, interpolate=False)
    for field in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_KEY"):
        if field in os.environ:
            config[field] = os.environ[field]
    url = config.get("SUPABASE_URL", "")
    if not isinstance(url, str):
        raise ValueError("Public project URL unavailable")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.username or parsed.password
            or parsed.port is not None or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment
            or not re.fullmatch(r"[a-z0-9]{20}\.supabase\.co", parsed.hostname or "")):
        raise ValueError("Expected the configured hosted Supabase project")
    project_ref = parsed.hostname.split(".")[0]
    for field in ("SUPABASE_ANON_KEY", "SUPABASE_KEY"):
        key = config.get(field, "")
        if not isinstance(key, str) or not 20 <= len(key) <= 4096:
            continue
        if re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]+", key):
            return url.rstrip("/"), key
        try:
            parts = key.split(".")
            if len(parts) != 3 or not all(re.fullmatch(r"[A-Za-z0-9_-]+", p) for p in parts):
                continue
            payload = _read_json(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
            if (isinstance(payload, dict) and payload.get("role") == "anon"
                    and payload.get("ref") == project_ref):
                return url.rstrip("/"), key
        except (ValueError, UnicodeError):
            continue
    raise ValueError("Existing anonymous credential unavailable")


def _fetch_public_manifest_once() -> dict:
    """One GET, no proxy/redirect/retry, <=16 KiB, no private arguments."""
    base, key = _public_credentials()
    headers = {
        "apikey": key,
        "Accept": "application/json", "Accept-Encoding": "identity",
        "User-Agent": "Macondo-Startup/1",  # Legacy transport identity, not branding.
    }
    if not key.startswith("sb_publishable_"):
        headers["Authorization"] = "Bearer " + key
    request = Request(base + "/rest/v1/rpc/macondo_agent_manifest", headers=headers, method="GET")
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    with opener.open(request, timeout=1.5) as response:
        if response.status != 200:
            raise ValueError("Public manifest unavailable")
        raw = response.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("Public manifest too large")
    return validate_public_manifest(_read_json(raw))


def fetch_public_manifest() -> dict | None:
    """Kill the request worker with headroom under the three-second budget."""
    try:
        result = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), "--fetch-public-manifest"],
            stdin=subprocess.DEVNULL, capture_output=True,
            timeout=MANIFEST_TIMEOUT_SECONDS, check=False,
        )
        if result.returncode != 0 or len(result.stdout) > MAX_MANIFEST_BYTES:
            return None
        return validate_public_manifest(_read_json(result.stdout))
    except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired):
        return None


def load_mission() -> dict:
    """Read only the fixed repository seed, never a hook-provided file path."""
    if MISSION_PATH.is_symlink() or not MISSION_PATH.is_file():
        raise ValueError("Mission seed must be a regular repository file")
    with MISSION_PATH.open("rb") as handle:
        raw = handle.read(MAX_MISSION_BYTES + 1)
    if len(raw) > MAX_MISSION_BYTES:
        raise ValueError("Mission seed exceeds the startup size limit")
    data = yaml.safe_load(raw)
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("Unsupported mission seed")
    if not isinstance(data.get("mission_version"), str):
        raise ValueError("Mission version is required")
    mission = data.get("mission")
    if not isinstance(mission, dict) or mission.get("name") != "Stargate":
        raise ValueError("Stargate local mission is required")
    for field in ("purpose", "formation_role"):
        if not isinstance(mission.get(field), str) or not mission[field].strip():
            raise ValueError("Mission purpose and formation rule are required")
    for field in ("valuable_without_company", "evidence_rules"):
        _text_list(mission.get(field))
    policy = data.get("policy")
    if not isinstance(policy, dict):
        raise ValueError("Mission policy is required")
    for field in ("source_holds", "guardrails", "provider_needs"):
        _text_list(policy.get(field))
    if (data.get("database_installation") != "not_installed_local_workflow_only"
            or policy.get("operating_mode") != "on_demand_research"
            or policy.get("automatic_refresh") is not False
            or policy.get("automatic_recording") is not False
            or policy.get("evidence_storage") != "temporary_local_bundle"
            or policy.get("selected_names") != "separate_explicit_export"
            or policy.get("current_research") != "same_run_source_checks_by_default"
            or policy.get("archive_export") != "offline_original_as_of"
            or policy.get("tool_freshness")
            != "verify_current_schema_and_official_source_at_search_time"):
        raise ValueError("Expected local on-demand research without database recording")
    runtime = data.get("runtime")
    if (not isinstance(runtime, dict)
            or runtime.get("research_executor") != "native_factory_tools_and_stateless_gateway"
            or runtime.get("route_catalog") != "scrapers.research_sources.list_routes"
            or runtime.get("network_opt_in") != "explicit_research_fetch_only"
            or runtime.get("fetch_budget") != "gateway_defaults_with_partial_overrides"
            or runtime.get("freshness_policy") != "scrapers.research_freshness.normalize_policy"):
        raise ValueError("Expected explicit stateless fetch and one authoritative route catalog")
    startup = data.get("startup")
    if not isinstance(startup, dict) or startup.get("operation") != "bootstrap":
        raise ValueError("Private bootstrap operation is required")
    if startup.get("scope") != "read_only_existing_directory_or_private_state_questions":
        raise ValueError("Private bootstrap must be a scoped read, not maintenance")
    if startup.get("arguments") != {"include_candidates": False, "candidate_limit": 20}:
        raise ValueError("Startup must use the bounded candidate-free bootstrap")
    automation = data.get("automation")
    if (not isinstance(automation, dict)
            or automation.get("run_mode") != "on_demand_only"
            or automation.get("startup_catchup") != "disabled"
            or automation.get("paid_calls") is not False
            or {"approved_schedule", "daily_budget", "status"} & set(automation)
            or "expansion" in data):
        raise ValueError("Automatic maintenance and expansion activation are disabled")
    for value in (automation.get("authority"), automation.get("resume_rule")):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Automation authority and explicit resume rule are required")
    return data


def _text_list(value) -> list[str]:
    if (not isinstance(value, list) or not 1 <= len(value) <= 20
            or any(not isinstance(item, str) or not item.strip() for item in value)):
        raise ValueError("Expected a bounded nonempty text list")
    return value


def startup_context(mission: dict, public_manifest: dict | None = None) -> str:
    """Keep live generic purpose distinct from local policy and private state."""
    core = mission["mission"]
    policy = mission["policy"]
    lines = [
        MARKER,
        f"Stargate local mission seed {mission['mission_version']}. NOT LIVE DATABASE STATE.",
        "This LOCAL on-demand workflow is NOT INSTALLED IN THE DATABASE.",
        "Macondo is a legacy alias; existing module/config/doc paths and database RPC names remain compatible.",
        "The existing database mission is historical metadata, not permission to refresh or record.",
        f"Purpose: {core['purpose']} {core['formation_role']}",
        "Valuable without a company: " + "; ".join(core["valuable_without_company"]) + ".",
        f"Repository: {ROOT}",
        "Read AGENTS.md, docs/macondo_startup.md, docs/macondo.md and docs/macondo_sources.md.",
        "For current stored-directory, coverage or private-state questions, obtain the read-only",
        "current private bootstrap through the connected Supabase administrative tool:",
        "public.macondo_chat_operation('bootstrap', "
        "'{\"include_candidates\":false,\"candidate_limit\":20}'::jsonb).",
        "This hook performed NO private database read, provider request or write.",
        "Do not call the private operation anonymously, copy keys, or treat this seed as live memory.",
        "Use bootstrap checked_at, mission, policy, runtime, coverage, maintenance, gaps,",
        "automation and next_actions. Default candidates are empty. If live access fails,",
        "say what is unavailable; continue only from explicitly dated local evidence.",
        "Public-only research does not require a private database connection.",
        "On demand: research tools -> temporary evidence -> cited downloadable paper.",
        "python3 -m scrapers.stargate research --query QUERY emits an OFFLINE UNEXECUTED plan.",
        "NEW CURRENT EXTERNAL research needs actual source checks THIS research run, not an old tool connection.",
        "freshness_context records UTC research_started_at, scope, normalized policy and selected_sources.",
        "source_outcomes: checked_this_run, checked_empty, failed, blocked or not_checked; explain gaps.",
        "Use scrapers.research_freshness.normalize_policy(); require_current_fetch=true, no global day TTL.",
        "Old/unmarked exports are offline ARCHIVE/as-of; original dates retained, never restamped current.",
        "Retrieval/publication/revision/activity/event clocks differ; keep unknown dates and year precision.",
        "Fetched now is not new activity/founding/membership; old papers and historical medals remain valid.",
        "Native receipts are caller_reported, not machine-attested; timestamps/JSON do not prove tool calls.",
        "No source calls for help/config/architecture, archive formatting or stored-count reads.",
        "No current evidence means limitations, not invented findings; missing USAMO routes remain missing.",
        "research --fetch is explicit network opt-in for one source and public query; no DB linkage.",
        "Use scrapers.research_sources.list_routes() as the SINGLE route catalog; it is not live health.",
        "Partial fetch-budget overrides retain gateway defaults. Count failed calls/pages; no paid spend.",
        "Eligible native routes return requires_native_tools, executed:false, zero HTTP and no evidence.",
        "Chat must actually call the named WebSearch/PubMed/FetchUrl tools; a handoff is not execution.",
        "Only approved exact page reads; source holds and robots still apply, never blanket lab permission.",
        "Temporary fetch evidence/export_sources are not a paper, verified identity or complete coverage.",
        "Synthesize cited prose from actual evidence; never store or journal the research results.",
        "research --export renders cited Markdown; --names-file exports explicitly selected names",
        "separately as CSV, not database records. Use the pdf-document skill only for an actual PDF request.",
        "Verify current tool schema and official API support, deprecations, permissions and free",
        "limits at search time. Keep source_checked_at distinct from publication/event dates.",
        "Old adapter lists/audits are not current readiness. Disclose unavailable or stale sources.",
        "NO automatic refresh, startup catch-up or database recording, regardless of old due policy.",
        "Preserve all existing data and protected prospects; selected-name export never deletes data.",
        "ReadAutomation is the source of actual native job status; local/DB caches are not proof.",
        "Honor paused status. Never resume the weekly job without a new explicit user instruction.",
        "043/044, mission-v4 and expansion activation are PAUSED, not prerequisites for research.",
        "Never auto-review lists/maps or invent success when MCP is unavailable. No paid calls.",
        "A scheduler hook is not an automation; the hook never schedules or scrapes.",
        "Evidence: " + " ".join(core["evidence_rules"]),
        "Source holds: " + " ".join(policy["source_holds"]),
        "Guardrails: " + " ".join(policy["guardrails"]),
        "API decisions: " + " ".join(policy["provider_needs"]),
        "Apply this routing only to Stargate (legacy Macondo) work. Respect the user's current request;",
        "do not hijack unrelated work or claim an unexecuted plan completed.",
    ]
    if public_manifest is None:
        lines[1:1] = [
            "STARGATE_PUBLIC_MANIFEST_UNAVAILABLE_V1",
            "public_purpose_source=local_fallback. Public manifest unavailable or rejected.",
            "The fallback mission is declarative local context, NOT LIVE DATABASE STATE.",
        ]
    else:
        safe = validate_public_manifest(public_manifest)
        lines[1:1] = [
            "STARGATE_LEGACY_PUBLIC_MANIFEST_LIVE_V1",
            "public_purpose_source=legacy_live_public_manifest. LIVE generic purpose/readiness from the legacy Macondo RPC only:",
            json.dumps(safe, sort_keys=True, separators=(",", ":")),
            "The live payload still says Macondo. It was not rebranded or installed as Stargate in the database.",
            "This is NOT private coverage, freshness, gaps, activity or automation status.",
        ]
    return "\n".join(lines)


def main(*, stdin=None, stdout=None, stderr=None) -> int:
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    try:
        raw = stdin.read(MAX_INPUT_BYTES + 1)
        if len(raw.encode("utf-8")) > MAX_INPUT_BYTES:
            raise ValueError("Hook input exceeds the startup size limit")
        event = json.loads(raw)
        if not isinstance(event, dict):
            raise ValueError("Hook input must be an object")
        if event.get("hook_event_name") != "SessionStart":
            print("{}", file=stdout)
            return 0
        source = event.get("source", "startup")
        if not isinstance(source, str) or source not in SOURCES:
            raise ValueError("Unsupported SessionStart source")
        mission = load_mission()
        context = startup_context(mission, fetch_public_manifest())
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": context,
        }}), file=stdout)
        return 0
    except (ValueError, OSError, UnicodeError, yaml.YAMLError):
        # Never echo untrusted input, file contents, inherited environment or secrets.
        print("Stargate startup context unavailable; read AGENTS.md and use read-only private bootstrap when stored context is needed.",
              file=stderr)
        return 1


def public_manifest_worker() -> int:
    """Never emit transport errors, URLs or inherited credentials."""
    try:
        print(json.dumps(_fetch_public_manifest_once(), separators=(",", ":")))
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--fetch-public-manifest"]:
        raise SystemExit(public_manifest_worker())
    if sys.argv[1:]:
        raise SystemExit(1)
    raise SystemExit(main())

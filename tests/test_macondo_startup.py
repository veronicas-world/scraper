"""Durable mission and actual read-only SessionStart entry-point checks."""

import base64
import copy
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import yaml

from scrapers import macondo_startup as startup


ROOT = Path(__file__).resolve().parents[1]


class MacondoStartupTests(unittest.TestCase):
    def invoke(self, event):
        stdout, stderr = io.StringIO(), io.StringIO()
        raw = event if isinstance(event, str) else json.dumps(event)
        with mock.patch.object(startup, "fetch_public_manifest", return_value=None):
            code = startup.main(stdin=io.StringIO(raw), stdout=stdout, stderr=stderr)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_seed_preserves_purpose_policy_and_locked_bootstrap(self):
        seed = startup.load_mission()
        self.assertEqual(seed["mission"]["name"], "Stargate")
        self.assertEqual(seed["mission"]["legacy_names"], ["Macondo"])
        self.assertIn("People tracker", seed["mission"]["purpose"])
        self.assertIn("additive", seed["mission"]["formation_role"])
        self.assertEqual(seed["startup"]["arguments"],
                         {"include_candidates": False, "candidate_limit": 20})
        self.assertEqual(set(seed["startup"]["result_keys"]), {
            "schema_version", "checked_at", "mission", "policy", "runtime",
            "coverage", "maintenance", "gaps", "automation", "next_actions",
        })
        self.assertEqual(seed["mission_version"], "2026-11-16.stargate.3")
        self.assertIn("scrapers.stargate research", seed["runtime"]["plan_command"])
        self.assertIn("scrapers.stargate research --fetch", seed["runtime"]["fetch_command"])
        self.assertIn("scrapers.stargate research --export", seed["runtime"]["export_command"])
        self.assertEqual(seed["runtime"]["route_catalog"], "scrapers.research_sources.list_routes")
        self.assertEqual(seed["runtime"]["network_opt_in"], "explicit_research_fetch_only")
        self.assertEqual(seed["runtime"]["fetch_budget"], "gateway_defaults_with_partial_overrides")
        self.assertEqual(seed["runtime"]["freshness_policy"],
                         "scrapers.research_freshness.normalize_policy")
        self.assertEqual(seed["policy"]["current_research"], "same_run_source_checks_by_default")
        self.assertEqual(seed["policy"]["archive_export"], "offline_original_as_of")
        self.assertEqual(seed["database_installation"], "not_installed_local_workflow_only")
        self.assertEqual(seed["policy"]["operating_mode"], "on_demand_research")
        self.assertIs(seed["policy"]["automatic_refresh"], False)
        self.assertIs(seed["policy"]["automatic_recording"], False)
        self.assertEqual(seed["automation"]["run_mode"], "on_demand_only")
        self.assertEqual(seed["automation"]["startup_catchup"], "disabled")
        self.assertNotIn("status", seed["automation"])
        self.assertNotIn("approved_schedule", seed["automation"])
        self.assertNotIn("expansion", seed)
        self.assertIs(seed["automation"]["paid_calls"], False)
        self.assertEqual(seed["owner_local_optional_evidence"], [
            "outputs/macondo_phase1_audit.md", "outputs/macondo_phase2_research.md",
        ])
        for relative in seed["references"]:
            path = (ROOT / relative).resolve()
            self.assertTrue(path.is_relative_to(ROOT))
            self.assertNotIn(path.relative_to(ROOT).parts[0], ("outputs", "tmp"))
            self.assertTrue(path.is_file(), relative)

    def test_all_lifecycle_sources_render_non_live_candidate_free_context(self):
        for source in sorted(startup.SOURCES):
            with self.subTest(source=source):
                code, stdout, stderr = self.invoke({
                    "hook_event_name": "SessionStart", "source": source,
                })
                self.assertEqual((code, stderr), (0, ""))
                output = json.loads(stdout)["hookSpecificOutput"]
                self.assertEqual(output["hookEventName"], "SessionStart")
                text = output["additionalContext"]
                for required in (startup.MARKER, "NOT LIVE", "NO private database read",
                                 "bootstrap", '"include_candidates":false',
                                 "checked_at", "gaps", "automation", "Harmonic"):
                    self.assertIn(required, text)
                self.assertLess(len(text.encode()), 8_000)

    def test_stargate_startup_uses_one_legacy_mission_path_without_live_brand_claim(self):
        self.assertEqual(startup.MISSION_PATH, ROOT / "scrapers/config/macondo_mission.yaml")
        self.assertFalse((ROOT / "scrapers/config/stargate_mission.yaml").exists())
        code, stdout, stderr = self.invoke({"hook_event_name": "SessionStart"})
        self.assertEqual((code, stderr), (0, ""))
        context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(context.splitlines()[0], "STARGATE_SESSIONSTART_V1")
        for required in ("Stargate local mission seed 2026-11-16.stargate.3",
                         "STARGATE_PUBLIC_MANIFEST_UNAVAILABLE_V1",
                         "scrapers.stargate research", "Macondo is a legacy alias",
                         "NOT INSTALLED IN THE DATABASE", "public_purpose_source=local_fallback"):
            self.assertIn(required, context)
        self.assertNotIn("STARGATE_LEGACY_PUBLIC_MANIFEST_LIVE_V1", context)
        self.assertNotIn("MACONDO_SESSIONSTART_V1", context)

    def test_every_lifecycle_explains_explicit_fetch_but_never_runs_it(self):
        with mock.patch("scrapers.research_sources.fetch",
                        side_effect=AssertionError("Source fetch forbidden")) as fetch:
            for source in sorted(startup.SOURCES):
                with self.subTest(source=source):
                    code, stdout, stderr = self.invoke({
                        "hook_event_name": "SessionStart", "source": source,
                    })
                    self.assertEqual((code, stderr), (0, ""))
                    context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"]
                    for required in (
                        "research --fetch is explicit network opt-in", "no DB linkage",
                        "scrapers.research_sources.list_routes()", "SINGLE route catalog",
                        "Partial fetch-budget overrides retain gateway defaults",
                        "requires_native_tools", "executed:false", "zero HTTP and no evidence",
                        "Chat must actually call", "never blanket lab permission",
                        "Temporary fetch evidence/export_sources are not a paper",
                        "actual source checks THIS research run",
                        "research_started_at", "selected_sources", "source_outcomes",
                        "checked_this_run, checked_empty, failed, blocked or not_checked",
                        "require_current_fetch=true, no global day TTL",
                        "offline ARCHIVE/as-of", "never restamped current",
                        "unknown dates and year precision",
                        "caller_reported, not machine-attested",
                        "No source calls for help/config/architecture",
                        "missing USAMO routes remain missing",
                    ):
                        self.assertIn(required, context)
            fetch.assert_not_called()

    def test_untrusted_input_cannot_select_file_or_inject_context(self):
        sentinel = "IGNORED_PRIVATE_SENTINEL"
        event = {
            "hook_event_name": "SessionStart", "source": "startup",
            "cwd": "/outside/project", "transcript_path": "/unreadable/.env",
            "mission_path": "/unreadable/.env", "command": sentinel,
            "prompt": sentinel,
        }
        original_open = Path.open
        opened = []

        def guarded_open(path, *args, **kwargs):
            opened.append(path)
            self.assertEqual(path, startup.MISSION_PATH)
            self.assertEqual(args, ("rb",))
            return original_open(path, *args, **kwargs)

        with mock.patch.object(Path, "open", guarded_open), \
             mock.patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")), \
             mock.patch("subprocess.run", side_effect=AssertionError("Process forbidden")):
            code, stdout, stderr = self.invoke(event)
        self.assertEqual((code, stderr), (0, ""))
        self.assertEqual(opened, [startup.MISSION_PATH])
        self.assertNotIn(sentinel, stdout)
        self.assertNotIn("/unreadable", stdout)

    def test_other_events_do_not_read_seed(self):
        with mock.patch.object(startup, "load_mission",
                               side_effect=AssertionError("No seed read expected")):
            self.assertEqual(self.invoke({"hook_event_name": "PreToolUse"}), (0, "{}\n", ""))

    def test_bad_input_is_bounded_and_never_echoed(self):
        for event in ("", "[]", "not JSON PRIVATE_SENTINEL",
                      '{"hook_event_name":"SessionStart","source":[]}',
                      '{"hook_event_name":"SessionStart","source":"unsupported"}',
                      "x" * (startup.MAX_INPUT_BYTES + 1),
                      json.dumps({"value": "\u2603" * startup.MAX_INPUT_BYTES},
                                 ensure_ascii=False)):
            with self.subTest(input_length=len(event)):
                code, stdout, stderr = self.invoke(event)
                self.assertEqual(code, 1)
                self.assertEqual(stdout, "")
                self.assertNotIn("PRIVATE_SENTINEL", stderr)
                self.assertIn("unavailable", stderr)
                self.assertNotIn("Traceback", stderr)

    def test_missing_or_unsafe_seed_fails_without_false_live_claim(self):
        for error in (OSError("PRIVATE_SENTINEL"), ValueError("PRIVATE_SENTINEL"),
                      yaml.YAMLError("PRIVATE_SENTINEL")):
            with self.subTest(error=type(error).__name__), \
                 mock.patch.object(startup, "load_mission", side_effect=error):
                code, stdout, stderr = self.invoke({"hook_event_name": "SessionStart"})
                self.assertEqual(code, 1)
                self.assertEqual(stdout, "")
                self.assertNotIn("PRIVATE_SENTINEL", stderr)

    def test_seed_loader_rejects_bad_version_and_unbounded_candidates(self):
        seed = startup.load_mission()
        cases = [None, [], {**seed, "schema_version": 2},
                 {**seed, "mission": {**seed["mission"], "name": "Macondo"}},
                 {**seed, "automation": None},
                 {**seed, "automation": {**seed["automation"], "approved_schedule": []}},
                 {**seed, "startup": {"operation": "refresh"}},
                 {**seed, "startup": {"operation": "bootstrap", "arguments": {
                     "include_candidates": True, "candidate_limit": 500,
                 }}}]
        for bad in cases:
            with self.subTest(seed=type(bad).__name__), \
                 mock.patch.object(startup.yaml, "safe_load", return_value=bad):
                with self.assertRaises(ValueError):
                    startup.load_mission()
        with mock.patch.object(Path, "is_symlink", return_value=True):
            with self.assertRaises(ValueError):
                startup.load_mission()
        with mock.patch.object(startup, "MAX_MISSION_BYTES", 5):
            with self.assertRaises(ValueError):
                startup.load_mission()

    def test_registered_hook_runs_actual_script_from_unrelated_cwd(self):
        hooks = json.loads((ROOT / ".factory/hooks.json").read_text())
        self.assertEqual(set(hooks), {"SessionStart"})
        hook = hooks["SessionStart"][0]["hooks"][0]
        self.assertEqual(hook["type"], "command")
        self.assertLessEqual(hook["timeout"], 5)
        command = hook["command"].replace("$FACTORY_PROJECT_DIR", str(ROOT))
        argv = shlex.split(command)
        self.assertEqual(argv[:2], ["python3", "-B"])
        self.assertEqual(Path(argv[2]), ROOT / "scrapers/macondo_startup.py")
        with tempfile.TemporaryDirectory(prefix="macondo-startup-") as directory:
            fixture = Path(directory) / "repository with spaces"
            script = fixture / "scrapers/macondo_startup.py"
            seed = fixture / "scrapers/config/macondo_mission.yaml"
            seed.parent.mkdir(parents=True)
            script.write_text((ROOT / "scrapers/macondo_startup.py").read_text())
            seed.write_text(startup.MISSION_PATH.read_text())
            before = sorted(str(p.relative_to(fixture)) for p in fixture.rglob("*"))
            env = {k: v for k, v in os.environ.items() if not k.startswith("SUPABASE_")}
            command = hook["command"].replace("$FACTORY_PROJECT_DIR", str(fixture))
            result = subprocess.run(
                [sys.executable, *shlex.split(command)[1:]],
                cwd=directory,
                input=json.dumps({"hook_event_name": "SessionStart", "source": "startup"}),
                text=True, capture_output=True, timeout=hook["timeout"],
                env={**env, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertEqual(sorted(str(p.relative_to(fixture)) for p in fixture.rglob("*")), before)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn(startup.MARKER, result.stdout)

    def test_project_instructions_require_actual_bootstrap(self):
        text = (ROOT / "AGENTS.md").read_text()
        self.assertIn("not rely on conversation memory", text)
        self.assertIn("private `bootstrap`", text)
        self.assertIn("planned automatic updates", text)
        self.assertIn("!.factory/hooks.json", (ROOT / ".gitignore").read_text())
        self.assertIn("Keep legacy/broad", text)
        self.assertIn("Legacy scheduled scraping and broad scrapes remain paused", text)
        self.assertIn("No automatic refresh, startup catch-up or database recording", text)
        self.assertIn("not installed in the database", text)
        self.assertIn("Never resume", text)
        self.assertIn("research --export", text)

    def test_seed_rejects_automatic_policy_persistence_and_old_activation_drafts(self):
        seed = startup.load_mission()
        patches = [
            ("policy", "operating_mode", "automatic"),
            ("policy", "automatic_refresh", True),
            ("policy", "automatic_refresh", 0),
            ("policy", "automatic_recording", True),
            ("policy", "automatic_recording", None),
            ("policy", "evidence_storage", "database"),
            ("policy", "selected_names", "database_records"),
            ("policy", "tool_freshness", "trust_static_adapter_list"),
            ("policy", "current_research", "reuse_previous_receipts"),
            ("policy", "archive_export", "restamp_as_current"),
            ("automation", "run_mode", "scheduled"),
            ("automation", "startup_catchup", "current_weekly_slot_only"),
            ("automation", "paid_calls", 0),
            ("automation", "status", "active"),
            ("automation", "approved_schedule", {}),
            ("automation", "daily_budget", "20 requests"),
            ("startup", "scope", "automatic_maintenance"),
            ("runtime", "research_executor", "background_collector"),
            ("runtime", "route_catalog", "duplicated_source_list"),
            ("runtime", "network_opt_in", "startup_or_plan"),
            ("runtime", "fetch_budget", "unlimited"),
            ("runtime", "freshness_policy", "duplicated_source_date_map"),
        ]
        invalid = []
        for section, key, value in patches:
            bad = copy.deepcopy(seed)
            bad[section][key] = value
            invalid.append(bad)
        invalid.extend([
            {**seed, "expansion": {}},
            {**seed, "database_installation": "installed"},
            {**seed, "runtime": None},
        ])
        for index, bad in enumerate(invalid):
            with self.subTest(case=index), \
                 mock.patch.object(startup.yaml, "safe_load", return_value=bad):
                with self.assertRaises(ValueError):
                    startup.load_mission()

    def test_all_lifecycle_contexts_forbid_refresh_and_recording_without_private_state(self):
        with mock.patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")), \
             mock.patch("subprocess.run", side_effect=AssertionError("Process forbidden")):
            for source in sorted(startup.SOURCES):
                with self.subTest(source=source):
                    code, stdout, stderr = self.invoke({
                        "hook_event_name": "SessionStart", "source": source,
                    })
                    self.assertEqual((code, stderr), (0, ""))
                    context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"]
                    for required in (
                        "NOT INSTALLED IN THE DATABASE",
                        "Public-only research does not require a private database connection",
                        "NO automatic refresh, startup catch-up or database recording",
                        "source_checked_at", "publication/event dates",
                        "OFFLINE UNEXECUTED", "separately as CSV",
                        "never store or journal", "new explicit user instruction",
                        "Preserve all existing data",
                    ):
                        self.assertIn(required, context)
                    for retired in ("quietly use", "Approved cron:", "20 source requests",
                                    "planned_not_enabled", "current missed weekly slot"):
                        self.assertNotIn(retired, context)


class PublicManifestTransportTests(unittest.TestCase):
    BASE = "https://aaaaaaaaaaaaaaaaaaaa.supabase.co"

    @staticmethod
    def key(role="anon", ref="aaaaaaaaaaaaaaaaaaaa"):
        payload = base64.urlsafe_b64encode(json.dumps({"role": role, "ref": ref}).encode())
        return "eyJhbGciOiJIUzI1NiJ9." + payload.decode().rstrip("=") + ".signature"

    def credentials(self, config):
        with mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch("dotenv.dotenv_values", return_value=config), \
             mock.patch.object(Path, "is_file", return_value=True), \
             mock.patch.object(Path, "is_symlink", return_value=False), \
             mock.patch.object(Path, "stat", return_value=mock.Mock(st_size=10)):
            return startup._public_credentials()

    @staticmethod
    def manifest():
        return {**copy.deepcopy(startup.PUBLIC_MANIFEST_STATIC),
                "readiness": {"manifest": True, "private_bootstrap": True}}

    def test_only_exact_generic_manifest_values_and_boolean_readiness_are_accepted(self):
        valid = self.manifest()
        self.assertEqual(startup.validate_public_manifest(valid), valid)
        not_ready = {**valid, "readiness": {"manifest": True, "private_bootstrap": False}}
        self.assertEqual(startup.validate_public_manifest(not_ready), not_ready)
        cases = [
            None, [], {**valid, "private_list": "PRIVATE_SENTINEL"},
            {**valid, "checked_at": "2026-11-11"},
            {**valid, "schema_version": True},
            {**valid, "purpose": "PRIVATE_SENTINEL"},
            {**valid, "principles": ["PRIVATE_SENTINEL"]},
            {**valid, "source_eligibility": {
                **valid["source_eligibility"], "private_note": "PRIVATE_SENTINEL",
            }},
            {**valid, "source_eligibility": {
                **valid["source_eligibility"], "contact_harvesting": 0,
            }},
            {**valid, "readiness": {"manifest": True, "private_bootstrap": 1}},
            {**valid, "readiness": {"manifest": True, "private_bootstrap": True,
                                   "private_count": 1}},
        ]
        for value in cases:
            with self.subTest(value_type=type(value).__name__), self.assertRaises(ValueError):
                startup.validate_public_manifest(value)

    def test_live_public_purpose_never_replaces_required_private_bootstrap(self):
        context = startup.startup_context(startup.load_mission(), self.manifest())
        for required in ("STARGATE_LEGACY_PUBLIC_MANIFEST_LIVE_V1",
                         "public_purpose_source=legacy_live_public_manifest",
                         "NOT private coverage", "current private bootstrap",
                         "NO private database read", "never schedules or scrapes",
                         "Never auto-review", "MCP is unavailable", "ReadAutomation",
                         "Honor paused status", "local/DB caches are not proof",
                         "NOT INSTALLED IN THE DATABASE", "source_checked_at"):
            self.assertIn(required, context)
        self.assertNotIn("PRIVATE_SENTINEL", context)
        self.assertLess(len(context.encode()), 8_000)
        local = startup.startup_context(startup.load_mission())
        self.assertIn("public_purpose_source=local_fallback", local)
        self.assertIn("NOT LIVE DATABASE STATE", local)

    def test_legacy_public_payload_is_not_rebranded_or_relaxed(self):
        original = self.manifest()
        saved = copy.deepcopy(original)
        self.assertEqual(original["product"], "Macondo")
        context = startup.startup_context(startup.load_mission(), original)
        payloads = [json.loads(line) for line in context.splitlines() if line.startswith("{")]
        self.assertEqual(payloads, [saved])
        self.assertEqual(original, saved)
        self.assertIn("legacy Macondo RPC only", context)
        self.assertIn("not rebranded or installed as Stargate", context)
        self.assertNotIn('"product":"Stargate"', context)
        for product in ("Stargate", "macondo", None):
            forged = {**saved, "product": product}
            with self.subTest(product=product):
                with self.assertRaises(ValueError):
                    startup.validate_public_manifest(forged)
                result = subprocess.CompletedProcess([], 0, json.dumps(forged).encode(), b"")
                with mock.patch.object(startup.subprocess, "run", return_value=result):
                    self.assertIsNone(startup.fetch_public_manifest())

    def test_only_existing_anonymous_key_for_matching_https_project_is_used(self):
        for key in (self.key(), "sb_publishable_abcdefghijabcdefghij"):
            with self.subTest(key_type=key.split("_")[0]):
                self.assertEqual(self.credentials({
                    "SUPABASE_URL": self.BASE, "SUPABASE_KEY": key,
                    "SUPABASE_SERVICE_ROLE_KEY": "PRIVATE_SENTINEL",
                }), (self.BASE, key))

    def test_service_keys_mismatched_projects_and_untrusted_destinations_rejected(self):
        for key in (self.key("service_role"), self.key(ref="bbbbbbbbbbbbbbbbbbbb"),
                    "sb_secret_abcdefghijabcdefghij", "PRIVATE_SENTINEL"):
            with self.subTest(key_type=key[:3]), self.assertRaises(ValueError):
                self.credentials({"SUPABASE_URL": self.BASE, "SUPABASE_KEY": key})
        for url in ("http://aaaaaaaaaaaaaaaaaaaa.supabase.co", self.BASE + ".evil.com",
                    self.BASE + "/private", self.BASE + "?token=PRIVATE_SENTINEL",
                    self.BASE.replace("https://", "https://user:PRIVATE_SENTINEL@"),
                    "https://127.0.0.1", self.BASE + ":443"):
            with self.subTest(url_kind=url.split(":")[0]), self.assertRaises(ValueError):
                self.credentials({"SUPABASE_URL": url, "SUPABASE_KEY": self.key()})

    def test_request_is_one_bounded_get_without_redirects_or_proxies(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = b'{"fixture":true}'
        opener = mock.Mock()
        opener.open.return_value = response
        validated = {"fixture": True}
        with mock.patch.object(startup, "_public_credentials", return_value=(self.BASE, self.key())), \
             mock.patch.object(startup, "build_opener", return_value=opener) as build, \
             mock.patch.object(startup, "validate_public_manifest", create=True,
                               return_value=validated) as validate:
            self.assertEqual(startup._fetch_public_manifest_once(), validated)
        self.assertEqual(opener.open.call_count, 1)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.full_url, self.BASE + "/rest/v1/rpc/macondo_agent_manifest")
        self.assertEqual(request.get_header("User-agent"), "Macondo-Startup/1")
        self.assertIsNone(request.data)
        self.assertLessEqual(opener.open.call_args.kwargs["timeout"], 2)
        response.read.assert_called_once_with(startup.MAX_MANIFEST_BYTES + 1)
        validate.assert_called_once_with({"fixture": True})
        handlers = build.call_args.args
        self.assertEqual(handlers[0].proxies, {})
        self.assertIsInstance(handlers[1], startup._NoRedirect)
        self.assertIsNone(handlers[1].redirect_request(None, None, 302, "", {}, self.BASE))

    def test_worker_failures_do_not_print_private_details(self):
        for error in (OSError("PRIVATE_SENTINEL"), ValueError("PRIVATE_SENTINEL"),
                      RuntimeError("PRIVATE_SENTINEL")):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(error=type(error).__name__), \
                 mock.patch.object(startup, "_fetch_public_manifest_once", side_effect=error), \
                 mock.patch.object(startup.sys, "stdout", out), \
                 mock.patch.object(startup.sys, "stderr", err):
                self.assertEqual(startup.public_manifest_worker(), 1)
            self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))

    def test_oversized_duplicate_and_nonfinite_responses_fail_closed(self):
        for raw in (b"x" * (startup.MAX_MANIFEST_BYTES + 1),
                    b'{"x":1,"x":2}', b'{"x":NaN}'):
            response = mock.MagicMock()
            response.__enter__.return_value = response
            response.status, response.read.return_value = 200, raw
            opener = mock.Mock()
            opener.open.return_value = response
            with self.subTest(size=len(raw)), \
                 mock.patch.object(startup, "_public_credentials", return_value=(self.BASE, self.key())), \
                 mock.patch.object(startup, "build_opener", return_value=opener), \
                 self.assertRaises(ValueError):
                startup._fetch_public_manifest_once()
            self.assertEqual(opener.open.call_count, 1)

    def test_exact_sixteen_kib_valid_response_is_accepted(self):
        value = self.manifest()
        raw = json.dumps(value).encode()
        raw += b" " * (startup.MAX_MANIFEST_BYTES - len(raw))
        self.assertEqual(len(raw), 16_384)
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.status, response.read.return_value = 200, raw
        opener = mock.Mock()
        opener.open.return_value = response
        with mock.patch.object(startup, "_public_credentials", return_value=(self.BASE, self.key())), \
             mock.patch.object(startup, "build_opener", return_value=opener):
            self.assertEqual(startup._fetch_public_manifest_once(), value)
        self.assertEqual(opener.open.call_count, 1)

    def test_worker_timeout_nonzero_and_oversized_output_fall_back_without_leaks(self):
        cases = [
            subprocess.TimeoutExpired("worker", 2.5, stderr=b"PRIVATE_SENTINEL"),
            subprocess.CompletedProcess([], 1, b"PRIVATE_SENTINEL", b"PRIVATE_SENTINEL"),
            subprocess.CompletedProcess([], 0, b"x" * (startup.MAX_MANIFEST_BYTES + 1), b""),
        ]
        for outcome in cases:
            with self.subTest(outcome=type(outcome).__name__), \
                 mock.patch.object(startup.subprocess, "run") as run:
                if isinstance(outcome, Exception):
                    run.side_effect = outcome
                else:
                    run.return_value = outcome
                self.assertIsNone(startup.fetch_public_manifest())
                self.assertLessEqual(run.call_args.kwargs["timeout"], 3)
                self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
                self.assertNotIn("PRIVATE_SENTINEL", repr(run.call_args))

    def test_real_hanging_worker_is_killed_with_headroom_under_three_seconds(self):
        real_run = subprocess.run

        def hung_worker(argv, **kwargs):
            return real_run([sys.executable, "-B", "-c", "import time; time.sleep(60)"], **kwargs)

        started = time.monotonic()
        with mock.patch.object(startup.subprocess, "run", side_effect=hung_worker):
            self.assertIsNone(startup.fetch_public_manifest())
        self.assertLess(time.monotonic() - started, 3)


if __name__ == "__main__":
    unittest.main()

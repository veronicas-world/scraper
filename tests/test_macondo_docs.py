"""Offline checks for the assistant-facing operating guide and examples."""

import contextlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import tempfile
import unittest
from unittest import mock

from scrapers.macondo import main, parser
from scrapers.stargate import main as stargate_main


ROOT = Path(__file__).resolve().parents[1]
DOCS = (
    ROOT / "docs" / "macondo.md",
    ROOT / "docs" / "macondo_startup.md",
    ROOT / "docs" / "macondo_sources.md",
    ROOT / "docs" / "macondo_catalog.md",
    ROOT / "docs" / "macondo_find.md",
    ROOT / "docs" / "macondo_adapter_contract.md",
)
LINK_DOCS = (*DOCS, ROOT / "README.md", ROOT / "docs/macondo_maintenance.md")
FRESHNESS_GUIDANCE = (
    "this research run", "freshness_context", "archive/as-of",
    "original dates retained", "restamped current", "year precision",
    "caller-reported", "not machine-attested", "stored-count reads", "no global day TTL",
)
PERSON_ID = "00000000-0000-4000-8000-000000000001"
GLOBAL_FLAGS = {"--json", "--via-factory", "--sql-plan"}


class MacondoDocsTests(unittest.TestCase):
    def test_local_markdown_links_exist(self):
        for path in LINK_DOCS:
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", path.read_text()):
                if "://" in target or target.startswith("#"):
                    continue
                with self.subTest(file=path.name, target=target):
                    resolved = (path.parent / target.split("#", 1)[0]).resolve()
                    self.assertTrue(resolved.is_relative_to(ROOT))
                    self.assertNotIn(resolved.relative_to(ROOT).parts[0], ("outputs", "tmp"),
                                     "Owner-local evidence must be labeled optional, not a repo link.")
                    self.assertTrue(resolved.is_file())

    def test_fenced_cli_examples_match_actual_parser(self):
        count = 0
        canonical_count = 0
        for path in (*DOCS, ROOT / "README.md"):
            for block in re.findall(r"```bash\n(.*?)```", path.read_text(), re.S):
                for line in block.replace("\\\n", " ").splitlines():
                    line = line.strip()
                    if not line.startswith(("python3 -m scrapers.macondo ",
                                            "python3 -m scrapers.stargate ")):
                        continue
                    argv = shlex.split(line)[3:]
                    argv = [value for value in argv if value not in GLOBAL_FLAGS]
                    with self.subTest(command=line), contextlib.redirect_stdout(io.StringIO()):
                        if "--help" in argv:
                            with self.assertRaises(SystemExit) as caught:
                                parser().parse_args(argv)
                            self.assertEqual(caught.exception.code, 0)
                        else:
                            parser().parse_args(argv)
                    count += 1
                    canonical_count += line.startswith("python3 -m scrapers.stargate ")
        self.assertGreaterEqual(count, 15)
        self.assertGreaterEqual(canonical_count, 10)

    def test_actual_offline_entry_points_cannot_contact_network(self):
        commands = (
            ["status", "--offline", "--json"],
            ["catalog", "--kind", "school", "--limit", "30", "--json"],
            ["refresh", "--person", PERSON_ID, "--source", "github",
             "--max-requests", "5", "--max-items", "10", "--json"],
        )
        with mock.patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")) as connect, \
             mock.patch("scrapers.scouting_service.EvidenceReader.read",
                        side_effect=AssertionError("Database read forbidden")) as read:
            for command in commands:
                output = io.StringIO()
                with self.subTest(command=command):
                    self.assertEqual(main(command, stdout=output), 0)
                    result = json.loads(output.getvalue())
                    self.assertEqual(result["provider_requests"], 0)
                    self.assertEqual(result.get("database_requests", 0), 0)
                    self.assertEqual(result.get("writes", 0), 0)
            connect.assert_not_called()
            read.assert_not_called()

    def test_private_plan_is_not_reported_as_execution(self):
        output = io.StringIO()
        with mock.patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")) as connect:
            self.assertEqual(main(["lists", "create", "Documentation fixture",
                                   "--via-factory", "--json"], stdout=output), 0)
            result = json.loads(output.getvalue())
            self.assertEqual(result["status"], "requires_factory_execution")
            self.assertEqual(result["database_requests"], 0)
            self.assertIn("macondo_chat_operation", result["sql"])
            connect.assert_not_called()

    def test_current_workflow_documents_on_demand_without_automatic_recording(self):
        paths = (ROOT / "AGENTS.md", ROOT / "README.md",
                 ROOT / "docs/macondo.md", ROOT / "docs/macondo_startup.md",
                 ROOT / "docs/macondo_find.md")
        for path in paths:
            text = path.read_text()
            with self.subTest(file=path.name):
                self.assertIn("research --", text)
                self.assertIn("source_checked_at", text)
                self.assertIn("pdf-document", text)
                self.assertRegex(text, r"(?i)no automatic (?:refresh|catch-up)")
                normalized = " ".join(text.split()).lower()
                self.assertTrue(re.search(
                    r"(?:not (?:a )?database (?:save|record)|"
                    r"no (?:automatic refresh, startup catch-up or )?"
                    r"database (?:record|fact))", normalized),
                    f"{path.name} must explicitly prohibit research-time DB recording")
        for path in (ROOT / "docs/macondo_find.md", ROOT / "docs/macondo_maintenance.md"):
            with self.subTest(history=path.name):
                self.assertIn("PAUSED historical", path.read_text())
        sources = (ROOT / "docs/macondo_sources.md").read_text()
        for term in ("macondo_on_demand_tool_audit.md", "November 11",
                     "live credentials", "current quota", "officially supported",
                     "old OpenAlex price/free-window"):
            self.assertIn(term, sources)

    def test_local_personal_routing_when_present_matches_current_workflow(self):
        if os.environ.get("STARGATE_TEST_PERSONAL_ROUTING") != "1":
            self.skipTest("Optional installation integration: set STARGATE_TEST_PERSONAL_ROUTING=1.")
        path = Path.home() / ".factory/AGENTS.md"
        self.assertTrue(path.is_file(), "The opted-in installation must supply personal routing.")
        routing = path.read_text()
        self.assertIn("Public-only research", routing)
        self.assertIn("No automatic refresh", routing)
        self.assertIn("not installed in the database", routing)
        self.assertIn("do not redirect unrelated chats", routing)
        self.assertIn("Stargate (legacy Macondo)", routing)
        self.assertIn("python3 -m scrapers.stargate", routing)
        self.assertIn("never relabel it as live Stargate", routing)
        self.assertIn("research --fetch", routing)
        self.assertIn("requires_native_tools", routing)
        normalized = " ".join(routing.split())
        for required in FRESHNESS_GUIDANCE:
            self.assertIn(required, normalized)

    def test_current_docs_separate_old_database_policy_from_native_job_status(self):
        for path in (ROOT / "docs/macondo_startup.md", ROOT / "docs/macondo.md"):
            with self.subTest(file=path.name):
                text = path.read_text()
                self.assertIn("2026-11-12T17:22:49.155Z", text)
                self.assertIn("ReadAutomation", text)
                self.assertIn("old", text)
                self.assertIn("not installed in the", text)
                self.assertIn("macondo_automation_pause_20261112T172249155Z.json", text)
                self.assertIn("Stargate weekly refresh and coverage review", text)
                self.assertIn("stargate_automation_rename_20261112T183147091Z.json", text)

    def test_active_docs_use_stargate_and_explain_legacy_compatibility(self):
        paths = (ROOT / "AGENTS.md", ROOT / "README.md",
                 ROOT / "docs/macondo.md", ROOT / "docs/macondo_startup.md",
                 ROOT / "docs/macondo_sources.md", ROOT / "docs/macondo_find.md",
                 ROOT / "docs/macondo_maintenance.md", ROOT / "docs/macondo_catalog.md",
                 ROOT / "docs/macondo_adapter_contract.md")
        for path in paths:
            with self.subTest(file=path.name):
                text = path.read_text()
                self.assertIn("Stargate", text.splitlines()[0] if path.name != "AGENTS.md"
                              else text.split("## ", 1)[1].splitlines()[0])
                self.assertRegex(text.lower(), r"legacy|compatib")
        sources = (ROOT / "docs/macondo_sources.md").read_text()
        for protocol in ("Macondo-public-metadata/1.0", "Macondo-public-metadata/2.0",
                         "MacondoPublicArtifacts"):
            self.assertIn(protocol, sources)
        guide = (ROOT / "docs/macondo.md").read_text()
        for schema in ("stargate.research.v1", "macondo.research.v1", "macondo.v1"):
            self.assertIn(schema, guide)

    def test_actual_research_plan_never_constructs_database_or_calls_provider(self):
        output = io.StringIO()
        with mock.patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")), \
             mock.patch("scrapers.macondo.ScoutingService",
                        side_effect=AssertionError("Database service forbidden")) as service, \
             mock.patch("scrapers.providers.execute_refresh",
                        side_effect=AssertionError("Provider execution forbidden")) as refresh, \
             mock.patch("scrapers.research_sources.fetch",
                        side_effect=AssertionError("Gateway fetch forbidden")) as fetch:
            self.assertIs(stargate_main, main)
            self.assertEqual(stargate_main(["research", "--query", "robotics research", "--json"],
                                          stdout=output), 0)
            result = json.loads(output.getvalue())
            self.assertEqual(result["provider_requests"], 0)
            self.assertEqual(result.get("database_requests", 0), 0)
            self.assertEqual(result.get("writes", 0), 0)
            context = result["freshness_context"]
            self.assertEqual(context["mode"], "current")
            self.assertEqual(context["scope"], "robotics research")
            self.assertEqual(context["policy"], {
                "require_current_fetch": True, "date_basis": None, "since": None, "until": None,
            })
            self.assertEqual({row["source"] for row in context["source_outcomes"]},
                             set(context["selected_sources"]))
            for row in context["source_outcomes"]:
                self.assertEqual(row["status"], "not_checked")
                self.assertEqual(row["source_ids"], [])
                self.assertTrue(row["reason"])
            service.assert_not_called()
            refresh.assert_not_called()
            fetch.assert_not_called()

    def test_active_guides_explain_fetch_catalog_and_unexecuted_native_handoffs(self):
        paths = (ROOT / "AGENTS.md", ROOT / "README.md", ROOT / "docs/macondo.md",
                 ROOT / "docs/macondo_startup.md", ROOT / "docs/macondo_sources.md",
                 ROOT / "docs/macondo_find.md", ROOT / "docs/macondo_catalog.md")
        for path in paths:
            with self.subTest(file=path.name):
                normalized = " ".join(path.read_text().split())
                for required in ("research --fetch", "scrapers.research_sources.list_routes()",
                                 "requires_native_tools", "executed: false", "zero HTTP",
                                 "gateway defaults"):
                    self.assertIn(required, normalized)
        sources = (ROOT / "docs/macondo_sources.md").read_text()
        for required in ("not an all-source green", "42766303", "19:02 UTC",
                         "HTTP 429", "required existing key missing",
                         "10.64898", "2025 / 49th", "Selected live-verified routes",
                         "12 minutes 26 seconds", "valid empty",
                         "22 actual API requests", "not an MCP failure",
                         "Known-paper lookup now works; topic search remains rate-blocked",
                         "three 429s and one 200",
                         "CDL passed the actual gateway on November 13, 2026 UTC",
                         "04:57:21/24Z",
                         "not a global wildcard ban",
                         "stargate_sources_labs_programs_formation.md",
                         "stargate_connection_acceptance_matrix_20261112.md",
                         "stargate_core_gateway_verification_20261112.md",
                         "stargate_competition_research_20261112.md"):
            self.assertIn(required, sources)

    def test_route_catalog_drives_every_source_plan_without_network_or_database(self):
        from scrapers.research import plan_research
        from scrapers.research_sources import list_routes, normalize_budget

        with mock.patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")), \
             mock.patch("scrapers.macondo.ScoutingService",
                        side_effect=AssertionError("Database service forbidden")), \
             mock.patch("scrapers.research_sources.fetch",
                        side_effect=AssertionError("Gateway fetch forbidden")):
            catalog = list_routes()
            self.assertEqual(len({row["source"] for row in catalog}), len(catalog))
            defaults = normalize_budget()
            self.assertEqual(normalize_budget({"max_requests": 1}),
                             {**defaults, "max_requests": 1})
            for row in catalog:
                with self.subTest(source=row["source"]):
                    plan = plan_research("public research", sources=[row["source"]])
                    self.assertEqual(plan["routes"][0]["identifier_kinds"], row["identifier_kinds"])
                    self.assertEqual(plan["routes"][0]["execution"], row["execution"])
                    self.assertEqual(plan["execution"], "UNEXECUTED")
                    self.assertEqual(plan["provider_requests"], 0)
                    self.assertEqual(plan["database_requests"], 0)
                    self.assertEqual(plan["writes"], 0)

    def test_documented_native_fetch_is_a_real_unexecuted_cli_handoff(self):
        output = io.StringIO()
        with mock.patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")), \
             mock.patch("subprocess.run", side_effect=AssertionError("Process forbidden")), \
             mock.patch("scrapers.macondo.ScoutingService",
                        side_effect=AssertionError("Database service forbidden")):
            code = stargate_main([
                "research", "--fetch", "--source", "pubmed", "--identifier-kind", "topic",
                "--identifier", "public biomedical literature", "--max-requests", "1", "--json",
            ], stdout=output)
        result = json.loads(output.getvalue())
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "requires_native_tools")
        self.assertIs(result["executed"], False)
        self.assertIs(result["persistable"], False)
        self.assertEqual(result["persistence_mode"], "research")
        self.assertEqual(result["metrics"]["requests_used"], 0)
        self.assertEqual(result["evidence"], [])
        self.assertEqual(result["database_requests"], 0)
        self.assertEqual(result["writes"], 0)

    def test_guides_distinguish_current_run_checks_from_offline_archive(self):
        paths = (ROOT / "AGENTS.md", ROOT / "README.md", ROOT / "docs/macondo.md",
                 ROOT / "docs/macondo_startup.md", ROOT / "docs/macondo_sources.md",
                 ROOT / "docs/macondo_find.md")
        for path in paths:
            with self.subTest(file=str(path)):
                text = " ".join(path.read_text().split())
                for required in FRESHNESS_GUIDANCE:
                    self.assertIn(required, text)
        guide = " ".join((ROOT / "docs/macondo.md").read_text().split())
        for required in ("checked_this_run", "checked_empty", "failed", "blocked", "not_checked",
                         "historical_context", "No current evidence", "USAMO",
                         "not fixtures/robots alone", "cannot authenticate tool execution",
                         "not current today", "As of original research run: ORIGINAL_START",
                         "Exporting is not a new source check", "new plan/run",
                         "`source.checked_at` must not precede actual `content_retrieved_at`"):
            self.assertIn(required, guide)

    def test_old_bundle_cli_export_is_archive_and_preserves_original_dates(self):
        from tests.test_research import bundle

        old = bundle()  # Existing synthetic archive fixture, not new source evidence.
        with tempfile.TemporaryDirectory(prefix="stargate-archive-") as directory:
            input_path, output_path = Path(directory) / "old.json", Path(directory) / "paper.md"
            input_path.write_text(json.dumps(old))
            input_path.chmod(0o600)
            output = io.StringIO()
            with mock.patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")), \
                 mock.patch("scrapers.macondo.ScoutingService",
                            side_effect=AssertionError("Database forbidden")), \
                 mock.patch("scrapers.research_sources.fetch",
                            side_effect=AssertionError("Fetch forbidden")):
                self.assertEqual(stargate_main([
                    "research", "--export", "--input-file", str(input_path),
                    "--output-file", str(output_path), "--json",
                ], stdout=output), 0)
            paper = output_path.read_text()
            result = json.loads(output.getvalue())
        self.assertRegex(paper.lower(), r"archive\s*/\s*as-of")
        self.assertIn(old["sources"][0]["checked_at"], paper)
        self.assertIn(old["sources"][0]["published_at"], paper)
        self.assertEqual(result["provider_requests"], 0)
        self.assertEqual(result["database_requests"], 0)
        self.assertEqual(result["writes"], 0)

    def test_new_current_plan_cannot_relabel_old_unchecked_bundle_as_current(self):
        from scrapers.research import plan_research, render_markdown
        from scrapers.scouting_service import ServiceError
        from tests.test_research import bundle

        old = bundle()
        with mock.patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")), \
             mock.patch("scrapers.research_sources.fetch", side_effect=AssertionError("Fetch forbidden")):
            context = plan_research(old["question"], sources=["pubmed"])["freshness_context"]
            context["source_outcomes"] = [
                {"source": "pubmed", "status": "checked_this_run", "source_ids": ["S1"]},
            ]
            old["freshness_context"] = context
            with self.assertRaises(ServiceError):
                render_markdown(old)


if __name__ == "__main__":
    unittest.main()

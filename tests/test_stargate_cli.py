"""Canonical/legacy command parity; all child commands use only offline paths."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scrapers.macondo import main as legacy_main, parser
from scrapers.scouting_service import EvidenceReader, ScoutingService
from scrapers.stargate import main
from tests.test_research import bundle, current_bundle

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("scrapers.stargate", "scrapers.macondo")


class StargateCLITests(unittest.TestCase):
    def command(self, module, *args, expected=0):
        result = subprocess.run([sys.executable, "-B", "-m", module, *args],
                                cwd=str(ROOT), capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout

    def test_alias_is_same_implementation_and_help_uses_stargate(self):
        self.assertIs(main, legacy_main)
        self.assertEqual(parser().prog, "python3 -m scrapers.stargate")
        for module in MODULES:
            for args in [[], ["--help"], ["research", "--help"]]:
                help_text = self.command(module, *args)
                self.assertIn("scrapers.stargate", help_text)
                self.assertNotIn("Macondo:", help_text)

    def test_both_actual_module_plans_share_canonical_brand_and_schema(self):
        for module in MODULES:
            result = json.loads(self.command(
                module, "research", "--query", "Cancer research", "--source", "pubmed", "--json"))
            self.assertEqual(result["project"], "Stargate")
            self.assertEqual(result["title"], "Stargate research plan")
            self.assertEqual(result["research_schema"], "stargate.research.v1")
            self.assertEqual(result["schema_version"], "macondo.v1")  # Stable legacy transport ID.
            self.assertEqual(result["execution"], "UNEXECUTED")
            self.assertEqual(result["freshness_context"]["mode"], "current")
            self.assertEqual(result["freshness_context"]["selected_sources"], ["pubmed"])
            self.assertEqual(result["freshness_context"]["source_outcomes"][0]["status"], "not_checked")
            self.assertFalse(result["directory_first"]["required"])
            for key in ("database_requests", "provider_requests", "native_actions", "writes"):
                self.assertEqual(result[key], 0)

    def test_both_commands_export_both_bundle_schemas_with_explicit_names_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for module in MODULES:
                for schema in ("stargate.research.v1", "macondo.research.v1"):
                    for export_names in (False, True):
                        with self.subTest(module=module, schema=schema, names=export_names):
                            prefix = module + schema + str(export_names)
                            handoff = root / (prefix + ".json")
                            paper = root / (prefix + ".md")
                            names = root / (prefix + ".csv")
                            data = bundle()
                            data["schema_version"] = schema
                            handoff.write_text(json.dumps(data), encoding="utf-8")
                            handoff.chmod(0o600)
                            original_input = handoff.read_bytes()
                            args = ["research", "--export", "--input-file", str(handoff),
                                    "--output-file", str(paper), "--json"]
                            if export_names:
                                args.extend(["--names-file", str(names)])
                            result = json.loads(self.command(module, *args))
                            self.assertEqual(result["research_schema"], "stargate.research.v1")
                            self.assertEqual(result["project"], "Stargate")
                            self.assertEqual(result["status"], "exported")
                            self.assertEqual(paper.stat().st_mode & 0o777, 0o600)
                            self.assertIn("**Stargate research brief**", paper.read_text())
                            self.assertIn("Archive / as-of export", paper.read_text())
                            self.assertIn("checked: 2026-01-02T12:00:00Z", paper.read_text())
                            self.assertIn("[S1](#source-s1)", paper.read_text())
                            self.assertEqual(handoff.read_bytes(), original_input)
                            self.assertEqual(names.exists(), export_names)
                            self.assertEqual(result["selected_names_exported"], int(export_names))
                            if export_names:
                                self.assertEqual(names.stat().st_mode & 0o777, 0o600)
                            for key in ("database_requests", "provider_requests", "native_actions", "writes"):
                                self.assertEqual(result[key], 0)

    def test_both_actual_commands_enforce_current_run_citations_without_fetching(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for module in MODULES:
                for valid in (True, False):
                    data = current_bundle()
                    if not valid:
                        data["sources"][0].pop("freshness")
                    handoff = root / (module + str(valid) + ".json")
                    paper = handoff.with_suffix(".md")
                    handoff.write_text(json.dumps(data))
                    handoff.chmod(0o600)
                    before = handoff.read_bytes()
                    result = json.loads(self.command(
                        module, "research", "--export", "--input-file", str(handoff),
                        "--output-file", str(paper), "--json", expected=0 if valid else 2))
                    self.assertEqual(handoff.read_bytes(), before)
                    if valid:
                        self.assertIn("Current-answer context", paper.read_text())
                        self.assertIn("checked: 2026-01-02T12:00:01Z", paper.read_text())
                        for key in ("database_requests", "provider_requests", "native_actions", "writes"):
                            self.assertEqual(result[key], 0)
                    else:
                        self.assertEqual(result["status"], "invalid_input")
                        self.assertFalse(paper.exists())

    def test_invalid_bundle_schema_still_fails_before_export_for_both_commands(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            handoff = root / "bundle.json"
            data = bundle()
            data["schema_version"] = "unrelated.research.v1"
            handoff.write_text(json.dumps(data))
            handoff.chmod(0o600)
            for module in MODULES:
                paper = root / (module + ".md")
                result = json.loads(self.command(
                    module, "research", "--export", "--input-file", str(handoff),
                    "--output-file", str(paper), "--json", expected=2))
                self.assertEqual(result["status"], "invalid_input")
                self.assertIn("Stargate", result["message"])
                self.assertFalse(paper.exists())

    def test_actual_native_fetch_is_unexecuted_handoff_not_success_or_http(self):
        for module in MODULES:
            for source in ("pubmed", "web"):
                result = json.loads(self.command(
                    module, "research", "--fetch", "--source", source,
                    "--identifier-kind", "topic", "--identifier", "Cancer research",
                    "--json", expected=2))
                self.assertEqual(result["status"], "requires_native_tools")
                self.assertEqual(result["schema"], "stargate.source_evidence.v1")
                self.assertEqual(result["metrics"]["requests_used"], 0)
                self.assertEqual(result["native_actions"], 0)
                self.assertEqual(result["export_sources"], [])
                self.assertFalse(result["persistable"])

    def test_actual_gateway_holds_and_private_inputs_cannot_issue_http(self):
        for module in MODULES:
            for source in ("devpost", "product_hunt", "sbir_sttr", "linkedin", "contact_harvesting"):
                result = json.loads(self.command(
                    module, "research", "--fetch", "--source", source,
                    "--identifier-kind", "public_id", "--identifier", "example", "--json", expected=1))
                self.assertEqual(result["status"], "unavailable")
                self.assertEqual(result["metrics"]["requests_used"], 0)
                self.assertEqual(result["export_sources"], [])
                self.assertEqual(result["database_requests"], 0)
            for source in ("lab_roster_page", "program_directory_page", "company_formation_page"):
                result = json.loads(self.command(
                    module, "research", "--fetch", "--source", source,
                    "--identifier-kind", "public_url", "--identifier", "https://www.linkedin.com/in/example",
                    "--json", expected=1))
                self.assertEqual(result["status"], "not_permitted")
                self.assertEqual(result["metrics"]["requests_used"], 0)
                self.assertEqual(result["native_actions"], 0)
                self.assertEqual(result["export_sources"], [])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private_query.json"
            private_id = "11111111-1111-4111-8111-111111111111"
            path.write_text(json.dumps({"source": "crossref", "query": {
                "identifier_kind": "doi", "target": "10.1234/example", "person_id": private_id}}))
            path.chmod(0o600)
            result = json.loads(self.command(
                "scrapers.stargate", "research", "--fetch", "--input-file", str(path),
                "--json", expected=1))
            self.assertEqual(result["metrics"]["requests_used"], 0)
            self.assertEqual(result["export_sources"], [])
            self.assertNotIn(private_id, json.dumps(result))

    def test_safe_cli_error_and_professional_data_are_not_blanket_renamed(self):
        output = io.StringIO()
        with patch("scrapers.macondo.dispatch", side_effect=ImportError("do not expose")):
            self.assertEqual(main(["research", "--query", "Research", "--json"], stdout=output), 2)
        self.assertIn("Stargate module", json.loads(output.getvalue())["message"])
        service = Mock()
        service.search.return_value = {
            "status": "ok", "people": [{"name": "Macondo Researcher", "bio": "Macondo laboratory"}],
            "rpc": "macondo_chat_operation", "writes": 0,
        }
        output = io.StringIO()
        self.assertEqual(main(["search", "--json"], service=service, stdout=output), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["project"], "Stargate")
        self.assertEqual(result["people"][0]["name"], "Macondo Researcher")
        self.assertEqual(result["people"][0]["bio"], "Macondo laboratory")
        self.assertEqual(result["rpc"], "macondo_chat_operation")

    def test_offline_status_has_no_product_name_gate_or_database_read(self):
        service = ScoutingService(reader=EvidenceReader(config={}))
        output = io.StringIO()
        with patch.object(service.reader, "read", side_effect=AssertionError("No database request")):
            code = main(["status", "--offline", "--json"], service=service, stdout=output)
        result = json.loads(output.getvalue())
        self.assertEqual(code, 1)  # Deliberately no credentials configured.
        self.assertEqual(result["status"], "credentials_not_configured")
        self.assertEqual(result["project"], "Stargate")
        self.assertEqual(result["provider_requests"], 0)
        self.assertEqual(result["writes"], 0)


if __name__ == "__main__":
    unittest.main()

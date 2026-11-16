"""Explicit-fetch CLI boundaries with a synthetic gateway, never source HTTP."""
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from contextlib import ExitStack, redirect_stderr
from unittest.mock import Mock, patch

from scrapers.macondo import main
from scrapers.research import export_research
from scrapers.research_sources import list_routes
from scrapers.research_freshness import normalize_policy
from tests.test_research import bundle


class ResearchFetchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.output = self.root / "evidence.json"
        self.gateway = ModuleType("scrapers.research_sources")
        self.result = {
            "schema": "stargate.source_evidence.v1", "source": "crossref", "status": "observed",
            "persistable": False, "persistence_mode": "research",
            "started_at": "2026-01-02T12:00:00Z", "finished_at": "2026-01-02T12:00:01Z",
            "checked_at": "2026-01-02T12:00:01Z", "evidence": [{"title": "Synthetic study"}],
            "candidates": [], "metrics": {"requests_used": 2, "items_used": 1, "bytes_emitted": 100},
            "errors": [], "limitations": ["Synthetic test result, not a live retrieval."],
        }
        self.gateway.fetch = Mock(side_effect=lambda *args, **kwargs: copy.deepcopy(self.result))
        self.gateway.as_export_sources = Mock(return_value=bundle()["sources"])
        self.gateway.list_routes = Mock(return_value=list_routes())
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(sys.modules, {"scrapers.research_sources": self.gateway}))
        for target in [
            "scrapers.macondo.ScoutingService", "scrapers.scouting_service.EvidenceReader.read",
            "scrapers.scouting_service.EvidenceReader.write",
            "scrapers.scouting_service.ScoutingService._private_input",
            "scrapers.scouting_service.ScoutingService._store_call",
            "scrapers.scouting_service.factory_sql_plan", "scrapers.scouting_service._v2_plan",
            "scrapers.providers.execute_refresh", "urllib.request.urlopen",
        ]:
            stack.enter_context(patch(target, side_effect=AssertionError("Forbidden service/store/network")))

    def cli(self, *args, expected=0):
        output = io.StringIO()
        code = main(["research", *args, "--json"], stdout=output)
        result = json.loads(output.getvalue())
        self.assertEqual(code, expected, result)
        return result

    def direct(self, *extra, expected=0):
        return self.cli("--fetch", "--source", "crossref", "--identifier-kind", "doi",
                        "--identifier", "10.1234/synthetic", *extra, expected=expected)

    def input_file(self, value, name="query.json"):
        path = self.root / name
        path.write_text(json.dumps(value))
        path.chmod(0o600)
        return path

    def test_explicit_fetch_only_calls_gateway_and_normalizer_once(self):
        result = self.direct("--query", "Read a known paper", "--via-factory")
        self.gateway.fetch.assert_called_once_with(
            "crossref", {"identifier_kind": "doi", "target": "10.1234/synthetic"},
            budget={"max_cost_usd": 0}, allow_network=True, freshness=normalize_policy())
        self.gateway.as_export_sources.assert_called_once()
        self.assertEqual(result["schema"], "stargate.source_evidence.v1")
        self.assertEqual(result["export_sources"], bundle()["sources"])
        self.assertEqual(result["metrics"]["requests_used"], 2)
        self.assertEqual(result["question"], "Read a known paper")
        self.assertEqual(result["database_requests"], 0)
        self.assertEqual(result["writes"], 0)
        self.assertEqual(result["native_actions"], 0)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_budget_dimensions_are_forwarded_without_reset_or_paid_override(self):
        self.direct("--max-requests", "7", "--max-items", "25", "--max-bytes", "64000",
                    "--max-seconds", "120", "--max-graphql-points", "30")
        self.assertEqual(self.gateway.fetch.call_args.kwargs["budget"], {
            "max_requests": 7, "max_items": 25, "max_bytes_per_run": 64000,
            "max_seconds": 120.0, "max_graphql_points": 30, "max_cost_usd": 0,
        })
        self.assertEqual(self.gateway.fetch.call_count, 1)

    def test_explicit_structured_public_query_file_forwarded_without_fake_identity(self):
        query = {"identifier_kind": "pi_name_org",
                 "target": {"first_name": "Ada", "last_name": "Example", "org": "Synthetic University"}}
        path = self.input_file({"source": "nih_reporter", "query": query})
        self.cli("--fetch", "--input-file", str(path))
        self.gateway.fetch.assert_called_once_with(
            "nih_reporter", query, budget={"max_cost_usd": 0}, allow_network=True, freshness=normalize_policy())
        self.assertNotIn("person_id", self.gateway.fetch.call_args.args[1])

    def test_optional_freshness_is_forwarded_outside_unchanged_public_query(self):
        query = {"identifier_kind": "doi", "target": "10.1234/synthetic"}
        policy = {"date_basis": "publication", "since": "2025", "until": "2026"}
        path = self.input_file({"source": "crossref", "query": query, "freshness": policy})
        self.cli("--fetch", "--input-file", str(path))
        self.gateway.fetch.assert_called_once_with(
            "crossref", query, budget={"max_cost_usd": 0}, allow_network=True,
            freshness=normalize_policy(policy))

    def test_invalid_freshness_is_rejected_before_gateway(self):
        for policy in ({"unknown": True}, {"require_current_fetch": "true"},
                       {"date_basis": "employment"}, {"since": "2026", "until": "2025"}):
            path = self.input_file({"source": "crossref",
                                    "query": {"identifier_kind": "doi", "target": "10.1234/synthetic"},
                                    "freshness": policy})
            self.cli("--fetch", "--input-file", str(path), expected=2)
        self.gateway.fetch.assert_not_called()

    def test_explicit_output_is_new_owner_only_and_no_output_means_no_file(self):
        result = self.direct("--output-file", str(self.output))
        saved = json.loads(self.output.read_text())
        self.assertEqual(result["evidence_file"], str(self.output))
        self.assertEqual(saved["metrics"]["requests_used"], 2)
        self.assertEqual(saved["export_sources"], bundle()["sources"])
        self.assertFalse(saved["persistable"])
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        self.direct("--output-file", str(self.output), expected=2)
        self.assertEqual(self.gateway.fetch.call_count, 1)  # Refuse before spending a second request.

    def test_bad_output_path_refused_before_gateway(self):
        for filename in ["relative.json", str(self.root / "paper.md")]:
            self.direct("--output-file", filename, expected=2)
        self.output.symlink_to(self.root / "missing.json")
        self.direct("--output-file", str(self.output), expected=2)
        self.gateway.fetch.assert_not_called()

    def test_conflicting_modes_and_inputs_cannot_enable_network(self):
        for args in [
            ["--fetch"],
            ["--fetch", "--source", "crossref"],
            ["--fetch", "--source", "crossref", "--source", "github"],
            ["--fetch", "--source", "crossref", "--identifier", "only-one-flag"],
            ["--fetch", "--names-file", str(self.root / "names.csv")],
            ["--fetch", "--max-actions", "5"],
            ["--query", "Public research", "--max-requests", "2"],
        ]:
            self.cli(*args, expected=2)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as failure:
            main(["research", "--fetch", "--export"])
        self.assertEqual(failure.exception.code, 2)
        self.gateway.fetch.assert_not_called()

    def test_structured_input_is_private_and_exact_top_level_shape(self):
        for value in [
            {"source": "crossref", "query": {"target": "10.1234/synthetic"}},
            {"source": "crossref", "query": {}, "notes": "private"},
            bundle(),
        ]:
            path = self.input_file(value)
            self.cli("--fetch", "--input-file", str(path), expected=2)
        path = self.input_file({"source": "crossref", "query": {"identifier_kind": "doi", "target": "10.1/x"}})
        self.cli("--fetch", "--input-file", str(path), "--source", "crossref", expected=2)
        path.chmod(0o644)
        self.cli("--fetch", "--input-file", str(path), expected=2)
        self.gateway.fetch.assert_not_called()

    def test_bad_contacts_credentials_or_budget_rejected_before_gateway(self):
        self.cli("--fetch", "--source", "crossref", "--identifier-kind", "doi",
                 "--identifier", "person@example.org", expected=2)
        self.direct("--max-requests", "-1", expected=2)
        self.direct("--max-seconds", "nan", expected=2)
        self.gateway.fetch.assert_not_called()

    def test_native_handoff_has_no_local_http_or_fake_native_activity(self):
        self.result.update(source="pubmed", status="requires_native_tools", evidence=[],
                           metrics={"requests_used": 0, "items_used": 0, "bytes_emitted": 0})
        self.gateway.as_export_sources.return_value = []
        result = self.cli("--fetch", "--source", "pubmed", "--identifier-kind", "topic",
                          "--identifier", "Cancer", expected=2)
        self.assertEqual(result["status"], "requires_native_tools")
        self.assertEqual(result["metrics"]["requests_used"], 0)
        self.assertEqual(result["native_actions"], 0)
        self.assertEqual(result["export_sources"], [])

    def test_gateway_failure_or_bound_is_not_a_success_exit(self):
        for status in ("unavailable", "bounded", "partial", "not_permitted"):
            self.result["status"] = status
            result = self.direct(expected=1)
            self.assertEqual(result["status"], status)
            self.assertEqual(result["metrics"]["requests_used"], 2)

    def test_storage_envelope_or_private_provider_payload_never_written(self):
        for change in [{"persistable": True}, {"persistence_mode": "lookup"},
                       {"email": "person@example.org"}]:
            original = copy.deepcopy(self.result)
            self.result.update(change)
            self.direct("--output-file", str(self.output), expected=2)
            self.assertFalse(self.output.exists())
            self.result = original

    def test_fetched_export_sources_feed_existing_cited_markdown_without_auto_prose(self):
        fetched = self.direct()
        paper_bundle = bundle()
        paper_bundle["sources"] = fetched["export_sources"]
        path = self.input_file(paper_bundle, name="paper_bundle.json")
        paper = self.root / "paper.md"
        export_research(str(path), str(paper))
        self.assertIn("[S1](#source-s1)", paper.read_text())
        self.assertIn("**Stargate research brief**", paper.read_text())
        self.assertFalse((self.root / "names.csv").exists())

    def test_existing_offline_plan_and_export_do_not_call_gateway_fetch(self):
        self.cli("--query", "Public research")
        path = self.input_file(bundle(), name="paper_bundle.json")
        self.cli("--export", "--input-file", str(path), "--output-file", str(self.root / "paper.md"))
        self.gateway.fetch.assert_not_called()
        self.gateway.as_export_sources.assert_not_called()


if __name__ == "__main__":
    unittest.main()

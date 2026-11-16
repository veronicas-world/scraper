"""Stateless research entry points with synthetic evidence, never live calls."""
import copy
import csv
import io
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

from scrapers.macondo import main
from scrapers.research import SCHEMA, export_research, plan_research, render_markdown, validate_bundle
from scrapers.scouting_service import ServiceError
from scrapers.research_freshness import assessment, date_observation, normalize_policy


def bundle():
    return {
        "schema_version": SCHEMA, "question": "What does the synthetic study show?",
        "title": "Synthetic research brief",
        "sources": [{
            "id": "S1", "title": "Synthetic study", "url": "https://example.org/paper",
            "status": "retrieved", "content_kind": "abstract",
            "evidence": "The synthetic abstract reports a limited result.",
            "checked_at": "2026-01-02T12:00:00Z", "published_at": "2025-12-01",
            "provenance": "Synthetic native fetch result, selected abstract field.",
            "tool": {"name": "pubmed__fetch_articles", "version": None,
                     "status": "available", "checked_at": "2026-01-02T12:00:00Z"},
        }],
        "sections": [{"heading": "Findings", "paragraphs": [{
            "text": "The supplied abstract reports a limited result.",
            "citations": ["S1"], "basis": "abstract",
        }]}],
        "limitations": ["Only an abstract was supplied, not full text."],
        "usage": {"native_actions": 2, "max_native_actions": 20},
        "selected_names": [{"name": "Ada Example", "affiliation": "Synthetic University",
                            "citations": ["S1"], "public_professional": True}],
    }


def current_bundle():
    """Synthetic declared gateway read, not a live execution receipt."""
    data = bundle()
    checked = "2026-01-02T12:00:01Z"
    data["sources"][0]["checked_at"] = checked
    data["sources"][0]["freshness"] = assessment(
        retrieval_status="retrieved_this_fetch", retrieval_basis="gateway_http",
        response_checked_at=checked, content_retrieved_at=checked, coverage="bounded",
        observations=[date_observation("publication", "published_at", "2025-12-01")])
    data["freshness_context"] = {
        "mode": "current", "research_started_at": "2026-01-02T12:00:00Z",
        "scope": data["question"], "selected_sources": ["crossref"], "policy": normalize_policy(),
        "source_outcomes": [{"source": "crossref", "status": "checked_this_run", "source_ids": ["S1"]}],
    }
    return data


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.input = self.directory / "bundle.json"
        self.output = self.directory / "paper.md"
        self.names = self.directory / "selected.csv"
        self.save(bundle())
        stack = ExitStack()
        self.addCleanup(stack.close)
        # Both CLI branches must remain entirely outside network, persistence,
        # maintenance and claim/finish/keep paths, even when --via-factory is set.
        for target in [
            "urllib.request.urlopen",
            "scrapers.scouting_service.EvidenceReader.read",
            "scrapers.scouting_service.EvidenceReader.write",
            "scrapers.scouting_service.factory_sql_plan",
            "scrapers.scouting_service._v2_plan",
            "scrapers.scouting_service.ScoutingService.factory_plan",
            "scrapers.scouting_service.ScoutingService._store_call",
            "scrapers.scouting_service.ScoutingService.find",
            "scrapers.scouting_service.ScoutingService.find_index_step",
            "scrapers.scouting_service.ScoutingService.find_claim_step",
            "scrapers.scouting_service.ScoutingService.find_keep",
            "scrapers.scouting_service.ScoutingService.refresh",
            "scrapers.scouting_service.ScoutingService.mutate_person",
            "scrapers.scouting_service.ScoutingService.maintain",
            "scrapers.providers.execute_refresh",
            "scrapers.sources.registry.execute_source_plan",
            "scrapers.research_sources.fetch",
            "scrapers.research_sources.as_export_sources",
        ]:
            stack.enter_context(patch(target, side_effect=AssertionError("Forbidden I/O or mutation")))

    def save(self, data):
        self.input.write_text(json.dumps(data), encoding="utf-8")
        self.input.chmod(0o600)

    def cli(self, *args, expected=0):
        output = io.StringIO()
        with patch("scrapers.macondo.ScoutingService", side_effect=AssertionError("Service construction")):
            code = main(["research", *args, "--json"], stdout=output)
        result = json.loads(output.getvalue())
        self.assertEqual(code, expected, result)
        return result

    def test_default_and_biomedical_plans_are_offline_unexecuted(self):
        for question, sources in [("Robotics research", ["web"]),
                                  ("Clinical cancer research", ["pubmed", "web"])]:
            result = self.cli("--query", question, "--via-factory")
            self.assertEqual(result["execution"], "UNEXECUTED")
            self.assertEqual(result["project"], "Stargate")
            self.assertEqual(result["title"], "Stargate research plan")
            self.assertEqual(result["research_schema"], "stargate.research.v1")
            self.assertEqual([route["source"] for route in result["routes"]], sources)
            context = result["freshness_context"]
            self.assertEqual(context["mode"], "current")
            self.assertEqual(context["scope"], question)
            self.assertEqual(context["selected_sources"], sources)
            started = datetime.fromisoformat(context["research_started_at"].replace("Z", "+00:00"))
            self.assertLess(abs((datetime.now(timezone.utc) - started).total_seconds()), 5)
            self.assertEqual([row["source"] for row in context["source_outcomes"]], sources)
            self.assertTrue(all(row["status"] == "not_checked" and row["source_ids"] == []
                                for row in context["source_outcomes"]))
            self.assertTrue(all(route["readiness"] == "unverified" for route in result["routes"]))
            self.assertFalse(result["directory_first"]["required"])
            self.assertIn("Public-only research needs no private database access.",
                          result["directory_first"]["instruction"])
            self.assertIn("not a dependency for public-only research", result["directory_first"]["when"])
            self.assertFalse(result["directory_first"]["bootstrap"]["include_candidates"])
            self.assertEqual(result["directory_first"]["professional_search"]["limit"], 20)
            for key in ("writes", "database_requests", "provider_requests", "native_actions"):
                self.assertEqual(result[key], 0)
            self.assertNotIn("sql", result)
        self.assertEqual(list(self.directory.iterdir()), [self.input])

    def test_legacy_unmarked_and_explicit_archive_preserve_dates_without_refresh(self):
        for schema in ("stargate.research.v1", "macondo.research.v1"):
            for context in (None, {"mode": "archive"}):
                data = bundle()
                data["schema_version"] = schema
                if context:
                    data["freshness_context"] = context
                before = copy.deepcopy(data)
                text = render_markdown(data)
                self.assertIn("Archive / as-of export", text)
                self.assertIn("checked: 2026-01-02T12:00:00Z", text)
                self.assertIn("Published: 2025-12-01", text)
                self.assertEqual(data, before)

    def test_current_context_ledger_requires_every_selected_source_exactly_once(self):
        changes = [
            lambda b: b["freshness_context"].update(source_outcomes=[]),
            lambda b: b["freshness_context"]["selected_sources"].append("pubmed"),
            lambda b: b["freshness_context"]["selected_sources"].append("crossref"),
            lambda b: b["freshness_context"]["source_outcomes"].append(
                copy.deepcopy(b["freshness_context"]["source_outcomes"][0])),
            lambda b: b["freshness_context"]["source_outcomes"][0].update(source="web"),
            lambda b: b["freshness_context"]["source_outcomes"][0].update(status="ready"),
            lambda b: b["freshness_context"]["source_outcomes"][0].update(source_ids=[]),
            lambda b: b["freshness_context"]["source_outcomes"][0].update(source_ids=["S99"]),
            lambda b: b["freshness_context"]["source_outcomes"][0].update(status="failed"),
            lambda b: b["freshness_context"].update(scope="Another public question"),
            lambda b: b["freshness_context"].update(research_started_at="2026-01-02"),
            lambda b: b["freshness_context"].update(policy={"require_current_fetch": False}),
        ]
        for change in changes:
            data = current_bundle()
            change(data)
            with self.subTest(change=change), self.assertRaises(ServiceError):
                validate_bundle(data)

    def test_current_summary_discloses_failed_blocked_and_unchecked_sources(self):
        data = current_bundle()
        context = data["freshness_context"]
        for source, status in (("pubmed", "failed"), ("web", "not_checked"), ("devpost", "blocked")):
            context["selected_sources"].append(source)
            context["source_outcomes"].append(
                {"source": source, "status": status, "source_ids": [], "reason": "Synthetic coverage gap."})
        text = render_markdown(data)
        self.assertIn("Checked this run: crossref (checked\\_this\\_run)", text)
        self.assertIn("Could not verify: pubmed (failed)", text)
        self.assertIn("devpost (blocked)", text)
        self.assertIn("Not checked: web (not\\_checked)", text)
        self.assertIn("caller-reported, not machine-attested", text)

    def test_current_claim_requires_actual_this_run_retrieval_not_a_docs_or_handoff_check(self):
        changes = [
            lambda b: b["sources"][0].pop("freshness"),
            lambda b: b["sources"][0]["freshness"].update(content_retrieved_at="2026-01-02T11:59:59Z"),
            lambda b: b["sources"][0]["freshness"].update(content_retrieved_at=None),
            lambda b: b["sources"][0]["freshness"].update(retrieval_status="fixture"),
            lambda b: b["sources"][0]["freshness"].update(retrieval_status="not_executed"),
            lambda b: b["sources"][0]["freshness"].update(retrieval_status="unverified"),
            lambda b: b["sources"][0]["freshness"].update(retrieval_basis="none"),
            lambda b: b["sources"][0].update(status="stale"),
            lambda b: b["sources"][0].update(checked_at="2026-01-02T11:59:59Z"),
            lambda b: b["freshness_context"]["source_outcomes"][0].update(
                status="not_checked", source_ids=[], reason="No read executed."),
        ]
        for change in changes:
            data = current_bundle()
            change(data)
            with self.subTest(change=change), self.assertRaises(ServiceError):
                validate_bundle(data)

    def test_freshly_read_old_paper_is_valid_without_requested_publication_window(self):
        data = current_bundle()
        self.assertIn("Current-answer context", render_markdown(data))
        self.assertEqual(data["sources"][0]["published_at"], "2025-12-01")
        self.assertIn("still describe old or unknown events", render_markdown(data))

    def test_run_boundary_crosses_midnight_and_long_runs_without_arbitrary_age_limit(self):
        data = current_bundle()
        data["freshness_context"]["research_started_at"] = "2025-12-30T23:59:59Z"
        self.assertIn("Current-answer context", render_markdown(data))
        data["freshness_context"]["research_started_at"] = "2026-01-02T12:00:02Z"
        with self.assertRaises(ServiceError):
            validate_bundle(data)

    def test_top_level_source_check_cannot_be_future_or_precede_actual_content_read(self):
        data = current_bundle()
        future = datetime.now(timezone.utc) + timedelta(minutes=1)
        data["sources"][0]["checked_at"] = future.isoformat()
        with self.assertRaises(ServiceError):
            validate_bundle(data)
        data["sources"][0]["checked_at"] = "2026-01-02T12:00:00Z"
        with self.assertRaises(ServiceError):
            validate_bundle(data)
        # A later assessment is fine, without an invented exact-equality or age limit.
        data["sources"][0]["checked_at"] = "2026-01-03T12:00:00Z"
        validate_bundle(data)

    def test_reprinting_current_bundle_preserves_original_as_of_run_without_new_check(self):
        data = current_bundle()
        before = copy.deepcopy(data)
        self.save(data)
        original_input = self.input.read_bytes()
        first = render_markdown(data)
        result = export_research(str(self.input), str(self.output))
        self.assertEqual(self.output.read_text(), first)
        self.assertEqual(data, before)
        self.assertEqual(self.input.read_bytes(), original_input)
        self.assertIn("As of original research run: 2026-01-02T12:00:00Z", first)
        self.assertIn("Export time is not a new source check", first)
        self.assertIn("not evidence of conditions at re-export time", first)
        self.assertIn("create a new plan/run", first)
        for key in ("database_requests", "provider_requests", "native_actions", "writes"):
            self.assertEqual(result[key], 0)

    def test_new_question_and_run_cannot_reuse_old_current_evidence_as_current(self):
        data = current_bundle()
        data["question"] = "What does a new synthetic search show now?"
        with self.assertRaises(ServiceError):
            validate_bundle(data)  # Old scope still belongs to the old question.
        data["freshness_context"].update(
            scope=data["question"], research_started_at="2026-01-03T12:00:00Z")
        with self.assertRaises(ServiceError):
            validate_bundle(data)  # Matching new scope does not refresh old evidence.

    def test_event_window_is_checked_separately_from_fresh_retrieval(self):
        for published, expected in (("2025-12-01", True), ("2024-12-01", False), (None, False)):
            data = current_bundle()
            policy = normalize_policy({"date_basis": "publication", "since": "2025", "until": "2025"})
            data["freshness_context"]["policy"] = policy
            data["sources"][0]["published_at"] = published
            data["sources"][0]["freshness"] = assessment(
                policy, retrieval_status="retrieved_this_fetch", retrieval_basis="gateway_http",
                response_checked_at=data["sources"][0]["checked_at"],
                content_retrieved_at=data["sources"][0]["checked_at"], coverage="bounded",
                observations=[date_observation("publication", "published_at", published)] if published else [])
            if expected:
                validate_bundle(data)
            else:
                with self.assertRaises(ServiceError):
                    validate_bundle(data)
                # An honest out-of-window source can still supply explicit background.
                data["sections"][0]["paragraphs"][0]["claim_scope"] = "historical_context"
                self.assertIn("Historical context", render_markdown(data))

    def test_old_background_must_be_explicit_and_cannot_silently_justify_current_claims(self):
        data = current_bundle()
        old = bundle()["sources"][0]
        old["id"] = "S2"
        data["sources"].append(old)
        paragraph = copy.deepcopy(data["sections"][0]["paragraphs"][0])
        paragraph.update(citations=["S2"], claim_scope="historical_context")
        data["sections"][0]["paragraphs"].append(paragraph)
        self.assertIn("Historical context", render_markdown(data))
        paragraph.pop("claim_scope")
        with self.assertRaises(ServiceError):
            validate_bundle(data)

    def test_native_reads_are_explicitly_caller_reported_not_machine_attested(self):
        data = current_bundle()
        data["sources"][0]["freshness"].update(
            retrieval_status="native_reported", retrieval_basis="caller_reported_native_read")
        self.assertIn("caller_reported_native_read", render_markdown(data))
        data["sources"][0]["freshness"]["retrieval_basis"] = "machine_attested_native_read"
        with self.assertRaises(ServiceError):
            validate_bundle(data)

    def test_checked_empty_needs_actual_this_run_response_not_a_findings_citation(self):
        data = current_bundle()
        context = data["freshness_context"]
        context["selected_sources"].append("pubmed")
        outcome = {
            "source": "pubmed", "status": "checked_empty", "source_ids": [],
            "reason": "Synthetic search returned no matching records.",
            "freshness": assessment(
                retrieval_status="checked_empty", retrieval_basis="caller_reported_native_read",
                response_checked_at="2026-01-02T12:00:01Z"),
        }
        context["source_outcomes"].append(outcome)
        self.assertIn("pubmed (checked\\_empty)", render_markdown(data))
        for change in [
            lambda o: o.pop("freshness"),
            lambda o: o["freshness"].update(response_checked_at="2026-01-02T11:59:59Z"),
            lambda o: o["freshness"].update(retrieval_status="not_executed", response_checked_at=None),
            lambda o: o.update(source_ids=["S1"]),
        ]:
            bad = copy.deepcopy(data)
            change(bad["freshness_context"]["source_outcomes"][-1])
            with self.subTest(change=change), self.assertRaises(ServiceError):
                validate_bundle(bad)

    def test_historical_only_current_context_has_explicit_no_current_findings_limit(self):
        data = current_bundle()
        data["freshness_context"]["source_outcomes"][0].update(
            status="failed", source_ids=[], reason="Synthetic current retrieval failed.")
        data["sources"] = bundle()["sources"]
        data["sections"][0]["paragraphs"][0]["claim_scope"] = "historical_context"
        self.assertIn("No current findings are supported", render_markdown(data))
        data["sections"][0]["paragraphs"][0].pop("claim_scope")
        with self.assertRaises(ServiceError):
            validate_bundle(data)

    def test_new_current_context_still_cannot_export_fabricated_zero_evidence_findings(self):
        data = current_bundle()
        data["sources"] = []
        data["freshness_context"]["source_outcomes"][0].update(
            status="failed", source_ids=[], reason="No source could be retrieved.")
        self.save(data)
        with self.assertRaises(ServiceError):
            export_research(str(self.input), str(self.output))
        self.assertFalse(self.output.exists())

    def test_requested_window_recomputed_without_trusting_source_label_or_exact_policy_identity(self):
        data = current_bundle()
        requested = normalize_policy({"date_basis": "publication", "since": "2024", "until": "2026"})
        effective = normalize_policy({"date_basis": "publication", "since": "2025", "until": "2025"})
        data["freshness_context"]["policy"] = requested
        row = data["sources"][0]["freshness"]
        row.update(policy=effective, event_window="matches")
        text = render_markdown(data)
        self.assertIn("Effective source date scope", text)
        self.assertIn("Answer-requested event window: matches", text)
        data["freshness_context"]["policy"] = normalize_policy(
            {"date_basis": "publication", "since": "2026", "until": "2026"})
        # Still says matches in supplied source metadata; requested observations do not.
        with self.assertRaises(ServiceError):
            validate_bundle(data)

    def test_requested_window_uses_shared_source_default_basis_when_unspecified(self):
        data = current_bundle()
        data["freshness_context"]["policy"] = normalize_policy({"since": "2025", "until": "2025"})
        validate_bundle(data)
        data["sources"][0]["freshness"]["date_observations"] = [
            date_observation("provider_update", "updated_date", "2025-12-01")]
        with self.assertRaises(ServiceError):
            validate_bundle(data)

    def test_stored_context_policy_is_conditional_not_an_intent_classifier(self):
        for question in ["Research cancer through PubMed",
                         "What is the coverage of my existing people and cohorts?",
                         "What does the stored runtime state say?"]:
            result = self.cli("--query", question)
            context = result["directory_first"]
            self.assertFalse(context["required"])
            for topic in ("existing people", "cohorts", "coverage", "runtime"):
                self.assertIn(topic, context["when"])
            self.assertIn("obtain live private bootstrap before using that state", context["instruction"])
            self.assertIn("only the bounded professional-directory read needed", context["instruction"])
            self.assertEqual(result["database_requests"], 0)
            self.assertEqual(result["native_actions"], 0)

    def test_adapter_plan_is_transient_typed_and_budget_not_entitlement(self):
        result = self.cli("--query", "Known repository", "--source", "github",
                          "--identifier-kind", "github_repository", "--identifier", "example/project",
                          "--max-actions", "200")
        route = result["routes"][0]
        self.assertEqual(route["execution"], "local")
        self.assertEqual(route["query"]["identifier_kind"], "github_repository")
        self.assertEqual(route["query"]["target"], "example/project")
        self.assertNotIn("lookup_plan", route)
        self.assertEqual(result["budget"]["max_native_actions"], 200)
        result = self.cli("--query", "Known DOI", "--identifier-kind", "doi",
                          "--identifier", "10.1234/synthetic")
        self.assertEqual(result["routes"][0]["query"]["identifier_kind"], "doi")
        self.assertEqual(result["routes"][0]["plan_status"], "unexecuted")
        self.assertNotIn("lookup_plan", result["routes"][0])

    def test_openalex_plan_uses_gateway_shape_and_does_not_claim_live_fetch(self):
        result = self.cli("--query", "robotics", "--source", "openalex")
        route = result["routes"][0]
        self.assertEqual(route["query"]["identifier_kind"], "people_search")
        self.assertEqual(route["query"]["target"], {"query": "robotics"})
        self.assertIsNone(result["budget"]["max_native_actions"])
        self.assertEqual(route["official_docs_url"],
                         "https://help.openalex.org/api/authentication/")
        self.assertEqual(route["docs_checked_at"], "2026-11-12")
        self.assertEqual(route["readiness"], "unverified")
        self.assertEqual(result["provider_requests"], 0)

    def test_identity_independent_gateway_routes_need_no_fake_linkage(self):
        for source, kind, target in [
            ("crossref", "doi", "10.1234/synthetic"),
            ("europe_pmc", "doi", "10.1234/synthetic"),
            ("openalex", "openalex_author", "A12345"),
        ]:
            result = self.cli("--query", "Read known source", "--source", source,
                              "--identifier-kind", kind, "--identifier", target)
            route = result["routes"][0]
            self.assertEqual(route["support_status"], "supported")
            self.assertTrue(route["gateway_fetch"])
            self.assertEqual(route["query"], {"identifier_kind": kind, "target": target})
            self.assertNotIn("lookup_plan", route)
            self.assertNotIn("person_id", json.dumps(route["query"]))

    def test_supported_ror_version_and_github_graphql_are_not_called_retired(self):
        for source, kind, target, version in [
            ("ror", "ror_id", "https://ror.org/03vek6s52", "v2 / schema 2.1"),
            ("github", "github_repository", "example/project", None),
        ]:
            result = self.cli("--query", "Known public entity", "--source", source,
                              "--identifier-kind", kind, "--identifier", target)
            freshness = result["routes"][0]
            self.assertEqual(freshness["api_version"], version)
            self.assertEqual(freshness["support_status"], "supported")
            self.assertEqual(freshness["readiness"], "unverified")
        result = self.cli("--query", "Normalize institution", "--source", "ror",
                          "--identifier-kind", "affiliation_string", "--identifier", "Synthetic University")
        self.assertEqual(result["routes"][0]["query"]["identifier_kind"], "affiliation_string")

    def test_holds_and_missing_input_are_visible_without_invented_routes(self):
        for source in ["devpost", "product_hunt", "sbir_sttr", "linkedin"]:
            result = self.cli("--query", "research", "--source", source)
            self.assertFalse(result["routes"][0]["gateway_fetch"])
            self.assertEqual(result["routes"][0]["readiness"], "held")
            self.assertEqual(result["routes"][0]["support_status"], "unsupported")
        for source in ["github", "crossref"]:
            result = self.cli("--query", "research", "--source", source)
            self.assertIn("required_input", result["routes"][0])
            self.assertNotIn("query", result["routes"][0])
        self.cli("--query", "research", "--source", "unknown", expected=2)
        self.cli("--query", "research", "--source", "pubmed",
                 "--identifier-kind", "name", "--identifier", "Ada Example", expected=2)
        self.cli("--query", "research", "--source", "github",
                 "--identifier-kind", "name", "--identifier", "Ada Example", expected=2)
        self.cli("--query", "research", "--identifier", "only-one-flag", expected=2)
        self.cli("--query", "research", "--max-actions", "0", expected=2)

    def test_new_registered_route_and_metadata_are_consumed_verbatim(self):
        record = {"source": "new_registered_source", "execution": "local",
                  "identifier_kinds": ["new_public_id"], "query_fields": ["identifier_kind", "target"],
                  "custom_audit": {"version": "fixture-version"}, "readiness": "unavailable"}
        original = copy.deepcopy(record)
        with patch("scrapers.research_sources.list_routes", return_value=[record]):
            result = self.cli("--query", "Question", "--source", "new_registered_source",
                              "--identifier-kind", "new_public_id", "--identifier", "public-id")
        for key, value in record.items():
            self.assertEqual(result["routes"][0][key], value)
        self.assertEqual(record, original)

    def test_cli_modes_do_not_guess_or_export_plans(self):
        self.cli(expected=2)
        self.cli("--query", "research", "--names-file", str(self.names), expected=2)
        self.cli("--export", "--input-file", str(self.input), expected=2)
        self.cli("--export", "--query", "research", "--input-file", str(self.input),
                 "--output-file", str(self.output), expected=2)
        self.save(plan_research("Research"))
        self.cli("--export", "--input-file", str(self.input), "--output-file", str(self.output), expected=2)
        self.assertFalse(self.output.exists())

    def test_export_real_entrypoint_markdown_only_owner_private(self):
        result = self.cli("--export", "--input-file", str(self.input),
                          "--output-file", str(self.output), "--via-factory")
        paper = self.output.read_text()
        self.assertEqual(result["status"], "exported")
        self.assertEqual(result["research_schema"], "stargate.research.v1")
        self.assertIn("**Stargate research brief**", paper)
        self.assertEqual(result["selected_names_exported"], 0)
        self.assertFalse(self.names.exists())
        self.assertNotIn("Ada Example", paper)
        self.assertIn("[S1](#source-s1)", paper)
        self.assertIn("<https://example.org/paper>", paper)
        self.assertIn("Published: 2025-12-01; checked: 2026-01-02T12:00:00Z", paper)
        self.assertIn("version: not exposed", paper)
        self.assertIn("Tool docs checked: unverified", paper)
        self.assertIn("not live execution", paper)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        self.assertEqual(result["writes"], 0)
        self.assertEqual(result["native_actions"], 0)

    def test_selected_names_export_explicit_and_source_bound(self):
        result = self.cli("--export", "--input-file", str(self.input),
                          "--output-file", str(self.output), "--names-file", str(self.names))
        rows = list(csv.DictReader(io.StringIO(self.names.read_text())))
        self.assertEqual(result["selected_names_exported"], 1)
        self.assertEqual(rows[0]["name"], "Ada Example")
        self.assertEqual(rows[0]["source_urls"], "https://example.org/paper")
        self.assertIn("not inferred", rows[0]["identity_status"])
        self.assertEqual(self.names.stat().st_mode & 0o777, 0o600)

    def test_legacy_bundle_schema_is_accepted_without_rewriting_input_or_data(self):
        data = bundle()
        data["schema_version"] = "macondo.research.v1"
        data["title"] = "Macondo laboratory, a professional source name"
        self.save(data)
        original_input = self.input.read_bytes()
        result = self.cli("--export", "--input-file", str(self.input),
                          "--output-file", str(self.output), "--names-file", str(self.names))
        self.assertEqual(result["research_schema"], "stargate.research.v1")
        self.assertEqual(self.input.read_bytes(), original_input)
        self.assertIn("# Macondo laboratory, a professional source name", self.output.read_text())
        self.assertIn("**Stargate research brief**", self.output.read_text())
        self.assertIn("Ada Example", self.names.read_text())

    def test_empty_names_or_existing_output_never_create_other_file(self):
        data = bundle()
        data["selected_names"] = []
        self.save(data)
        self.cli("--export", "--input-file", str(self.input), "--output-file", str(self.output),
                 "--names-file", str(self.names), expected=2)
        self.assertFalse(self.output.exists())
        self.save(bundle())
        self.names.write_text("user data")
        self.cli("--export", "--input-file", str(self.input), "--output-file", str(self.output),
                 "--names-file", str(self.names), expected=2)
        self.assertEqual(self.names.read_text(), "user data")
        self.assertFalse(self.output.exists())

    def test_safe_new_paths_and_private_input(self):
        for mode in [0o644, 0o660]:
            self.input.chmod(mode)
            with self.assertRaises(ServiceError):
                export_research(str(self.input), str(self.output))
        self.input.chmod(0o600)
        link = self.directory / "link.json"
        link.symlink_to(self.input)
        for input_path, output_path in [(link, self.output), (self.input, Path("relative.md")),
                                        (self.input, self.directory / "paper.pdf")]:
            with self.assertRaises(ServiceError):
                export_research(str(input_path), str(output_path))
        self.output.symlink_to(self.input)
        with self.assertRaises(ServiceError):
            export_research(str(self.input), str(self.output))
        self.assertEqual(json.loads(self.input.read_text()), bundle())

    def test_invalid_citation_evidence_and_provenance_rejected_before_write(self):
        changes = [
            lambda b: b.update(sources=[]),
            lambda b: b.update(sections=[]),
            lambda b: b["sections"][0]["paragraphs"][0].update(citations=[]),
            lambda b: b["sections"][0]["paragraphs"][0].update(citations=["S99"]),
            lambda b: b["sections"][0]["paragraphs"][0].update(citations=["S1", "S1"]),
            lambda b: b["sections"][0]["paragraphs"][0].update(basis="full_text"),
            lambda b: b["sources"][0].update(evidence=""),
            lambda b: b["sources"][0].update(provenance=""),
            lambda b: b["sources"][0].update(status="metadata_only"),
            lambda b: b["sources"][0].update(status="unavailable", evidence=None),
            lambda b: b["sources"][0].update(id="arbitrary-id"),
            lambda b: b["sources"].append(copy.deepcopy(b["sources"][0])),
            lambda b: b["usage"].update(native_actions=True),
            lambda b: b["usage"].update(native_actions=21),
            lambda b: b["usage"].update(upstream_http_requests=2),
            lambda b: b["sources"][0]["tool"].update(status="unsupported"),
            lambda b: b["sources"][0]["tool"].update(checked_at="2026-01-01"),
            lambda b: b["sources"][0].update(checked_at="2999-01-01T00:00:00Z"),
            lambda b: b["sources"][0].update(published_at="not-a-date"),
            lambda b: b["selected_names"][0].update(public_professional=False),
            lambda b: b["selected_names"][0].update(citations=["S99"]),
        ]
        for change in changes:
            with self.subTest(change=change):
                data = bundle()
                change(data)
                self.save(data)
                with self.assertRaises(ServiceError):
                    export_research(str(self.input), str(self.output), names_file=str(self.names))
                self.assertFalse(self.output.exists())
                self.assertFalse(self.names.exists())

    def test_metadata_partial_stale_and_unavailable_are_honest(self):
        for status, kind in [("metadata_only", "metadata"), ("partial", "abstract"), ("stale", "abstract")]:
            with self.subTest(status=status):
                data = bundle()
                data["sources"][0].update(status=status, content_kind=kind, published_at=None)
                data["sections"][0]["paragraphs"][0]["basis"] = kind
                data["sources"][0]["tool"]["status"] = "unverified"
                text = render_markdown(data)
                self.assertIn(f"S1: {status}; tool unverified.", text)
                self.assertIn("Published: unknown", text)
        data = bundle()
        unavailable = copy.deepcopy(data["sources"][0])
        unavailable.update(id="S2", status="unavailable", evidence=None)
        unavailable["tool"]["status"] = "unavailable"
        data["sources"].append(unavailable)
        self.assertIn("S2: unavailable; tool unavailable.", render_markdown(data))

    def test_docs_date_api_version_and_live_evidence_time_remain_separate(self):
        data = bundle()
        data["sources"][0]["tool"].update({
            "official_docs_url": "https://www.ncbi.nlm.nih.gov/books/NBK25501/",
            "docs_checked_at": "2026-01-01", "api_version": "documented-version",
            "endpoint": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
            "last_adapter_verified_at": "2026-01-01", "verification_kind": "connector_schema",
            "support_status": "supported",
        })
        text = render_markdown(data)
        self.assertIn("Tool docs checked: 2026-01-01.", text)
        self.assertIn("checked: 2026-01-02T12:00:00Z", text)
        self.assertIn("Documented API version: documented-version", text)
        self.assertIn("version: not exposed", text)
        self.assertIn("verification kind: connector_schema", text)
        self.assertNotIn("Tool docs checked: 2026-01-01T", text)
        for field, invalid in [
            ("docs_checked_at", "2999-01-01"), ("official_docs_url", "http://localhost/docs"),
            ("support_status", "unsupported"), ("verification_kind", "docs_prove_live"),
        ]:
            bad = copy.deepcopy(data)
            bad["sources"][0]["tool"][field] = invalid
            with self.subTest(field=field), self.assertRaises(ServiceError):
                validate_bundle(bad)

    def test_fulltext_basis_requires_explicit_fulltext_evidence(self):
        data = bundle()
        data["sources"][0]["content_kind"] = "full_text"
        data["sections"][0]["paragraphs"][0]["basis"] = "full_text"
        self.assertIn("Evidence basis: full_text.", render_markdown(data))
        # This validates only declared source kind, not whether a real fetch
        # happened. Chat remains responsible for actual evidence and claims.
        data["sources"][0]["content_kind"] = "metadata"
        data["sources"][0]["status"] = "metadata_only"
        with self.assertRaises(ServiceError):
            validate_bundle(data)

    def test_measured_source_requests_are_separate_from_native_tool_actions(self):
        data = bundle()
        data["usage"] = {"native_actions": 0, "provider_requests": 3}
        text = render_markdown(data)
        self.assertIn("Native research tool actions (supplied, not independently verified): 0.", text)
        self.assertIn("Measured source HTTP requests (supplied gateway metrics): 3.", text)
        for invalid in (-1, True, "3"):
            data["usage"]["provider_requests"] = invalid
            with self.assertRaises(ServiceError):
                validate_bundle(data)

    def test_contacts_secrets_private_fields_and_raw_links_rejected(self):
        for text in ["person@example.org", "(212) 555-0100", "Bearer placeholder",
                     "api_key=placeholder", "sk-" + "a" * 20, "DRF", "drf_internal", "Dorm Room Fund"]:
            data = bundle()
            data["sections"][0]["paragraphs"][0]["text"] = text
            with self.subTest(text=text), self.assertRaises(ServiceError):
                validate_bundle(data)
        for url in ["http://localhost/data", "https://127.0.0.1/data",
                    "https://example.org/?token=placeholder", "https://example.org/?%74oken=placeholder",
                    "https://example.org/#token=placeholder", "https://user:pass@example.org",
                    "file:///tmp/paper", "https://example.org/<image>"]:
            data = bundle()
            data["sources"][0]["url"] = url
            with self.subTest(url=url), self.assertRaises(ServiceError):
                validate_bundle(data)
        data = bundle()
        data["notes"] = "private workflow"
        with self.assertRaises(ServiceError):
            validate_bundle(data)
        data = bundle()
        data["sections"][0]["paragraphs"][0]["text"] = "See https://example.org/unbound"
        with self.assertRaises(ServiceError):
            validate_bundle(data)

    def test_csv_formula_escaping_and_no_markdown_image_execution(self):
        data = bundle()
        data["selected_names"][0]["affiliation"] = "=FORMULA()"
        data["sections"][0]["paragraphs"][0]["text"] = "An ![image] and <script> are literal evidence text."
        self.save(data)
        export_research(str(self.input), str(self.output), names_file=str(self.names))
        self.assertIn("'=FORMULA()", self.names.read_text())
        self.assertNotIn("<script>", self.output.read_text())
        self.assertNotIn("![image]", self.output.read_text())
        self.assertTrue(self.input.exists())


if __name__ == "__main__":
    unittest.main()

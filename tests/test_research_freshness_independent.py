"""Independent synthetic acceptance cases. No receipt here proves live execution."""
import copy
import io
import json
import unittest
from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch

from scrapers import macondo, research, research_freshness as fresh, research_sources, stargate
from scrapers.scouting_service import ServiceError
from scrapers.sources import research_pages as pages
from scrapers.sources.registry import SourceError


START = "2026-11-12T23:59:59.900000Z"
READ = "2026-11-13T00:00:00.100000Z"
END = "2026-11-13T00:00:01Z"
RECENT = {"date_basis": "publication", "since": "2026-01-01"}


def observation(value, basis="publication", field="published_at"):
    return fresh.date_observation(basis, field, value)


def block(*, read_at=READ, policy=None, observations=None, native=False):
    return fresh.build_freshness(
        retrieval_status="native_reported" if native else "retrieved_this_fetch",
        retrieval_basis="caller_reported_native_read" if native else "gateway_http",
        response_checked_at=read_at, content_retrieved_at=read_at, policy=policy,
        date_observations=([observation("2017-06-12")] if observations is None else observations),
        coverage="bounded")


def bundle():
    question = "What does the selected historical paper describe?"
    return {
        "schema_version": research.SCHEMA, "question": question,
        "title": "Synthetic independent acceptance brief",
        "sources": [{
            "id": "S1", "title": "Synthetic historical paper",
            "url": "https://example.org/historical-paper",
            "status": "metadata_only", "content_kind": "metadata",
            "evidence": "Synthetic title and publication metadata, not a live response.",
            "checked_at": READ, "published_at": "2017-06-12",
            "provenance": "Synthetic declared gateway metadata for offline acceptance testing.",
            "tool": {"name": "Crossref", "version": None, "status": "available", "checked_at": READ},
            "freshness": block(),
        }],
        "sections": [{"heading": "Evidence", "paragraphs": [{
            "text": "The supplied metadata describes a paper published in 2017.",
            "citations": ["S1"], "basis": "metadata",
        }]}],
        "limitations": ["Synthetic metadata only; no live source call was made."],
        "usage": {"native_actions": 0, "provider_requests": 0}, "selected_names": [],
        "freshness_context": {
            "mode": "current", "research_started_at": START, "scope": question,
            "policy": fresh.normalize_policy(), "selected_sources": ["crossref"],
            "source_outcomes": [{"source": "crossref", "status": "checked_this_run",
                                 "source_ids": ["S1"]}],
        },
    }


class OfflineIndependentCase(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for target in (
            "urllib.request.urlopen", "scrapers.sources.registry.build_opener",
            "scrapers.macondo.ScoutingService", "scrapers.scouting_service.factory_sql_plan",
            "scrapers.sources.github_graphql.credential", "scrapers.sources.openalex.credential",
        ):
            blocked = stack.enter_context(patch(target, side_effect=AssertionError("Forbidden I/O")))
            self.addCleanup(blocked.assert_not_called)


class RunBoundaryIndependentTests(OfflineIndependentCase):
    def test_midnight_and_offset_are_instants_not_calendar_day_rules(self):
        row = block(read_at="2026-11-12T19:00:00.100000-05:00")
        self.assertTrue(fresh.current_source_eligibility(row, START, as_of=END)["eligible"])

    def test_inclusive_run_start_and_end(self):
        for at in (START, END):
            with self.subTest(at=at):
                self.assertTrue(fresh.current_source_eligibility(
                    block(read_at=at), START, as_of=END)["eligible"])

    def test_one_microsecond_before_run_is_not_current(self):
        row = block(read_at="2026-11-12T23:59:59.899999Z")
        result = fresh.current_source_eligibility(row, START, as_of=END)
        self.assertFalse(result["eligible"])
        self.assertIn("before_research_run", result["reasons"])

    def test_no_arbitrary_maximum_run_age(self):
        self.assertTrue(fresh.current_source_eligibility(
            block(), "2020-01-01T00:00:00Z", as_of=END)["eligible"])

    def test_future_relative_to_assessment_is_not_current(self):
        result = fresh.current_source_eligibility(
            block(read_at="2026-11-13T00:00:01.000001Z"), START, as_of=END)
        self.assertFalse(result["eligible"])
        self.assertIn("future_retrieval", result["reasons"])

    def test_date_only_cannot_prove_retrieval_in_this_run(self):
        row = block()
        row["response_checked_at"] = row["content_retrieved_at"] = "2026-11-13"
        self.assertFalse(fresh.current_source_eligibility(row, START, as_of=END)["eligible"])

    def test_calendar_precision_is_not_synthetic_january_first(self):
        year = observation(2026)
        self.assertEqual((year["value"], year["precision"]), ("2026", "year"))
        policy = {"date_basis": "publication", "since": "2026", "until": "2026"}
        self.assertEqual(fresh.evaluate_window([year], policy, as_of=END), "unknown")
        self.assertEqual(fresh.evaluate_window([observation("2027")], policy, as_of=END), "outside")

    def test_query_bounds_are_inclusive_but_observation_precision_is_unchanged(self):
        lower, upper = fresh.window_bounds({"since": "2024-02", "until": "2024-02"})
        self.assertEqual(lower.isoformat(), "2024-02-01T00:00:00+00:00")
        self.assertEqual(upper.isoformat(), "2024-02-29T23:59:59.999999+00:00")
        self.assertEqual(observation("2024-02")["precision"], "month")


class EventMeaningIndependentTests(OfflineIndependentCase):
    def test_current_retrieval_is_not_recent_publication(self):
        row = block()
        self.assertTrue(fresh.current_source_eligibility(
            row, START, as_of=END, policy=RECENT, check_event_window=False)["eligible"])
        result = fresh.current_source_eligibility(row, START, as_of=END, policy=RECENT)
        self.assertFalse(result["eligible"])
        self.assertIn("event_window_outside", result["reasons"])

    def test_new_crossref_deposit_is_not_a_new_publication(self):
        rows = fresh.source_date_observations("crossref", {
            "published": {"date-parts": [[2017]]},
            "deposited": {"date-time": "2026-11-12T12:00:00Z"},
        })
        self.assertEqual(fresh.evaluate_window(rows, RECENT, as_of=END), "outside")
        self.assertEqual(fresh.evaluate_window(
            rows, {**RECENT, "date_basis": "provider_update"}, as_of=END), "matches")
        self.assertIn(observation("2017", field="published.date-parts"), rows)

    def test_new_company_page_does_not_make_an_old_formation_new(self):
        rows = fresh.source_date_observations("company_formation_page", {
            "published_at": "2026-11-12", "claim_type": "founder_statement",
            "event_date": "2020-02-01",
        })
        self.assertEqual(fresh.evaluate_window(rows, RECENT, as_of=END), "matches")
        self.assertEqual(fresh.evaluate_window(
            rows, {**RECENT, "date_basis": "formation"}, as_of=END), "outside")

    def test_release_and_repository_activity_are_separate_clocks(self):
        for pushed, released, activity, release in (
            ("2019-01-01T00:00:00Z", "2026-11-12T12:00:00Z", "outside", "matches"),
            ("2026-11-12T12:00:00Z", "2019-01-01T00:00:00Z", "matches", "outside"),
        ):
            with self.subTest(pushed=pushed):
                rows = fresh.source_date_observations("github", {
                    "top_repos": [{"pushed_at": pushed, "release_at": released}]})
                for basis, expected in (("activity", activity), ("release", release)):
                    self.assertEqual(fresh.evaluate_window(
                        rows, {**RECENT, "date_basis": basis}, as_of=END), expected)

    def test_bounded_repository_dates_do_not_claim_all_repositories(self):
        rows = fresh.source_date_observations("github", {"top_repos": [
            {"pushed_at": "2019-01-01T00:00:00Z"},
            {"pushed_at": "2020-01-01T00:00:00Z"},
            {"pushed_at": "2026-11-12T12:00:00Z"},
        ]})
        self.assertTrue(all("top_repos[2]" not in row["source_field"] for row in rows))
        self.assertEqual(fresh.evaluate_window(
            rows, {**RECENT, "date_basis": "activity"}, as_of=END), "outside")


class CurrentArchiveIndependentTests(OfflineIndependentCase):
    def test_default_plan_real_cli_is_offline_current_intent_in_both_aliases(self):
        for entry in (stargate.main, macondo.main):
            with self.subTest(entry=entry):
                output = io.StringIO()
                code = entry(["research", "--query", "Selected robotics research",
                              "--via-factory", "--sql-plan", "--json"], stdout=output)
                self.assertEqual(code, 0, output.getvalue())
                plan = json.loads(output.getvalue())
                self.assertEqual(plan["execution"], "UNEXECUTED")
                self.assertEqual(plan["freshness_context"]["mode"], "current")
                self.assertEqual(plan["provider_requests"], 0)
                self.assertEqual(plan["database_requests"], 0)
                self.assertEqual(plan["writes"], 0)
                self.assertTrue(all(row["status"] == "not_checked"
                                    for row in plan["freshness_context"]["source_outcomes"]))

    def test_fetched_now_historical_paper_keeps_its_original_date(self):
        data = bundle()
        original = copy.deepcopy(data)
        paper = research.render_markdown(data)
        self.assertIn("2017-06-12", paper)
        self.assertIn(READ, paper)
        self.assertIn("can still describe old or unknown events", paper)
        self.assertEqual(data, original)

    def test_current_bundle_reprint_is_as_of_original_run_not_a_new_check(self):
        data = bundle()
        original = copy.deepcopy(data)
        paper = research.render_markdown(data)
        self.assertIn("As of original research run: " + START, paper)
        self.assertIn("Export time is not a new source check", paper)
        self.assertIn("not evidence of conditions at re-export time", paper)
        self.assertEqual(data, original)

    def test_source_check_cannot_precede_content_but_may_be_a_later_assessment(self):
        data = bundle()
        data["sources"][0]["checked_at"] = "2026-11-13T00:00:00Z"
        with self.assertRaises(ServiceError):
            research.validate_bundle(data)
        data["sources"][0]["checked_at"] = "2026-11-13T00:00:00.200000Z"
        research.validate_bundle(data)

    def test_recent_claim_cannot_use_historical_paper_but_context_can(self):
        data = bundle()
        data["freshness_context"]["policy"] = fresh.normalize_policy(RECENT)
        with self.assertRaises(ServiceError):
            research.validate_bundle(data)
        data["sections"][0]["paragraphs"][0]["claim_scope"] = "historical_context"
        paper = research.render_markdown(data)
        self.assertIn("No current findings are supported", paper)
        self.assertIn("Historical context, not evidence of current conditions", paper)
        self.assertIn("2017-06-12", paper)

    def test_bundle_from_previous_run_cannot_be_restamped_current(self):
        data = bundle()
        data["freshness_context"]["research_started_at"] = "2026-11-13T00:00:00.100001Z"
        with self.assertRaises(ServiceError):
            research.validate_bundle(data)

    def test_old_input_schemas_and_explicit_or_implicit_archive_preserve_dates(self):
        for schema in ("macondo.research.v1", "stargate.research.v1"):
            for explicit in (False, True):
                with self.subTest(schema=schema, explicit=explicit):
                    data = bundle()
                    data["schema_version"] = schema
                    if explicit:
                        data["freshness_context"] = {"mode": "archive"}
                    else:
                        del data["freshness_context"]
                    original = copy.deepcopy(data)
                    paper = research.render_markdown(data)
                    self.assertIn("Archive / as-of export", paper)
                    self.assertIn(READ, paper)
                    self.assertIn("2017-06-12", paper)
                    self.assertEqual(data, original)

    def test_every_selected_source_needs_an_outcome(self):
        data = bundle()
        data["freshness_context"]["selected_sources"].append("arxiv")
        with self.assertRaises(ServiceError):
            research.validate_bundle(data)

    def test_failed_blocked_and_not_checked_sources_stay_visible(self):
        data = bundle()
        for source, status, reason in (
            ("semantic_scholar", "failed", "Direct provider HTTP 429, no fallback."),
            ("uspto_odp", "blocked", "Existing access missing."),
            ("arxiv", "not_checked", "Question action budget exhausted."),
        ):
            data["freshness_context"]["selected_sources"].append(source)
            data["freshness_context"]["source_outcomes"].append(
                {"source": source, "status": status, "source_ids": [], "reason": reason})
        paper = research.render_markdown(data)
        for text in ("Could not verify:", "Not checked:", "HTTP 429",
                     "Existing access missing", "Question action budget exhausted"):
            self.assertIn(text, paper)

    def test_failed_source_cannot_supply_old_finding_as_current(self):
        data = bundle()
        data["freshness_context"]["source_outcomes"][0].update(
            status="failed", reason="Source request failed.")
        with self.assertRaises(ServiceError):
            research.validate_bundle(data)

    def test_all_failed_sources_allow_only_honest_historical_context(self):
        data = bundle()
        data["freshness_context"]["source_outcomes"][0].update(
            status="failed", source_ids=[], reason="No current response.")
        data["sections"][0]["paragraphs"][0]["claim_scope"] = "historical_context"
        self.assertIn("No current findings are supported", research.render_markdown(data))

    def test_future_top_level_source_stamp_is_not_accepted_as_current(self):
        data = bundle()
        data["sources"][0]["checked_at"] = (
            datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        with self.assertRaises(ServiceError):
            research.validate_bundle(data)

    def test_native_metadata_stays_caller_reported_not_attested(self):
        data = bundle()
        data["sources"][0]["freshness"] = block(native=True)
        data["sources"][0]["tool"]["name"] = "FetchUrl"
        data["freshness_context"]["selected_sources"] = ["web"]
        data["freshness_context"]["source_outcomes"][0]["source"] = "web"
        paper = research.render_markdown(data)
        self.assertIn("caller-reported, not machine-attested", paper)
        self.assertIn("caller_reported_native_read", paper)


class GatewaySafetyIndependentTests(OfflineIndependentCase):
    def test_native_handoff_is_not_a_current_source_read(self):
        for source in ("web", "pubmed"):
            with self.subTest(source=source):
                result = research_sources.fetch(source, {"query": "Public synthetic research"},
                                                allow_network=True)
                self.assertFalse(result["executed"])
                self.assertEqual(result["metrics"]["requests_used"], 0)
                self.assertEqual(result["evidence"], [])
                self.assertEqual(research_sources.as_export_sources(result), [])
                self.assertFalse(fresh.current_source_eligibility(
                    result["freshness"], START)["eligible"])

    def test_fixture_transport_never_counts_as_a_current_retrieval(self):
        transport = Mock(return_value={"message": {
            "DOI": "10.1234/synthetic", "title": ["Synthetic metadata"],
            "published": {"date-parts": [[2017]]}}})
        result = research_sources.fetch(
            "crossref", {"identifier_kind": "doi", "target": "10.1234/synthetic"},
            allow_network=True, transport=transport)
        self.assertTrue(transport.called)
        self.assertEqual(result["freshness"]["retrieval_status"], "fixture")
        self.assertIsNone(result["freshness"]["content_retrieved_at"])
        self.assertFalse(fresh.current_source_eligibility(
            result["freshness"], START)["eligible"])

    def test_holds_and_private_queries_do_not_turn_freshness_into_permission(self):
        cases = [
            ("devpost", {"identifier_kind": "doi", "target": "10.1234/synthetic"}),
            ("crossref", {"identifier_kind": "doi", "target": "10.1234/synthetic",
                          "person_id": "private-link"}),
            ("web", {"query": "Public synthetic research", "private_notes": "Private context"}),
        ]
        for source, query in cases:
            with self.subTest(source=source):
                transport = Mock(side_effect=AssertionError("No source call permitted"))
                result = research_sources.fetch(source, query, allow_network=True, transport=transport)
                transport.assert_not_called()
                self.assertEqual(result["metrics"]["requests_used"], 0)
                self.assertFalse(result["persistable"])
                self.assertFalse(fresh.current_source_eligibility(
                    result["freshness"], START)["eligible"])

    def test_partial_freshness_policy_does_not_disable_default_current_fetch(self):
        self.assertEqual(fresh.normalize_policy({"since": "2026"}), {
            "require_current_fetch": True, "date_basis": None, "since": "2026", "until": None})
        data = bundle()
        data["freshness_context"]["policy"]["require_current_fetch"] = False
        with self.assertRaises(ServiceError):
            research.validate_bundle(data)


class NativeSnapshotIndependentTests(OfflineIndependentCase):
    URL = "https://qa-company.example.com/about"
    PAGE = ("Published November 12, 2026.\n"
            "Acme Robotics was founded in 2020.\n"
            "In November 2026 Acme Robotics announced a seed round.")
    CLAIM = {"company": "Acme Robotics", "claim_type": "founder_statement",
             "quote": "Acme Robotics was founded in 2020.",
             "claim_date": "2026-11-12", "event_date": 2020}

    def receipt(self, url=None):
        return pages.fetch_receipt(
            {"effectiveUrl": url or self.URL, "metadata": {"statusCode": 200}},
            started_at=START, completed_at=READ, research_started_at=START)

    def formation(self, *, claims=None, receipt=True, **extra):
        decision = pages.route("company_formation_page", url=self.URL,
                               today=date(2026, 11, 12), robots={
                                   "status": 200, "text": "User-agent: *\nDisallow: /private/\n",
                                   "checked_at": START})
        values = {
            "decision": decision, "source_id": "S1", "page_title": "Acme Robotics",
            "publisher": "company", "publisher_name": "Acme Robotics",
            "published_at": "2026-11-12",
            "now": datetime.fromisoformat(END.replace("Z", "+00:00")),
            "read_receipt": self.receipt() if receipt is True else receipt,
            "freshness": {"date_basis": "formation", "since": "2026"},
        }
        values.update(extra)
        return pages.formation_source(
            self.PAGE, copy.deepcopy([self.CLAIM] if claims is None else claims), **values)

    def test_reported_read_keeps_old_event_and_original_year_precision(self):
        result = self.formation()
        row = result["export_source"]["freshness"]
        self.assertEqual(row["retrieval_basis"], "caller_reported_native_read")
        dates = [o for o in row["date_observations"] if o["basis"] == "formation"]
        self.assertEqual([(o["value"], o["precision"]) for o in dates], [("2020", "year")])
        self.assertEqual(row["event_window"], "outside")
        self.assertFalse(fresh.current_source_eligibility(row, START, as_of=END)["eligible"])
        self.assertTrue(fresh.current_source_eligibility(
            row, START, as_of=END, check_event_window=False)["eligible"])

    def test_claim_date_without_event_date_is_not_new_formation(self):
        result = self.formation(claims=[{**self.CLAIM, "event_date": None}])
        row = result["export_source"]["freshness"]
        self.assertFalse(any(o["basis"] == "formation" for o in row["date_observations"]))
        self.assertEqual(row["event_window"], "unknown")

    def test_recent_funding_event_does_not_replace_historical_formation(self):
        funding = {"company": "Acme Robotics", "claim_type": "funding_announcement",
                   "quote": "In November 2026 Acme Robotics announced a seed round.",
                   "event_date": "2026-11"}
        row = self.formation(claims=[self.CLAIM, funding])["export_source"]["freshness"]
        self.assertEqual(row["event_window"], "outside")
        self.assertIn(("funding", "2026-11", "month"),
                      [(o["basis"], o["value"], o["precision"]) for o in row["date_observations"]])

    def test_same_host_redirect_does_not_authorize_a_different_private_page(self):
        with self.assertRaises(SourceError):
            self.formation(receipt=self.receipt(
                "https://qa-company.example.com/private/company"))

    def test_bare_page_and_date_cannot_supply_current_native_evidence(self):
        result = self.formation(receipt=None, checked_at=READ)
        source = result["export_source"]
        self.assertFalse(fresh.current_source_eligibility(
            source["freshness"], START, as_of=END)["eligible"])
        data = bundle()
        data["sources"] = [source]
        data["sections"][0]["paragraphs"][0]["basis"] = "web_page"
        context = data["freshness_context"]
        context["selected_sources"] = ["company_formation_page"]
        context["source_outcomes"][0]["source"] = "company_formation_page"
        with self.assertRaises(ServiceError):
            research.validate_bundle(data)
        data["freshness_context"] = {"mode": "archive"}
        self.assertIn("Archive / as-of export", research.render_markdown(data))

    def test_gateway_native_handoff_preserves_requested_event_policy(self):
        policy = {"date_basis": "formation", "since": "2026"}
        result = research_sources.fetch(
            "company_formation_page", {"identifier_kind": "public_url", "target": self.URL},
            allow_network=True, freshness=policy)
        self.assertEqual(result["native_plan"]["freshness"]["policy"], fresh.normalize_policy(policy))
        self.assertFalse(result["executed"])
        self.assertEqual(result["metrics"]["requests_used"], 0)

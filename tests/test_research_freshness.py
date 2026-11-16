"""Offline freshness contract, real gateway entry point and unchanged legacy path."""
import copy
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from scrapers import research_freshness as freshness, research_sources as gateway
from scrapers.sources import github_graphql, registry
from tests.test_research_sources import BUDGET, CROSSREF, DOI, EUROPE, GH, run
from tests.test_source_openalex_ror import WORK_ROWS
from tests.test_source_contract_v3 import PAGE_SPEC, ROBOTS

START = "2026-11-12T01:00:00+00:00"
READ = "2026-11-12T02:00:00+00:00"
END = "2026-11-12T03:00:00+00:00"


def observation(value, basis="publication", field="published"):
    return freshness.date_observation(basis, field, value)


def block(**kwargs):
    return freshness.build_freshness(
        retrieval_status="retrieved_this_fetch", retrieval_basis="gateway_http",
        response_checked_at=READ, content_retrieved_at=READ, **kwargs)


class PolicyTests(unittest.TestCase):
    def test_exact_safe_defaults_and_no_mutation(self):
        expected = {"require_current_fetch": True, "date_basis": None, "since": None, "until": None}
        self.assertEqual(freshness.normalize_policy(), expected)
        first = freshness.normalize_policy()
        first["require_current_fetch"] = False
        self.assertEqual(freshness.normalize_policy(), expected)

    def test_invalid_policy_types_dates_and_extra_fields(self):
        cases = [[], {"fresh": True}, {"require_current_fetch": 1}, {"date_basis": []},
                 {"date_basis": "created_at"}, {"since": "2026-02-30"}, {"until": True},
                 {"since": "2026-05", "until": "2026-04"}, {"since": "yesterday"}, {"since": 2026}]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                freshness.normalize_policy(case)

    def test_precision_is_retained_not_invented(self):
        for value, precision in (("2025", "year"), ("2025-02", "month"), ("2024-02-29", "day"),
                                 ("2025-02-03T12:13:14-05:00", "timestamp")):
            with self.subTest(value=value):
                row = observation(value)
                self.assertEqual(row["value"], value)
                self.assertEqual(row["precision"], precision)
        self.assertIsNone(observation("2025-02-29"))
        self.assertIsNone(observation("2025-02-03T12:00:00"))
        self.assertIsNone(observation("2025-02-03T12Z"))
        self.assertIsNone(freshness.date_observation([], "published", "2025"))

    def test_public_inclusive_bounds_and_utc_offsets(self):
        lower, upper = freshness.window_bounds({"since": "2024-02", "until": "2024-02"})
        self.assertEqual(lower.isoformat(), "2024-02-01T00:00:00+00:00")
        self.assertEqual(upper.isoformat(), "2024-02-29T23:59:59.999999+00:00")
        lower, upper = freshness.window_bounds({"since": "2025-01-01T01:00:00+01:00"})
        self.assertEqual(lower.isoformat(), "2025-01-01T00:00:00+00:00")
        self.assertIsNone(upper)
        self.assertEqual(freshness.window_bounds({}), (None, None))

    def test_window_matches_outside_unknown_and_not_requested(self):
        policy = {"since": "2025-03-01", "until": "2025-03-31", "date_basis": "publication"}
        for value, expected in (("2025-03-02", "matches"), ("2024", "outside"),
                                ("2025", "unknown"), ("2025-03", "matches")):
            with self.subTest(value=value):
                self.assertEqual(freshness.evaluate_window([observation(value)], policy), expected)
        self.assertEqual(freshness.evaluate_window([], policy), "unknown")
        self.assertEqual(freshness.evaluate_window([], {}), "not_requested")
        self.assertEqual(freshness.evaluate_window([observation("2025-03-02", "revision")], policy), "unknown")

    def test_partial_year_and_future_event_never_become_today(self):
        policy = {"since": "2026", "date_basis": "publication"}
        self.assertEqual(freshness.evaluate_window([observation("2026")], policy, as_of=END), "unknown")
        self.assertEqual(freshness.evaluate_window([observation("2027-01-01")], policy, as_of=END), "outside")

    def test_source_windows_and_correct_preprint_semantics(self):
        policy = freshness.policy_for_query("preprints", {"target": {
            "date_from": "2026-10-01", "date_to": "2026-10-31"}})
        self.assertEqual(policy["date_basis"], "revision")
        self.assertEqual(policy["since"], "2026-10-01")
        rows = freshness.source_date_observations("preprints", {
            "version": 4, "publication_date": "2026-10-12", "version_posted_at": "2026-10-12"})
        self.assertEqual([row["basis"] for row in rows], ["revision"])
        rows = freshness.source_date_observations("preprints", {
            "version_posted_at": "2026-10-12", "original_posted_at": "2020-04-01"})
        self.assertEqual({row["basis"] for row in rows}, {"revision", "publication"})
        self.assertEqual(freshness.policy_for_query("semantic_scholar", {
            "target": {"year": "2025-2026"}})["until"], "2026")

    def test_crossref_precision_metadata_and_awards_are_distinct(self):
        rows = freshness.source_date_observations("crossref", {
            "published": {"date-parts": [[2020, 2]]}, "created": {"date-time": "2026-10-01T12:00:00Z"}})
        self.assertEqual(rows[0], observation("2020-02", field="published.date-parts"))
        self.assertEqual(rows[1]["basis"], "provider_update")
        self.assertEqual(freshness.source_date_observations("nsf_awards", {
            "start_date": "2026-01-01", "end_date": "2027-12-01"}), [])
        self.assertEqual(freshness.source_date_observations("nsf_awards", {
            "award_date": "2025-01-02"})[0]["basis"], "award")
        self.assertEqual(freshness.source_date_observations("company_formation_page", {
            "claim_date": "2026-01-01", "event_type": "funding"}), [])
        self.assertIsNotNone(observation("2026-01-01", "funding", "round_announced_at"))

    def test_existing_hn_hf_and_candidate_date_fields(self):
        self.assertEqual(freshness.source_date_observations("hn", {"time": 0})[0]["value"],
                         "1970-01-01T00:00:00+00:00")
        self.assertEqual(freshness.source_date_observations("huggingface", {
            "last_modified": "2026-10-01"})[0]["basis"], "activity")
        row = freshness.source_date_observations("openalex", {"works": [{"publication_year": 2025}]})[0]
        self.assertEqual(row["source_field"], "works[0].publication_year")
        self.assertEqual(row["precision"], "year")

    def test_company_statement_and_funding_dates_never_become_founding_dates(self):
        rows = freshness.source_date_observations("company_formation_page", {"claims": [
            {"claim_type": "founder_statement", "claim_date": "2026-10-01", "event_date": "2018"},
            {"claim_type": "funding_announcement", "claim_date": "2026-10-01", "event_date": "2026-09"},
            {"claim_type": "program_participation", "claim_date": "2026-10-01", "event_date": "2026"},
        ]})
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["basis"], "formation")
        self.assertEqual(rows[0]["value"], "2018")
        self.assertEqual(rows[1]["basis"], "funding")
        self.assertEqual(freshness.evaluate_window(rows, {"since": "2026", "date_basis": "formation"}), "outside")
        self.assertEqual(freshness.evaluate_window(rows, {"since": "2026", "date_basis": "funding"}), "matches")


class CitationEligibilityTests(unittest.TestCase):
    def eligible(self, row, **kwargs):
        return freshness.current_source_eligibility(row, START, as_of=END, **kwargs)

    def test_actual_run_boundary_not_a_ttl(self):
        self.assertTrue(self.eligible(block())["eligible"])
        later_run = "2026-11-12T02:00:01+00:00"
        result = freshness.current_source_eligibility(block(), later_run, as_of=END)
        self.assertFalse(result["eligible"])
        self.assertIn("before_research_run", result["reasons"])
        self.assertTrue(freshness.current_source_eligibility(block(), "2026-01-01T00:00:00Z",
                                                            as_of=END)["eligible"])

    def test_context_window_recomputed_not_trusted_or_downgraded(self):
        row = block(policy={"date_basis": "publication", "require_current_fetch": False},
                    date_observations=[observation("2020")])
        row["event_window"] = "matches"
        row["policy"]["since"] = "2020"
        result = self.eligible(row, policy={"since": "2025", "date_basis": "publication"})
        self.assertFalse(result["eligible"])
        self.assertIn("event_window_outside", result["reasons"])
        row = block(policy={"require_current_fetch": False})
        self.assertFalse(freshness.current_source_eligibility(
            row, "2026-11-12T02:00:01Z", as_of=END, policy={})["eligible"])

    def test_source_scope_can_differ_from_context_policy(self):
        row = block(policy={"date_basis": "revision", "since": "2026-10", "until": "2026-10"},
                    date_observations=[observation("2026-10-12", "revision")])
        self.assertTrue(self.eligible(row, policy={"since": "2026-01", "until": "2026-11"})["eligible"])

    def test_checked_empty_is_outcome_only(self):
        row = freshness.build_freshness(retrieval_status="checked_empty", retrieval_basis="gateway_http",
                                        response_checked_at=READ, content_retrieved_at=None)
        self.assertFalse(self.eligible(row)["eligible"])
        self.assertTrue(self.eligible(row, allow_empty=True)["eligible"])
        self.assertTrue(self.eligible(row, allow_empty=True, policy={"since": "2026"})["eligible"])

    def test_current_retrieval_of_historical_paper_counts_in_ledger_not_current_findings(self):
        row = block(date_observations=[observation("2020")])
        requested = {"since": "2026", "date_basis": "publication"}
        self.assertFalse(self.eligible(row, policy=requested)["eligible"])
        self.assertTrue(self.eligible(row, policy=requested, check_event_window=False)["eligible"])

    def test_fixture_failed_plan_and_unverified_never_current(self):
        for status, basis in (("fixture", "none"), ("not_executed", "none"),
                              ("attempt_failed", "gateway_http"), ("unverified", "none")):
            row = freshness.build_freshness(retrieval_status=status, retrieval_basis=basis,
                                            response_checked_at=None, content_retrieved_at=None)
            self.assertFalse(self.eligible(row)["eligible"])

    def test_native_is_explicitly_caller_reported_not_gateway_attestation(self):
        row = freshness.build_freshness(retrieval_status="native_reported",
                                        retrieval_basis="caller_reported_native_read",
                                        response_checked_at=READ, content_retrieved_at=READ)
        self.assertTrue(self.eligible(row)["eligible"])
        row["retrieval_basis"] = "gateway_http"
        self.assertFalse(self.eligible(row)["eligible"])

    def test_future_machine_timestamps_and_inconsistent_precision_rejected(self):
        row = block()
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        row["response_checked_at"] = future
        with self.assertRaises(ValueError):
            freshness.validate_source_freshness(row)
        row = block(date_observations=[observation("2025")])
        row["date_observations"][0]["precision"] = "day"
        with self.assertRaises(ValueError):
            freshness.validate_source_freshness(row)


class GatewayFreshnessTests(unittest.TestCase):
    def live_path(self, source="crossref", kind="doi", target=DOI, payload=CROSSREF, status=200, headers=None,
                  freshness_policy=None):
        raw = Mock()
        raw.status, raw.headers = status, headers or {}
        raw.read.return_value = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        opened = Mock()
        opened.__enter__ = Mock(return_value=raw)
        opened.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = opened
        with patch.object(registry, "build_opener", return_value=opener):
            result = gateway.fetch(source, {"identifier_kind": kind, "target": target},
                                   budget=BUDGET, allow_network=True, freshness=freshness_policy)
        return result, opener.open.call_args.args[0]

    def test_live_path_binds_validated_record_and_exports_flat_sidecar(self):
        result, request = self.live_path(headers={
            "Date": "Thu, 12 Nov 2026 02:00:00 GMT", "Age": "17",
            "Last-Modified": "Mon, 02 Feb 2026 00:00:00 GMT", "Authorization": "DROP-SECRET"})
        sidecar = result["freshness"]
        self.assertEqual(sidecar["retrieval_status"], "retrieved_this_fetch")
        self.assertEqual(sidecar["retrieval_basis"], "gateway_http")
        self.assertTrue(sidecar["content_retrieved_at"])
        self.assertEqual(request.get_header("Cache-control"), "no-cache")
        self.assertEqual(result["metrics"]["http"][0]["http_observations"]["age_seconds"], 17)
        self.assertNotIn("DROP-SECRET", json.dumps(result))
        self.assertNotIn("age", result["metrics"]["http"][0]["quota_hints"])
        exported = gateway.as_export_sources(result)
        self.assertEqual(exported[0]["freshness"], result["record_freshness"][0])
        self.assertNotIn("freshness", result["evidence"][0])
        self.assertEqual(sum(len(gateway._encoded(row)) for row in result["evidence"]),
                         result["metrics"]["bytes_emitted"])

    def test_plan_native_hold_and_invalid_policy_are_network_free(self):
        for source, query, policy in (
            ("crossref", {"identifier_kind": "doi", "target": DOI}, None),
            ("web", {"query": "public robotics"}, None),
            ("devpost", {"identifier_kind": "doi", "target": DOI}, None),
            ("crossref", {"identifier_kind": "doi", "target": DOI}, {"fresh": True}),
        ):
            result = gateway.fetch(source, query, freshness=policy)
            self.assertEqual(result["freshness"]["retrieval_status"], "not_executed")
            self.assertEqual(result["metrics"]["requests_used"], 0)

    def test_native_planner_receives_same_normalized_freshness_policy(self):
        result = gateway.fetch("company_formation_page", {
            "identifier_kind": "public_url", "target": "https://example.edu/public-page"},
            freshness={"since": "2026", "date_basis": "funding"})
        self.assertEqual(result["status"], "requires_native_tools", result["errors"])
        self.assertEqual(result["native_plan"]["freshness"]["policy"], result["freshness"]["policy"])
        self.assertEqual(result["native_plan"]["freshness"]["retrieval_status"], "not_executed")
        self.assertEqual(result["metrics"]["requests_used"], 0)

    def test_fixture_data_never_becomes_live_freshness(self):
        result, _ = run("crossref", "doi", DOI, CROSSREF)
        self.assertEqual(result["freshness"]["retrieval_status"], "fixture")
        self.assertIsNone(result["record_freshness"][0]["content_retrieved_at"])

    def test_empty_success_is_not_absence_or_retrieved_source(self):
        result, _ = self.live_path("europe_pmc", payload={"hitCount": 0, "resultList": {"result": []}})
        self.assertEqual(result["freshness"]["retrieval_status"], "checked_empty")
        self.assertEqual(result["record_freshness"], [])
        self.assertEqual(gateway.as_export_sources(result), [])

    def test_schema_failure_and_bodyless304_are_not_fresh(self):
        for payload, status in (({}, 200), (b"{malformed", 200), (None, 304), ({"error": "rate limited"}, 429)):
            with self.subTest(status=status):
                result, _ = self.live_path(payload=payload, status=status)
                self.assertEqual(result["freshness"]["retrieval_status"], "attempt_failed")
                self.assertIsNone(result["freshness"]["content_retrieved_at"])
                self.assertEqual(result["evidence"], [])

    def test_explicit_historical_opt_out_does_not_change_legacy_transport(self):
        result, request = self.live_path(freshness_policy={"require_current_fetch": False})
        self.assertIsNone(request.get_header("Cache-control"))
        self.assertEqual(result["freshness"]["retrieval_status"], "retrieved_this_fetch")

    def test_real_send_path_never_rounds_ten_second_crawl_delay_down(self):
        clock, sent = [6.4], []
        def sleep(seconds):
            clock[0] += seconds
        def open_request(request, **kwargs):
            sent.append(clock[0])
            raw = Mock()
            raw.status, raw.headers = 200, {}
            raw.read.return_value = ROBOTS.encode() if request.full_url.endswith("/robots.txt") else b"page"
            opened = Mock()
            opened.__enter__ = Mock(return_value=raw)
            opened.__exit__ = Mock(return_value=False)
            return opened
        opener = Mock()
        opener.open.side_effect = open_request
        ctx = registry.SourceContext(PAGE_SPEC, {}, registry.SourceBudget(3, 2), allow_network=True)
        with patch.object(registry, "build_opener", return_value=opener), \
                patch.object(registry.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(registry.time, "sleep", side_effect=sleep):
            ctx.text("https://example.edu/one")
            ctx.text("https://example.edu/two")
        self.assertEqual(len(sent), 3)
        self.assertGreaterEqual(sent[1] - sent[0], 10.0)
        self.assertGreaterEqual(sent[2] - sent[1], 10.0)
        self.assertGreaterEqual(ctx.state["next_request_at"]["example.edu"] - sent[-1], 10.0)

    def test_robots_success_alone_is_not_retrieved_or_checked_empty(self):
        original = gateway._binding
        def collector(job, ctx):
            ctx._request("https://api.crossref.org/robots.txt", response_type="text")
            raise registry.SourceError("robots_disallowed")
        with patch.object(gateway, "_binding", return_value=(original("crossref")[0], collector)):
            result, _ = self.live_path()
        self.assertEqual(result["freshness"]["retrieval_status"], "attempt_failed")
        self.assertIsNone(result["freshness"]["content_retrieved_at"])

    def test_partial_failure_retains_successfully_retrieved_record(self):
        original = gateway._binding
        def collector(job, ctx):
            ctx.json("https://api.crossref.org/works/" + DOI)
            ctx.emit("doi:" + DOI, "https://doi.org/" + DOI, "publication", {"title": "First"})
            raise registry.SourceError("deadline_reached")
        with patch.object(gateway, "_binding", return_value=(original("crossref")[0], collector)):
            result, _ = self.live_path()
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["record_freshness"][0]["retrieval_status"], "retrieved_this_fetch")
        self.assertEqual(result["freshness"]["coverage"], "truncated")

    def test_old_fact_retained_with_outside_window_not_destroyed(self):
        result, _ = self.live_path(freshness_policy={"since": "2026-01-01"})
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["record_freshness"][0]["event_window"], "outside")

    def test_openalex_free_date_filters_and_day_precision(self):
        payload = copy.deepcopy(WORK_ROWS)
        for row in payload["results"]:
            row["publication_date"] = "2026-10-12"
        result, calls = run("openalex", "people_search", {"query": "robotics"}, payload,
                            freshness={"since": "2026-10-01", "until": "2026-10-31"})
        url = calls[0][0]
        self.assertIn("from_publication_date:2026-10-01", url)
        self.assertIn("to_publication_date:2026-10-31", url)
        self.assertIn("sort=publication_date:desc", url)
        self.assertIn("publication_date,updated_date", url)
        self.assertNotIn("from_updated_date", url)
        self.assertTrue(result["candidates"], result["errors"])
        self.assertEqual(result["record_freshness"][0]["date_observations"][0]["precision"], "day")

    def test_openalex_small_item_budget_bounds_requested_page_and_detects_more_results(self):
        payload = copy.deepcopy(WORK_ROWS)
        payload["meta"] = {"count": 99}
        result, calls = run("openalex", "people_search", {"query": "robotics"}, payload,
                            budget={**BUDGET, "max_items": 3})
        self.assertIn("per_page=3", calls[0][0])
        self.assertEqual(result["status"], "bounded")
        self.assertLessEqual(result["metrics"]["items_used"], 3)
        self.assertEqual(result["freshness"]["coverage"], "truncated")

    def test_github_research_selection_and_legacy_query_remain_separate(self):
        entries = [{"kind": "github_username", "target": "example", "person_id": None}]
        legacy = github_graphql.build_query(entries)
        research = github_graphql.build_research_query(entries)
        self.assertIn("query MacondoPublicArtifacts{", legacy["query"])
        self.assertIn("field:STARGAZERS", legacy["query"])
        self.assertNotIn("pushedAt", legacy["query"])
        self.assertIn("query StargateResearchArtifacts{", research["query"])
        self.assertIn("field:PUSHED_AT", research["query"])
        self.assertIn("defaultBranchRef{target{... on Commit{committedDate}}}", research["query"])
        self.assertIn("latestRelease{publishedAt}", research["query"])
        self.assertLessEqual(research["max_nodes"], 12)
        self.assertEqual(research["point_upper_bound"], 1)
        self.assertIn("field:UPDATED_AT", github_graphql.build_research_query(
            entries, date_basis="provider_update")["query"])

    def test_github_activity_revision_release_are_explicit_and_bounded(self):
        repo = copy.deepcopy(GH["data"]["p0r0"])
        repo.update(pushedAt="2026-10-12T12:00:00Z", updatedAt="2026-10-13T12:00:00Z",
                    defaultBranchRef={"target": {"committedDate": "2026-10-11T12:00:00Z"}},
                    latestRelease={"publishedAt": "2025-01-01T00:00:00Z"})
        payload = {"data": {"p0": {"login": "org", "databaseId": 1,
                                   "repositories": {"totalCount": 20, "nodes": [repo]}},
                            "rateLimit": {"cost": 1, "limit": 5000, "remaining": 4999}}}
        with patch.object(github_graphql, "credential", return_value="fixture"):
            result, _ = run("github", "github_username", "org", payload, freshness={"since": "2026-01-01"})
        self.assertEqual(result["status"], "bounded", result["errors"])
        data = result["evidence"][0]["data"]
        self.assertEqual(data["rule"], "top2_public_original_by_push")
        self.assertEqual(data["top_repos"][0]["release_at"], "2025-01-01T00:00:00Z")
        self.assertIn("not_maximum", data["release_semantics"])
        self.assertEqual(result["record_freshness"][0]["event_window"], "matches")
        self.assertEqual({row["basis"] for row in result["record_freshness"][0]["date_observations"]},
                         {"activity", "provider_update", "release"})


if __name__ == "__main__":
    unittest.main()

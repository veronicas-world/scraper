"""Source date semantics; network calls are always injected fixtures."""
import copy
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scrapers.research_freshness import (
    evaluate_window, normalize_policy, source_date_observations,
)
from scrapers.research_sources import ResearchContext, fetch
from scrapers.sources import arxiv, preprints, semantic_scholar
from scrapers.sources.registry import SourceBudget
from tests.test_source_scholarly_research import ATOM, PAPER, PREPRINT


class ScholarlyDateTests(unittest.TestCase):
    def collect(self, module, query, payload, *, freshness=None, max_items=10):
        calls = []

        def transport(url, *, method, headers, body, response_type):
            calls.append({"url": url, "method": method, "response_type": response_type})
            return payload

        job = {"source": module.SPEC.name, **module.prepare_research_job(query)}
        ctx = ResearchContext(module.SPEC, job, SourceBudget(1, max_items),
                              allow_network=True, transport=transport)
        if freshness is not None:
            ctx.freshness_policy = normalize_policy(freshness)
        module.collect(job, ctx)
        return ctx, calls

    def test_preprint_version_one_establishes_original_date(self):
        ctx, _ = self.collect(
            preprints, {"identifier_kind": "doi", "target": PREPRINT["doi"]},
            {"messages": [{"status": "ok"}], "collection": [PREPRINT]})
        data = ctx.evidence[0]["data"]
        self.assertEqual(data["version_posted_at"], "2018-06-05")
        self.assertEqual(data["original_posted_at"], "2018-06-05")
        self.assertEqual(data["publication_date"], "2018-06-05")

    def test_preprint_original_date_requires_actual_version_one_in_response(self):
        revision = {**PREPRINT, "version": "4", "date": "2026-11-14"}
        ctx, _ = self.collect(
            preprints, {"identifier_kind": "doi", "target": PREPRINT["doi"]},
            {"messages": [{"status": "ok"}], "collection": [revision]})
        data = ctx.evidence[0]["data"]
        self.assertEqual(data["version_posted_at"], "2026-11-14")
        self.assertNotIn("original_posted_at", data)
        self.assertEqual(data["latest_version_in_response"], 4)
        self.assertNotIn("latest_version", data)

    def test_preprint_original_date_survives_latest_version_output_cap(self):
        ctx, _ = self.collect(
            preprints, {"identifier_kind": "doi", "target": PREPRINT["doi"]},
            {"messages": [{"status": "ok"}], "collection": [
                PREPRINT, {**PREPRINT, "version": "4", "date": "2026-11-14"}]},
            max_items=1)
        data = ctx.evidence[0]["data"]
        self.assertEqual(data["version"], 4)
        self.assertEqual(data["version_posted_at"], "2026-11-14")
        self.assertEqual(data["original_posted_at"], "2018-06-05")
        self.assertTrue(data["is_latest_version_in_response"])

    def test_arxiv_published_and_revised_timestamps_remain_distinct(self):
        ctx, _ = self.collect(
            arxiv, {"identifier_kind": "arxiv_id", "target": "1706.03762"}, ATOM)
        data = ctx.evidence[0]["data"]
        self.assertEqual(data["published_at"], "2017-06-12T17:57:34Z")
        self.assertEqual(data["updated_at"], "2023-08-02T00:00:00Z")

    def test_arxiv_official_atom_timezone_offset_is_preserved(self):
        stamp = "2017-06-12T13:57:34-04:00"
        ctx, _ = self.collect(
            arxiv, {"identifier_kind": "arxiv_id", "target": "1706.03762"},
            ATOM.replace("2017-06-12T17:57:34Z", stamp))
        self.assertEqual(ctx.evidence[0]["data"]["published_at"], stamp)

    def test_arxiv_missing_publication_date_is_not_retrieval_date(self):
        ctx, _ = self.collect(
            arxiv, {"identifier_kind": "topic", "target": "robotics"},
            ATOM.replace("<published>2017-06-12T17:57:34Z</published>", ""))
        self.assertFalse(ctx.evidence[0]["data"].get("published_at"))
        self.assertNotEqual(ctx.evidence[0]["data"].get("published_at"),
                            ctx.evidence[0]["retrieved_at"])

    def test_arxiv_revision_sort_does_not_claim_publication_filter(self):
        _, calls = self.collect(
            arxiv, {"identifier_kind": "topic", "target": "robotics"}, ATOM,
            freshness={"require_current_fetch": True, "date_basis": "revision",
                       "since": "2023-01-01", "until": "2023-12-31"})
        params = parse_qs(urlsplit(calls[0]["url"]).query)
        self.assertEqual(params["sortBy"], ["lastUpdatedDate"])
        self.assertNotIn("submittedDate:", params["search_query"][0])

    def test_arxiv_publication_window_is_supported_query_not_extra_parameters(self):
        ctx, calls = self.collect(
            arxiv, {"identifier_kind": "topic", "target": "robotics"}, ATOM,
            freshness={"since": "2026-11-01", "until": "2026-11-15"})
        params = parse_qs(urlsplit(calls[0]["url"]).query)
        self.assertEqual(params["search_query"],
                         ["(all:robotics) AND submittedDate:[202611010000 TO 202611160000]"])
        self.assertEqual(params["sortBy"], ["submittedDate"])
        self.assertEqual(params["max_results"], ["10"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(ctx.budget.requests_used, 1)
        # A provider returning an out-of-window record does not turn that
        # historical paper into recent evidence or trigger an extra request.
        self.assertEqual(len(ctx.evidence), 1)
        self.assertEqual(evaluate_window(
            source_date_observations("arxiv", ctx.evidence[0]["data"]),
            ctx.freshness_policy, default_basis="publication"), "outside")

    def test_arxiv_open_windows_are_left_to_shared_assessment(self):
        for policy in ({"since": "2026-11-01"},
                       {"until": "2026-11-15"}):
            with self.subTest(policy=policy):
                _, calls = self.collect(
                    arxiv, {"identifier_kind": "topic", "target": "robotics"},
                    ATOM, freshness=policy)
                params = parse_qs(urlsplit(calls[0]["url"]).query)
                self.assertEqual(params["search_query"], ["all:robotics"])

    def test_arxiv_partial_precision_and_offsets_use_shared_query_bounds(self):
        vectors = [
            ({"since": "2026", "until": "2026-11"},
             "(all:robotics) AND submittedDate:[202601010000 TO 202612010000]"),
            ({"since": "2026-11-01T00:00:00+14:00", "until": "2026-11-15T23:59:59Z"},
             "(all:robotics) AND submittedDate:[202610311000 TO 202611160000]"),
        ]
        for policy, expected in vectors:
            with self.subTest(policy=policy):
                ctx, calls = self.collect(
                    arxiv, {"identifier_kind": "topic", "target": "robotics"},
                    ATOM, freshness=policy)
                params = parse_qs(urlsplit(calls[0]["url"]).query)
                self.assertEqual(params["search_query"], [expected])
                self.assertEqual(ctx.freshness_policy["since"], policy["since"])
                self.assertEqual(ctx.freshness_policy["until"], policy["until"])

    def test_arxiv_inclusive_last_second_is_not_lost_by_minute_prefilter(self):
        atom = ATOM.replace("2017-06-12T17:57:34Z", "2026-11-15T23:59:59Z")
        ctx, calls = self.collect(
            arxiv, {"identifier_kind": "topic", "target": "robotics"}, atom,
            freshness={"since": "2026-11-15", "until": "2026-11-15"})
        query = parse_qs(urlsplit(calls[0]["url"]).query)["search_query"][0]
        self.assertEqual(query,
                         "(all:robotics) AND submittedDate:[202611150000 TO 202611160000]")
        self.assertEqual(evaluate_window(
            source_date_observations("arxiv", ctx.evidence[0]["data"]),
            ctx.freshness_policy, default_basis="publication"), "matches")

    def test_arxiv_known_historical_id_is_retrieved_not_provider_date_filtered(self):
        ctx, calls = self.collect(
            arxiv, {"identifier_kind": "arxiv_id", "target": "1706.03762"},
            ATOM, freshness={"since": "2026-11-01", "until": "2026-11-15"})
        params = parse_qs(urlsplit(calls[0]["url"]).query)
        self.assertEqual(params["id_list"], ["1706.03762"])
        self.assertNotIn("search_query", params)
        self.assertEqual(ctx.evidence[0]["data"]["published_at"],
                         "2017-06-12T17:57:34Z")

    def test_arxiv_recent_window_missing_publication_is_unknown(self):
        ctx, _ = self.collect(
            arxiv, {"identifier_kind": "topic", "target": "robotics"},
            ATOM.replace("<published>2017-06-12T17:57:34Z</published>", ""),
            freshness={"since": "2026-11-01", "until": "2026-11-15"})
        self.assertEqual(evaluate_window(
            source_date_observations("arxiv", ctx.evidence[0]["data"]),
            ctx.freshness_policy, default_basis="publication"), "unknown")

    def test_preprint_missing_date_keeps_metadata_without_inventing_original(self):
        paper = {**PREPRINT, "date": None}
        ctx, _ = self.collect(
            preprints, {"identifier_kind": "category_window", "target": {
                "category": "bioinformatics", "date_from": "2026-11-01",
                "date_to": "2026-11-15"}},
            {"messages": [{"status": "ok"}], "collection": [paper]})
        data = ctx.evidence[0]["data"]
        self.assertFalse(data.get("version_posted_at"))
        self.assertNotIn("original_posted_at", data)

    def test_preprint_year_precision_is_not_expanded_to_a_day(self):
        paper = {**PREPRINT, "date": "2018"}
        ctx, _ = self.collect(
            preprints, {"identifier_kind": "doi", "target": PREPRINT["doi"]},
            {"messages": [{"status": "ok"}], "collection": [paper]})
        self.assertEqual(ctx.evidence[0]["data"]["version_posted_at"], "2018")
        self.assertEqual(ctx.evidence[0]["data"]["original_posted_at"], "2018")

    def test_preprint_revision_window_narrows_existing_category_dates(self):
        ctx, calls = self.collect(
            preprints, {"identifier_kind": "category_window", "target": {
                "category": "bioinformatics", "date_from": "2026-11-01",
                "date_to": "2026-11-15"}},
            {"messages": [{"status": "ok"}], "collection": [
                {**PREPRINT, "version": "4", "date": "2026-11-14"}]},
            freshness={"since": "2026-11-10", "until": "2026-11-14"})
        self.assertIn("/2026-11-10/2026-11-14/0/json?", calls[0]["url"])
        self.assertEqual(len(ctx.evidence), 1)
        self.assertNotIn("original_posted_at", ctx.evidence[0]["data"])

    def test_preprint_original_publication_basis_does_not_filter_by_revision(self):
        ctx, calls = self.collect(
            preprints, {"identifier_kind": "category_window", "target": {
                "category": "bioinformatics", "date_from": "2026-11-01",
                "date_to": "2026-11-15"}},
            {"messages": [{"status": "ok"}], "collection": [
                {**PREPRINT, "version": "4", "date": "2026-11-14"}]},
            freshness={"date_basis": "publication", "since": "2026-11-10",
                       "until": "2026-11-14"})
        self.assertIn("/2026-11-01/2026-11-15/0/json?", calls[0]["url"])
        self.assertEqual(evaluate_window(
            source_date_observations("preprints", ctx.evidence[0]["data"]),
            ctx.freshness_policy, default_basis="revision"), "unknown")

    def test_preprint_disjoint_revision_window_makes_no_request(self):
        ctx, calls = self.collect(
            preprints, {"identifier_kind": "category_window", "target": {
                "category": "bioinformatics", "date_from": "2026-11-01",
                "date_to": "2026-11-15"}},
            {}, freshness={"since": "2026-12-01", "until": "2026-12-15"})
        self.assertEqual(calls, [])
        self.assertEqual(ctx.budget.requests_used, 0)
        self.assertEqual(ctx.evidence, [])

    def test_preprint_ignored_provider_prefilter_retains_outside_record(self):
        ctx, calls = self.collect(
            preprints, {"identifier_kind": "category_window", "target": {
                "category": "bioinformatics", "date_from": "2026-11-01",
                "date_to": "2026-11-15"}},
            {"messages": [{"status": "ok"}], "collection": [
                {**PREPRINT, "version": "4", "date": "2026-11-02"}]},
            freshness={"date_basis": "revision", "since": "2026-11-10",
                       "until": "2026-11-14"})
        self.assertIn("/2026-11-10/2026-11-14/0/json?", calls[0]["url"])
        self.assertEqual(evaluate_window(
            source_date_observations("preprints", ctx.evidence[0]["data"]),
            ctx.freshness_policy, default_basis="revision"), "outside")

    def test_preprint_timestamp_window_uses_shared_utc_days_without_exact_claim(self):
        ctx, calls = self.collect(
            preprints, {"identifier_kind": "category_window", "target": {
                "category": "bioinformatics", "date_from": "2026-11-01",
                "date_to": "2026-11-15"}},
            {"messages": [{"status": "ok"}], "collection": [
                {**PREPRINT, "version": "4", "date": "2026-11-09"}]},
            freshness={"date_basis": "revision", "since": "2026-11-10T00:00:00+14:00",
                       "until": "2026-11-14T23:59:59Z"})
        self.assertIn("/2026-11-09/2026-11-14/0/json?", calls[0]["url"])
        self.assertEqual(evaluate_window(
            source_date_observations("preprints", ctx.evidence[0]["data"]),
            ctx.freshness_policy, default_basis="revision"), "unknown")

    @patch.object(semantic_scholar, "credential", return_value=None)
    def test_semantic_scholar_window_intersects_existing_coarse_years(self, _):
        ctx, calls = self.collect(
            semantic_scholar, {"identifier_kind": "topic", "target": {
                "query": "robotics", "year": "2024-2027"}},
            {"total": 1, "data": [PAPER]},
            freshness={"since": "2025-11-01", "until": "2026-11-15"})
        params = parse_qs(urlsplit(calls[0]["url"]).query)
        self.assertEqual(params["year"], ["2025-2026"])
        self.assertEqual(params["limit"], ["10"])
        self.assertNotIn("publicationDate", params)
        self.assertEqual(len(ctx.evidence), 1)

    @patch.object(semantic_scholar, "credential", return_value=None)
    def test_semantic_scholar_single_year_policy_is_coarse_not_exact_days(self, _):
        _, calls = self.collect(
            semantic_scholar, {"identifier_kind": "topic", "target": "robotics"},
            {"total": 1, "data": [PAPER]},
            freshness={"since": "2026-11-01", "until": "2026-11-15"})
        params = parse_qs(urlsplit(calls[0]["url"]).query)
        self.assertEqual(params["year"], ["2026"])

    @patch.object(semantic_scholar, "credential", return_value=None)
    def test_semantic_scholar_disjoint_years_make_no_request(self, _):
        ctx, calls = self.collect(
            semantic_scholar, {"identifier_kind": "topic", "target": {
                "query": "robotics", "year": "2024-2025"}}, {},
            freshness={"since": "2026-11-01", "until": "2026-11-15"})
        self.assertEqual(calls, [])
        self.assertEqual(ctx.budget.requests_used, 0)
        self.assertEqual(ctx.evidence, [])

    @patch.object(semantic_scholar, "credential", return_value=None)
    def test_semantic_scholar_partial_window_does_not_invent_an_end_year(self, _):
        _, calls = self.collect(
            semantic_scholar, {"identifier_kind": "topic", "target": "robotics"},
            {"total": 1, "data": [PAPER]}, freshness={"since": "2026-11-01"})
        self.assertNotIn("year", parse_qs(urlsplit(calls[0]["url"]).query))

    @patch.object(semantic_scholar, "credential", return_value=None)
    def test_semantic_scholar_offset_window_uses_shared_utc_year(self, _):
        _, calls = self.collect(
            semantic_scholar, {"identifier_kind": "topic", "target": "robotics"},
            {"total": 1, "data": [PAPER]},
            freshness={"since": "2026-01-01T00:00:00+14:00",
                       "until": "2026-01-01T23:59:59Z"})
        params = parse_qs(urlsplit(calls[0]["url"]).query)
        self.assertEqual(params["year"], ["2025-2026"])

    @patch.object(semantic_scholar, "credential", return_value=None)
    def test_semantic_scholar_year_only_partial_overlap_is_unknown(self, _):
        ctx, _ = self.collect(
            semantic_scholar, {"identifier_kind": "paper_id", "target": PAPER["paperId"]},
            {**PAPER, "publicationDate": None},
            freshness={"since": "2017-06-01", "until": "2017-06-30"})
        observations = source_date_observations("semantic_scholar", ctx.evidence[0]["data"])
        self.assertEqual(observations, [
            {"basis": "publication", "source_field": "year", "value": "2017",
             "precision": "year"}])
        self.assertEqual(evaluate_window(
            observations, ctx.freshness_policy, default_basis="publication"), "unknown")

    @patch.object(semantic_scholar, "credential", return_value=None)
    def test_semantic_scholar_year_only_is_not_january_first(self, _):
        paper = copy.deepcopy(PAPER)
        paper.pop("publicationDate")
        ctx, _ = self.collect(
            semantic_scholar, {"identifier_kind": "paper_id", "target": PAPER["paperId"]},
            paper)
        data = ctx.evidence[0]["data"]
        self.assertEqual(data["year"], 2017)
        self.assertFalse(data.get("publication_date"))


class ScholarlyFreshnessGatewayTests(unittest.TestCase):
    def fetch(self, source, query, payload, freshness, *, max_items=10):
        calls = []

        def transport(url, *, method, headers, body, response_type):
            calls.append({"url": url, "headers": headers})
            return payload

        result = fetch(source, query, freshness=freshness,
                       budget={"max_requests": 1, "max_items": max_items},
                       allow_network=True, transport=transport)
        self.assertEqual(result["errors"], [])
        self.assertFalse(result["persistable"])
        self.assertFalse(result["executed"])
        self.assertEqual(result["verification_kind"], "fixture")
        self.assertEqual(result["freshness"]["retrieval_status"], "fixture")
        return result, calls

    def test_actual_gateway_passes_policy_and_preserves_historical_facts(self):
        result, calls = self.fetch(
            "arxiv", {"identifier_kind": "topic", "target": "robotics"}, ATOM,
            {"since": "2026-11-01", "until": "2026-11-15"})
        self.assertIn("submittedDate:", parse_qs(urlsplit(calls[0]["url"]).query)["search_query"][0])
        self.assertEqual(calls[0]["headers"]["Cache-Control"], "no-cache")
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["record_freshness"][0]["event_window"], "outside")
        self.assertNotIn("freshness", result["evidence"][0])
        self.assertNotIn("freshness", result["evidence"][0]["data"])

    def test_actual_gateway_preprint_revision_and_publication_are_separate(self):
        payload = {"messages": [{"status": "ok"}], "collection": [
            PREPRINT, {**PREPRINT, "version": "4", "date": "2026-11-14"}]}
        for basis, expected in (("revision", "matches"), ("publication", "outside")):
            with self.subTest(basis=basis):
                result, _ = self.fetch(
                    "preprints", {"identifier_kind": "doi", "target": PREPRINT["doi"]},
                    payload, {"date_basis": basis, "since": "2026-11-01",
                              "until": "2026-11-15"}, max_items=1)
                self.assertEqual(len(result["evidence"]), 1)
                self.assertEqual(result["evidence"][0]["data"]["version"], 4)
                sidecar = result["record_freshness"][0]
                self.assertEqual(sidecar["event_window"], expected)
                self.assertIn(
                    {"basis": "publication", "source_field": "original_posted_at",
                     "value": "2018-06-05", "precision": "day"},
                    sidecar["date_observations"])
                self.assertIn(
                    {"basis": "revision", "source_field": "version_posted_at",
                     "value": "2026-11-14", "precision": "day"},
                    sidecar["date_observations"])

    def test_actual_gateway_preprint_default_is_revision_not_fake_original(self):
        result, _ = self.fetch(
            "preprints", {"identifier_kind": "doi", "target": PREPRINT["doi"]},
            {"messages": [{"status": "ok"}], "collection": [
                {**PREPRINT, "version": "4", "date": "2026-11-14"}]},
            {"since": "2026-11-01", "until": "2026-11-15"})
        sidecar = result["record_freshness"][0]
        self.assertEqual(sidecar["event_window"], "matches")
        self.assertFalse(any(o["basis"] == "publication" for o in sidecar["date_observations"]))

    @patch.object(semantic_scholar, "credential", return_value=None)
    def test_actual_gateway_scholar_coarse_year_has_unknown_partial_overlap(self, _):
        result, calls = self.fetch(
            "semantic_scholar", {"identifier_kind": "topic", "target": {
                "query": "robotics", "year": "2016-2018"}},
            {"total": 1, "data": [{**PAPER, "publicationDate": None}]},
            {"since": "2017-06-01", "until": "2017-06-30"})
        self.assertEqual(parse_qs(urlsplit(calls[0]["url"]).query)["year"], ["2017"])
        self.assertEqual(result["record_freshness"][0]["event_window"], "unknown")
        self.assertFalse(result["evidence"][0]["data"].get("publication_date"))

    def test_actual_gateway_recent_window_missing_publication_is_unknown(self):
        result, _ = self.fetch(
            "arxiv", {"identifier_kind": "topic", "target": "robotics"},
            ATOM.replace("<published>2017-06-12T17:57:34Z</published>", ""),
            {"since": "2026-11-01", "until": "2026-11-15"})
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["record_freshness"][0]["event_window"], "unknown")

    def test_actual_gateway_preprint_missing_date_is_unknown_not_recent(self):
        result, _ = self.fetch(
            "preprints", {"identifier_kind": "category_window", "target": {
                "category": "bioinformatics", "date_from": "2026-11-01",
                "date_to": "2026-11-15"}},
            {"messages": [{"status": "ok"}], "collection": [{**PREPRINT, "date": None}]},
            None)
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["record_freshness"][0]["event_window"], "unknown")
        self.assertEqual(result["freshness"]["policy"]["since"], "2026-11-01")


if __name__ == "__main__":
    unittest.main()

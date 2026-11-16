"""Offline source-specific checks; live callability is separately recorded."""
import copy
import json
import unittest
from unittest.mock import patch

from scrapers.sources import arxiv, nih_reporter, nsf_awards, preprints, semantic_scholar
from scrapers.sources.registry import SourceBudget, SourceContext, SourceError

PAPER_ID = "a" * 40
ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"
 xmlns:o="http://a9.com/-/spec/opensearch/1.1/">
 <o:totalResults>1</o:totalResults><entry>
 <id>http://arxiv.org/abs/1706.03762v7</id><title>Attention Is All You Need</title>
 <published>2017-06-12T17:57:34Z</published><updated>2023-08-02T00:00:00Z</updated>
 <author><name>Ashish Vaswani</name></author><category term="cs.CL"/>
 <summary>DROP_ABSTRACT</summary></entry></feed>"""
PAPER = {"paperId": PAPER_ID, "title": "Attention Is All You Need", "year": 2017,
         "publicationDate": "2017-06-12", "venue": "NeurIPS", "citationCount": 100,
         "externalIds": {"ArXiv": "1706.03762", "DOI": "10.5555/3295222.3295349"},
         "authors": [{"name": "Ashish Vaswani"}], "abstract": "DROP_ABSTRACT"}
PREPRINT = {"doi": "10.1101/339747", "title": "A preprint", "authors": "One Author;Two Author",
            "server": "biorxiv", "date": "2018-06-05", "version": "1",
            "category": "bioinformatics", "license": "cc_by",
            "published": "10.1000/published", "abstract": "DROP_ABSTRACT",
            "author_corresponding": "DROP_CONTACT@example.edu"}


class ResearchFixtureContext(SourceContext):
    persistence_mode = "research"


class ScholarlyResearchTests(unittest.TestCase):
    def collect(self, module, job, payload, max_items=10):
        calls = []
        def transport(url, **kwargs):
            calls.append((url, kwargs))
            return payload
        ctx = ResearchFixtureContext(
            module.SPEC, job, SourceBudget(1, max_items, max_bytes_per_run=16384),
            allow_network=True, transport=transport, mode="lookup")
        module.collect(job, ctx)
        for row in ctx.observations:
            serialized = json.dumps(row)
            self.assertNotIn("DROP_", serialized)
            self.assertNotIn("secret-marker", serialized)
            self.assertIsNone(row["person_id"])
        self.assertEqual(ctx.candidates, [])
        return ctx, calls

    def test_gateway_preparers_accept_only_source_public_fields(self):
        vectors = [
            (nih_reporter, "pi_name_org",
             {"first_name": "Jennifer", "last_name": "Doudna", "org": "UC Berkeley",
              "fiscal_years": [2026]}, "Jennifer Doudna"),
            (nih_reporter, "org_recent_awards",
             {"org": "MIT", "since_date": "2026-01-01"}, "MIT"),
            (nsf_awards, "nsf_pi_name",
             {"name": "Regina Barzilay", "awardee": "MIT"}, "Regina Barzilay"),
            (nsf_awards, "nsf_org_program",
             {"org": "Columbia University", "program": "I-Corps",
              "date_start": "2026-01-01"}, "Columbia University"),
            (semantic_scholar, "topic", {"query": "robotics", "year": "2026"}, "robotics"),
            (preprints, "doi", {"doi": "10.1101/339747", "server": "biorxiv"}, "10.1101/339747"),
            (preprints, "category_window", {"category": "bioinformatics",
             "date_from": "2026-11-01", "date_to": "2026-11-02"}, "bioinformatics"),
        ]
        for module, kind, target, expected in vectors:
            query = {"identifier_kind": kind, "target": target}
            job = module.prepare_research_job(query)
            self.assertEqual(module.research_job(query), job)
            self.assertEqual(job["target"], expected)
            self.assertNotIn("person_id", job)
            for field in ("person_id", "tracked_entity", "notes", "store", "arbitrary"):
                with self.assertRaises(SourceError):
                    module.prepare_research_job({**query, field: "rejected"})
                with self.assertRaises(SourceError):
                    module.prepare_research_job({**query, "target": {**target, field: "rejected"}})
        self.assertEqual(arxiv.prepare_research_job(
            {"identifier_kind": "arxiv_id", "target": "1706.03762"}),
            {"identifier_kind": "arxiv_id", "target": "1706.03762"})

    def test_research_nih_amount_is_labeled_as_selected_project_row(self):
        from pathlib import Path
        from scrapers.research_sources import ResearchContext
        fixture = json.loads((Path(__file__).parent / "fixtures" / "sources" /
                              "nih_projects_pi.json").read_text())
        job = {"identifier_kind": "nih_profile_id", "target": "1900251"}
        ctx = ResearchContext(
            nih_reporter.SPEC, job, SourceBudget(1, 10), allow_network=True,
            transport=lambda *a, **k: fixture)
        nih_reporter.collect(job, ctx)
        self.assertEqual(ctx.evidence[0]["data"]["amount_scope"],
                         "selected_project_row_not_core_total")

    def test_research_grant_uses_actual_record_cap_not_old_observation_size(self):
        from pathlib import Path
        from scrapers.research_sources import ResearchContext
        fixture = json.loads((Path(__file__).parent / "fixtures" / "sources" /
                              "nih_projects_by_number.json").read_text())
        row = fixture["results"][0]
        row["project_title"] = "界" * 160
        row["organization"]["org_name"] = "界" * 100
        row["contact_pi_name"] = "界" * 90
        row["principal_investigators"] = [
            {"full_name": "界" * 80, "profile_id": i, "is_contact_pi": i == 1}
            for i in range(1, 4)]
        job = {"identifier_kind": "project_num", "target": "5R01DK102815-05"}
        ctx = ResearchContext(
            nih_reporter.SPEC, job, SourceBudget(1, 10), allow_network=True,
            transport=lambda *a, **k: fixture)
        nih_reporter.collect(job, ctx)
        self.assertEqual(len(ctx.evidence), 1)
        data = ctx.evidence[0]["data"]
        self.assertEqual(data["title"], "界" * 160)
        self.assertEqual(data["org_name"], "界" * 100)
        self.assertEqual(data["pis"][0]["name"], "界" * 80)
        self.assertNotIn("research_compaction", data)
        self.assertLessEqual(len(json.dumps(ctx.evidence[0], ensure_ascii=False).encode()),
                             ctx.max_record_bytes)

    def test_research_grant_exact_4096_boundary_and_overflow_are_honest(self):
        from scrapers.research_sources import ResearchContext
        from scrapers.sources._grant_facts import fit_grant
        source_id, url = "core:R01DK102815", "https://reporter.nih.gov/project-details/9754113"
        ctx = ResearchContext(nih_reporter.SPEC, {}, SourceBudget(0, 2))
        data = {"title": "界" * 160, "org_name": "界" * 100,
                "pis": [{"name": "界" * 80, "profile_id": 123}],
                "award_amount": 355904, "award_notice_date": "2019-07-03"}
        extra = ctx.max_record_bytes - ctx.research_record_size(
            source_id, url, "grant_award", data)
        self.assertGreater(extra, 0)
        data["title"] += "X" * extra
        self.assertEqual(ctx.research_record_size(source_id, url, "grant_award", data), 4096)
        fitted = fit_grant(ctx, source_id, url, data,
                           text_fields=("title", "org_name"))
        self.assertEqual(fitted["title"], data["title"])
        self.assertEqual(fitted["org_name"], data["org_name"])
        self.assertNotIn("research_compaction", fitted)
        ctx.emit(source_id, url, "grant_award", fitted)
        self.assertEqual(len(json.dumps(ctx.evidence[0], ensure_ascii=False, sort_keys=True,
                                        separators=(",", ":")).encode()), 4096)
        overflow = {**data, "title": data["title"] + "界"}
        fitted = fit_grant(ctx, source_id, url, overflow,
                           text_fields=("title", "org_name"))
        self.assertEqual(fitted["award_amount"], 355904)
        self.assertEqual(fitted["award_notice_date"], "2019-07-03")
        self.assertEqual(fitted["org_name"], data["org_name"])
        self.assertTrue(fitted["research_compaction"]["partial"])
        self.assertIn("title", fitted["research_compaction"]["truncated_fields"])
        self.assertLessEqual(ctx.research_record_size(source_id, url, "grant_award", fitted), 4096)

    def test_research_nsf_preserves_fitting_unicode_pi_and_copi_names(self):
        from pathlib import Path
        from scrapers.research_sources import ResearchContext
        fixture = json.loads((Path(__file__).parent / "fixtures" / "sources" /
                              "nsf_awards_pi.json").read_text())
        for row in fixture["response"]["award"]:
            row["title"] = "界" * 160
            row["awardeeName"] = "界" * 100
            row["pdPIName"] = "界" * 90
            row["coPDPI"] = ["界" * 80] * 3
        ctx = ResearchContext(
            nsf_awards.SPEC, {"identifier_kind": "nsf_pi_name", "target": "Regina Barzilay"},
            SourceBudget(1, 10), allow_network=True, transport=lambda *a, **k: fixture)
        nsf_awards.collect(ctx.job, ctx)
        self.assertEqual(len(ctx.evidence), 2)
        for fact in ctx.evidence:
            self.assertEqual(fact["data"]["title"], "界" * 160)
            self.assertEqual(fact["data"]["awardee_name"], "界" * 100)
            self.assertEqual(fact["data"]["pi_name"], "界" * 90)
            self.assertEqual(fact["data"]["co_pis"], ["界" * 80] * 3)
            self.assertNotIn("research_compaction", fact["data"])

    def test_all_sources_require_explicit_research_context_before_http(self):
        for module in (arxiv, semantic_scholar, preprints):
            job = {"identifier_kind": module.SPEC.identifier_kinds[0], "target": "anything"}
            ctx = SourceContext(module.SPEC, job, SourceBudget(1, 10),
                                allow_network=True,
                                transport=lambda *a, **k: self.fail("no HTTP allowed"))
            with self.assertRaisesRegex(SourceError, "research_mode_required"):
                module.collect(job, ctx)

    @patch.object(semantic_scholar, "credential", return_value="secret-marker")
    def test_new_sources_use_real_research_context_and_transport_signature(self, _):
        from scrapers.research_sources import ResearchContext
        vectors = [
            (arxiv, {"identifier_kind": "arxiv_id", "target": "1706.03762"}, ATOM),
            (semantic_scholar, {"identifier_kind": "paper_id", "target": PAPER_ID}, PAPER),
            (preprints, {"identifier_kind": "doi",
                        "target": {"doi": "10.1101/339747", "server": "biorxiv"}},
             {"messages": [{"status": "ok"}], "collection": [PREPRINT]}),
        ]
        for module, query, payload in vectors:
            calls = []
            def transport(url, *, method, headers, body, response_type):
                calls.append({"url": url, "method": method, "response_type": response_type})
                return payload
            job = {"source": module.SPEC.name, **module.research_job(query)}
            ctx = ResearchContext(module.SPEC, job, SourceBudget(1, 10),
                                  allow_network=True, transport=transport)
            module.collect(job, ctx)
            self.assertEqual(ctx.persistence_mode, "research")
            self.assertEqual(ctx.budget.requests_used, 1)
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(ctx.evidence), 1)
            self.assertEqual(ctx.candidates, [])
            self.assertNotIn("person_id", ctx.evidence[0])
            self.assertNotIn("storage_class", ctx.evidence[0])
            self.assertEqual(ctx.request_metrics[0]["http_status"], 200)

    def test_arxiv_known_id_metadata_only(self):
        ctx, calls = self.collect(arxiv, {"identifier_kind": "arxiv_id", "target": "1706.03762"}, ATOM)
        data = ctx.observations[0]["data"]
        self.assertEqual(data["arxiv_id"], "1706.03762v7")
        self.assertEqual(data["authors"], ["Ashish Vaswani"])
        self.assertEqual(data["publication_type"], "preprint")
        self.assertIn("id_list=1706.03762", calls[0][0])
        self.assertEqual(calls[0][1]["response_type"], "text")

    def test_arxiv_topic_is_one_small_page_and_reports_more(self):
        ctx, calls = self.collect(arxiv, {"identifier_kind": "topic", "target": "robotics"},
                                  ATOM.replace(">1</o:totalResults>", ">100</o:totalResults>"),
                                  max_items=2)
        self.assertIn("max_results=2", calls[0][0])
        self.assertTrue(ctx.window_limited)
        self.assertEqual(len(calls), 1)

    def test_arxiv_mismatched_id_is_not_a_result(self):
        with self.assertRaisesRegex(SourceError, "identifier_mismatch"):
            self.collect(arxiv, {"identifier_kind": "arxiv_id", "target": "2001.00001"}, ATOM)

    def test_arxiv_error_entry_or_bad_feed_fails_closed(self):
        for payload in ("<html/>", ATOM.replace("http://arxiv.org/abs/1706.03762v7",
                                               "http://arxiv.org/api/errors#incorrect_id_format")):
            with self.assertRaisesRegex(SourceError, "unexpected_response"):
                self.collect(arxiv, {"identifier_kind": "arxiv_id", "target": "1706.03762"}, payload)

    def test_arxiv_unknown_id_cannot_be_claimed_from_empty_feed(self):
        empty = '<feed xmlns="http://www.w3.org/2005/Atom"/>'
        ctx, _ = self.collect(arxiv, {"identifier_kind": "arxiv_id", "target": "1706.03762"}, empty)
        self.assertEqual(ctx.observations, [])

    @patch.object(semantic_scholar, "credential", return_value="secret-marker")
    def test_semantic_scholar_existing_key_is_header_only(self, _):
        ctx, calls = self.collect(semantic_scholar,
            {"identifier_kind": "paper_id", "target": "ARXIV:1706.03762"}, PAPER)
        self.assertEqual(calls[0][1]["headers"]["x-api-key"], "secret-marker")
        self.assertEqual(calls[0][1]["headers"]["Cache-Control"], "no-cache")
        self.assertNotIn("secret-marker", calls[0][0])
        self.assertEqual(ctx.observations[0]["data"]["attribution"], "Semantic Scholar")

    @patch.object(semantic_scholar, "credential", return_value=None)
    def test_semantic_scholar_topic_uses_bounded_supported_search(self, _):
        ctx, calls = self.collect(semantic_scholar,
            {"identifier_kind": "topic", "target": "robotics", "year": "2025-2026"},
            {"total": 100, "data": [PAPER], "next": 1}, max_items=3)
        self.assertIn("limit=3", calls[0][0])
        self.assertIn("year=2025-2026", calls[0][0])
        self.assertNotIn("x-api-key", calls[0][1]["headers"])
        self.assertEqual(calls[0][1]["headers"]["Cache-Control"], "no-cache")
        self.assertTrue(ctx.window_limited)

    @patch.object(semantic_scholar, "credential", return_value="secret-marker")
    def test_semantic_scholar_http200_error_body_not_healthy_or_retried(self, _):
        with self.assertRaisesRegex(SourceError, "provider_rejected"):
            self.collect(semantic_scholar,
                {"identifier_kind": "paper_id", "target": PAPER_ID},
                {"error": "invalid API key", "message": "DROP_PROVIDER_BODY"})

    @patch.object(semantic_scholar, "credential", return_value="secret-marker")
    def test_semantic_scholar_external_identity_must_match(self, _):
        with self.assertRaisesRegex(SourceError, "identifier_mismatch"):
            self.collect(semantic_scholar,
                {"identifier_kind": "paper_id", "target": "DOI:10.1000/wrong"}, PAPER)

    def test_scholarly_bad_targets_rejected_before_http(self):
        for module, kind in ((arxiv, "arxiv_id"), (semantic_scholar, "paper_id"), (preprints, "doi")):
            for target in ("https://localhost/private", "person@example.edu", "../anything"):
                with self.assertRaisesRegex(SourceError, "invalid_job"):
                    self.collect(module, {"identifier_kind": kind, "target": target}, {})

    def test_preprint_doi_metadata_retains_version_license_and_publication_link(self):
        ctx, calls = self.collect(preprints,
            {"identifier_kind": "doi", "target": "10.1101/339747"},
            {"messages": [{"status": "ok"}], "collection": [PREPRINT]})
        self.assertEqual(calls[0][0], "https://api.biorxiv.org/details/biorxiv/10.1101/339747/na/json")
        data = ctx.observations[0]["data"]
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["license"], "cc_by")
        self.assertEqual(data["published_doi"], "10.1000/published")
        self.assertEqual(data["authors"], ["One Author", "Two Author"])

    def test_preprint_medrxiv_is_separate_explicit_server(self):
        paper = {**PREPRINT, "server": "medrxiv"}
        ctx, calls = self.collect(preprints,
            {"identifier_kind": "doi", "target": "10.1101/339747", "server": "medrxiv"},
            {"messages": [{"status": "ok"}], "collection": [paper]})
        self.assertIn("/medrxiv/", calls[0][0])
        self.assertEqual(ctx.observations[0]["data"]["server"], "medrxiv")

    def test_preprint_category_uses_cursor_zero_and_current_30row_window(self):
        ctx, calls = self.collect(preprints,
            {"identifier_kind": "category_window", "target": "bioinformatics",
             "date_from": "2018-06-01", "date_to": "2018-06-07"},
            {"messages": [{"status": "ok", "total": "31"}], "collection": [PREPRINT]})
        self.assertIn("/2018-06-01/2018-06-07/0/json?", calls[0][0])
        self.assertIn("category=bioinformatics", calls[0][0])
        self.assertEqual(len(calls), 1)
        self.assertTrue(ctx.window_limited)
        self.assertEqual(preprints.SPEC.rate_limit["details_page_size"], 30)

    def test_preprint_versions_are_distinct_and_duplicates_deduplicated(self):
        later = {**PREPRINT, "version": "2"}
        ctx, _ = self.collect(preprints,
            {"identifier_kind": "doi", "target": "10.1101/339747"},
            {"messages": [{"status": "ok"}], "collection": [PREPRINT, PREPRINT, later]})
        self.assertEqual(len(ctx.observations), 2)
        self.assertEqual({o["data"]["version"] for o in ctx.observations}, {1, 2})
        self.assertEqual({o["source_url"] for o in ctx.observations},
                         {"https://www.biorxiv.org/content/10.1101/339747v1",
                          "https://www.biorxiv.org/content/10.1101/339747v2"})
        self.assertEqual([o["data"]["version"] for o in ctx.observations], [2, 1])
        self.assertTrue(ctx.observations[0]["data"]["is_latest_version_in_response"])
        self.assertFalse(ctx.observations[1]["data"]["is_latest_version_in_response"])
        self.assertEqual(ctx.observations[1]["data"]["latest_version_in_response"], 2)

    def test_preprint_one_item_selects_latest_version_not_provider_first(self):
        from scrapers.research_sources import ResearchContext
        payload = {"messages": [{"status": "ok"}], "collection": [
            PREPRINT, {**PREPRINT, "version": "4", "date": "2019-05-10"},
            {**PREPRINT, "version": "2", "date": "2019-02-07"}]}
        job = {"source": "preprints", "identifier_kind": "doi", "target": PREPRINT["doi"]}
        ctx = ResearchContext(
            preprints.SPEC, job, SourceBudget(1, 1),
            allow_network=True, transport=lambda *a, **k: payload)
        preprints.collect(job, ctx)
        self.assertEqual(len(ctx.evidence), 1)
        self.assertEqual(ctx.evidence[0]["data"]["version"], 4)
        self.assertEqual(ctx.evidence[0]["data"]["latest_version_in_response"], 4)
        self.assertTrue(ctx.evidence[0]["data"]["is_latest_version_in_response"])
        self.assertEqual(ctx.evidence[0]["url"],
                         "https://www.biorxiv.org/content/10.1101/339747v4")
        self.assertTrue(ctx.window_limited)
        self.assertEqual(ctx.budget.requests_used, 1)

    def test_preprint_current_openrxiv_prefix_is_valid_on_both_servers(self):
        for server in ("biorxiv", "medrxiv"):
            paper = {**PREPRINT, "doi": "10.64898/2026.11.11.123456",
                     "date": "2026-11-12", "server": server}
            ctx, _ = self.collect(preprints,
                {"identifier_kind": "doi", "target": paper["doi"], "server": server},
                {"messages": [{"status": "ok"}], "collection": [paper]})
            self.assertEqual(ctx.observations[0]["data"]["doi"], paper["doi"])
            self.assertEqual(ctx.observations[0]["source_url"],
                             f"https://www.{server}.org/content/{paper['doi']}v1")

    def test_preprint_errors_and_schema_drift_fail_closed(self):
        for payload in ({"messages": [{"status": "invalid server"}], "collection": []},
                        {"messages": [], "collection": []},
                        {"messages": [{"status": "ok"}], "collection": "wrong"}):
            with self.assertRaises(SourceError):
                self.collect(preprints, {"identifier_kind": "doi", "target": "10.1101/339747"}, payload)

    def test_preprint_invalid_dates_and_wide_intervals_rejected(self):
        for start, end in (("2026-02-30", "2026-03-01"), ("2025-01-01", "2026-01-01"),
                           ("2026-01-02", "2026-01-01")):
            with self.assertRaisesRegex(SourceError, "invalid_job"):
                self.collect(preprints,
                    {"identifier_kind": "category_window", "target": "bioinformatics",
                     "date_from": start, "date_to": end}, {})

    def test_preprint_wrong_doi_or_server_rejected(self):
        for paper in ({**PREPRINT, "doi": "10.1101/12345"},
                      {**PREPRINT, "server": "medrxiv"}):
            with self.assertRaisesRegex(SourceError, "identifier_mismatch"):
                self.collect(preprints, {"identifier_kind": "doi", "target": "10.1101/339747"},
                             {"messages": [{"status": "ok"}], "collection": [paper]})

    @patch.object(semantic_scholar, "credential", return_value="secret-marker")
    def test_long_names_fit_and_name_truncation_is_explicit(self, _):
        paper = copy.deepcopy(PAPER)
        paper["title"] = "界" * 240
        paper["authors"] = [{"name": "界" * 100} for _ in range(100)]
        ctx, _ = self.collect(semantic_scholar,
            {"identifier_kind": "paper_id", "target": PAPER_ID}, paper)
        data = ctx.observations[0]["data"]
        self.assertEqual(data["author_count"], 100)
        self.assertTrue(data["authors_truncated"])
        self.assertEqual(len(data["authors"]), 5)
        self.assertLessEqual(len(json.dumps(ctx.observations[0], ensure_ascii=False).encode()), 2048)


if __name__ == "__main__":
    unittest.main()

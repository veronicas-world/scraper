"""Offline real-collector gateway tests. No service, database or live calls."""
import copy
import json
import unittest
from unittest.mock import Mock, patch

from scrapers import providers, research_sources as gateway
from scrapers.sources import legacy, openalex
from scrapers.sources.registry import (
    SourceBudget, SourceContext, SourceError, SourceResponse, execute_source_plan,
)
from tests.test_source_huggingface import MODEL_DETAIL
from tests.test_source_openalex_ror import AUTHOR_ROW, WORK_ROWS

BUDGET = {"max_requests": 3, "max_items": 10, "max_bytes_per_run": 16384,
          "max_seconds": 30, "max_cost_usd": 0, "max_graphql_points": 10}
DOI = "10.1234/example"
CROSSREF = {"message": {"DOI": DOI, "title": ["Fixture paper"], "type": "journal-article",
                        "published": {"date-parts": [[2025, 2, 3]]},
                        "author": [{"email": "discard@example.org"}], "abstract": "DROP-ABSTRACT"}}
EUROPE = {"hitCount": 1, "resultList": {"result": [
    {"doi": DOI, "source": "MED", "id": "123", "title": "Fixture biomedical paper",
     "pubYear": "2025", "firstPublicationDate": "2025-02-03",
     "authorString": "DROP-AUTHOR", "abstractText": "DROP-ABSTRACT"}]}}
ROR = {"id": "https://ror.org/03vek6s52", "names": [{"value": "Fixture institution", "types": ["ror_display"]}],
       "types": ["education"], "locations": [{"geonames_details": {"country_code": "US"}}]}
GH = {"data": {"rateLimit": {"cost": 1, "limit": 5000, "remaining": 4999},
               "p0r0": {"nameWithOwner": "org/repo", "isPrivate": False, "isFork": False,
                      "stargazerCount": 3, "releases": {"nodes": [{"publishedAt": "2025-01-01T00:00:00Z"}]}}}}


def run(source, kind, target, payload, **kwargs):
    calls = []
    def transport(url, **options):
        calls.append((url, options))
        return payload(url) if callable(payload) else copy.deepcopy(payload)
    result = gateway.fetch(source, {"identifier_kind": kind, "target": target},
                           budget=kwargs.pop("budget", dict(BUDGET)),
                           allow_network=True, transport=transport, **kwargs)
    return result, calls


class CoreGatewayTests(unittest.TestCase):
    def assert_temporary(self, result, count=1):
        self.assertEqual(result["schema"], "stargate.source_evidence.v1")
        self.assertFalse(result["persistable"])
        self.assertEqual(result["persistence_mode"], "research")
        self.assertEqual(result["verification_kind"], "fixture")
        self.assertEqual(result["metrics"]["requests_used"], count)
        self.assertEqual(result["metrics"]["paid_spend_usd"], 0)
        self.assertNotIn("observations", result)
        for item in result["evidence"] + result["candidates"]:
            self.assertNotIn("person_id", item)
            self.assertNotIn("storage_class", item)
            self.assertNotIn("tracked_entity", item)
        actual_bytes = sum(len(gateway._encoded(item)) for item in result["evidence"] + result["candidates"])
        self.assertEqual(result["metrics"]["bytes_emitted"], actual_bytes)

    def test_default_is_network_free_and_does_not_load_credentials(self):
        with patch.object(gateway.github_graphql, "credential", side_effect=AssertionError("credential read")):
            result = gateway.fetch("github", {"identifier_kind": "github_repository", "target": ["org/repo"]},
                                   budget=dict(BUDGET))
        self.assertEqual(result["status"], "planned")
        self.assertEqual(result["metrics"]["requests_used"], 0)
        self.assertIsNone(result["checked_at"])
        self.assertEqual(result["verification_kind"], "plan")

    def test_crossref_and_europe_pmc_are_identity_independent(self):
        for source, payload in (("crossref", CROSSREF), ("europe_pmc", EUROPE)):
            with self.subTest(source=source):
                result, calls = run(source, "doi", DOI, payload)
                self.assertEqual(result["status"], "observed", result["errors"])
                self.assertEqual(result["evidence"][0]["kind"], "publication")
                self.assert_temporary(result)
                self.assertEqual(len(calls), 1)
                self.assertNotIn("DROP", json.dumps(result))
                self.assertNotIn("discard@example.org", json.dumps(result))

    def test_openalex_author_anonymous_singleton_without_linkage(self):
        with patch.object(openalex, "credential", side_effect=AssertionError("key must not be read")):
            result, calls = run("openalex", "openalex_author", "A123", AUTHOR_ROW)
        self.assertEqual(result["status"], "observed", result["errors"])
        self.assertEqual(result["evidence"][0]["data"]["works_count"], 42)
        self.assertEqual(calls[0][1]["headers"], {"Cache-Control": "no-cache"})
        self.assertNotIn("api_key", calls[0][0])
        self.assert_temporary(result)

    def test_openalex_doi_is_publication_not_guessed_person_identity(self):
        work = {**WORK_ROWS["results"][0], "display_name": "Fixture title",
                "publication_date": "2025-02-03", "is_retracted": False}
        with patch.object(openalex, "credential", side_effect=AssertionError("key must not be read")):
            result, _ = run("openalex", "doi", DOI, work)
        self.assertEqual(result["status"], "observed", result["errors"])
        data = result["evidence"][0]["data"]
        self.assertEqual(data["doi"], DOI)
        self.assertEqual(data["title"], "Fixture title")
        self.assertNotIn("expected_author_id", data)
        self.assert_temporary(result)

    def test_openalex_expected_author_constraint_is_not_person_link(self):
        query = {"identifier_kind": "doi", "target": DOI, "expected_author_id": "A555"}
        calls = []
        result = gateway.fetch("openalex", query, budget=dict(BUDGET), allow_network=True,
                               transport=lambda *args, **kwargs: calls.append(1) or WORK_ROWS["results"][0])
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["errors"][0]["code"], "expected_author_not_on_work")
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["evidence"], [])
        query["expected_author_id"] = "not-an-id"
        calls.clear()
        result = gateway.fetch("openalex", query, budget=dict(BUDGET), allow_network=True,
                               transport=lambda *args, **kwargs: calls.append(1))
        self.assertEqual(calls, [])
        self.assertEqual(result["metrics"]["requests_used"], 0)

    def test_openalex_name_and_topic_are_unconfirmed_candidates(self):
        cases = [("name_institution", {"name": "Fixture Person"}, {"results": [AUTHOR_ROW]}),
                 ("people_search", {"query": "robotics"}, WORK_ROWS)]
        for kind, target, payload in cases:
            with self.subTest(kind=kind):
                result, calls = run("openalex", kind, target, payload)
                self.assertEqual(result["status"], "observed", result["errors"])
                self.assertEqual(result["evidence"], [])
                self.assertTrue(result["candidates"])
                self.assertEqual(result["candidates"][0]["identity_status"], "unconfirmed_provider_candidate")
                self.assertEqual(len(calls), 1)
                self.assert_temporary(result)

    def test_github_reuses_real_query_and_counts_actual_cost(self):
        with patch.object(gateway.github_graphql, "credential", return_value="fixture-bearer"):
            result, calls = run("github", "github_repository", ["org/repo"], GH)
        self.assertEqual(result["status"], "observed", result["errors"])
        self.assertEqual(calls[0][1]["method"], "POST")
        self.assertEqual(calls[0][1]["headers"], {"Authorization": "Bearer fixture-bearer",
                                               "Cache-Control": "no-cache"})
        self.assertEqual(result["metrics"]["graphql_points"], 1)
        self.assertNotIn("fixture-bearer", json.dumps(result))
        self.assert_temporary(result)

    def test_huggingface_and_ror_reuse_real_parsers(self):
        cases = [("huggingface", "hf_repo", "model:openvla/openvla-7b", MODEL_DETAIL),
                 ("ror", "ror_id", "03vek6s52", ROR)]
        for source, kind, target, payload in cases:
            with self.subTest(source=source):
                result, _ = run(source, kind, target, payload)
                self.assertEqual(result["status"], "observed", result["errors"])
                self.assert_temporary(result)

    def test_hn_and_pypi_reuse_real_parsers(self):
        hn = {"id": 8863, "type": "story", "title": "Show HN: Fixture",
              "url": "https://example.org/project", "by": "DROP-AUTHOR"}
        pypi = {"info": {"name": "fixture-package", "version": "1.0", "author_email": "drop@example.org"},
                "releases": {"1.0": [{"upload_time_iso_8601": "2025-02-03T00:00:00Z"}]}}
        for source, kind, target, payload in [
            ("hn", "hn_item_id", "8863", hn),
            ("pypi", "pypi_package", "Fixture_Package", pypi),
        ]:
            result, _ = run(source, kind, target, payload)
            self.assertEqual(result["status"], "observed", result["errors"])
            self.assertNotIn("DROP-AUTHOR", json.dumps(result))
            self.assertNotIn("drop@example.org", json.dumps(result))
            self.assert_temporary(result)

    def test_holds_and_unknown_sources_make_zero_requests(self):
        for source in sorted(gateway.HELD) + ["made_up", "pubmed", "web"]:
            calls = []
            result = gateway.fetch(source, {"identifier_kind": "doi", "target": DOI},
                                   budget=dict(BUDGET), allow_network=True,
                                   transport=lambda *args, **kwargs: calls.append(1))
            self.assertEqual(result["status"], "unavailable")
            self.assertEqual(calls, [])
            self.assertEqual(result["metrics"]["requests_used"], 0)

    def test_private_or_malformed_inputs_fail_before_credentials(self):
        queries = [
            {"identifier_kind": "github_username", "target": "valid", "person_id": "fake"},
            {"identifier_kind": "github_username", "target": "valid", "tracked_entity": {}},
            {"identifier_kind": "github_username", "target": "name@example.org"},
            {"identifier_kind": "github_username", "target": "valid", "store": True},
            {"identifier_kind": "github_repository", "target": ["../repo"]},
            {"identifier_kind": "github_repository", "target": {"name": "org/repo"}},
            {"identifier_kind": "github_username", "target": "valid", "expected_author_id": "A123"},
        ]
        with patch.object(gateway.github_graphql, "credential", side_effect=AssertionError("no credential read")):
            for query in queries:
                result = gateway.fetch("github", query, budget=dict(BUDGET), allow_network=True,
                                       transport=Mock(side_effect=AssertionError("no HTTP")))
                self.assertEqual(result["status"], "unavailable", query)
                self.assertEqual(result["metrics"]["requests_used"], 0)

    def test_budgets_paid_spend_and_output_limits(self):
        for changes in ({"max_requests": 0}, {"max_requests": 21}, {"max_items": 31},
                        {"max_seconds": float("nan")}, {"max_cost_usd": 0.001},
                        {"max_bytes_per_run": True}):
            result, calls = run("crossref", "doi", DOI, CROSSREF, budget={**BUDGET, **changes})
            self.assertEqual(calls, [])
            self.assertEqual(result["status"], "unavailable")
        result, calls = run("crossref", "doi", DOI, CROSSREF, budget={**BUDGET, "max_bytes_per_run": 20})
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["evidence"], [])
        self.assertEqual(result["metrics"]["bytes_emitted"], 0)

    def test_actual_http_status_and_sanitized_rate_hints(self):
        response = SourceResponse(CROSSREF, {"X-Rate-Limit-Limit": "5",
                                             "X-Concurrency-Limit": "1", "Authorization": "DROP-SECRET"}, 201)
        result, _ = run("crossref", "doi", DOI, response)
        metric = result["metrics"]["http"][0]
        self.assertEqual(metric["http_status"], 201)
        self.assertEqual(metric["quota_hints"]["x-rate-limit-limit"], 5)
        self.assertNotIn("DROP-SECRET", json.dumps(result))
        self.assertIsNone(metric["response_bytes"])  # fixtures are not wire-byte proof

    def test_429_is_counted_once_and_never_retried(self):
        response = SourceResponse({"secret": "DROP-BODY"}, {"Retry-After": "60", "X-RateLimit-Reset": "21243"}, 429)
        result, calls = run("openalex", "openalex_author", "A123", response)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["errors"][0]["retry_after_seconds"], 60)
        self.assertNotIn("rate_limit_reset_at", result["errors"][0])
        self.assertEqual(result["metrics"]["http"][0]["quota_hints"]["reset_basis"], "seconds_until_reset")
        self.assertNotIn("DROP-BODY", json.dumps(result))

    def test_candidate_and_request_caps_are_honest(self):
        author2 = {**AUTHOR_ROW, "id": "https://openalex.org/A124"}
        result, _ = run("openalex", "name_institution", {"name": "Fixture"}, {"results": [AUTHOR_ROW, author2]},
                        budget={**BUDGET, "max_items": 1})
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["metrics"]["items_used"], 1)
        self.assert_temporary(result)
        queue = [[], []]
        result, calls = run("huggingface", "hf_author", "openvla", lambda url: queue.pop(0),
                           budget={**BUDGET, "max_requests": 1})
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(len(calls), 1)

    def test_original_linkage_guards_stay_strict(self):
        legacy.register_legacy_adapters()
        plan = providers.plan_lookup({"source": "crossref", "person_id": None,
                                      "identifier_kind": "doi", "target": DOI})
        result = execute_source_plan(plan, allow_network=True, transport=lambda *a, **kw: CROSSREF)
        self.assertEqual(result["errors"][0]["code"], "undeclared_fact_kind_or_linkage")
        context = SourceContext(openalex.SPEC, {"person_id": None}, SourceBudget(1, 1))
        with self.assertRaisesRegex(SourceError, "undeclared_fact_kind_or_linkage"):
            context.emit("author:A123", "https://openalex.org/A123", "scholar_profile", {})
        self.assertEqual(openalex.SPEC.fact_kinds["scholar_profile"], "linked")
        with self.assertRaises(ValueError):
            SourceContext(openalex.SPEC, {}, SourceBudget(1, 1), mode="research")

    def test_research_context_explicit_discriminator_and_no_claims(self):
        context = gateway.ResearchContext(openalex.SPEC, {"person_id": None}, SourceBudget(1, 1))
        self.assertEqual(context.persistence_mode, "research")
        with self.assertRaisesRegex(SourceError, "research_identity_link_rejected"):
            context.propose_claim("published_name", "subject", {})
        with self.assertRaisesRegex(SourceError, "research_identity_link_rejected"):
            context.emit("author:A123", "https://openalex.org/A123", "scholar_profile", {}, person_id="fake")

    def test_native_transport_status_parse_failure_and_timeout(self):
        raw = Mock()
        raw.status, raw.headers = 200, {"Authorization": "DROP-SECRET"}
        raw.read.return_value = b"not-json"
        opened = Mock()
        opened.__enter__ = Mock(return_value=raw)
        opened.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = opened
        with patch("scrapers.sources.registry.build_opener", return_value=opener):
            result = gateway.fetch("crossref", {"identifier_kind": "doi", "target": DOI},
                                   budget={**BUDGET, "max_seconds": 1}, allow_network=True)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["metrics"]["http"][0]["http_status"], 200)
        self.assertEqual(result["metrics"]["http"][0]["response_bytes"], 8)
        self.assertLessEqual(opener.open.call_args.kwargs["timeout"], 1)
        self.assertNotIn("DROP-SECRET", json.dumps(result))
        self.assertEqual(result["errors"][0]["code"], "transport_or_schema_error")

    def test_pure_catalog_and_export_mapping(self):
        routes = gateway.list_routes()
        self.assertEqual({row["source"] for row in routes if row["gateway_fetch"]}, set(gateway.SOURCE_KINDS))
        self.assertFalse(next(row for row in routes if row["source"] == "pubmed")["gateway_fetch"])
        result, _ = run("europe_pmc", "doi", DOI, EUROPE)
        with self.assertRaises(ValueError):
            gateway.as_export_sources(result)
        # Synthetic live-shaped input tests the pure mapper, not connectivity.
        result["verification_kind"] = "live"
        rows = gateway.as_export_sources(result)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "metadata_only")
        self.assertEqual(rows[0]["content_kind"], "metadata")
        self.assertEqual(rows[0]["published_at"], "2025-02-03")
        self.assertIsNone(rows[0]["tool"]["version"])
        self.assertEqual(gateway.as_export_sources(result, start_index=3)[0]["id"], "S3")

    def test_native_handoff_does_not_proxy_or_claim_execution(self):
        for source in ("web", "pubmed"):
            for query in ("robotics public research", {"query": "robotics public research"},
                          {"identifier_kind": "topic", "target": "robotics public research"},
                          {"identifier_kind": "query", "target": "robotics public research"}):
                with self.subTest(source=source, query=query):
                    transport = Mock(side_effect=AssertionError("no HTTP"))
                    with patch.object(gateway.github_graphql, "credential", side_effect=AssertionError("no credentials")), \
                            patch.object(gateway.openalex, "credential", side_effect=AssertionError("no credentials")):
                        result = gateway.fetch(source, query, allow_network=True, transport=transport)
                    self.assertEqual(result["status"], "requires_native_tools")
                    self.assertFalse(result["executed"])
                    self.assertEqual(result["verification_kind"], "plan")
                    self.assertEqual(result["metrics"]["requests_used"], 0)
                    self.assertEqual(result["metrics"]["http"], [])
                    self.assertEqual(result["evidence"], [])
                    self.assertIsNone(result["checked_at"])
                    self.assertTrue(result["tools"])
                    self.assertEqual(gateway.as_export_sources(result), [])
                    transport.assert_not_called()
            for query in ({"query": "robotics", "person_id": "private"}, "private@example.org", ""):
                result = gateway.fetch(source, query, allow_network=True)
                self.assertEqual(result["status"], "unavailable")
                self.assertFalse(result["executed"])
                self.assertEqual(result["metrics"]["requests_used"], 0)

    def test_native_page_bindings_are_permission_plans_not_http(self):
        from scrapers.sources import research_pages
        for source in research_pages.ROUTE_KINDS:
            with self.subTest(source=source):
                transport = Mock(side_effect=AssertionError("no proxy"))
                result = gateway.fetch(source, {"identifier_kind": "public_url",
                                               "target": "https://example.edu/public-page"},
                                       allow_network=True, transport=transport)
                self.assertEqual(result["status"], "requires_native_tools", result["errors"])
                self.assertEqual(result["native_plan"]["decision"], "robots_first")
                self.assertFalse(result["executed"])
                self.assertEqual(result["metrics"]["http"], [])
                self.assertEqual(result["evidence"], [])
                self.assertEqual(gateway.as_export_sources(result), [])
                transport.assert_not_called()
                result = gateway.fetch(source, {"identifier_kind": "public_url",
                                               "target": "https://devpost.com/public-page"},
                                       allow_network=True)
                self.assertEqual(result["status"], "not_permitted")
                self.assertIn(result["native_plan"]["decision"], {"blocked_host", "held"})
                self.assertEqual(result["metrics"]["requests_used"], 0)

    def test_program_feed_uses_existing_permission_and_robots_gates(self):
        feed = """<rss><channel><title>Public program feed</title><item>
        <title>Robotics public project</title>
        <link>https://creativedestructionlab.com/public-project/</link>
        <guid>public-project</guid><pubDate>Thu, 12 Nov 2026 12:00:00 GMT</pubDate>
        </item></channel></rss>"""
        result, calls = run(
            "program_cohorts", "official_page", "program:cdl",
            lambda url: "User-agent: *\nAllow: /\n" if url.endswith("/robots.txt") else feed)
        self.assertEqual(result["status"], "observed", result["errors"])
        self.assertEqual(result["evidence"][0]["kind"], "official_feed_state")
        self.assertEqual(result["evidence"][0]["data"]["basis"], "feed_listing_not_program_membership")
        self.assertEqual(len(calls), 2)
        self.assert_temporary(result, count=2)
        for target in ("lab:not_approved", "program:not_approved"):
            result, calls = run("program_cohorts", "official_page", target, feed)
            self.assertEqual(result["status"], "unavailable")
            self.assertEqual(calls, [])

    def test_research_record_cap_does_not_relax_or_mirror_legacy_storage_cap(self):
        spec, _ = gateway._binding("program_cohorts")
        self.assertEqual(spec.max_fact_bytes, 1024)
        job = gateway._query("program_cohorts", {"identifier_kind": "official_page", "target": "program:cdl"})
        limits, _ = gateway._budget(None)
        ctx = gateway.ResearchContext(spec, job, limits)
        data = {"title": "Public professional metadata " * 50}
        url = "https://creativedestructionlab.com/public-project/"
        ctx.emit("public-project", url, "official_feed_item", data)
        self.assertEqual(ctx.evidence[0]["data"], data)
        self.assertGreater(len(gateway._encoded(ctx.evidence[0])), spec.max_fact_bytes)
        self.assertLessEqual(len(gateway._encoded(ctx.evidence[0])), gateway.MAX_RESEARCH_RECORD_BYTES)
        old = SourceContext(spec, job, gateway._budget(None)[0], mode="lookup")
        with self.assertRaises(SourceError) as error:
            old.emit("public-project", url, "official_feed_item", data)
        self.assertEqual(error.exception.code, "fact_byte_cap_exceeded")

    def test_invalid_provider_data_cannot_leak_contacts(self):
        payload = {"message": {**CROSSREF["message"], "title": ["private@example.org"]}}
        result, _ = run("crossref", "doi", DOI, payload)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["evidence"], [])
        self.assertNotIn("private@example.org", json.dumps(result))

    def test_specialist_bindings_validate_pure_jobs_without_network(self):
        cases = [
            ("nih_reporter", "nih_profile_id", "1234"),
            ("nih_reporter", "pi_name_org", {"first_name": "Public", "last_name": "Researcher", "org": "Institution"}),
            ("nsf_awards", "nsf_award_id", "1234567"),
            ("arxiv", "arxiv_id", "2406.09246"),
            ("semantic_scholar", "topic", {"query": "robotics", "year": "2025-2026"}),
            ("preprints", "doi", {"doi": "10.1101/2020.01.01.123456", "server": "biorxiv"}),
            ("ioi_stats", "ioi_person_id", "681"),
            ("imo_official", "imo_year", {"year": 2026, "country_iso": "USA"}),
            ("icpc_world_finals", "wf_results", {"year": 2026}),
            ("program_cohorts", "official_page", "program:cdl"),
        ]
        for source, kind, target in cases:
            with self.subTest(source=source, kind=kind):
                result = gateway.fetch(source, {"identifier_kind": kind, "target": target})
                self.assertEqual(result["status"], "planned", result["errors"])
                self.assertEqual(result["metrics"]["requests_used"], 0)
                malicious = {"identifier_kind": kind, "target": target, "person_id": "fake"}
                result = gateway.fetch(source, malicious, allow_network=True,
                                       transport=Mock(side_effect=AssertionError("no HTTP")))
                self.assertEqual(result["status"], "unavailable")
                self.assertEqual(result["metrics"]["requests_used"], 0)

    def test_budget_defaults_have_one_home_and_network_flag_is_explicit(self):
        self.assertEqual(gateway.normalize_budget(), gateway.DEFAULT_BUDGET)
        self.assertEqual(gateway.normalize_budget({"max_items": 1})["max_items"], 1)
        result = gateway.fetch("crossref", {"identifier_kind": "doi", "target": DOI},
                               allow_network="yes", transport=Mock(side_effect=AssertionError("no HTTP")))
        self.assertEqual(result["errors"][0]["code"], "explicit_network_flag_required")
        self.assertEqual(result["metrics"]["requests_used"], 0)


class ResearchCompactionTests(unittest.TestCase):
    def setUp(self):
        from scrapers.sources._facts import fit
        self.fit = fit
        self.spec, _ = gateway._binding("program_cohorts")
        self.job = gateway._query(
            "program_cohorts", {"identifier_kind": "official_page", "target": "program:cdl"})
        self.ctx = gateway.ResearchContext(self.spec, self.job, gateway._budget(None)[0])
        self.url = "https://creativedestructionlab.com/public-project/"
        self.kind = "official_feed_item"

    def fit_record(self, data, **kwargs):
        return self.fit(self.ctx, "public-project", self.url, self.kind, data, **kwargs)

    def record_size(self, data):
        return self.ctx.research_record_size("public-project", self.url, self.kind, data)

    def test_unicode_names_and_full_title_fit_research_but_legacy_stays_compact(self):
        data = {"title": "研究界 " * 110, "name": "Élodie García " * 20}
        self.assertGreater(self.record_size(data), 1024)
        self.assertLessEqual(self.record_size(data), 4096)
        fitted = self.fit_record(data, optional=["name"])
        self.assertEqual(fitted, data)
        self.ctx.emit("public-project", self.url, self.kind, fitted)
        actual = len(json.dumps(self.ctx.evidence[0], ensure_ascii=False, sort_keys=True,
                                separators=(",", ":"), allow_nan=False).encode("utf-8"))
        self.assertEqual(actual, self.record_size(fitted))
        self.assertNotIn("research_compaction", fitted)
        old = SourceContext(self.spec, self.job, gateway._budget(None)[0], mode="lookup")
        compact = self.fit(old, "public-project", self.url, self.kind, data, optional=["name"])
        self.assertLess(len(compact["title"]), len(data["title"]))
        old.emit("public-project", self.url, self.kind, compact)
        self.assertLessEqual(len(json.dumps(old.observations[0], ensure_ascii=False, sort_keys=True,
                                            separators=(",", ":")).encode()), 1024)
        self.assertEqual(self.spec.max_fact_bytes, 1024)

    def test_exact_4096_boundary_and_one_byte_over_are_measured_as_new_wrapper(self):
        room = 4096 - self.record_size({"title": ""})
        data = {"title": "界界" + "A" * (room - 6)}
        self.assertEqual(self.record_size(data), 4096)
        self.assertEqual(self.fit_record(data), data)
        self.ctx.emit("public-project", self.url, self.kind, data)
        self.assertEqual(self.ctx.budget.bytes_emitted, 4096)
        self.assertEqual(len(json.dumps(
            self.ctx.evidence[-1], ensure_ascii=False, sort_keys=True,
            separators=(",", ":")).encode("utf-8")), 4096)
        over = {"title": data["title"] + "B"}
        self.assertEqual(self.record_size(over), 4097)
        partial = self.fit_record(over)
        self.assertEqual(partial["research_compaction"], {
            "partial": True, "omitted_fields": [], "truncated_fields": ["title"]})
        self.assertTrue(over["title"].startswith(partial["title"]))
        self.assertEqual(self.record_size(partial), 4096)
        self.ctx.emit("public-project", self.url, self.kind, partial)
        self.assertTrue(self.ctx.state["research_compacted"])
        self.assertEqual(self.ctx.budget.bytes_emitted, 8192)
        self.assertEqual(len(json.dumps(
            self.ctx.evidence[-1], ensure_ascii=False, sort_keys=True,
            separators=(",", ":")).encode("utf-8")), 4096)

    def test_optional_omission_is_explicit_and_never_shortens_a_fitting_title(self):
        data = {"title": "Complete public project title", "extra": "界" * 1500}
        partial = self.fit_record(data, optional=["extra"])
        self.assertEqual(partial["title"], data["title"])
        self.assertNotIn("extra", partial)
        self.assertEqual(partial["research_compaction"], {
            "partial": True, "omitted_fields": ["extra"], "truncated_fields": []})
        self.assertEqual(data["extra"], "界" * 1500)
        with self.assertRaises(SourceError) as error:
            self.fit_record({"title": "A title", "required": "界" * 2000})
        self.assertEqual(error.exception.code, "research_item_too_large")
        with self.assertRaises(SourceError) as error:
            self.fit_record({"title": "A title"}, person_id="not-permitted")
        self.assertEqual(error.exception.code, "research_identity_link_rejected")

    def test_compaction_is_partial_through_fetch_and_export(self):
        spec, _ = gateway._binding("crossref")
        def collector(job, ctx):
            ctx.json("https://api.crossref.org/works/" + DOI)
            data = self.fit(ctx, DOI, "https://doi.org/" + DOI, "publication",
                            {"title": "界" * 2000})
            ctx.emit(DOI, "https://doi.org/" + DOI, "publication", data)
        with patch.object(gateway, "_binding", return_value=(spec, collector)):
            result, _ = run("crossref", "doi", DOI, {})
        self.assertEqual(result["status"], "partial", result["errors"])
        self.assertEqual(result["metrics"]["requests_used"], 1)
        self.assertTrue(result["evidence"][0]["data"]["research_compaction"]["partial"])
        self.assertTrue(any("shortened" in note for note in result["limitations"]))
        result["verification_kind"] = "live"  # Pure mapper input, not live-call proof.
        self.assertEqual(gateway.as_export_sources(result)[0]["status"], "partial")

    def test_actual_scholarly_publication_date_fields_export_without_award_date_inference(self):
        from scrapers.sources import semantic_scholar
        from tests.test_source_scholarly_research import PAPER, PAPER_ID, PREPRINT
        with patch.object(semantic_scholar, "credential", return_value=None):
            scholarly, _ = run("semantic_scholar", "paper_id", PAPER_ID, PAPER)
        preprint, _ = run("preprints", "doi", PREPRINT["doi"], {
            "messages": [{"status": "ok"}], "collection": [
                PREPRINT, {**PREPRINT, "version": "4", "date": "2019-05-10"}]},
            budget={"max_items": 1})
        for result, expected in ((scholarly, "2017-06-12"), (preprint, "2019-05-10")):
            with self.subTest(source=result["source"]):
                self.assertTrue(result["evidence"], result["errors"])
                self.assertEqual(result["evidence"][0]["data"]["publication_date"], expected)
                result["verification_kind"] = "live"  # Pure mapping, never actual live evidence.
                self.assertEqual(gateway.as_export_sources(result)[0]["published_at"], expected)
        award = copy.deepcopy(scholarly)
        award["source"] = "nih_reporter"
        award["evidence"][0]["data"] = {"title": "Public grant metadata", "award_date": "2026-11-01"}
        self.assertIsNone(gateway.as_export_sources(award)[0]["published_at"])


if __name__ == "__main__":
    unittest.main()

"""Public competition requests through the real stateless research gateway."""
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from scrapers import research_sources
from scrapers.sources import icpc, imo, ioi
from scrapers.sources.registry import SourceError, SourceResponse, execute_source_plan, register_adapter

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sources"
BUDGET = {"max_requests": 3, "max_items": 20, "max_bytes_per_run": 16384,
          "max_seconds": 30, "max_cost_usd": 0}


def text(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def transport(url, **kwargs):
    if url.endswith("/robots.txt"):
        name = ("ioi_robots.txt" if "ioinformatics" in url else
                "imo_robots.txt" if "imo-official" in url else "icpc_robots.txt")
        return text(name)
    if url == "https://stats.ioinformatics.org/people/681":
        return text("ioi_person_681.html")
    if url == "https://www.imo-official.org/results/individual/year/2026/":
        return text("imo_year_2026.html")
    if url == "https://icpc.global/api/help/cms/virtpublic/worldfinals/results-2025":
        payload = json.loads(text("icpc_wf_results.json"))
        payload["content"] = payload["content"].replace(
            "Results for 48th ICPC World Finals", "Results for the 49th ICPC World Finals Baku")
        return json.dumps(payload)
    raise AssertionError("unexpected public route")


class CompetitionResearchTests(unittest.TestCase):
    def fetch(self, source, query, **kwargs):
        result = research_sources.fetch(source, query, budget=kwargs.pop("budget", BUDGET),
                                        allow_network=True,
                                        transport=kwargs.pop("transport", transport), **kwargs)
        self.assertEqual(result["persistence_mode"], "research")
        self.assertFalse(result["persistable"])
        self.assertEqual(result["candidates"], [])
        for item in result["evidence"]:
            self.assertFalse({"person_id", "storage_class", "tracked_entity"} & item.keys())
            self.assertLessEqual(len(json.dumps(
                item, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()), 4096)
        return result

    def test_ioi_public_known_id_has_no_fake_person_or_claim(self):
        with patch.object(research_sources.ResearchContext, "propose_claim",
                          side_effect=AssertionError("research must not propose claims")):
            result = self.fetch("ioi_stats", {"identifier_kind": "ioi_person_id", "target": "681"})
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["metrics"]["requests_used"], 2)
        self.assertTrue(result["evidence"])
        self.assertTrue(all(item["data"]["competition"] == "IOI" for item in result["evidence"]))
        for excluded in ("mailto", "linkedin", "@", "Leader", "alternatename"):
            self.assertNotIn(excluded, json.dumps(result))
        self.assertEqual(ioi.SPEC.fact_kinds["competition_result"], "linked")
        self.assertEqual(ioi.SPEC.max_unlinked_per_run, 0)

    def test_ioi_optional_year_filters_known_profile_not_results_route(self):
        result = self.fetch("ioi_stats", {"identifier_kind": "ioi_person_id",
                                        "target": "681", "year": 2011})
        self.assertEqual([item["data"]["year"] for item in result["evidence"]], [2011])
        self.assertEqual(result["evidence"][0]["data"]["award"], "Gold")

    def test_ioi_disallowed_known_id_still_obeys_robots(self):
        result = self.fetch("ioi_stats", {"identifier_kind": "ioi_person_id", "target": "874"})
        self.assertEqual(result["errors"][0]["code"], "robots_disallowed")
        self.assertEqual(result["metrics"]["requests_used"], 1)
        self.assertEqual(result["evidence"], [])

    def test_ioi_item_budget_bounds_all_years(self):
        result = self.fetch("ioi_stats", {"identifier_kind": "ioi_person_id", "target": "681"},
                            budget={**BUDGET, "max_items": 1})
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(len(result["evidence"]), 1)

    def test_ioi_unicode_respects_research_cap_without_dropping_valid_name(self):
        def unicode_page(url, **kwargs):
            page = transport(url, **kwargs)
            if "/people/" in url:
                page = page.replace("Eduards Kaļiņičenko", "\U00010000" * 120)
                page = page.replace("Latvia", "\U00010000" * 60)
            return page
        result = self.fetch("ioi_stats", {"identifier_kind": "ioi_person_id", "target": "681"},
                            transport=unicode_page)
        self.assertEqual(result["status"], "observed")
        self.assertTrue(result["evidence"])
        self.assertEqual(result["evidence"][0]["data"]["name"], "\U00010000" * 120)

    def test_ioi_legacy_unicode_compaction_keeps_storage_cap(self):
        def unicode_page(url, **kwargs):
            page = transport(url, **kwargs)
            if "/people/" in url:
                page = page.replace("Eduards Kaļiņičenko", "\U00010000" * 120)
                page = page.replace("Latvia", "\U00010000" * 60)
            return page
        register_adapter(ioi.SPEC, ioi.collect, ioi.plan_jobs)
        result = execute_source_plan({
            "jobs": [{"source": "ioi_stats", "identifier_kind": "ioi_person_id",
                      "target": "681", "person_id": "11111111-1111-4111-8111-111111111111"}],
            "max_requests": 3, "max_items": 20},
            allow_network=True, mode="automatic", transport=unicode_page)
        self.assertEqual(result["errors"], [])
        self.assertTrue(result["observations"])
        for item in result["observations"]:
            self.assertLessEqual(len(json.dumps(
                item, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()), 1024)

    def test_imo_public_contestant_in_year_has_no_link_or_claim(self):
        with patch.object(research_sources.ResearchContext, "propose_claim",
                          side_effect=AssertionError("research must not propose claims")):
            result = self.fetch("imo_official", {
                "identifier_kind": "imo_year", "target": {"year": 2026, "contestant_id": "35092"}})
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["metrics"]["requests_used"], 2)
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["evidence"][0]["source_id"], "imo:2026:35092")
        self.assertEqual(result["evidence"][0]["data"]["award"], "Gold Medal")

    def test_imo_public_country_year_filters(self):
        result = self.fetch("imo_official", {
            "identifier_kind": "imo_year", "target": {"year": 2026, "country_iso": "AZE"}})
        self.assertEqual(result["status"], "observed")
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["evidence"][0]["data"]["award"], "Honorable Mention")

    def test_imo_anonymized_empty_names_emit_nothing(self):
        def anonymous(url, **kwargs):
            page = transport(url, **kwargs)
            if "/results/individual/" in url:
                page = page.replace(">Leyan Deng</span>", "></span>")
            return page
        result = self.fetch("imo_official", {
            "identifier_kind": "imo_year", "target": {"year": 2026, "contestant_id": "35092"}},
                            transport=anonymous)
        self.assertEqual(result["status"], "empty")
        self.assertEqual(result["evidence"], [])

    def test_imo_no_medal_only_on_explicit_request(self):
        query = {"identifier_kind": "imo_year", "target": {
            "year": 2026, "country_iso": "CUB", "include_non_medalists": True}}
        result = self.fetch("imo_official", query)
        self.assertEqual(len(result["evidence"]), 1)
        self.assertNotIn("award", result["evidence"][0]["data"])

    def test_icpc_resolved_year_uses_actual_the_49th_title_and_citation(self):
        result = self.fetch("icpc_world_finals", {
            "identifier_kind": "wf_results", "target": {"year": 2025}})
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["metrics"]["requests_used"], 2)
        self.assertEqual(len(result["evidence"]), 2)
        for item in result["evidence"]:
            self.assertEqual(item["data"]["edition"], "49th")
            self.assertEqual(item["url"], "https://icpc.global/worldfinals/results-2025")
            self.assertIn("team", item["data"])
            self.assertNotIn("name", item["data"])

    def test_icpc_json_cms_accepts_json_despite_robots_checked_text_read(self):
        def content_negotiation(url, **kwargs):
            if "/api/" in url and kwargs["headers"].get("Accept") != "application/json":
                return SourceResponse("", {}, 406)
            return transport(url, **kwargs)
        result = self.fetch("icpc_world_finals", {
            "identifier_kind": "wf_results", "target": {"year": 2025}},
                            transport=content_negotiation)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["evidence"]), 2)

    def test_icpc_does_not_guess_latest_from_stale_generic_page(self):
        result = self.fetch("icpc_world_finals", {
            "identifier_kind": "wf_results", "target": "current"},
                            transport=lambda *a, **kw: self.fail("no request"))
        self.assertEqual(result["errors"][0]["code"], "latest_edition_requires_official_year")
        self.assertEqual(result["metrics"]["requests_used"], 0)
        self.assertEqual(result["evidence"], [])

    def test_icpc_bad_year_page_fails_closed(self):
        def bad_page(url, **kwargs):
            return text("icpc_robots.txt") if url.endswith("/robots.txt") else "<html>unavailable</html>"
        result = self.fetch("icpc_world_finals", {
            "identifier_kind": "wf_results", "target": {"year": 2025}}, transport=bad_page)
        self.assertEqual(result["errors"][0]["code"], "unexpected_response")
        self.assertEqual(result["evidence"], [])

    def test_icpc_new_year_route_still_enforces_robots(self):
        result = self.fetch("icpc_world_finals", {
            "identifier_kind": "wf_results", "target": {"year": 2025}},
                            transport=lambda *a, **kw: "User-agent: *\nDisallow: /api/\n")
        self.assertEqual(result["errors"][0]["code"], "robots_disallowed")
        self.assertEqual(result["metrics"]["requests_used"], 1)
        self.assertEqual(result["evidence"], [])

    def test_default_gateway_does_not_fetch(self):
        result = research_sources.fetch("ioi_stats", {
            "identifier_kind": "ioi_person_id", "target": "681"}, budget=BUDGET,
            transport=lambda *a, **kw: self.fail("network default must be off"))
        self.assertEqual(result["status"], "planned")
        self.assertEqual(result["metrics"]["requests_used"], 0)


class PublicCompetitionQueryTests(unittest.TestCase):
    def test_structured_targets_normalize_without_person_identity(self):
        job = imo.research_job({"identifier_kind": "imo_year", "target": {
            "year": 2026, "contestant_id": "35092", "country_iso": "CHN"}})
        self.assertEqual(job["target"], "2026")
        self.assertEqual(job["contestant_id"], "35092")
        self.assertIsNone(job["person_id"])
        job = icpc.research_job({"identifier_kind": "wf_results", "target": {"year": 2025}})
        self.assertEqual(job["target"], "current")
        self.assertEqual(job["year"], 2025)

    def test_invalid_or_private_query_fields_rejected(self):
        future = datetime.now(timezone.utc).year + 1
        cases = [
            (ioi, {"identifier_kind": "ioi_person_id", "target": "６８１"}),
            (ioi, {"identifier_kind": "ioi_person_id", "target": "681", "person_id": "fake"}),
            (ioi, {"identifier_kind": "ioi_person_id", "target": "681", "year": True}),
            (ioi, {"identifier_kind": "ioi_person_id", "target": "681", "year": future}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": True}}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": future}}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": 2026, "email": "private"}}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": 2026, "contestant_id": "１２"}}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": 2026, "country_iso": "chn"}}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": 2026, "include_non_medalists": 1}}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": 2026, "awards": []}}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": 2026, "awards": [{}]}}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": 2026, "awards": [[]]}}),
            (imo, {"identifier_kind": "imo_year", "target": {"year": 2026, "awards": ["G"] * 5}}),
            (icpc, {"identifier_kind": "wf_results", "target": {"year": True}}),
            (icpc, {"identifier_kind": "wf_results", "target": {"year": future}}),
            (icpc, {"identifier_kind": "wf_results", "target": {"year": 2025, "include_honors": 1}}),
            (icpc, {"identifier_kind": "wf_results", "target": {"year": 2025, "person_id": "fake"}}),
        ]
        for module, query in cases:
            with self.subTest(module=module.__name__, query=query):
                with self.assertRaises(SourceError):
                    module.research_job(query)


if __name__ == "__main__":
    unittest.main()

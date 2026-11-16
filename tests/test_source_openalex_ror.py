import json
import unittest
from unittest.mock import patch

from scrapers.sources import openalex as oa
from scrapers.sources import ror
from scrapers.sources.registry import execute_source_plan, register_adapter

P = "11111111-1111-4111-8111-111111111111"
AUTHOR_ROW = {"id": "https://openalex.org/A123", "display_name": "Fixture Person",
              "orcid": None, "works_count": 42, "cited_by_count": 100,
              "affiliations": [{"institution": {"ror": "https://ror.org/03vek6s52"},
                                 "years": [2024, 2023]}],
              "last_known_institutions": [{"ror": "https://ror.org/03vek6s52"}]}
WORK_ROWS = {"results": [{"id": "https://openalex.org/W1",
                          "doi": "https://doi.org/10.1234/example",
                          "publication_year": 2025,
                          "authorships": [
                              {"author": {"id": "https://openalex.org/A123"},
                               "author_position": "first",
                               "institutions": [{"ror": "https://ror.org/03vek6s52"}]},
                              {"author": {"id": "https://openalex.org/A999"},
                               "author_position": "last", "institutions": []}]}],
             "meta": {"cost": 0.0001}}


class OpenAlexTests(unittest.TestCase):
    def setUp(self):
        register_adapter(oa.SPEC, oa.collect, oa.plan_jobs)

    def run_jobs(self, jobs, payloads, **plan):
        queue = list(payloads)
        calls = []
        def transport(url, **kw):
            calls.append((url, kw.get("headers", {})))
            return queue.pop(0)
        with patch.object(oa, "credential", return_value="fixture-only"):
            result = execute_source_plan({"jobs": jobs, "max_requests": 10,
                                          "max_items": 30, "max_cost_usd": 0.01,
                                          **plan}, allow_network=True, transport=transport)
        return result, calls

    def test_author_refresh_compact_fact_and_bearer_header(self):
        job = {"source": "openalex", "person_id": P, "identifier_kind": "openalex_author",
               "target": "A123"}
        result, calls = self.run_jobs([job], [AUTHOR_ROW, WORK_ROWS])
        self.assertEqual(result["status"], "observed")
        self.assertEqual(len(result["observations"]), 1)
        data = result["observations"][0]["data"]
        self.assertEqual(data["works_count"], 42)
        self.assertEqual(data["recent_work_ids"], ["10.1234/example"])
        self.assertEqual(data["affiliations"][0]["ror_id"], "03vek6s52")
        self.assertTrue(all(h.get("Authorization") == "Bearer fixture-only" for _, h in calls))
        self.assertNotIn("api_key", "".join(url for url, _ in calls))
        self.assertLess(result["bytes_emitted"], 1024)
        self.assertAlmostEqual(result["telemetry"]["cost_usd"], 0.0001)

    def test_doi_authorship_resolves_expected_author_only(self):
        job = {"source": "openalex", "person_id": P, "identifier_kind": "doi",
               "target": "10.1234/EXAMPLE", "expected_author_id": "A123"}
        work = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1234/example",
                "publication_year": 2025,
                "authorships": WORK_ROWS["results"][0]["authorships"]}
        result, _ = self.run_jobs([job], [work])
        data = result["observations"][0]["data"]
        self.assertEqual(len(data["authorships"]), 1)
        self.assertEqual(data["authorships"][0]["openalex_author_id"], "A123")
        self.assertEqual(data["authorships"][0]["author_position"], "first")

    def test_expected_author_absent_is_failure_not_link(self):
        job = {"source": "openalex", "person_id": P, "identifier_kind": "doi",
               "target": "10.1234/example", "expected_author_id": "A555"}
        work = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1234/example",
                "publication_year": 2025, "authorships": []}
        result, _ = self.run_jobs([job], [work])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["code"], "expected_author_not_on_work")
        self.assertEqual(result["observations"], [])

    def test_name_search_returns_candidates_never_observations(self):
        job = {"source": "openalex", "person_id": P, "identifier_kind": "name_institution",
               "target": {"name": "Fixture Person", "ror_id": "03vek6s52"}}
        search = {"results": [AUTHOR_ROW], "meta": {"cost": 0.001}}
        result, calls = self.run_jobs([job], [search, WORK_ROWS])
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["status"], "empty")
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]["candidate"]
        self.assertEqual(candidate["author"]["id"], "A123")
        self.assertLessEqual(len(candidate["works"]), 25)
        self.assertEqual(candidate["works"][0]["authorship_position"], "first")
        self.assertIn("10.1234/example", candidate["works"][0]["doi"])
        self.assertIn("A999", candidate["coauthors"])
        self.assertNotIn("abstract", json.dumps(candidate))

    def test_cost_budget_blocks_search_before_call(self):
        job = {"source": "openalex", "person_id": P, "identifier_kind": "name_institution",
               "target": {"name": "Fixture Person", "ror_id": "03vek6s52"}}
        result, calls = self.run_jobs([job], [], max_cost_usd=0.0005)
        self.assertEqual(calls, [])
        self.assertEqual(result["status"], "bounded")


class RorTests(unittest.TestCase):
    def setUp(self):
        register_adapter(ror.SPEC, ror.collect, ror.plan_jobs)
        self.org = {"id": "https://ror.org/03vek6s52", "types": ["education"],
                    "names": [{"value": "Harvard University", "types": ["ror_display", "label"]}],
                    "locations": [{"geonames_details": {"country_code": "US"}}]}

    def test_ror_id_lookup_emits_compact_identity(self):
        job = {"source": "ror", "person_id": P, "identifier_kind": "ror_id",
               "target": "03vek6s52"}
        result = execute_source_plan({"jobs": [job]}, allow_network=True,
                                     transport=lambda url, **kw: self.org)
        self.assertEqual(result["status"], "observed")
        data = result["observations"][0]["data"]
        self.assertEqual((data["ror_id"], data["name"], data["country"]),
                         ("03vek6s52", "Harvard University", "US"))
        self.assertLess(result["bytes_emitted"], 600)

    def test_affiliation_match_requires_chosen_true(self):
        job = {"source": "ror", "person_id": P, "identifier_kind": "affiliation_string",
               "target": "Department of Fixture, Harvard University, Cambridge MA"}
        chosen = {"items": [{"chosen": True, "organization": self.org}]}
        result = execute_source_plan({"jobs": [job]}, allow_network=True,
                                     transport=lambda url, **kw: chosen)
        self.assertEqual(len(result["observations"]), 1)
        self.assertEqual(result["observations"][0]["data"]["matched_by"],
                         "ror_affiliation_chosen")
        unchosen = {"items": [{"chosen": False, "organization": self.org}]}
        result = execute_source_plan({"jobs": [job]}, allow_network=True,
                                     transport=lambda url, **kw: unchosen)
        self.assertEqual(result["status"], "empty")
        self.assertEqual(result["observations"], [])


if __name__ == "__main__":
    unittest.main()

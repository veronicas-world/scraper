"""Funding research regression checks, no network or database connections."""
import json
import unittest
from pathlib import Path

from scrapers.sources import nih_reporter, nsf_awards
from scrapers.sources.registry import execute_source_plan, register_adapter

FIXTURES = Path(__file__).parent / "fixtures" / "sources"


class FundingResearchTests(unittest.TestCase):
    def run_source(self, module, job, fixture, mutate=None):
        register_adapter(module.SPEC, module.collect, module.plan_jobs)
        payload = json.loads((FIXTURES / fixture).read_text())
        if mutate:
            mutate(payload)
        return execute_source_plan(
            {"jobs": [{"source": module.SPEC.name, **job}],
             "max_requests": 1, "max_items": 20},
            allow_network=True, mode="lookup", transport=lambda *a, **kw: payload)

    def assert_unlinked_facts(self, result, count):
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["observations"]), count)
        self.assertFalse(result["persistable"])
        self.assertEqual(result["requests_used"], 1)
        for fact in result["observations"]:
            self.assertIsNone(fact["person_id"])
            self.assertEqual(fact["storage_class"], "unlinked_discovery")
            size = len(json.dumps(fact, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":")).encode())
            self.assertLessEqual(size, 1024)

    def test_known_nih_project_needs_no_stored_person(self):
        result = self.run_source(nih_reporter,
            {"identifier_kind": "project_num", "target": "5R01DK102815-05"},
            "nih_projects_by_number.json")
        self.assert_unlinked_facts(result, 1)
        self.assertEqual(result["observations"][0]["source_id"], "core:R01DK102815")

    def test_known_nsf_award_needs_no_stored_person(self):
        result = self.run_source(nsf_awards,
            {"identifier_kind": "nsf_award_id", "target": "1052893"},
            "nsf_award_single.json")
        self.assert_unlinked_facts(result, 1)
        self.assertEqual(result["observations"][0]["data"]["estimated_total_amt"], 99911)

    def test_nih_long_utf8_names_keep_award_identifiers_amounts_and_dates(self):
        def mutate(payload):
            for row in payload["results"]:
                row["project_title"] = "界" * 160
                row["organization"]["org_name"] = "界" * 100
                row["contact_pi_name"] = "界" * 90
                row["principal_investigators"] = [
                    {"full_name": "界" * 80, "profile_id": i, "is_contact_pi": i == 1}
                    for i in range(1, 4)]
        result = self.run_source(nih_reporter,
            {"identifier_kind": "nih_profile_id", "target": "1900251"},
            "nih_projects_pi.json", mutate)
        self.assert_unlinked_facts(result, 1)
        data = result["observations"][0]["data"]
        self.assertEqual(data["core_project_num"], "U19NS132303")
        self.assertEqual(data["pi_count"], 3)
        self.assertEqual([pi["profile_id"] for pi in data["pis"]], [1, 2, 3])
        self.assertEqual(data["fiscal_year"], 2026)
        self.assertIn("award_amount", data)
        self.assertIn("project_start_date", data)

    def test_nsf_long_utf8_names_keep_every_award(self):
        def mutate(payload):
            for row in payload["response"]["award"]:
                row["title"] = "界" * 160
                row["awardeeName"] = "界" * 100
                row["pdPIName"] = "界" * 90
                row["coPDPI"] = ["界" * 80] * 3
        result = self.run_source(nsf_awards,
            {"identifier_kind": "nsf_pi_name", "target": "Regina Barzilay"},
            "nsf_awards_pi.json", mutate)
        self.assert_unlinked_facts(result, 2)
        self.assertEqual({o["data"]["award_id"] for o in result["observations"]},
                         {"0415865", "0835445"})
        for fact in result["observations"]:
            self.assertEqual(len(fact["data"]["co_pis"]), 3)
            self.assertIn("start_date", fact["data"])
            self.assertIn("estimated_total_amt", fact["data"])


if __name__ == "__main__":
    unittest.main()

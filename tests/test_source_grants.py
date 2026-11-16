"""Offline fixture tests for the NIH RePORTER, NSF Awards and SBIR/STTR adapters.

Run: python3 -m unittest tests.test_source_grants -v
"""
import json
import unittest
from pathlib import Path

from scrapers.sources import nih_reporter, nsf_awards, sbir_sttr
from scrapers.sources.registry import (
    SourceResponse, execute_source_plan, register_adapter,
)
from tests.test_source_contract import assert_adapter_conforms

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sources"
PERSON = "11111111-1111-4111-8111-111111111111"


def fixture_json(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def blob(result):
    return json.dumps(result, ensure_ascii=False)


def transport_returning(payload, calls):
    def transport(url, **kwargs):
        calls.append((url, kwargs))
        return payload
    return transport


class NIHReporterTests(unittest.TestCase):
    def setUp(self):
        register_adapter(nih_reporter.SPEC, nih_reporter.collect, nih_reporter.plan_jobs)

    def test_project_num_conformance_and_fields(self):
        job = {"source": "nih_reporter", "person_id": PERSON,
               "identifier_kind": "project_num", "target": "5R01DK102815-05"}
        result = assert_adapter_conforms(
            self, nih_reporter, job,
            lambda url, **kw: fixture_json("nih_projects_by_number.json"))
        self.assertEqual(result["status"], "observed")
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["observations"]), 1)
        obs = result["observations"][0]
        self.assertEqual(obs["kind"], "grant_award")
        self.assertEqual(obs["person_id"], PERSON)
        self.assertEqual(obs["storage_class"], "linked")
        self.assertEqual(obs["source_id"], "core:R01DK102815")
        self.assertEqual(obs["source_url"],
                         "https://reporter.nih.gov/project-details/9754113")
        data = obs["data"]
        self.assertEqual(data["core_project_num"], "R01DK102815")
        self.assertEqual(data["org_name"], "NORTHWESTERN UNIVERSITY")
        self.assertEqual(data["fiscal_year"], 2019)
        self.assertEqual(data["award_amount"], 355904)
        self.assertEqual(data["contact_pi"], "DAVID, NICOLAE VALENTIN")
        self.assertNotIn("email", blob(result).lower())
        self.assertNotIn("phone", blob(result).lower())

    def test_one_fact_per_core_project_latest_year(self):
        job = {"source": "nih_reporter", "person_id": PERSON,
               "identifier_kind": "nih_profile_id", "target": "1900251"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: fixture_json("nih_projects_pi.json"))
        self.assertEqual(result["status"], "observed")
        self.assertEqual(len(result["observations"]), 1)  # 3 rows, one core
        data = result["observations"][0]["data"]
        self.assertEqual(data["fiscal_year"], 2026)
        self.assertEqual(data["core_project_num"], "U19NS132303")
        self.assertEqual(data["pis"][0]["profile_id"], 1900251)
        self.assertEqual(data["agency_ic"], "NINDS")
        self.assertLessEqual(result["bytes_emitted"], 1024 * len(result["observations"]))

    def test_org_recent_is_unlinked_discovery(self):
        job = {"source": "nih_reporter", "person_id": None,
               "identifier_kind": "org_recent_awards",
               "target": "MASSACHUSETTS INSTITUTE OF TECHNOLOGY",
               "since_date": "2026-09-01"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: fixture_json("nih_projects_org_recent.json"))
        self.assertEqual(len(result["observations"]), 2)
        for obs in result["observations"]:
            self.assertIsNone(obs["person_id"])
            self.assertEqual(obs["storage_class"], "unlinked_discovery")
            self.assertEqual(obs["data"]["award_type"], "1")

    def test_org_recent_can_link_to_tracked_entity(self):
        job = {"source": "nih_reporter", "person_id": None,
               "identifier_kind": "org_recent_awards",
               "target": "MASSACHUSETTS INSTITUTE OF TECHNOLOGY",
               "since_date": "2026-09-01",
               "tracked_entity": {"kind": "lab", "id": "lab-uuid-1"}}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: fixture_json("nih_projects_org_recent.json"))
        self.assertEqual(result["observations"][0]["storage_class"], "linked")
        self.assertEqual(result["observations"][0]["tracked_entity"],
                         {"kind": "lab", "id": "lab-uuid-1"})

    def test_pi_name_search_never_linked_and_requires_org(self):
        bad = {"source": "nih_reporter", "person_id": PERSON,
               "identifier_kind": "pi_name_org", "target": "doudna",
               "first_name": "Jennifer", "last_name": "Doudna",
               "org": "UNIVERSITY OF CALIFORNIA BERKELEY"}
        result = execute_source_plan(
            {"jobs": [bad], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: self.fail("no request allowed"))
        self.assertEqual(result["errors"][0]["code"], "invalid_job")
        self.assertEqual(result["requests_used"], 0)

    def test_criteria_payload_shape(self):
        calls = []
        job = {"source": "nih_reporter", "person_id": None,
               "identifier_kind": "org_recent_awards",
               "target": "MASSACHUSETTS INSTITUTE OF TECHNOLOGY",
               "since_date": "2026-09-01"}
        execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=transport_returning(fixture_json("nih_projects_org_recent.json"), calls))
        url, kwargs = calls[0]
        self.assertEqual(url, "https://api.reporter.nih.gov/v2/projects/search")
        self.assertEqual(kwargs["method"], "POST")
        criteria = kwargs["body"]["criteria"]
        self.assertEqual(criteria["org_names_exact_match"],
                         ["MASSACHUSETTS INSTITUTE OF TECHNOLOGY"])
        self.assertEqual(criteria["award_notice_date"]["from_date"], "2026-09-01")
        self.assertEqual(criteria["award_types"], ["1"])
        self.assertTrue(criteria["exclude_subprojects"])
        self.assertLessEqual(kwargs["body"]["limit"], 500)

    def test_unexpected_schema_fails_closed(self):
        job = {"source": "nih_reporter", "person_id": PERSON,
               "identifier_kind": "project_num", "target": "5R01DK102815-05"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: {"meta": {"total": "lots"}})
        self.assertEqual(result["errors"][0]["code"], "unexpected_response")
        self.assertEqual(result["observations"], [])

    def test_window_limited_when_more_pages_exist(self):
        payload = fixture_json("nih_projects_by_number.json")
        payload["meta"]["total"] = 40
        job = {"source": "nih_reporter", "person_id": PERSON,
               "identifier_kind": "project_num", "target": "5R01DK102815-05"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: payload)
        self.assertTrue(result["window_limited"])
        self.assertEqual(result["status"], "bounded")
        self.assertFalse(result["complete"])

    def test_plan_jobs(self):
        jobs = nih_reporter.plan_jobs(
            {"id": PERSON, "nih_profile_ids": [1900251], "nih_project_nums": ["R01DK102815"]})
        self.assertEqual({j["identifier_kind"] for j in jobs},
                         {"nih_profile_id", "project_num"})
        self.assertTrue(all(j["person_id"] == PERSON for j in jobs))
        discovery = nih_reporter.plan_jobs(
            {"nih_org_exact": "MASSACHUSETTS INSTITUTE OF TECHNOLOGY",
             "since_date": "2026-11-01"})
        self.assertEqual(discovery[0]["identifier_kind"], "org_recent_awards")
        self.assertIsNone(discovery[0]["person_id"])


class NSFAwardsTests(unittest.TestCase):
    def setUp(self):
        register_adapter(nsf_awards.SPEC, nsf_awards.collect, nsf_awards.plan_jobs)

    def test_award_id_conformance_and_contact_drop(self):
        job = {"source": "nsf_awards", "person_id": PERSON,
               "identifier_kind": "nsf_award_id", "target": "1052893"}
        result = assert_adapter_conforms(
            self, nsf_awards, job,
            lambda url, **kw: fixture_json("nsf_award_single.json"))
        self.assertEqual(result["status"], "observed")
        obs = result["observations"][0]
        self.assertEqual(obs["source_id"], "award:1052893")
        self.assertEqual(obs["data"]["pi_name"], "Penelope F Kukuk")
        self.assertEqual(obs["data"]["awardee_name"], "University of Montana")
        self.assertEqual(obs["data"]["estimated_total_amt"], 99911)
        self.assertEqual(obs["data"]["start_date"], "2010-09-15")
        dump = blob(result)
        for leaked in ("example.edu", "example.gov", "5550100", "5550101",
                       "EXAMPLE ST", "000000000", "SHOULD_BE_DROPPED", "@"):
            self.assertNotIn(leaked, dump)

    def test_pi_name_search_strips_copi_emails(self):
        job = {"source": "nsf_awards", "person_id": None,
               "identifier_kind": "nsf_pi_name", "target": "Regina Barzilay",
               "awardee": "Massachusetts Institute of Technology"}
        calls = []
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=transport_returning(fixture_json("nsf_awards_pi.json"), calls))
        self.assertEqual(len(result["observations"]), 2)
        by_id = {o["data"]["award_id"]: o["data"] for o in result["observations"]}
        self.assertEqual(by_id["0415865"]["co_pis"], ["James R Glass"])
        self.assertNotIn("@", blob(result))
        self.assertIn("%22Regina+Barzilay%22", calls[0][0])
        for obs in result["observations"]:
            self.assertEqual(obs["storage_class"], "unlinked_discovery")

    def test_icorps_flagged_as_commercialization_exploration(self):
        job = {"source": "nsf_awards", "person_id": None,
               "identifier_kind": "nsf_org_program",
               "target": "Columbia University", "program": "I-Corps",
               "date_start": "2025-01-01"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: fixture_json("nsf_awards_icorps.json"))
        self.assertEqual(len(result["observations"]), 2)
        for obs in result["observations"]:
            self.assertTrue(obs["data"]["commercialization_exploration"])
            self.assertEqual(obs["data"]["fund_program_name"], "I-Corps")

    def test_provider_notification_is_sanitized_error(self):
        job = {"source": "nsf_awards", "person_id": PERSON,
               "identifier_kind": "nsf_award_id", "target": "1052893"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: fixture_json("nsf_error.json"))
        self.assertEqual(result["errors"][0]["code"], "provider_rejected")
        self.assertNotIn("SHOULD_NOT_BE_RETAINED", blob(result))
        self.assertEqual(result["observations"], [])

    def test_name_search_is_never_linked(self):
        job = {"source": "nsf_awards", "person_id": PERSON,
               "identifier_kind": "nsf_pi_name", "target": "Regina Barzilay"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: self.fail("no request allowed"))
        self.assertEqual(result["errors"][0]["code"], "invalid_job")
        self.assertEqual(result["requests_used"], 0)

    def test_plan_jobs_only_known_award_ids(self):
        jobs = nsf_awards.plan_jobs({"id": PERSON, "nsf_award_ids": ["2629077"]})
        self.assertEqual(jobs, [{"source": "nsf_awards", "person_id": PERSON,
                                 "identifier_kind": "nsf_award_id", "target": "2629077"}])
        self.assertEqual(nsf_awards.plan_jobs({"id": PERSON}), [])


class SbirSttrTests(unittest.TestCase):
    def setUp(self):
        register_adapter(sbir_sttr.SPEC, sbir_sttr.collect, sbir_sttr.plan_jobs)

    def test_firm_search_conformance_filter_and_contact_drop(self):
        job = {"source": "sbir_sttr", "person_id": None,
               "identifier_kind": "firm_awards", "target": "luna",
               "tracked_entity": {"kind": "company", "id": "company-uuid-1"}}
        result = assert_adapter_conforms(
            self, sbir_sttr, job,
            lambda url, **kw: fixture_json("sbir_awards.json"))
        self.assertEqual(len(result["observations"]), 1)
        obs = result["observations"][0]
        self.assertEqual(obs["storage_class"], "linked")
        self.assertEqual(obs["data"]["firm"], "Luna Labs Inc")
        self.assertEqual(obs["data"]["program"], "SBIR")
        self.assertEqual(obs["data"]["phase"], "Phase I")
        self.assertEqual(obs["data"]["award_amount"], 200000)
        self.assertEqual(obs["data"]["ri_name"], "Massachusetts Institute of Technology")
        self.assertTrue(obs["data"]["company_recipient"])
        dump = blob(result)
        for leaked in ("pat@example.com", "sam@example.com", "jordan@example.com",
                       "casey@example.com", "555-01", "MAIN ST", "OAK AVE", "02143",
                       "hubzone", "duns", "DUNS", "women_owned", "abstract",
                       "SHOULD_BE_DROPPED", "poc", "solicitation", "@",
                       "123456789", "Pat Example", "Riley Example"):
            self.assertNotIn(leaked, dump)

    def test_documented_maintenance_response_is_http_error(self):
        job = {"source": "sbir_sttr", "person_id": None,
               "identifier_kind": "firm_awards", "target": "luna"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: SourceResponse({"message": "Forbidden"}, {}, 403))
        self.assertEqual(result["errors"][0]["code"], "http_error")
        self.assertEqual(result["errors"][0]["http_status"], 403)
        self.assertEqual(result["observations"], [])

    def test_non_list_payload_fails_closed(self):
        job = {"source": "sbir_sttr", "person_id": None,
               "identifier_kind": "firm_awards", "target": "luna"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: {"unexpected": "dict"})
        self.assertEqual(result["errors"][0]["code"], "unexpected_response")

    def test_plan_jobs_links_tracked_company(self):
        jobs = sbir_sttr.plan_jobs(
            {"sbir_firm": "Luna Labs Inc",
             "tracked_entity": {"kind": "company", "id": "company-uuid-1"}})
        self.assertEqual(jobs[0]["identifier_kind"], "firm_awards")
        self.assertEqual(jobs[0]["tracked_entity"]["kind"], "company")
        self.assertEqual(sbir_sttr.plan_jobs({"sbir_firm": "x"})[0].get("tracked_entity"), None)

    def test_dropped_field_list_covers_contacts(self):
        for field in ("poc_email", "poc_phone", "pi_email", "pi_phone",
                      "ri_poc_phone", "address1", "address2", "zip",
                      "hubzone_owned", "women_owned",
                      "socially_economically_disadvantaged"):
            self.assertIn(field, sbir_sttr.DROPPED_FIELDS)


if __name__ == "__main__":
    unittest.main()

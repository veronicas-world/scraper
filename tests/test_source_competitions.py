"""Offline fixture tests for the ICPC, IOI and IMO official results adapters.

Run: python3 -m unittest tests.test_source_competitions -v
"""
import json
import unittest
from pathlib import Path

from scrapers.sources import icpc, imo, ioi
from scrapers.sources.registry import SourceResponse, execute_source_plan, register_adapter
from tests.test_source_contract import assert_adapter_conforms

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sources"
PERSON = "11111111-1111-4111-8111-111111111111"


def fixture_json(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fixture_text(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def blob(result):
    return json.dumps(result, ensure_ascii=False)


class IcpcTests(unittest.TestCase):
    def setUp(self):
        register_adapter(icpc.SPEC, icpc.collect, None)

    def job(self, **extra):
        return {"source": "icpc_world_finals", "person_id": None,
                "identifier_kind": "wf_results", "target": "current", **extra}

    def test_medal_rows_conformance(self):
        result = assert_adapter_conforms(
            self, icpc, self.job(),
            lambda url, **kw: fixture_json("icpc_wf_results.json"))
        self.assertEqual(result["status"], "observed")
        self.assertEqual(len(result["observations"]), 2)
        first = result["observations"][0]["data"]
        self.assertEqual(first["competition"], "ICPC World Finals")
        self.assertEqual(first["edition"], "48th")
        self.assertEqual(first["team"], "Peking University")
        self.assertEqual(first["place"], 1)
        self.assertEqual(first["award"], "Gold Medal")
        self.assertEqual(first["solved"], 9)
        for obs in result["observations"]:
            self.assertEqual(obs["storage_class"], "unlinked_discovery")
            self.assertEqual(obs["source_url"], "https://icpc.global/worldfinals/results")

    def test_honors_only_when_requested(self):
        result = execute_source_plan(
            {"jobs": [self.job(include_honors=True)], "max_requests": 5, "max_items": 20},
            allow_network=True,
            transport=lambda url, **kw: fixture_json("icpc_wf_results.json"))
        awards = [o["data"]["award"] for o in result["observations"]]
        self.assertEqual(awards, ["Gold Medal", "Gold Medal",
                                  "Highest Honors", "Highest Honors"])

    def test_honors_sections_keep_published_order(self):
        self.assertEqual(icpc._HONORS, ("Highest Honors", "High Honors", "Honors"))


    def test_team_facts_carry_no_person_data(self):
        result = execute_source_plan(
            {"jobs": [self.job()], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: fixture_json("icpc_wf_results.json"))
        for obs in result["observations"]:
            self.assertIsNone(obs["person_id"])
            self.assertNotIn("name", obs["data"])

    def test_bad_payload_fails_closed(self):
        result = execute_source_plan(
            {"jobs": [self.job()], "max_requests": 5, "max_items": 20}, allow_network=True,
            transport=lambda url, **kw: {"no_content": True})
        self.assertEqual(result["errors"][0]["code"], "unexpected_response")

    def test_invalid_job_rejected(self):
        result = execute_source_plan(
            {"jobs": [self.job(target="2024")], "max_requests": 5, "max_items": 20},
            allow_network=True,
            transport=lambda url, **kw: self.fail("no request allowed"))
        self.assertEqual(result["errors"][0]["code"], "invalid_job")
        self.assertEqual(result["requests_used"], 0)


def ioi_transport(url, **kwargs):
    if url.endswith("/robots.txt"):
        return fixture_text("ioi_robots.txt")
    if url == "https://stats.ioinformatics.org/people/681":
        return fixture_text("ioi_person_681.html")
    raise AssertionError("unexpected URL " + url)


class IoiTests(unittest.TestCase):
    def setUp(self):
        register_adapter(ioi.SPEC, ioi.collect, ioi.plan_jobs)

    def test_person_refresh_conformance(self):
        job = ioi.plan_jobs({"id": PERSON, "ioi_person_id": 681})[0]
        result = assert_adapter_conforms(self, ioi, job, ioi_transport)
        self.assertEqual(result["status"], "observed")
        years = {o["data"]["year"]: o["data"] for o in result["observations"]}
        self.assertEqual(years[2011]["award"], "Gold")
        self.assertEqual(years[2010]["award"], "Silver")
        self.assertNotIn("award", years[2007])  # published participation, no medal
        for obs in result["observations"]:
            self.assertEqual(obs["person_id"], PERSON)
            self.assertEqual(obs["storage_class"], "linked")
            self.assertEqual(obs["data"]["competition"], "IOI")
            self.assertEqual(obs["data"]["name"], "Eduards Kaļiņičenko")
            self.assertEqual(obs["data"]["country"], "Latvia")
            self.assertEqual(obs["source_url"],
                             "https://stats.ioinformatics.org/people/681")
            self.assertEqual(set(obs["data"]), {"competition", "name", "country",
                                                "year", *({"award"} if "award" in obs["data"] else set())})

    def test_contacts_and_delegation_roles_never_emitted(self):
        job = ioi.plan_jobs({"id": PERSON, "ioi_person_id": 681})[0]
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True, transport=ioi_transport)
        dump = blob(result)
        for leaked in ("@", "mailto", "linkedin", "codeforces", "topcoder",
                       "kattis", "facebook", "homepage", "Leader", "IC member",
                       "alternatename", "Калиниченко"):
            self.assertNotIn(leaked, dump)
        # two requests: robots.txt then the person page
        self.assertEqual(result["requests_used"], 2)

    def test_robots_disallowed_person_fails_closed(self):
        def transport(url, **kwargs):
            if url.endswith("/robots.txt"):
                return fixture_text("ioi_robots.txt")
            return fixture_text("ioi_person_681.html")
        job = {"source": "ioi_stats", "person_id": PERSON,
               "identifier_kind": "ioi_person_id", "target": "874"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True, transport=transport)
        self.assertEqual(result["errors"][0]["code"], "robots_disallowed")
        self.assertEqual(result["observations"], [])

    def test_unlinked_job_rejected(self):
        job = {"source": "ioi_stats", "person_id": None,
               "identifier_kind": "ioi_person_id", "target": "681"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True,
            transport=lambda url, **kw: self.fail("no request allowed"))
        self.assertEqual(result["errors"][0]["code"], "invalid_job")


    def test_unchanged_person_page_emits_nothing(self):
        def transport(url, **kwargs):
            if url.endswith("/robots.txt"):
                return fixture_text("ioi_robots.txt")
            self.assertEqual(kwargs["headers"]["If-Modified-Since"],
                             "Wed, 11 Nov 2026 00:00:00 GMT")
            return SourceResponse("", {}, 304)
        job = {**ioi.plan_jobs({"id": PERSON, "ioi_person_id": 681})[0],
               "last_modified": "Wed, 11 Nov 2026 00:00:00 GMT"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True, transport=transport)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["observations"], [])

    def test_plan_jobs_requires_link(self):
        self.assertEqual(ioi.plan_jobs({"id": PERSON}), [])
        self.assertEqual(ioi.plan_jobs({"ioi_person_id": 681}), [])


def imo_transport(url, **kwargs):
    if url.endswith("/robots.txt"):
        return fixture_text("imo_robots.txt")
    if url == "https://www.imo-official.org/results/individual/year/2026/":
        return fixture_text("imo_year_2026.html")
    raise AssertionError("unexpected URL " + url)


class ImoTests(unittest.TestCase):
    def setUp(self):
        register_adapter(imo.SPEC, imo.collect, imo.plan_jobs)

    def test_linked_contestant_refresh_conformance(self):
        job = {"source": "imo_official", "person_id": PERSON,
               "identifier_kind": "imo_year", "target": "2026",
               "contestant_id": "35092"}
        result = assert_adapter_conforms(self, imo, job, imo_transport)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(len(result["observations"]), 1)
        obs = result["observations"][0]
        self.assertEqual(obs["person_id"], PERSON)
        self.assertEqual(obs["storage_class"], "linked")
        self.assertEqual(obs["source_id"], "imo:2026:35092")
        data = obs["data"]
        self.assertEqual(data["name"], "Leyan Deng")
        self.assertEqual(data["country"], "People's Republic of China")
        self.assertEqual(data["country_iso"], "CHN")
        self.assertEqual(data["award"], "Gold Medal")
        self.assertEqual(data["year"], 2026)
        self.assertNotIn("points", data)
        self.assertNotIn("rank", data)

    def test_country_filter_is_unlinked_discovery(self):
        job = {"source": "imo_official", "person_id": None,
               "identifier_kind": "imo_year", "target": "2026",
               "country_iso": "AZE"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True, transport=imo_transport)
        self.assertEqual(len(result["observations"]), 1)
        obs = result["observations"][0]
        self.assertEqual(obs["storage_class"], "unlinked_discovery")
        self.assertEqual(obs["data"]["name"], "Farhad Iskandar")
        self.assertEqual(obs["data"]["award"], "Honorable Mention")

    def test_award_filter_and_non_medalist_default(self):
        job = {"source": "imo_official", "person_id": None,
               "identifier_kind": "imo_year", "target": "2026", "awards": ["G"]}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True, transport=imo_transport)
        self.assertEqual(len(result["observations"]), 1)
        self.assertEqual(result["observations"][0]["data"]["award"], "Gold Medal")
        # default: the published no-award row is skipped
        self.assertNotIn("Davy Abreu", blob(result))

    def test_non_medalists_only_when_requested(self):
        job = {"source": "imo_official", "person_id": None,
               "identifier_kind": "imo_year", "target": "2026",
               "country_iso": "CUB", "include_non_medalists": True}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True, transport=imo_transport)
        self.assertEqual(len(result["observations"]), 1)
        data = result["observations"][0]["data"]
        self.assertEqual(data["name"], "Yeison Alejandro Davy Abreu")
        self.assertNotIn("award", data)

    def test_invalid_jobs_rejected_before_http(self):
        for job in (
            {"person_id": None, "target": "abcd"},
            {"person_id": None, "target": "2026", "country_iso": "xx"},
            {"person_id": None, "target": "2026", "contestant_id": "35092"},
            {"person_id": PERSON, "target": "2026", "awards": ["platinum"]},
        ):
            with self.subTest(job=job):
                full = {"source": "imo_official", "identifier_kind": "imo_year", **job}
                result = execute_source_plan(
                    {"jobs": [full], "max_requests": 5, "max_items": 20},
                    allow_network=True,
                    transport=lambda url, **kw: self.fail("no request allowed"))
                self.assertEqual(result["errors"][0]["code"], "invalid_job")
                self.assertEqual(result["requests_used"], 0)

    def test_page_without_table_fails_closed(self):
        def transport(url, **kwargs):
            if url.endswith("/robots.txt"):
                return fixture_text("imo_robots.txt")
            return "<html><body>maintenance</body></html>"
        job = {"source": "imo_official", "person_id": PERSON,
               "identifier_kind": "imo_year", "target": "2026",
               "contestant_id": "35092"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True, transport=transport)
        self.assertEqual(result["errors"][0]["code"], "unexpected_response")


    def test_same_year_jobs_share_one_page_read(self):
        other = "22222222-2222-4222-8222-222222222222"
        jobs = [{"source": "imo_official", "person_id": PERSON,
                 "identifier_kind": "imo_year", "target": "2026",
                 "contestant_id": "35092"},
                {"source": "imo_official", "person_id": other,
                 "identifier_kind": "imo_year", "target": "2026",
                 "contestant_id": "35445"}]
        result = execute_source_plan(
            {"jobs": jobs, "max_requests": 5, "max_items": 20},
            allow_network=True, transport=imo_transport)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["requests_used"], 2)  # robots.txt + one page
        self.assertEqual([o["person_id"] for o in result["observations"]],
                         [PERSON, other])

    def test_unchanged_page_emits_nothing(self):
        seen = []

        def transport(url, **kwargs):
            if url.endswith("/robots.txt"):
                return fixture_text("imo_robots.txt")
            seen.append(kwargs["headers"])
            return SourceResponse("", {"ETag": '"v1"'}, 304)
        job = {"source": "imo_official", "person_id": PERSON,
               "identifier_kind": "imo_year", "target": "2026",
               "contestant_id": "35092", "etag": '"v1"'}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True, transport=transport)
        self.assertEqual(seen[0]["If-None-Match"], '"v1"')
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["status"], "empty")

    def test_malformed_validator_rejected_before_http(self):
        job = {"source": "imo_official", "person_id": PERSON,
               "identifier_kind": "imo_year", "target": "2026",
               "contestant_id": "35092", "etag": "bad\r\nX-Injected: 1"}
        result = execute_source_plan(
            {"jobs": [job], "max_requests": 5, "max_items": 20},
            allow_network=True,
            transport=lambda url, **kw: self.fail("no request allowed"))
        self.assertEqual(result["errors"][0]["code"], "invalid_job")
        self.assertEqual(result["requests_used"], 0)

    def test_plan_jobs_per_known_year(self):
        jobs = imo.plan_jobs({"id": PERSON, "imo_contestant_id": 35092,
                              "imo_years": [2025, 2026]})
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["contestant_id"], "35092")
        self.assertEqual(jobs[0]["target"], "2025")
        self.assertEqual(imo.plan_jobs({"id": PERSON}), [])


if __name__ == "__main__":
    unittest.main()

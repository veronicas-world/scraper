"""Offline tests for the review-only identity claims of the IOI and IMO adapters.

A claim is an extra offered next to a fact on a lookup; scheduled automatic
runs offer none. These tests pin its exact identity_claim.v1 shape and prove a
refused claim never costs a fact.

Run: python3 -m unittest tests.test_source_competition_claims -v
"""
import inspect
import unittest
from datetime import datetime, timezone
from unittest import mock

from scrapers.identity_claims import ClaimValidationError, validate_claim_candidate
from scrapers.identity_proposals import score_proposal
from scrapers.sources import _countries, icpc, imo, ioi, nih_reporter, nsf_awards, sbir_sttr
from scrapers.sources.registry import (
    SourceContext, SourceError, execute_source_plan, register_adapter,
)
from tests.test_source_competitions import (
    PERSON, fixture_json, fixture_text, imo_transport, ioi_transport,
)

OTHER = "22222222-2222-4222-8222-222222222222"
IOI_URL = "https://stats.ioinformatics.org/people/681"
IMO_URL = "https://www.imo-official.org/results/individual/year/2026/"
CLAIM_KEYS = {"schema", "kind", "subject_ref", "claims", "evidence"}


def run(jobs, transport, mode="lookup", **plan):
    return execute_source_plan(
        {"jobs": jobs, "max_requests": 5, "max_items": 100, **plan},
        allow_network=True, transport=transport, mode=mode)


def ioi_job():
    return ioi.plan_jobs({"id": PERSON, "ioi_person_id": 681})[0]


def imo_job(person_id=None, **extra):
    return {"source": "imo_official", "person_id": person_id,
            "identifier_kind": "imo_year", "target": "2026", **extra}


def imo_page(rows):
    """Minimal official-table markup: (contestant_id, given, surname, country, code, award)."""
    body = "".join(
        f'<tr><td><a href="/results/contestant/{cid}/"><span data-person-name '
        f'data-name="{given}" data-surname="{surname}">{given} {surname}</span></a></td>'
        f'<td data-value="{country}"><span class="data-table__country-iso">{code}</span></td>'
        f'<td class="data-table__award-cell" data-value="{award}"></td></tr>'
        for cid, given, surname, country, code, award in rows)
    return f"<html><body><table><tbody>{body}</tbody></table></body></html>"


def imo_serving(page):
    def transport(url, **kwargs):
        if url.endswith("/robots.txt"):
            return fixture_text("imo_robots.txt")
        assert url == IMO_URL, url
        return page
    return transport


def ioi_serving(page):
    def transport(url, **kwargs):
        if url.endswith("/robots.txt"):
            return fixture_text("ioi_robots.txt")
        assert url == IOI_URL, url
        return page
    return transport


def gold_rows(count):
    return [(40000 + i, "Ada", f"Row{i}", "Latvia", "LVA", "5") for i in range(count)]


class ClaimTestCase(unittest.TestCase):
    def setUp(self):
        register_adapter(icpc.SPEC, icpc.collect, None)
        register_adapter(ioi.SPEC, ioi.collect, ioi.plan_jobs)
        register_adapter(imo.SPEC, imo.collect, imo.plan_jobs)

    def assert_clean(self, result, facts, status="observed"):
        self.assertEqual(result["status"], status)
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["observations"]), facts)

    def assert_review_only(self, wrapped, name):
        """The stored validator accepts the claim and the scorer can only review it."""
        candidate = wrapped["candidate"]
        now = datetime.now(timezone.utc)
        self.assertEqual(validate_claim_candidate(candidate, as_of=now), candidate)
        person = {"id": PERSON, "name": name, "orcid": "0000-0002-1825-0097",
                  "olympiad": {"competition": candidate["claims"]["competition"],
                               "year": candidate["claims"]["year"]}}
        proposal = score_proposal(person, candidate, {"as_of": now}, auto_link_enabled=True)
        self.assertEqual(proposal["decision"], "needs_review")
        self.assertEqual(proposal["effective_action"], "needs_review")
        self.assertEqual(proposal["auto_link_gate"], "claim_review_only")


class ClaimShapeTests(ClaimTestCase):
    def test_ioi_linked_person_gets_one_exact_claim(self):
        result = run([ioi_job()], ioi_transport)
        self.assert_clean(result, facts=5)
        self.assertEqual(len(result["candidates"]), 1)
        wrapped = result["candidates"][0]
        self.assertEqual(set(wrapped), {"person_id", "candidate"})
        self.assertEqual(wrapped["person_id"], PERSON)
        candidate = wrapped["candidate"]
        self.assertEqual(set(candidate), CLAIM_KEYS)
        self.assertEqual(candidate["schema"], "identity_claim.v1")
        self.assertEqual(candidate["kind"], "competition_result")
        self.assertEqual(candidate["subject_ref"], "result:IOI:681:2011")
        self.assertEqual(candidate["claims"], {
            "name": "Eduards Kaļiņičenko", "competition": "IOI", "year": 2011,
            "result_id": "681:2011", "country_code": "LV", "award": "gold"})
        self.assertEqual(set(candidate["evidence"]), {"url", "observed_at"})
        self.assertEqual(candidate["evidence"]["url"], IOI_URL)
        self.assert_review_only(wrapped, "Eduards Kaļiņičenko")

    def test_imo_unlinked_rows_each_get_an_exact_claim(self):
        result = run([imo_job(include_non_medalists=True)], imo_transport)
        self.assert_clean(result, facts=4)
        claims = {c["candidate"]["subject_ref"]: c for c in result["candidates"]}
        self.assertEqual(set(claims), {"result:IMO:2026:35092", "result:IMO:2026:35503",
                                       "result:IMO:2026:35445", "result:IMO:2026:35598"})
        expected = {
            "35092": ("Leyan Deng", "CN", "gold"),
            "35503": ("André Tremetsberger", "AT", "silver"),
            "35445": ("Farhad Iskandar", "AZ", "honorable_mention"),
            "35598": ("Yeison Alejandro Davy Abreu", "CU", "participant"),
        }
        for contestant, (name, country, award) in expected.items():
            with self.subTest(contestant=contestant):
                wrapped = claims[f"result:IMO:2026:{contestant}"]
                self.assertIsNone(wrapped["person_id"])
                candidate = wrapped["candidate"]
                self.assertEqual(set(candidate), CLAIM_KEYS)
                self.assertEqual(candidate["claims"], {
                    "name": name, "competition": "IMO", "year": 2026,
                    "result_id": f"2026:{contestant}", "country_code": country,
                    "award": award})
                self.assertEqual(candidate["evidence"]["url"], IMO_URL)
                self.assert_review_only(wrapped, name)

    def test_claim_matches_its_fact(self):
        result = run([imo_job(include_non_medalists=True)], imo_transport)
        facts = {o["source_id"]: o for o in result["observations"]}
        self.assertEqual(len(result["candidates"]), 4)
        for wrapped in result["candidates"]:
            candidate = wrapped["candidate"]
            fact = facts["imo:" + candidate["claims"]["result_id"]]
            self.assertEqual(candidate["claims"]["name"], fact["data"]["name"])
            self.assertEqual(candidate["claims"]["year"], fact["data"]["year"])
            self.assertEqual(candidate["evidence"]["url"], fact["source_url"])

    def test_imo_linked_person_gets_one_claim_per_run(self):
        jobs = [imo_job(PERSON, contestant_id="35092"),
                imo_job(PERSON, contestant_id="35503"),
                imo_job(OTHER, contestant_id="35445")]
        result = run(jobs, imo_transport)
        self.assert_clean(result, facts=3)
        self.assertEqual(
            [(c["person_id"], c["candidate"]["subject_ref"]) for c in result["candidates"]],
            [(PERSON, "result:IMO:2026:35092"), (OTHER, "result:IMO:2026:35445")])

    def test_claims_carry_only_the_approved_fields(self):
        result = run([ioi_job(), imo_job(include_non_medalists=True)],
                     lambda url, **kw: (ioi_transport if "ioinformatics" in url
                                        else imo_transport)(url, **kw))
        self.assertEqual(len(result["candidates"]), 5)
        allowed = {"name", "competition", "year", "result_id", "country_code", "award"}
        for wrapped in result["candidates"]:
            self.assertLessEqual(set(wrapped["candidate"]["claims"]), allowed)
            for value in wrapped["candidate"]["claims"].values():
                self.assertNotIn("@", str(value))

    def test_asterisked_ioi_award_is_not_mapped(self):
        self.assertIsNone(ioi._CLAIM_AWARD.get("Gold*"))
        self.assertEqual(ioi._CLAIM_AWARD[""], "participant")


class CountryCodeTests(ClaimTestCase):
    def test_every_mapped_code_is_a_validator_accepted_iso2(self):
        now = datetime.now(timezone.utc)
        for scheme in ("imo", "iso3"):
            table = _countries._TABLES[scheme]
            self.assertEqual(len(table), 116)
            self.assertEqual(len({entry[0] for entry in table.values()}), 116)
            for code, (iso2, names) in table.items():
                with self.subTest(scheme=scheme, code=code):
                    candidate = {
                        "schema": "identity_claim.v1", "kind": "competition_result",
                        "subject_ref": "result:IMO:2026:1",
                        "claims": {"name": "Ada Lovelace", "competition": "IMO",
                                   "year": 2026, "result_id": "2026:1", "country_code": iso2},
                        "evidence": {"url": IMO_URL, "observed_at": now.isoformat()}}
                    validate_claim_candidate(candidate, as_of=now)

    def test_source_specific_codes_resolve_only_in_their_own_scheme(self):
        cases = (("imo", "GER", "Germany", "DE"), ("iso3", "DEU", "Germany", "DE"),
                 ("iso3", "GER", "Germany", None), ("imo", "DEU", "Germany", None),
                 ("imo", "UNK", "United Kingdom", "GB"), ("imo", "SUI", "Switzerland", "CH"),
                 ("imo", "HEL", "Greece", "GR"), ("imo", "CHI", "Chile", "CL"),
                 ("imo", "CHN", "People’s Republic of China", "CN"),
                 ("iso3", "LVA", " latvia ", "LV"),
                 ("imo", "KSV", "Kosovo", None), ("imo", "USS", "Soviet Union", None),
                 ("imo", "AUT", "Australia", None), ("imo", "", "Latvia", None),
                 ("imo", None, None, None), ("imo", "lva", "Latvia", None))
        for scheme, code, name, expected in cases:
            with self.subTest(scheme=scheme, code=code, name=name):
                self.assertEqual(_countries.country_code(scheme, code, name), expected)

    def test_unknown_or_disagreeing_country_is_dropped_from_the_claim_only(self):
        rows = [(1, "Ada", "One", "Kosovo", "KSV", "5"),
                (2, "Ada", "Two", "Atlantis", "XYZ", "5"),
                (3, "Ada", "Three", "Australia", "AUT", "5"),
                (4, "Ada", "Four", "Germany", "GER", "5")]
        result = run([imo_job()], imo_serving(imo_page(rows)))
        self.assert_clean(result, facts=4)
        self.assertEqual([o["data"]["country_iso"] for o in result["observations"]],
                         ["KSV", "XYZ", "AUT", "GER"])
        codes = [c["candidate"]["claims"].get("country_code") for c in result["candidates"]]
        self.assertEqual(codes, [None, None, None, "DE"])

    def test_ioi_country_needs_code_and_name_to_agree(self):
        page = fixture_text("ioi_person_681.html")
        for label, changed in (("name", page.replace(">Latvia</a>", ">Atlantis</a>")),
                               ("code", page.replace("delegations/LVA/", "delegations/GER/"))):
            with self.subTest(changed=label):
                result = run([ioi_job()], ioi_serving(changed))
                self.assert_clean(result, facts=5)
                self.assertEqual(len(result["candidates"]), 1)
                self.assertNotIn("country_code", result["candidates"][0]["candidate"]["claims"])


class FactsSurviveRefusedClaimsTests(ClaimTestCase):
    def test_validator_refusal_keeps_every_fact(self):
        # A real surname the strict validator refuses as a credential word.
        page = fixture_text("ioi_person_681.html").replace("Eduards Kaļiņičenko", "Secret Kamau")
        with self.assertRaises(ClaimValidationError):
            validate_claim_candidate({
                "schema": "identity_claim.v1", "kind": "competition_result",
                "subject_ref": "result:IOI:681:2011",
                "claims": {"name": "Secret Kamau", "competition": "IOI", "year": 2011,
                           "result_id": "681:2011"},
                "evidence": {"url": IOI_URL, "observed_at": "2026-11-11T00:00:00Z"}},
                as_of=datetime.now(timezone.utc))
        result = run([ioi_job()], ioi_serving(page))
        self.assert_clean(result, facts=5)
        self.assertEqual({o["data"]["name"] for o in result["observations"]}, {"Secret Kamau"})
        self.assertEqual(result["candidates"], [])
        self.assertIsNone(result.get("bound_code"))
        self.assertTrue(result["complete"])

    def test_one_refused_row_does_not_block_other_rows(self):
        rows = gold_rows(4)
        rows[1] = (rows[1][0], "علی\u200cرضا", "محمدی", "Latvia", "LVA", "5")
        result = run([imo_job()], imo_serving(imo_page(rows)))
        self.assert_clean(result, facts=4)
        self.assertEqual(result["observations"][1]["data"]["name"], "علی\u200cرضا محمدی")
        self.assertEqual([c["candidate"]["subject_ref"] for c in result["candidates"]],
                         ["result:IMO:2026:40000", "result:IMO:2026:40002",
                          "result:IMO:2026:40003"])

    def test_candidate_budget_refusal_keeps_every_fact(self):
        # 20 facts leave room for 10 claims on the 30-item lookup page.
        result = run([imo_job()], imo_serving(imo_page(gold_rows(20))),
                     max_bytes_per_run=65536)
        self.assert_clean(result, facts=20)
        self.assertEqual([c["candidate"]["subject_ref"] for c in result["candidates"]],
                         [f"result:IMO:2026:{40000 + i}" for i in range(10)])
        self.assertIsNone(result.get("bound_code"))
        self.assertTrue(result["complete"])

    def test_unavailable_or_failing_hook_keeps_every_fact(self):
        for code in ("claim_validation_unavailable", "invalid_claim_proposal",
                     "unsupported_claim_kind", "undeclared_claim_kind", "unapproved_url",
                     "byte_budget_exhausted",
                     "item_budget_exhausted", "page_budget_exhausted"):
            with self.subTest(code=code):
                def refuse(self, *args, **kwargs):
                    raise SourceError(code)
                with mock.patch.object(SourceContext, "propose_claim", refuse):
                    for mode in ("automatic", "lookup"):
                        result = run([ioi_job(), imo_job(include_non_medalists=True)],
                                     lambda url, **kw: (ioi_transport if "ioinformatics" in url
                                                        else imo_transport)(url, **kw),
                                     mode=mode)
                        self.assert_clean(result, facts=9)
                        self.assertEqual(result["candidates"], [])
                        self.assertIsNone(result.get("bound_code"))

    def test_claims_never_take_more_than_an_eighth_of_the_byte_budget(self):
        result = run([imo_job(include_non_medalists=True)], imo_transport,
                     max_bytes_per_run=4096)
        self.assert_clean(result, facts=4)
        self.assertEqual(len(result["candidates"]), 2)
        self.assertLess(result["candidate_bytes"], 4096 // 8 + 512)

    def test_automatic_fact_limit_still_reports(self):
        result = run([imo_job()], imo_serving(imo_page(gold_rows(30))),
                     mode="automatic", max_bytes_per_run=65536)
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(result["bound_code"], "unlinked_budget_exhausted")
        self.assertEqual(len(result["observations"]), 25)
        self.assertEqual(result["candidates"], [])

    def test_lookup_pages_lose_no_fact_to_claims(self):
        transport = imo_serving(imo_page(gold_rows(35)))
        first = run([imo_job()], transport, mode="lookup", max_bytes_per_run=65536)
        self.assertEqual(first["status"], "bounded")
        self.assertEqual(first["bound_code"], "page_budget_exhausted")
        self.assertEqual(len(first["observations"]), 30)
        self.assertEqual(first["candidates"], [])
        second = run([imo_job()], transport, mode="lookup", max_bytes_per_run=65536,
                     cursor=first["cursor"])
        self.assertEqual(second["errors"], [])
        self.assertEqual(len(second["observations"]), 5)
        seen = [o["source_id"] for o in first["observations"] + second["observations"]]
        self.assertEqual(seen, [f"imo:2026:{40000 + i}" for i in range(35)])
        self.assertTrue(second["candidates"])
        for wrapped in second["candidates"]:
            self.assert_review_only(wrapped, wrapped["candidate"]["claims"]["name"])


class AutomaticRunsOfferNoClaimsTests(ClaimTestCase):
    """Scheduled refreshes store facts only; a claim there would hold the group back."""

    CASES = (
        ("ioi linked", lambda: [ioi_job()], 5, 1),
        ("imo unlinked", lambda: [imo_job(include_non_medalists=True)], 4, 4),
        ("imo linked", lambda: [imo_job(PERSON, contestant_id="35092"),
                                imo_job(OTHER, contestant_id="35445")], 2, 2),
    )

    @staticmethod
    def transport(url, **kwargs):
        return (ioi_transport if "ioinformatics" in url else imo_transport)(url, **kwargs)

    @staticmethod
    def stored(result):
        return [{key: value for key, value in fact.items() if key != "observed_at"}
                for fact in result["observations"]]

    def test_automatic_run_keeps_the_same_facts_and_offers_nothing(self):
        for label, jobs, facts, claims in self.CASES:
            with self.subTest(case=label):
                lookup = run(jobs(), self.transport, mode="lookup")
                automatic = run(jobs(), self.transport, mode="automatic")
                self.assert_clean(lookup, facts=facts)
                self.assertEqual(len(lookup["candidates"]), claims)
                self.assert_clean(automatic, facts=facts)
                self.assertEqual(automatic["candidates"], [])
                self.assertEqual(automatic["candidate_bytes"], 0)
                self.assertTrue(automatic["complete"])
                self.assertEqual(self.stored(automatic), self.stored(lookup))

    def test_automatic_run_never_reaches_the_claim_hook(self):
        with mock.patch.object(SourceContext, "propose_claim") as hook:
            for _label, jobs, facts, _claims in self.CASES:
                self.assert_clean(run(jobs(), self.transport, mode="automatic"), facts=facts)
            self.assertEqual(hook.call_count, 0)
            run([ioi_job()], self.transport, mode="lookup")
            self.assertEqual(hook.call_count, 1)


class NoClaimSourcesTests(ClaimTestCase):
    def test_icpc_team_facts_never_produce_claims(self):
        job = {"source": "icpc_world_finals", "person_id": None,
               "identifier_kind": "wf_results", "target": "current", "include_honors": True}
        for mode in ("automatic", "lookup"):
            result = run([job], lambda url, **kw: fixture_json("icpc_wf_results.json"), mode=mode)
            self.assertTrue(result["observations"])
            self.assertEqual(result["candidates"], [])

    def test_grant_and_team_adapters_have_no_claim_path(self):
        for module in (nih_reporter, nsf_awards, sbir_sttr, icpc):
            with self.subTest(source=module.SPEC.name):
                source = inspect.getsource(module)
                for call in ("propose(", "propose_claim", "emit_with_claims", "result_claim"):
                    self.assertNotIn(call, source)

    def test_grant_pi_names_never_become_candidates(self):
        runs = (
            (nih_reporter, {"source": "nih_reporter", "person_id": PERSON,
                            "identifier_kind": "project_num", "target": "5R01DK102815-05"},
             "nih_projects_by_number.json"),
            (nsf_awards, {"source": "nsf_awards", "person_id": PERSON,
                          "identifier_kind": "nsf_award_id", "target": "1052893"},
             "nsf_award_single.json"),
            (sbir_sttr, {"source": "sbir_sttr", "person_id": None,
                         "identifier_kind": "firm_awards", "target": "luna",
                         "tracked_entity": {"kind": "company", "id": "company-uuid-1"}},
             "sbir_awards.json"),
        )
        for module, job, fixture in runs:
            with self.subTest(source=module.SPEC.name):
                register_adapter(module.SPEC, module.collect, module.plan_jobs)
                result = run([job], lambda url, **kw: fixture_json(fixture))
                self.assertTrue(result["observations"])
                self.assertEqual(result["candidates"], [])


if __name__ == "__main__":
    unittest.main()

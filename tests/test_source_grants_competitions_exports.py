"""Export contract for the grant and competition adapters as registered builtins.

Run: python3 -m unittest tests.test_source_grants_competitions_exports -v
"""
import unittest

from scrapers.sources import get_adapter, icpc, imo, ioi, nih_reporter, nsf_awards, sbir_sttr
from scrapers.sources import register_builtin_adapters
from scrapers.sources.registry import CONTRACT_VERSION, AdapterSpec

PERSON = "11111111-1111-4111-8111-111111111111"

# module, canonical name, identifier kinds, fact kinds, unlinked cap, page source
EXPORTS = (
    (nih_reporter, "nih_reporter",
     ("nih_profile_id", "project_num", "pi_name_org", "org_recent_awards"),
     {"grant_award": "linked_or_discovery"}, 25, False),
    (nsf_awards, "nsf_awards",
     ("nsf_award_id", "nsf_pi_name", "nsf_org_program"),
     {"grant_award": "linked_or_discovery"}, 25, False),
    (sbir_sttr, "sbir_sttr",
     ("firm_awards", "agency_year_awards", "ri_awards"),
     {"grant_award": "linked_or_discovery"}, 25, False),
    (icpc, "icpc_world_finals", ("wf_results",),
     {"competition_result": "linked_or_discovery"}, 25, False),
    (ioi, "ioi_stats", ("ioi_person_id",),
     {"competition_result": "linked"}, 0, True),
    (imo, "imo_official", ("imo_year",),
     {"competition_result": "linked_or_discovery"}, 25, True),
)

# Stored-identifier records each planner accepts, and the jobs they must yield.
PLANNER_INPUTS = (
    (nih_reporter, {"id": PERSON, "nih_profile_ids": [1900251],
                    "nih_project_nums": ["R01DK102815"]},
     [("nih_profile_id", "1900251", PERSON), ("project_num", "R01DK102815", PERSON)]),
    (nih_reporter, {"nih_org_exact": "MASSACHUSETTS INSTITUTE OF TECHNOLOGY",
                    "since_date": "2026-11-01"},
     [("org_recent_awards", "MASSACHUSETTS INSTITUTE OF TECHNOLOGY", None)]),
    (nsf_awards, {"id": PERSON, "nsf_award_ids": ["2629077"]},
     [("nsf_award_id", "2629077", PERSON)]),
    (sbir_sttr, {"sbir_firm": "Luna Labs Inc"},
     [("firm_awards", "Luna Labs Inc", None)]),
    (ioi, {"id": PERSON, "ioi_person_id": 681},
     [("ioi_person_id", "681", PERSON)]),
    (imo, {"id": PERSON, "imo_contestant_id": 35092, "imo_years": [2026]},
     [("imo_year", "2026", PERSON)]),
)


class ExportContractTests(unittest.TestCase):
    def test_module_exports(self):
        for module, name, kinds, fact_kinds, unlinked, page in EXPORTS:
            with self.subTest(source=name):
                spec = module.SPEC
                self.assertIsInstance(spec, AdapterSpec)
                self.assertEqual(spec.name, name)
                self.assertEqual(spec.contract_version, CONTRACT_VERSION)
                self.assertEqual(spec.identifier_kinds, kinds)
                self.assertEqual(spec.fact_kinds, fact_kinds)
                self.assertEqual(spec.max_unlinked_per_run, unlinked)
                self.assertEqual(spec.max_fact_bytes, 1024)
                self.assertEqual(spec.access, "allowed_metadata")
                self.assertEqual(spec.credential_env, ())
                self.assertEqual(spec.page_fetch, page)
                self.assertEqual(spec.robots_policy,
                                 "required" if page else "not_applicable_api")
                self.assertTrue(callable(module.collect))

    def test_only_person_row_sources_declare_a_claim_kind(self):
        # A grant PI name or an ICPC team is never an identity assertion.
        declared = {module.SPEC.name: module.SPEC.claim_kinds for module, *_ in EXPORTS}
        self.assertEqual(declared, {
            "nih_reporter": (), "nsf_awards": (), "sbir_sttr": (),
            "icpc_world_finals": (),
            "ioi_stats": ("competition_result",),
            "imo_official": ("competition_result",),
        })

    def test_builtin_registration_uses_module_exports(self):
        register_builtin_adapters()
        for module, name, *_ in EXPORTS:
            with self.subTest(source=name):
                spec, collect, planner = get_adapter(name)
                self.assertIs(spec, module.SPEC)
                self.assertIs(collect, module.collect)
                self.assertIs(planner, getattr(module, "plan_jobs", None))

    def test_icpc_has_no_planner(self):
        # Published results are team-level; no stored person identifier can
        # plan a job, so the optional planner is deliberately not exported.
        self.assertFalse(hasattr(icpc, "plan_jobs"))
        register_builtin_adapters()
        self.assertIsNone(get_adapter("icpc_world_finals")[2])

    def test_planners_yield_declared_jobs_from_stored_identifiers(self):
        for module, record, expected in PLANNER_INPUTS:
            with self.subTest(source=module.SPEC.name, record=sorted(record)):
                jobs = module.plan_jobs(record)
                self.assertEqual(
                    [(job["identifier_kind"], job["target"], job["person_id"])
                     for job in jobs], expected)
                for job in jobs:
                    self.assertEqual(job["source"], module.SPEC.name)
                    self.assertIn(job["identifier_kind"], module.SPEC.identifier_kinds)
                    self.assertIsInstance(job["target"], str)

    def test_planners_never_plan_from_names_or_missing_identifiers(self):
        record = {"id": PERSON, "name": "Ada Lovelace", "university": "MIT"}
        for module, *_ in EXPORTS:
            planner = getattr(module, "plan_jobs", None)
            if planner:
                with self.subTest(source=module.SPEC.name):
                    self.assertEqual(planner(record), [])
                    self.assertEqual(planner({}), [])


if __name__ == "__main__":
    unittest.main()

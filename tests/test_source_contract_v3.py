"""Contract v3: conditional GET, per-host spacing, claims, lookup facade."""
import json
import sys
import types
import unittest
from dataclasses import replace
from unittest.mock import patch

from scrapers import maintenance, providers
from scrapers.sources import NOT_MODIFIED, openalex as oa
from scrapers.sources.registry import (
    AdapterSpec, SourceError, SourceResponse, execute_source_plan,
    register_adapter,
)
from scrapers.sources import registry


class IsolatedRegistryTest(unittest.TestCase):
    def setUp(self):
        self.registry_patch = patch.dict(registry._ADAPTERS, {}, clear=True)
        self.registry_patch.start()
        self.addCleanup(self.registry_patch.stop)

P = "11111111-1111-4111-8111-111111111111"
PAGE_SPEC = AdapterSpec(
    name="contract_v3_page", identifier_kinds=("page",), hosts=("example.edu",),
    terms_url="https://example.edu/terms", terms_reviewed_on="2026-11-11",
    rate_limit={"min_interval_seconds": 1.0}, page_fetch=True,
    robots_policy="required", fact_kinds={"page_summary": "linked"},
    max_unlinked_per_run=0)
ROBOTS = "User-agent: Macondo-public-metadata\nCrawl-delay: 10\nAllow: /\n"


def run_page(collect, transport, jobs=None):
    register_adapter(PAGE_SPEC, collect)
    job = jobs or {"source": PAGE_SPEC.name, "person_id": P,
                   "identifier_kind": "page", "target": "https://example.edu/team"}
    return execute_source_plan({"jobs": [job]}, allow_network=True, transport=transport)


class ConditionalGetTests(IsolatedRegistryTest):
    def test_conditional_headers_sent_and_304_returns_sentinel(self):
        seen = {}

        def collect(job, ctx):
            payload = ctx.text(job["target"], etag='"v1"',
                               last_modified="Wed, 11 Nov 2026 00:00:00 GMT")
            seen["payload"] = payload
            seen["validators"] = ctx.response_validators

        def transport(url, **kw):
            if url.endswith("/robots.txt"):
                return ROBOTS
            seen["headers"] = kw.get("headers", {})
            return SourceResponse("", {"ETag": '"v1"'}, 304)

        result = run_page(collect, transport)
        self.assertEqual(seen["headers"]["If-None-Match"], '"v1"')
        self.assertEqual(seen["headers"]["If-Modified-Since"],
                         "Wed, 11 Nov 2026 00:00:00 GMT")
        self.assertIs(seen["payload"], NOT_MODIFIED)
        self.assertEqual(seen["validators"], {"etag": '"v1"',
                         "last-modified": "Wed, 11 Nov 2026 00:00:00 GMT"})
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["status"], "empty")

    def test_fresh_validators_stored_for_next_revalidation(self):
        seen = {}

        def collect(job, ctx):
            ctx.text(job["target"])
            seen["stored"] = dict(ctx.state.get("validators", {}))

        def transport(url, **kw):
            if url.endswith("/robots.txt"):
                return ROBOTS
            return SourceResponse("<html>roster</html>",
                                  {"ETag": '"v2"', "Last-Modified": "Thu, 12 Nov 2026 00:00:00 GMT"}, 200)

        run_page(collect, transport)
        stored = seen["stored"]["https://example.edu/team"]
        self.assertEqual(stored["etag"], '"v2"')
        self.assertEqual(stored["last-modified"], "Thu, 12 Nov 2026 00:00:00 GMT")

    def test_malformed_validator_rejected_before_any_http(self):
        calls = []

        def collect(job, ctx):
            ctx.text(job["target"], etag="bad\r\nX-Injected: 1")

        result = run_page(collect, lambda url, **kw: calls.append(url) or ROBOTS)
        self.assertEqual(calls, [])
        self.assertEqual(result["errors"][0]["code"], "invalid_validator")


class PerHostSpacingTests(IsolatedRegistryTest):
    def test_crawl_delay_sets_shared_host_interval(self):
        seen = {}

        def collect(job, ctx):
            ctx.text(job["target"])
            seen["state"] = ctx.state

        def transport(url, **kw):
            return ROBOTS if url.endswith("/robots.txt") else SourceResponse("ok", {}, 200)

        run_page(collect, transport)
        state = seen["state"]
        # One key per host, shared across adapters; never per-spec aliases.
        self.assertEqual(set(state["last_request"]), {"example.edu"})
        sent = state["last_request"]["example.edu"]
        self.assertGreaterEqual(state["next_request_at"]["example.edu"] - sent, 10.0)


CLAIM_SPEC = AdapterSpec(
    name="contract_v3_claim", identifier_kinds=("page",),
    hosts=("example.edu", "huggingface.co", "stats.ioinformatics.org"),
    terms_url="https://example.edu/terms", terms_reviewed_on="2026-11-11",
    claim_kinds=("published_name", "competition_result", "lab_membership"),
    rate_limit={"min_interval_seconds": 0}, fact_kinds={"page_summary": "linked"})
CLAIM_ARGS = ("competition_result", "result:IOI:abc",
              {"name": "Ada Lovelace", "competition": "IOI", "year": 2026,
               "result_id": "abc"})


def run_claim(collect, spec=CLAIM_SPEC):
    register_adapter(spec, collect)
    return execute_source_plan(
        {"jobs": [{"source": spec.name, "person_id": P,
                   "identifier_kind": "page", "target": "x"}]},
        allow_network=True, transport=lambda url, **kw: {})


def stub_validator(accept=True):
    module = types.ModuleType("scrapers.identity_claims")
    def validate_claim_candidate(candidate, *, as_of, approved_hosts=()):
        if not accept:
            raise ValueError("rejected by strict rules")
        return candidate
    module.validate_claim_candidate = validate_claim_candidate
    return module


class ClaimBoundaryTests(IsolatedRegistryTest):
    def test_claim_kinds_default_empty_and_registration_rejects_invalid_declarations(self):
        self.assertEqual(PAGE_SPEC.claim_kinds, ())
        for invalid in (["competition_result"], "lab_membership",
                        ("unknown",), ("competition_result", "competition_result"),
                        (["lab_membership"],)):
            with self.assertRaises(ValueError):
                register_adapter(replace(CLAIM_SPEC, claim_kinds=invalid), lambda job, ctx: None)

    def test_undeclared_kind_stops_before_validator_url_or_count_mutation(self):
        def collect(job, ctx):
            before = dict(ctx.state)
            with self.assertRaises(SourceError) as caught:
                ctx.propose_claim("lab_membership", "lab:some-lab",
                    {"name": "Ada", "institution_ror": "00f54p054",
                     "role": "member", "is_current": True},
                    evidence_url="https://stats.ioinformatics.org/team")
            self.assertEqual(caught.exception.code, "undeclared_claim_kind")
            self.assertEqual(ctx.state, before)
            self.assertEqual(ctx.candidates, [])
        with patch("scrapers.identity_claims.validate_claim_candidate") as validator:
            result = run_claim(collect, replace(CLAIM_SPEC,
                claim_kinds=("competition_result",)))
        validator.assert_not_called()
        self.assertEqual(result["errors"], [])

    def test_default_empty_spec_cannot_assert_even_a_valid_fixed_host_kind(self):
        def collect(job, ctx):
            with self.assertRaises(SourceError) as caught:
                ctx.propose_claim(*CLAIM_ARGS,
                    evidence_url="https://stats.ioinformatics.org/people/abc")
            self.assertEqual(caught.exception.code, "undeclared_claim_kind")
        result = run_claim(collect, replace(CLAIM_SPEC, claim_kinds=()))
        self.assertEqual(result["candidates"], [])

    def test_all_three_approved_claim_kinds_use_strict_validator(self):
        captured = []
        def collect(job, ctx):
            ctx.propose_claim("published_name", "hf_username:ada",
                {"name": "Ada", "arxiv_id": "2601.00001"},
                evidence_url="https://huggingface.co/papers/2601.00001")
            ctx.propose_claim(*CLAIM_ARGS,
                evidence_url="https://stats.ioinformatics.org/people/abc")
            ctx.propose_claim("lab_membership", "lab:example",
                {"name": "Ada", "institution_ror": "00f54p054", "role": "member",
                 "is_current": True},
                evidence_url="https://example.edu/team")
            captured.extend(ctx.candidates)
        result = run_claim(collect)
        self.assertEqual(result["errors"], [])
        self.assertEqual([row["candidate"]["kind"] for row in captured],
                         ["published_name", "competition_result", "lab_membership"])
    def test_real_strict_validator_normalizes_and_rejects_without_mutation(self):
        captured = {}
        def collect(job, ctx):
            ctx.propose_claim(*CLAIM_ARGS, evidence_url="https://stats.ioinformatics.org/people/abc",
                              observed_at="2026-11-11T00:00:00Z")
            before = dict(ctx.state)
            for kind, claims in (("published_name", {"name": "Ada", "arxiv_id": "2601.00001"}),
                                 ("competition_result", {**CLAIM_ARGS[2], "email": "private"})):
                with self.assertRaises(SourceError):
                    ctx.propose_claim(kind, CLAIM_ARGS[1], claims,
                                      evidence_url="https://example.edu/team")
                self.assertEqual(ctx.state, before)
            captured["candidate"] = ctx.candidates[0]["candidate"]
        result = run_claim(collect)
        self.assertEqual(result["errors"], [])
        self.assertEqual(captured["candidate"]["evidence"]["observed_at"],
                         "2026-11-11T00:00:00+00:00")

    def test_fails_closed_fixed_code_until_validator_module_lands(self):
        captured = {}

        def collect(job, ctx):
            try:
                ctx.propose_claim(*CLAIM_ARGS, evidence_url="https://example.edu/team")
            except SourceError as exc:
                captured["code"] = exc.code
            captured["state"] = dict(ctx.state)

        with patch.dict(sys.modules, {"scrapers.identity_claims": None}):
            result = run_claim(collect)
        # Never a NameError/adapter_schema_error; a fixed fail-closed code.
        self.assertEqual(captured["code"], "claim_validation_unavailable")
        self.assertEqual(result["candidates"], [])
        self.assertNotIn("candidate_bytes", captured["state"])
        self.assertNotIn("candidate_count", captured["state"])

    def test_oversize_and_non_utc_rejected_before_validator_import(self):
        captured = {}

        def collect(job, ctx):
            for kwargs in ({"claims": {"name": "x" * 3000, "competition": "IOI",
                                       "year": 2026, "result_id": "abc"}},
                           {"observed_at": "2026-11-11T00:00:00+05:00"}):
                args = ("competition_result", "result:IOI:2026-abc",
                        kwargs.get("claims") or CLAIM_ARGS[2])
                try:
                    ctx.propose_claim(*args, evidence_url="https://example.edu/team",
                                      observed_at=kwargs.get("observed_at"))
                except SourceError as exc:
                    captured.setdefault("codes", []).append(exc.code)
            captured["state"] = dict(ctx.state)

        run_claim(collect)
        self.assertEqual(captured["codes"], ["invalid_claim_proposal"] * 2)
        self.assertEqual(captured["state"], {"outputs_before": 0})

    def test_validator_contract_when_module_present(self):
        captured = {}

        def collect(job, ctx):
            ctx.propose_claim(*CLAIM_ARGS, evidence_url="https://example.edu/team",
                              observed_at="2026-11-11T00:00:00+00:00")
            captured["candidate"] = ctx.candidates[0]["candidate"]

        with patch.dict(sys.modules, {"scrapers.identity_claims": stub_validator(True)}):
            result = run_claim(collect)
        candidate = captured["candidate"]
        self.assertEqual(candidate["schema"], "identity_claim.v1")
        self.assertEqual(set(candidate), {"schema", "kind", "subject_ref", "claims", "evidence"})
        self.assertLessEqual(len(json.dumps(candidate).encode()), 2048)
        self.assertEqual(result["observations"], [])

    def test_validator_rejection_leaves_no_state_or_candidates(self):
        captured = {}

        def collect(job, ctx):
            try:
                ctx.propose_claim(*CLAIM_ARGS, evidence_url="https://example.edu/team")
            except SourceError as exc:
                captured["code"] = exc.code
            captured["state"] = dict(ctx.state)

        with patch.dict(sys.modules, {"scrapers.identity_claims": stub_validator(False)}):
            result = run_claim(collect)
        self.assertEqual(captured["code"], "invalid_claim_proposal")
        self.assertEqual(result["candidates"], [])
        self.assertEqual(captured["state"], {"outputs_before": 0})

    def test_fixed_kind_hosts_cannot_be_broadened_by_adapter_hosts(self):
        captured = []
        def collect(job, ctx):
            for kind, subject, claims, url in [
                (*CLAIM_ARGS, "https://huggingface.co/papers/2601.00001"),
                ("published_name", "hf_username:ada", {"name": "Ada", "arxiv_id": "2601.00001"},
                 "https://stats.ioinformatics.org/people/abc")]:
                before = dict(ctx.state)
                with self.assertRaises(SourceError):
                    ctx.propose_claim(kind, subject, claims, evidence_url=url)
                self.assertEqual(ctx.state, before)
                captured.append(kind)
        result = run_claim(collect)
        self.assertEqual(len(captured), 2)
        self.assertEqual(result["candidates"], [])

    def test_raw_proposals_rejected_from_other_sources_and_fake_claims_from_openalex(self):
        def rejected(job, ctx):
            before = dict(ctx.state)
            with self.assertRaises(SourceError):
                ctx.propose({"author": {"id": "A1", "display_name": "Ada"}})
            self.assertEqual(ctx.state, before)
        self.assertEqual(run_claim(rejected)["candidates"], [])
        def fake_claim(job, ctx):
            with self.assertRaises(SourceError):
                ctx.propose({"schema": "identity_claim.v1", "kind": "competition_result",
                             "author": {"id": "A1"}})
        register_adapter(replace(CLAIM_SPEC, name="openalex"), fake_claim)
        result = execute_source_plan({"jobs": [{"source": "openalex",
            "identifier_kind": "page", "target": "x"}]}, allow_network=True)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["candidates"], [])

    def test_utf8_astral_name_is_not_rejected_by_ascii_size_precheck(self):
        name = "𐐀" * 150
        def collect(job, ctx):
            ctx.propose_claim(*CLAIM_ARGS[:2], {**CLAIM_ARGS[2], "name": name},
                evidence_url="https://stats.ioinformatics.org/people/abc")
        result = run_claim(collect)
        self.assertEqual(result["errors"], [])
        candidate = result["candidates"][0]["candidate"]
        self.assertEqual(candidate["claims"]["name"], name)
        self.assertLessEqual(len(json.dumps(candidate, ensure_ascii=False,
            separators=(",", ":"), sort_keys=True).encode()), 2048)
        self.assertGreater(len(json.dumps(candidate).encode()), 2048)


class InstitutionKindTests(IsolatedRegistryTest):
    def test_institution_tracked_entity_links_facts(self):
        spec = AdapterSpec(
            name="contract_v3_inst", identifier_kinds=("page",), hosts=("example.edu",),
            terms_url="https://example.edu/terms", terms_reviewed_on="2026-11-11",
            rate_limit={"min_interval_seconds": 0},
            fact_kinds={"institution_summary": "linked"})

        def collect(job, ctx):
            ctx.emit("inst:1", "https://example.edu/x", "institution_summary",
                     {"name": "Example Institute"})

        register_adapter(spec, collect)
        job = {"source": spec.name, "person_id": None, "identifier_kind": "page",
               "target": "x", "tracked_entity": {"kind": "institution", "id": "inst-1"}}
        result = execute_source_plan({"jobs": [job]}, allow_network=True,
                                     transport=lambda url, **kw: {})
        observation = result["observations"][0]
        self.assertEqual(observation["storage_class"], "linked")
        self.assertEqual(observation["tracked_entity"],
                         {"kind": "institution", "id": "inst-1"})


class LookupVsPersistCapTests(IsolatedRegistryTest):
    def spec(self):
        return AdapterSpec(
            name="contract_v3_caps", identifier_kinds=("page",), hosts=("example.edu",),
            terms_url="https://example.edu/terms", terms_reviewed_on="2026-11-11",
            rate_limit={"min_interval_seconds": 0},
            fact_kinds={"fact": "unlinked_discovery"}, max_unlinked_per_run=1)

    def jobs(self, count):
        return [{"source": "contract_v3_caps", "person_id": None,
                 "identifier_kind": "page", "target": i} for i in range(count)]

    def test_automatic_mode_enforces_unlinked_cap(self):
        register_adapter(self.spec(), lambda job, ctx: ctx.emit(
            f"fact:{job['target']}", "https://example.edu/x", "fact", {"n": job["target"]}))
        result = execute_source_plan({"jobs": self.jobs(3), "max_items": 50},
                                     allow_network=True, mode="automatic",
                                     transport=lambda url, **kw: {})
        self.assertEqual(len(result["observations"]), 1)
        self.assertEqual(result["status"], "bounded")

    def test_lookup_mode_ignores_unlinked_cap_but_pages_at_thirty(self):
        register_adapter(self.spec(), lambda job, ctx: ctx.emit(
            f"fact:{job['target']}", "https://example.edu/x", "fact", {"n": job["target"]}))
        result = execute_source_plan({"jobs": self.jobs(35), "max_items": 100},
                                     allow_network=True, mode="lookup",
                                     transport=lambda url, **kw: {})
        # No silent 25-item cap: the full 30-fact page is returned, then the
        # run stops with a resumable cursor rather than a truncation.
        self.assertEqual(len(result["observations"]), 30)
        self.assertEqual(result["status"], "bounded")
        self.assertTrue(result["window_limited"])
        self.assertEqual(result["cursor"], {"next_job": 30, "lookup_items_used": 30})
        self.assertFalse(result["persistable"])

    def test_one_job_pages_without_repeating_emitted_prefix(self):
        def collect(job, ctx):
            ctx.json("https://example.edu/data")
            for number in range(75):
                ctx.emit(f"fact:{number}", "https://example.edu/x", "fact", {"n": number})
        register_adapter(self.spec(), collect)
        plan = {"jobs": self.jobs(1), "max_items": 100, "max_bytes_per_run": 65536}
        facts, pages = [], []
        for _ in range(3):
            result = execute_source_plan(plan, allow_network=True, mode="lookup",
                                         transport=lambda url, **kw: {})
            pages.append(len(result["observations"]))
            facts.extend(row["data"]["n"] for row in result["observations"])
            plan = {**plan, "cursor": result["cursor"]}
        self.assertEqual(pages, [30, 30, 15])
        self.assertEqual(facts, list(range(75)))
        self.assertTrue(result["complete"])

    def test_lookup_candidates_have_no_silent_twenty_five_cap(self):
        def collect(job, ctx):
            for number in range(31):
                ctx.propose({"author": {"id": f"A{number}", "display_name": "Fixture"}})
        register_adapter(replace(self.spec(), name="openalex"), collect)
        result = execute_source_plan({"jobs": [{**self.jobs(1)[0], "source": "openalex"}], "max_items": 100},
                                     allow_network=True, mode="lookup",
                                     transport=lambda url, **kw: {})
        self.assertEqual(len(result["candidates"]), 30)
        self.assertEqual(result["bound_code"], "page_budget_exhausted")
        self.assertFalse(result["persistable"])

    def test_candidate_and_fact_share_actual_byte_budget(self):
        def collect(job, ctx):
            ctx.propose({"author": {"id": "A1", "display_name": "界" * 100}})
        register_adapter(replace(self.spec(), name="openalex"), collect)
        result = execute_source_plan({"jobs": [{**self.jobs(1)[0], "source": "openalex"}], "max_bytes_per_run": 100},
                                     allow_network=True, mode="lookup",
                                     transport=lambda url, **kw: {})
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["bound_code"], "byte_budget_exhausted")

    def test_direct_lookup_plan_rejects_above_one_hundred(self):
        with self.assertRaises(ValueError):
            execute_source_plan({"jobs": [], "max_items": 101}, mode="lookup")


class LookupFacadeTests(IsolatedRegistryTest):
    def test_plan_lookup_shape_and_safety(self):
        plan = providers.plan_lookup({"source": "openalex",
                                      "identifier_kind": "people_search",
                                      "target": {"query": "robotics"}})
        self.assertEqual(plan["persistence_mode"], "lookup")
        self.assertEqual(plan["adapter_contract_version"], 3)
        self.assertEqual(plan["jobs"][0]["identifier_kind"], "people_search")
        wide = providers.plan_lookup({"source": "openalex", "identifier_kind": "people_search",
                                      "target": {"query": "robotics"}}, max_items=100)
        self.assertEqual(wide["max_items"], 100)
        with self.assertRaises(ValueError):
            providers.plan_lookup({"source": "openalex", "identifier_kind": "people_search",
                                   "target": {"query": "robotics"}}, max_items=101)
        for bad in ({"source": "devpost", "identifier_kind": "x", "target": "y"},
                    {"source": "openalex", "identifier_kind": "people_search",
                     "target": {"query": "x"}, "notes": "private"},
                    {"source": "openalex", "identifier_kind": "openalex_author",
                     "target": "A1", "extra": 1}):
            with self.assertRaises((ValueError, SourceError), msg=bad):
                providers.plan_lookup(bad)

    def test_people_search_is_topic_to_works_never_author_name(self):
        plan = providers.plan_lookup({"source": "openalex",
                                      "identifier_kind": "people_search",
                                      "target": {"query": "robotics", "ror_id": "00f54p054"}},
                                     max_cost_usd=0.001)
        work = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1234/ex",
                "publication_year": 2026,
                "authorships": [
                    {"author": {"id": "https://openalex.org/A7", "display_name": "Fixture Person",
                                "orcid": None},
                     "author_position": "first",
                     "institutions": [{"ror": "https://ror.org/00f54p054"}]}]}
        urls = []
        with patch.object(oa, "credential", return_value="fixture-only"):
            result = providers.execute_refresh(
                plan, allow_network=True,
                transport=lambda url, **kw: urls.append(url) or {"results": [work]})
        self.assertIn("/works?", urls[0])
        self.assertNotIn("/authors?", urls[0])
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["persistence_mode"], "lookup")
        self.assertFalse(result["persistable"])
        candidate = result["candidates"][0]["candidate"]
        self.assertEqual(candidate["author"]["id"], "A7")
        self.assertEqual(candidate["works"][0]["authorship_position"], "first")
        self.assertEqual(candidate["affiliations"], [{"ror_id": "00f54p054"}])


class MaterializerTests(unittest.TestCase):
    def result(self, name="Fixture Person"):
        return {"persistence_mode": "lookup", "persistable": False,
                "candidates": [{"person_id": None, "candidate": {
                    "author": {"id": "A7", "display_name": name,
                               "orcid": "https://orcid.org/0000-0001-0002-000X"},
                    "works": [{"openalex_work_id": "W1", "doi": "10.1234/ex",
                               "publication_year": 2026, "authorship_position": "first"}],
                    "affiliations": [{"ror_id": "00f54p054"}], "coauthors": []}}]}

    def materialize(self, result):
        return providers.materialize_person_candidates(
            result, observed_at="2026-11-11T00:00:00Z")

    def test_complete_unconfirmed_fact_without_mutating_original(self):
        import copy
        result = self.result()
        before = copy.deepcopy(result)
        facts = self.materialize(result)
        self.assertEqual(result, before)
        self.assertEqual(len(facts), 1)
        fact = facts[0]
        self.assertEqual(fact["source_url"], "https://openalex.org/A7")
        self.assertEqual(fact["source_id"], "candidate:A7")
        self.assertEqual(fact["kind"], "person_candidate")
        self.assertIsNone(fact["person_id"])
        self.assertEqual(fact["data"]["identity_status"], "unconfirmed_provider_candidate")
        self.assertTrue(fact["data"]["review_only"])
        self.assertEqual(fact["data"]["orcid_status"], "provider_asserted")
        self.assertEqual(fact["data"]["institution_ror_ids"], ["00f54p054"])
        self.assertLessEqual(len(json.dumps(fact, ensure_ascii=False,
                             separators=(",", ":"), sort_keys=True).encode()), 2048)

    def test_tracked_and_generic_claims_are_not_materialized(self):
        result = self.result()
        result["candidates"][0]["person_id"] = P
        result["candidates"].append({"person_id": None, "candidate": {
            "schema": "identity_claim.v1", "kind": "competition_result"}})
        self.assertEqual(self.materialize(result), [])

    def test_requires_lookup_and_strong_work_reference(self):
        result = self.result()
        result["candidates"][0]["candidate"]["works"] = []
        self.assertEqual(self.materialize(result), [])
        with self.assertRaises(ValueError):
            self.materialize({**result, "persistable": True})

    def test_worst_case_unicode_shrinks_deterministically_under_cap(self):
        result = self.result("界" * 160)
        candidate = result["candidates"][0]["candidate"]
        candidate["works"] = [{"openalex_work_id": f"W{number}",
                              "doi": "10.1234/" + "x" * 195,
                              "publication_year": 2026,
                              "authorship_position": "first"} for number in range(25)]
        first = self.materialize(result)
        self.assertEqual(first, self.materialize(result))
        self.assertEqual(len(first), 1)
        self.assertLessEqual(len(json.dumps(first[0], ensure_ascii=False,
                             separators=(",", ":"), sort_keys=True).encode()), 2048)
        self.assertGreaterEqual(len(first[0]["data"]["works"]), 1)

    def test_contact_raw_query_and_other_extra_fields_never_copied(self):
        result = self.result()
        candidate = result["candidates"][0]["candidate"]
        candidate.update(query="private-query", raw={"body": "raw-body"}, email="contact")
        facts = self.materialize(result)
        serialized = json.dumps(facts)
        for forbidden in ("private-query", "raw-body", "contact", "email"):
            self.assertNotIn(forbidden, serialized)
        candidate["author"]["display_name"] = "Ada <private@example.test>"
        self.assertEqual(self.materialize(result), [])


class AdapterModeTests(IsolatedRegistryTest):
    def test_sbir_hold_cannot_be_bypassed_by_missing_health_or_edited_plan(self):
        plan = providers.plan_refresh([{"id": P, "sbir_firm": "Fixture"}],
                                      ["sbir_sttr"], adapter_mode=True)
        self.assertEqual(plan["jobs"], [])
        self.assertEqual(plan["skipped"][0]["status"], "permission_hold")
        with self.assertRaises(ValueError):
            providers.plan_lookup({"source": "sbir_sttr", "identifier_kind": "firm_awards",
                                   "target": "Fixture"})
        plan["jobs"] = [{"source": "sbir_sttr", "person_id": P,
                         "identifier_kind": "firm_awards", "target": "Fixture"}]
        with self.assertRaises(ValueError):
            providers.execute_refresh(plan, allow_network=True,
                                      transport=lambda *a, **kw: self.fail("held HTTP"))

    def test_plan_refresh_opt_in_and_execute_envelope(self):
        person = {"id": P, "github_username": "fixture",
                  "openalex_author_id": "A5107863564"}
        plan = providers.plan_refresh([person], ["github", "openalex"], adapter_mode=True)
        self.assertEqual(plan["adapter_contract_version"], 3)
        self.assertEqual(plan["persistence_mode"], "lookup")
        kinds = {job["identifier_kind"] for job in plan["jobs"]}
        self.assertEqual(kinds, {"github_batch", "openalex_author"})
        # Baseline planning is untouched by the new path.
        legacy = providers.plan_refresh([person], ["github"])
        self.assertNotIn("adapter_contract_version", legacy)
        self.assertEqual(legacy["jobs"][0]["target"], "user:fixture")

    def test_execute_adapter_plan_uses_registry(self):
        person = {"id": P, "ror_id": "03vek6s52"}
        plan = providers.plan_refresh([person], ["ror"], adapter_mode=True)
        org = {"id": "https://ror.org/03vek6s52", "types": ["education"],
               "names": [{"value": "Harvard University", "types": ["ror_display"]}],
               "locations": [{"geonames_details": {"country_code": "US"}}]}
        result = providers.execute_refresh(plan, allow_network=True,
                                           transport=lambda url, **kw: org)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["observations"][0]["kind"], "institution_identity")
        self.assertFalse(result["persistable"])
        mismatched = dict(plan, adapter_contract_version=2)
        with self.assertRaises(ValueError):
            providers.execute_refresh(mismatched, allow_network=True,
                                      transport=lambda url, **kw: org)

    def test_execute_source_plan_defaults_to_lookup(self):
        from scrapers.sources import fake
        register_adapter(fake.SPEC, fake.collect, fake.plan_jobs)
        job = fake.plan_jobs({"id": None, "fixture_ids": [1]})[0]
        result = execute_source_plan({"jobs": [job]}, allow_network=True,
                                     transport=lambda url, **kw: {"id": 1, "title": "t"})
        self.assertEqual(result["persistence_mode"], "lookup")
        self.assertFalse(result["persistable"])


class MaintenanceAdapterTests(IsolatedRegistryTest):
    def context(self):
        return {"people": [{"id": P, "github_username": "fixture",
                            "openalex_author_id": "A5107863564", "source_urls": [],
                            "dois": [], "papers": [], "projects": []}],
                "lists": [], "maps": [], "sources": ["github", "openalex"],
                "scheduler": {"version": 0, "cursor": {}},
                "source_states": {}, "coverage": {}, "server_selected_due": True}

    def test_adapter_plan_keeps_baseline_shape(self):
        plan = maintenance.plan_maintenance(self.context(), adapter_mode=True)
        provider = plan["provider_plan"]
        self.assertEqual(provider["adapter_contract_version"], 3)
        self.assertEqual(provider["persistence_mode"], "automatic")
        self.assertEqual(plan["persistence_status"], "requires_v2_bridge")
        self.assertEqual(plan["selected_person_ids"], [P])
        kinds = {job["identifier_kind"] for job in provider["jobs"]}
        self.assertEqual(kinds, {"github_batch", "openalex_author"})
        # Baseline default path unchanged.
        legacy = maintenance.plan_maintenance(self.context())
        self.assertNotIn("adapter_contract_version", legacy["provider_plan"])

    def test_execute_rejects_search_jobs_and_unselected_people(self):
        plan = maintenance.plan_maintenance(self.context(), adapter_mode=True)
        search = {"source": "openalex", "person_id": P,
                  "identifier_kind": "people_search", "target": {"query": "robotics"}}
        tampered = {**plan, "provider_plan": {**plan["provider_plan"],
                                              "jobs": plan["provider_plan"]["jobs"] + [search]}}
        with self.assertRaises(ValueError):
            maintenance.execute_maintenance(tampered, allow_network=True,
                                            runner=lambda *a, **kw: {})
        stranger = {"source": "openalex", "person_id": "22222222-2222-4222-8222-222222222222",
                    "identifier_kind": "openalex_author", "target": "A1"}
        tampered = {**plan, "provider_plan": {**plan["provider_plan"],
                                              "jobs": [stranger]}}
        with self.assertRaises(ValueError):
            maintenance.execute_maintenance(tampered, allow_network=True,
                                            runner=lambda *a, **kw: {})

    def test_execute_tracks_attempted_batch_people(self):
        plan = maintenance.plan_maintenance(self.context(), adapter_mode=True)

        def runner(provider_plan, **options):
            self.assertTrue(options["allow_network"])
            runs = []
            for job in provider_plan["jobs"]:
                run = {"source": job["source"], "status": "observed",
                       "records_found": 0, "complete": True}
                if job["identifier_kind"] == "github_batch":
                    run["person_ids"] = [entry["person_id"] for entry in job["target"]]
                runs.append(run)
            return {"status": "observed", "observations": [], "requests_used": 2,
                    "items_used": 0, "cursor": {"next_job": 2}, "errors": [],
                    "source_runs": runs}

        result = maintenance.execute_maintenance(plan, allow_network=True, runner=runner)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["visited_person_ids"], [P])
        self.assertEqual(result["provider_requests"], 2)

    def test_stored_identifiers_reach_actual_adapter_planners(self):
        context = self.context()
        context["sources"] = ["nih_reporter", "nsf_awards", "ioi_stats", "imo_official"]
        context["people"][0].update(nih_profile_ids=[123], nih_project_nums=["R01EX123456"],
                                    nsf_award_ids=["1234567"], ioi_person_id=681,
                                    imo_contestant_id=35092, imo_years=[2026])
        plan = maintenance.plan_maintenance(context, adapter_mode=True)
        jobs = plan["provider_plan"]["jobs"]
        self.assertEqual({job["identifier_kind"] for job in jobs},
                         {"nih_profile_id", "project_num", "nsf_award_id",
                          "ioi_person_id", "imo_year"})
        self.assertTrue(all(job["person_id"] == P for job in jobs))


if __name__ == "__main__":
    unittest.main()

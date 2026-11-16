"""Offline tests for on-demand official page routes. No network, no database.

Run: python3 -m unittest tests.test_source_research_pages -v
"""
import copy
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

from scrapers import research
from scrapers import research_freshness as freshness
from scrapers import scouting_discovery_targets as discovery
from scrapers.scouting_service import ServiceError, clean_output
from scrapers.sources import research_pages as pages
from scrapers.sources.registry import SourceError

TODAY = date(2026, 11, 12)
CHECKED = "2026-11-12T12:00:00+00:00"
DOCUMENT = discovery.load_registry()
TARGETS = {row["id"]: row for row in DOCUMENT["targets"]}
HELD = sorted(key for key, row in TARGETS.items() if row["permission_status"] == "held")
ROBOTS_OK = {"status": 200, "text": "User-agent: *\nDisallow: /private/\n", "checked_at": CHECKED}
ROSTER_URL = "https://lab.example.edu/people"
ROSTER = """
[Home](https://lab.example.edu/)

# People

### Current Students [Right-click here](https://lab.example.edu/people\\#current "Copy link")

The lab's students work on field robotics.

![Photo of Ada Quill](https://lab.example.edu/img/ada.jpg)

[Ada Quill](https://lab.example.edu/people/ada-quill)

PhD Student, Robotics

[Bo Tran-Ng](https://lab.example.edu/people/bo-tran-ng)

Graduate Student, write to bo@lab.example.edu

### Alumni

[Cy Okoro](https://lab.example.edu/people/cy-okoro)

PhD '24 - Engineer, Acme Robotics

### Staff

[Dee Marsh](https://lab.example.edu/people/dee-marsh)

Former Lab Manager

[Eli Stone](https://lab.example.edu/people/eli-stone)

Research Engineer
"""
FORMATION_URL = "https://acme-robotics.example.com/blog/seed-round"
FORMATION = """
# Acme Robotics raises a seed round

November 3, 2026

Acme Robotics was founded in 2025 by Ada Quill and Cy Okoro after their doctoral work.
Today we are announcing a $4 million seed round to bring our inspection robots to market.
Acme Robotics took part in the Summer Launchpad program in 2025.
Press: press@acme-robotics.example.com
"""


def decide(kind, target=None, **extra):
    extra.setdefault("today", TODAY)
    return pages.route(kind, target, **extra)


def code(test, callable_, *args, **kwargs):
    with test.assertRaises(SourceError) as caught:
        callable_(*args, **kwargs)
    return caught.exception.code


def overlay_file(mutate):
    document = yaml.safe_load(pages.OVERLAY_PATH.read_text(encoding="utf-8"))
    mutate(document)
    handle = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8")
    yaml.safe_dump(document, handle)
    handle.close()
    return Path(handle.name)


class PermissionTests(unittest.TestCase):
    def test_every_held_target_stays_held_for_every_route_kind(self):
        self.assertEqual(len(HELD), 19)
        self.assertIn("tto:stanford", HELD)
        for target in HELD:
            for kind in pages.ROUTE_KINDS:
                result = decide(kind, target)
                self.assertEqual(result["decision"], "held", target)
                self.assertEqual(result["steps"], [])
                self.assertNotIn("permission_basis", result)

    def test_other_url_on_a_held_host_is_held_with_or_without_fresh_robots(self):
        url = "https://" + TARGETS["tto:stanford"]["host"] + "/some/other/page"
        self.assertEqual(decide("company_formation_page", url=url)["decision"], "held")
        self.assertEqual(decide("company_formation_page", url=url, robots=ROBOTS_OK)["decision"], "held")

    def test_overlay_cannot_confirm_a_held_or_allowed_target(self):
        for target in ("tto:stanford", "program:cdl"):
            path = overlay_file(lambda doc: doc["reviews"].append({
                "target": target, "url": TARGETS[target]["url"], "reviewed_on": "2026-11-12",
                "decision": "native_read_ok"}))
            self.assertEqual(code(self, pages.load_overlay, path),
                             "overlay_cannot_change_registry_permission")

    def test_malformed_overlay_fails_closed(self):
        for mutate in (lambda doc: doc.pop("blocked_hosts"),
                       lambda doc: doc.update(max_reads_per_host=50),
                       lambda doc: doc["reviews"][0].update(decision="allow_everything"),
                       lambda doc: doc["reviews"][0].update(target="lab:does_not_exist")):
            self.assertEqual(code(self, pages.load_overlay, overlay_file(mutate)), "overlay_invalid")

    def test_standing_hold_hosts_are_blocked_even_with_permissive_robots(self):
        for url in ("https://www.linkedin.com/in/someone", "https://devpost.com/software/x",
                    "https://www.producthunt.com/posts/x", "https://orcid.org/0000-0000-0000-0000",
                    "https://www.sbir.gov/awards/1", "https://www.crunchbase.com/organization/x"):
            result = decide("company_formation_page", url=url, robots=ROBOTS_OK)
            self.assertEqual(result["decision"], "blocked_host", url)
            self.assertEqual(result["steps"], [])

    def test_tech_transfer_pair_needs_the_dated_exact_url_review(self):
        for target in ("tto:mit", "tto:columbia"):
            ok = decide("program_directory_page", target)
            self.assertEqual(ok["decision"], "native_read_ok")
            self.assertTrue(ok["permission_basis"].startswith("reviewed_2026-11-12_"))
            self.assertEqual(ok["steps"], [{"tool": "FetchUrl", "url": TARGETS[target]["url"],
                                            "purpose": "directory_source"}])
            expired = decide("program_directory_page", target, today=date(2026, 12, 20))
            self.assertEqual(expired["decision"], "needs_review")
            other = decide("program_directory_page", target,
                           url="https://" + TARGETS[target]["host"] + "/another/listing")
            self.assertEqual(other["decision"], "needs_review")
            empty = pages.load_overlay(overlay_file(lambda doc: doc.update(reviews=[])))
            self.assertEqual(decide("program_directory_page", target, overlay=empty)["decision"],
                             "needs_review")

    def test_manual_target_without_published_grant_is_labelled_not_granted(self):
        result = decide("lab_roster_page", "lab:grasp")
        self.assertEqual(result["decision"], "native_read_ok")
        self.assertEqual(result["permission_basis"], "no_published_terms_found_not_a_grant")
        self.assertEqual(result["robots"]["proof"], "saved_registry_directives")
        self.assertIn("not disclosed", result["robots"]["user_agent_note"])
        self.assertFalse(result["gateway_fetch"])
        self.assertFalse(result["persistable"])
        self.assertEqual(decide("lab_roster_page", "lab:resnick")["min_interval_seconds"], 10.0)

    def test_technical_or_unreachable_terms_need_review(self):
        for target, reason in (("lab:birck", "terms_unreachable"),
                               ("lab:princeton_quantum", "technical_connect_timeout"),
                               ("fellowship:cyclotron_road", "terms_unreachable")):
            result = decide("lab_roster_page", target)
            self.assertEqual(result["decision"], "needs_review", target)
            self.assertIn(reason, result["reasons"])
        scripted = decide("program_directory_page", "fellowship:neo_scholars")
        self.assertEqual(scripted["reasons"], ["technical_javascript_only"])

    def test_saved_robots_proof_expires(self):
        result = decide("lab_roster_page", "lab:grasp", today=date(2026, 11, 25))
        self.assertEqual(result["decision"], "robots_first")
        self.assertEqual(result["steps"][0]["url"], "https://www.grasp.upenn.edu/robots.txt")

    def test_review_robots_proof_expires_before_the_terms_review(self):
        for target, kind in (("tto:mit", "program_directory_page"),
                             ("tto:columbia", "program_directory_page"),
                             ("lab:bair", "lab_roster_page")):
            week = decide(kind, target, today=date(2026, 11, 19))
            self.assertEqual((week["decision"], week["robots"]["proof"]),
                             ("native_read_ok", "review_overlay"), target)
            later = decide(kind, target, today=date(2026, 11, 20))
            self.assertEqual(later["decision"], "robots_first", target)
            self.assertEqual(later["steps"], [{
                "tool": "FetchUrl", "url": "https://" + TARGETS[target]["host"] + "/robots.txt",
                "purpose": "robots.txt for this host, then call route() again with the result"}])
            fresh = decide(kind, target, today=date(2026, 11, 20), robots={
                **ROBOTS_OK, "checked_at": "2026-11-20T09:00:00+00:00"})
            self.assertEqual((fresh["decision"], fresh["robots"]["proof"]),
                             ("native_read_ok", "native_robots_read"), target)

    def test_ai_agent_block_in_saved_robots_refuses_the_native_read(self):
        result = decide("lab_roster_page", "lab:csail")
        self.assertEqual(result["decision"], "robots_disallowed")
        self.assertEqual(result["reasons"], ["ai_agent_disallowed"])
        note = result["robots"]["user_agent_note"]
        self.assertIn("not a wildcard ban", note)
        self.assertIn("says nothing about other readers", note)
        self.assertNotEqual(result["robots"]["agent_group"], "*")

    def test_ai_agents_sharing_the_wildcard_group_follow_its_rules(self):
        result = decide("program_directory_page", "program:mit_sandbox")
        self.assertEqual((result["decision"], result["robots"]["basis"]),
                         ("native_read_ok", "robots_wildcard_group"))

    def test_allowed_feed_target_points_to_the_gateway_adapter(self):
        result = decide("program_directory_page", "program:cdl")
        self.assertEqual(result["decision"], "gateway_feed")
        self.assertEqual(result["gateway"], {"source": "program_cohorts",
                                             "identifier_kind": "official_page",
                                             "target": "program:cdl"})

    def test_unregistered_host_needs_current_robots_first(self):
        first = decide("company_formation_page", url=FORMATION_URL)
        self.assertEqual(first["decision"], "robots_first")
        self.assertEqual(first["steps"][0]["url"], "https://acme-robotics.example.com/robots.txt")
        ready = decide("company_formation_page", url=FORMATION_URL, robots=ROBOTS_OK)
        self.assertEqual(ready["decision"], "native_read_ok")
        self.assertEqual(ready["permission_basis"], "unregistered_host_site_terms_not_reviewed")
        denied = decide("company_formation_page", url=FORMATION_URL, robots={
            **ROBOTS_OK, "text": "User-agent: *\nDisallow: /blog/\n"})
        self.assertEqual(denied["decision"], "robots_disallowed")
        missing = decide("company_formation_page", url=FORMATION_URL,
                         robots={**ROBOTS_OK, "status": 403, "text": ""})
        self.assertEqual(missing["decision"], "robots_disallowed")
        stale = {**ROBOTS_OK, "checked_at": "2026-10-01T12:00:00+00:00"}
        self.assertEqual(code(self, decide, "company_formation_page", url=FORMATION_URL,
                              robots=stale), "invalid_robots_proof")

    def test_route_kind_and_url_guards(self):
        self.assertEqual(decide("lab_roster_page", "program:mit_delta_v")["decision"], "needs_review")
        news = decide("lab_roster_page", url="https://lab.example.edu/news/new-students",
                      robots=ROBOTS_OK)
        self.assertEqual(news["reasons"], ["news_page_is_not_a_roster"])
        self.assertEqual(code(self, decide, "lab_roster_page", "lab:nope"), "unknown_target")
        self.assertEqual(code(self, decide, "lab_roster_page", "lab:grasp",
                              url="https://example.org/people"), "url_host_mismatch")
        self.assertEqual(code(self, decide, "roster"), "unsupported_route_kind")
        for url in ("http://lab.example.edu/people", "https://user:pw@lab.example.edu/people",
                    "https://lab.example.edu/people?token=abc", "ftp://lab.example.edu/x", None):
            self.assertEqual(code(self, decide, "lab_roster_page", url=url), "unapproved_url")


class RobotsTests(unittest.TestCase):
    def verdict(self, text, path="/people/", status=200):
        return pages.robots_decision(text, "https://lab.example.edu" + path, status=status)

    def test_longest_match_and_allow_tie(self):
        text = "User-agent: *\nDisallow: /people\nAllow: /people/\nDisallow: /people/private\n"
        self.assertTrue(self.verdict(text)["allowed"])
        self.assertFalse(self.verdict(text, "/people/private/x")["allowed"])
        self.assertFalse(self.verdict(text, "/people")["allowed"])
        self.assertTrue(self.verdict("User-agent: *\nDisallow: /x\nAllow: /x\n", "/x")["allowed"])

    def test_wildcards_end_anchor_query_and_crawl_delay(self):
        text = "User-agent: *\nCrawl-delay: 10\nDisallow: /*paged=\nDisallow: /*.pdf$\n"
        self.assertFalse(self.verdict(text, "/people/?paged=2")["allowed"])
        self.assertFalse(self.verdict(text, "/files/a.pdf")["allowed"])
        self.assertTrue(self.verdict(text, "/files/a.pdf.html")["allowed"])
        self.assertEqual(self.verdict(text)["crawl_delay_seconds"], 10.0)

    def test_missing_file_allows_and_denied_file_blocks(self):
        self.assertEqual(self.verdict(None, status=404)["basis"], "no_robots_file")
        self.assertTrue(self.verdict(None, status=404)["allowed"])
        for status in (401, 403, 429, 500, 503):
            self.assertFalse(self.verdict("", status=status)["allowed"])

    def test_other_agents_do_not_apply_but_ai_agent_blocks_do(self):
        self.assertTrue(self.verdict("User-agent: SemrushBot\nDisallow: /\n\nUser-agent: *\nDisallow:\n")["allowed"])
        blocked = self.verdict("User-agent: *\nAllow: /\n\nUser-agent: GPTBot\nUser-agent: ClaudeBot\nDisallow: /\n")
        self.assertFalse(blocked["allowed"])
        self.assertEqual(blocked["basis"], "ai_agent_disallowed")
        shared = self.verdict("User-agent: GPTBot\nUser-agent: *\nDisallow: /wp-admin/\n")
        self.assertTrue(shared["allowed"])

    def test_every_verdict_states_the_user_agent_limit(self):
        self.assertIn("wildcard group only", self.verdict("User-agent: *\n")["user_agent_note"])


class PlanTests(unittest.TestCase):
    def test_gateway_plan_statuses_never_claim_a_local_fetch(self):
        ready = pages.research_plan("lab_roster_page", {"identifier_kind": "discovery_target",
                                                        "target": "lab:grasp"}, today=TODAY)
        self.assertEqual((ready["status"], ready["execution"], ready["gateway_fetch"]),
                         ("requires_native_tools", "native", False))
        typed = pages.research_plan("lab_roster_page", {
            "identifier_kind": "discovery_target",
            "target": {"target_id": "lab:resnick",
                       "url": "https://resnick.caltech.edu/people/alumni"}}, today=TODAY)
        self.assertEqual(typed["steps"][0]["url"], "https://resnick.caltech.edu/people/alumni")
        held = pages.research_plan("program_directory_page", {
            "identifier_kind": "discovery_target", "target": "tto:stanford"}, today=TODAY)
        self.assertEqual((held["status"], held["decision"]), ("not_permitted", "held"))
        first = pages.research_plan("company_formation_page", {
            "identifier_kind": "public_url", "target": FORMATION_URL}, today=TODAY)
        self.assertEqual((first["status"], first["decision"]), ("requires_native_tools", "robots_first"))

    def test_gateway_plan_rejects_private_or_extra_fields(self):
        for query in ({"identifier_kind": "discovery_target", "target": "lab:grasp", "person_id": "x"},
                      {"identifier_kind": "discovery_target", "target": {"target_id": "lab:grasp",
                                                                         "tracked_entity": {}}},
                      {"identifier_kind": "person_name", "target": "Ada Quill"},
                      {"identifier_kind": "public_url", "target": {"url": FORMATION_URL}},
                      {"target": "lab:grasp"}, "lab:grasp"):
            self.assertEqual(code(self, pages.research_plan, "lab_roster_page", query, today=TODAY),
                             "unsupported_research_query")

    def test_gateway_returns_the_plan_without_any_request(self):
        from scrapers import research_sources as gateway

        budget = {"max_requests": 1, "max_items": 1, "max_bytes_per_run": 1024, "max_seconds": 5}
        expected = (("lab_roster_page", {"identifier_kind": "discovery_target", "target": "lab:grasp"},
                     "requires_native_tools"),
                    ("lab_roster_page", {"identifier_kind": "discovery_target", "target": "lab:sail"},
                     "not_permitted"),
                    ("program_directory_page", {"identifier_kind": "discovery_target",
                                                "target": "tto:stanford"}, "not_permitted"),
                    ("company_formation_page", {"identifier_kind": "public_url",
                                                "target": FORMATION_URL}, "requires_native_tools"),
                    ("company_formation_page", {"identifier_kind": "public_url",
                                                "target": "https://www.linkedin.com/company/x"},
                     "not_permitted"))
        for source, query, status in expected:
            result = gateway.fetch(source, query, budget=budget, allow_network=True)
            self.assertEqual(result["status"], status, query)
            self.assertEqual((result["executed"], result["verification_kind"],
                              result["metrics"]["requests_used"], result["evidence"]),
                             (False, "plan", 0, []))
            self.assertEqual(result["native_plan"]["gateway_fetch"], False)
            self.assertEqual(gateway.as_export_sources(result), [])
        listed = {row["source"]: row for row in gateway.list_routes()}
        for source in pages.ROUTE_KINDS:
            self.assertEqual((listed[source]["execution"], listed[source]["gateway_fetch"]),
                             ("native", False))

    def test_inventory_rows_are_native_only(self):
        rows = pages.native_routes()
        self.assertEqual([row["source"] for row in rows], list(pages.ROUTE_KINDS))
        for row in rows:
            self.assertEqual((row["execution"], row["gateway_fetch"], row["tools"]),
                             ("native", False, ["FetchUrl"]))
            self.assertEqual(row["readiness"], "unverified")

    def test_module_has_no_network_or_file_write_path(self):
        source = Path(pages.__file__).read_text(encoding="utf-8")
        for needle in ("urllib.request", "urlopen", "import requests", "socket", "subprocess",
                       "os.open", ".write(", "write_text"):
            self.assertNotIn(needle, source)


class RosterTests(unittest.TestCase):
    def setUp(self):
        self.decision = decide("lab_roster_page", url=ROSTER_URL, robots=ROBOTS_OK)
        self.rows = pages.listing_rows(ROSTER)

    def build(self, rows=None, page=ROSTER, **extra):
        values = {"decision": self.decision, "checked_at": CHECKED, "source_id": "S1",
                  "lab_name": "Example Field Robotics Lab", "page_title": "People"}
        values.update(extra)
        return pages.roster_source(page, self.rows if rows is None else rows, **values)

    def test_parser_reads_sections_names_and_role_lines(self):
        by_label = {row["label"]: row for row in self.rows}
        self.assertEqual(by_label["Ada Quill"]["section_as_stated"], "Current Students")
        self.assertEqual(by_label["Ada Quill"]["detail_as_stated"], "PhD Student, Robotics")
        self.assertEqual(by_label["Cy Okoro"]["section_as_stated"], "Alumni")
        self.assertIsNone(by_label["Home"]["detail_as_stated"])

    def test_parser_handles_list_items_wrapped_links_and_linked_headings(self):
        page = (
            "[Skip to main content](https://x.example.edu/people#main)\n\n# Faculty\n\n"
            "- [**Alex Dimakis**\\\\\n\\\\\nSteering Committee](https://people.example.edu/~alex/)\n"
            "- [**Jen Listgarten**\\\\\n\\\\\nSteering Committee Chair](http://www.example.com/)\n\n"
            "## Startups\n\n"
            "[![Logo of Aclaris](https://x.example.edu/a.png)\\\\\n\\\\\nAclaris Therapeutics](https://www.aclaristx.example/)\n\n"
            "- ### [Cambridge\\ \\  Terahertz](https://www.thzcorp.example/)\n\n2026\n\n"
            "**Technology Areas:**\nElectronics\n\n"
            "  - [Connected World](https://x.example.edu/impact/connected-world \"Connected World\")\n\n"
            "- [AutoAce](https://www.autoace.example/)\n")
        rows = {row["label"]: row for row in pages.listing_rows(page)}
        self.assertEqual(rows["Alex Dimakis"]["detail_as_stated"], "Steering Committee")
        self.assertEqual(rows["Alex Dimakis"]["section_as_stated"], "Faculty")
        self.assertIsNone(rows["Aclaris Therapeutics"]["detail_as_stated"])
        self.assertEqual(rows["Cambridge Terahertz"]["detail_as_stated"], "2026")
        self.assertEqual(rows["AutoAce"]["section_as_stated"], "Startups")
        siblings = pages.listing_rows("## 2024\n\n- [Otomo](https://otomo.example/)\n- Pixca\n")
        self.assertIsNone(siblings[0]["detail_as_stated"])
        self.assertNotIn("Logo of Aclaris", json.dumps(list(rows.values())))
        decision = decide("lab_roster_page", url="https://x.example.edu/people", robots=ROBOTS_OK)
        result = pages.roster_source(
            page, [rows["Skip to main content"], rows["Alex Dimakis"], rows["Jen Listgarten"]],
            decision=decision, checked_at=CHECKED, source_id="S1", lab_name="Example Lab",
            page_title="Faculty")
        self.assertEqual([row["name"] for row in result["rows"]], ["Alex Dimakis", "Jen Listgarten"])
        self.assertEqual(result["dropped"]["not_a_person_name"], 1)
        self.assertTrue(all("profile_url" not in row for row in result["rows"]))

    def test_quotes_match_the_visible_text_across_inline_links(self):
        page = ("Its co-founder, [**Ada Quill**](https://www.linkedin.com/in/ada/) (Class of 2023), "
                "leads the lab's spinout.\n\n[Ada Quill](https://lab.example.edu/people/ada-quill)\n\nFounder\n")
        result = self.build([{"name": "Ada Quill", "role_as_stated": "Founder"}], page=page,
                            scope_quote="Its co-founder, Ada Quill (Class of 2023), leads the lab's spinout.")
        self.assertNotIn("linkedin", json.dumps(result))

    def test_status_comes_only_from_the_pages_own_wording(self):
        result = self.build(scope_quote="The lab's students work on field robotics.")
        status = {row["name"]: (row["listing_status"], row["status_basis"]) for row in result["rows"]}
        self.assertEqual(status["Ada Quill"], ("current_as_stated", "section_wording"))
        self.assertEqual(status["Cy Okoro"], ("alumni_or_former_as_stated", "section_wording"))
        self.assertEqual(status["Dee Marsh"], ("alumni_or_former_as_stated", "role_wording"))
        self.assertEqual(status["Eli Stone"], ("not_stated", "page_does_not_say_current_or_former"))
        self.assertEqual(result["dropped"]["not_a_person_name"], 1)
        self.assertEqual(result["identity_status"], "page_statement_not_person_identity")
        self.assertFalse(result["persistable"])

    def test_contacts_and_photos_never_reach_evidence(self):
        result = self.build()
        bo = next(row for row in result["rows"] if row["name"] == "Bo Tran-Ng")
        self.assertIsNone(bo["role_as_stated"])
        self.assertEqual(result["dropped"]["contact_in_role"], 1)
        text = json.dumps(result)
        for needle in ("@", "mailto", "img/ada.jpg", "Photo of"):
            self.assertNotIn(needle, text)
        self.assertEqual(clean_output(result), result)
        for key in ("email", "photo_url", "phone", "bio"):
            self.assertEqual(code(self, self.build, [{"name": "Ada Quill", key: "x"}]),
                             "contact_or_photo_field_rejected")

    def test_values_not_on_the_page_are_refused(self):
        self.assertEqual(code(self, self.build, [{"name": "Zed Nobody"}]), "name_not_on_page")
        self.assertEqual(code(self, self.build, [{"name": "Ada Quill", "role_as_stated": "Founder"}]),
                         "role_not_on_page")
        self.assertEqual(code(self, self.build, [{"name": "Ada Quill", "section_as_stated": "Postdocs"}]),
                         "section_not_on_page")
        self.assertEqual(code(self, self.build, scope_quote="All members are current."),
                         "quote_not_on_page")
        self.assertEqual(code(self, self.build, [{"name": "Home"}]), "no_rows_selected")
        self.assertEqual(code(self, self.build, [{"name": "Ada Quill", "score": 1}]),
                         "unsupported_row_field")

    def test_evidence_requires_a_permitted_decision_of_the_same_kind(self):
        held = decide("lab_roster_page", "lab:wyss")
        other = decide("company_formation_page", url=ROSTER_URL, robots=ROBOTS_OK)
        first = decide("lab_roster_page", url=ROSTER_URL)
        for decision in (held, other, first, None, {}):
            self.assertEqual(code(self, self.build, decision=decision), "read_not_permitted")
        self.assertEqual(code(self, self.build, checked_at="2026-11-12T12:00:00"), "invalid_checked_at")
        self.assertEqual(code(self, self.build, checked_at="2026-11-01T12:00:00+00:00"),
                         "invalid_checked_at")

    def test_page_text_is_not_returned_and_row_cap_marks_partial(self):
        result = self.build()
        self.assertNotIn("page_text", result)
        self.assertEqual(len(result["page_sha256"]), 64)
        self.assertNotIn("Right-click", json.dumps(result))
        names = [f"Person Number{chr(65 + i // 26)}{chr(97 + i % 26)}" for i in range(70)]
        page = "# People\n\n" + "\n\n".join(names)
        big = self.build([{"name": name} for name in names], page=page)
        self.assertEqual(len(big["rows"]), pages.MAX_ROWS)
        self.assertEqual(big["dropped"]["over_row_cap"], 10)
        self.assertEqual(big["export_source"]["status"], "partial")

    def test_export_source_passes_the_research_bundle_contract(self):
        result = self.build(partial_reason="first page of a longer list")
        source = result["export_source"]
        self.assertEqual((source["content_kind"], source["status"], source["tool"]["name"]),
                         ("web_page", "partial", "FetchUrl"))
        self.assertIn("not a reuse grant", source["provenance"])
        bundle = {
            "schema_version": research.SCHEMA, "question": "Who does the example lab list?",
            "title": "Example roster", "sources": [source],
            "sections": [{"heading": "Roster", "paragraphs": [{
                "text": "The page lists Ada Quill as a PhD student.", "citations": ["S1"],
                "basis": "web_page"}]}],
            "limitations": list(result["limitations"]), "usage": {"native_actions": 2},
            "selected_names": [{"name": "Ada Quill", "affiliation": "Example Field Robotics Lab",
                                "citations": ["S1"], "public_professional": True}],
        }
        research.validate_bundle(copy.deepcopy(bundle))
        self.assertIn("Ada Quill", research.render_markdown(bundle))


class DirectoryAndFormationTests(unittest.TestCase):
    def test_program_listing_is_context_not_formation(self):
        decision = decide("program_directory_page", "program:mit_delta_v")
        page = "# Past Teams\n\n## 2025\n\n[Acme Robotics](https://acme-robotics.example.com/)\n\n[Tidal Labs](https://tidal.example.com/)\n"
        result = pages.directory_source(page, pages.listing_rows(page), decision=decision,
                                        checked_at=CHECKED, source_id="S2",
                                        program_name="MIT delta v", page_title="Past Teams")
        self.assertEqual([row["name"] for row in result["rows"]], ["Acme Robotics", "Tidal Labs"])
        self.assertEqual({row["section_as_stated"] for row in result["rows"]}, {"2025"})
        self.assertEqual({row["basis"] for row in result["rows"]},
                         {"program_listing_not_formation_or_membership"})
        self.assertIn("not company formation", result["export_source"]["evidence"])
        self.assertEqual(code(self, pages.directory_source, page, [{"name": "Ghost Co"}],
                              decision=decision, checked_at=CHECKED, source_id="S2",
                              program_name="MIT delta v", page_title="Past Teams"),
                         "name_not_on_page")

    def build(self, claims, **extra):
        values = {"decision": decide("company_formation_page", url=FORMATION_URL, robots=ROBOTS_OK),
                  "checked_at": CHECKED, "source_id": "S3", "page_title": "Acme Robotics raises a seed round",
                  "publisher": "company", "publisher_name": "Acme Robotics",
                  "published_at": "2026-11-03"}
        values.update(extra)
        return pages.formation_source(FORMATION, claims, **values)

    def test_quoted_claims_keep_separate_confidence(self):
        founder = {"company": "Acme Robotics", "claim_type": "founder_statement",
                   "quote": "Acme Robotics was founded in 2025 by Ada Quill and Cy Okoro",
                   "people_as_stated": ["Ada Quill", "Cy Okoro"], "claim_date": "2026-11-03"}
        funding = {"company": "Acme Robotics", "claim_type": "funding_announcement",
                   "quote": "Today we are announcing a $4 million seed round"}
        program = {"company": "Acme Robotics", "claim_type": "program_participation",
                   "quote": "Acme Robotics took part in the Summer Launchpad program in 2025."}
        result = self.build([founder, funding, program])
        confidence = [(row["claim_type"], row["formation_signal"], row["formation_confidence"])
                      for row in result["rows"]]
        self.assertEqual(confidence, [
            ("founder_statement", True, "first_party_company_statement"),
            ("funding_announcement", True, "first_party_company_statement"),
            ("program_participation", False, "context_only_not_formation")])
        self.assertTrue(all(row["legal_entity_verified"] is False for row in result["rows"]))
        self.assertEqual(result["export_source"]["published_at"], "2026-11-03")
        self.assertEqual(clean_output(result), result)
        university = self.build([founder], publisher="university", publisher_name="Example University")
        self.assertEqual(university["rows"][0]["formation_confidence"], "official_university_statement")

    def test_unsupported_or_unquoted_claims_are_refused(self):
        base = {"company": "Acme Robotics", "claim_type": "launch",
                "quote": "Today we are announcing a $4 million seed round"}
        cases = [({**base, "quote": "Acme Robotics is now a unicorn company."}, "quote_not_on_page"),
                 ({**base, "company": "Other Co"}, "company_not_on_page"),
                 ({**base, "claim_type": "github_stars"}, "unsupported_row_field"),
                 ({**base, "claim_type": "grant_award"}, "unsupported_row_field"),
                 ({**base, "people_as_stated": ["Ada Quill"]}, "person_not_in_quote"),
                 ({**base, "quote": "Press: press@acme-robotics.example.com"}, "contact_in_quote"),
                 ({**base, "claim_date": "2027-01-01"}, "invalid_claim_date"),
                 ({**base, "email": "x"}, "contact_or_photo_field_rejected"),
                 ({**base, "quote": "seed round"}, "contact_in_quote")]
        for claim, expected in cases:
            self.assertEqual(code(self, self.build, [claim]), expected, claim)
        self.assertEqual(code(self, self.build, [base], publisher="news"), "unsupported_publisher")
        self.assertEqual(code(self, self.build, []), "no_rows_selected")


RUN = "2026-11-12T11:58:00Z"
STARTED = "2026-11-12T12:00:01.250Z"
DONE = "2026-11-12T12:00:03.500Z"
NOW = datetime(2026, 11, 12, 12, 5, tzinfo=timezone.utc)
# The result shape the native FetchUrl tool returns; it carries no fetch time.
FETCH = {"markdown": ROSTER, "title": "People", "effectiveUrl": ROSTER_URL,
         "metadata": {"url": ROSTER_URL, "statusCode": 200, "error": None, "title": "People"},
         "linkedUrls": ["https://lab.example.edu/people/ada-quill"]}
DATED_PAGE = """
# Acme Robotics raises a seed round

Published November 3, 2026. Last updated: November 5, 2026.

Acme Robotics was founded in 2025 by Ada Quill and Cy Okoro after their doctoral work.
Acme Robotics was incorporated in March 2025 as a Delaware company.
In November 2026 Acme Robotics closed a $4 million seed round.
Acme Robotics took part in the Summer Launchpad program in 2025.
Press: press@acme-robotics.example.com, updated 2026
"""
FOUNDED = {"company": "Acme Robotics", "claim_type": "founder_statement",
           "quote": "Acme Robotics was founded in 2025 by Ada Quill and Cy Okoro",
           "claim_date": "2026-11-03", "event_date": 2025}
INCORPORATED = {"company": "Acme Robotics", "claim_type": "incorporation",
                "quote": "Acme Robotics was incorporated in March 2025 as a Delaware company.",
                "event_date": "2025-03"}
ROUND = {"company": "Acme Robotics", "claim_type": "funding_announcement",
         "quote": "In November 2026 Acme Robotics closed a $4 million seed round.",
         "event_date": "2026-11"}
COHORT = {"company": "Acme Robotics", "claim_type": "program_participation",
          "quote": "Acme Robotics took part in the Summer Launchpad program in 2025.",
          "claim_date": "2025"}


def receipt(result=FETCH, **times):
    values = {"started_at": STARTED, "completed_at": DONE, "research_started_at": RUN}
    values.update(times)
    return pages.fetch_receipt(result, **values)


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        self.decision = decide("lab_roster_page", url=ROSTER_URL, robots=ROBOTS_OK)
        self.rows = pages.listing_rows(ROSTER)

    def roster(self, rows=None, **extra):
        values = {"decision": self.decision, "source_id": "S1", "now": NOW,
                  "lab_name": "Example Field Robotics Lab", "page_title": "People",
                  "read_receipt": receipt()}
        values.update(extra)
        return pages.roster_source(ROSTER, self.rows if rows is None else rows, **values)

    def formation(self, claims, **extra):
        values = {"decision": decide("company_formation_page", url=FORMATION_URL, robots=ROBOTS_OK),
                  "source_id": "S3", "page_title": "Acme Robotics raises a seed round",
                  "publisher": "company", "publisher_name": "Acme Robotics", "now": NOW,
                  "read_receipt": receipt({"effectiveUrl": FORMATION_URL,
                                           "metadata": {"statusCode": 200}}),
                  "published_at": "2026-11-03"}
        values.update(extra)
        return pages.formation_source(DATED_PAGE, claims, **values)

    def bundle(self, source, **extra):
        return {"schema_version": research.SCHEMA, "question": "Who does the example lab list?",
                "title": "Example roster", "sources": [source],
                "sections": [{"heading": "Roster", "paragraphs": [{
                    "text": "The page lists a PhD student.", "citations": [source["id"]],
                    "basis": "web_page"}]}],
                "limitations": [], "usage": {"native_actions": 2}, **extra}

    def current(self, source):
        return self.bundle(source, freshness_context={
            "mode": "current", "research_started_at": RUN,
            "scope": "Who does the example lab list?", "selected_sources": ["lab_roster_page"],
            "source_outcomes": [{"source": "lab_roster_page", "status": "checked_this_run",
                                 "source_ids": [source["id"]]}]})

    def test_real_tool_result_shape_gives_a_caller_reported_read(self):
        made = receipt()
        self.assertEqual(made, {"tool": "FetchUrl", "effective_url": ROSTER_URL, "status_code": 200,
                                "started_at": STARTED, "completed_at": DONE,
                                "research_started_at": RUN})
        result = self.roster()
        fresh = result["export_source"]["freshness"]
        self.assertEqual(result["checked_at"], DONE)
        self.assertEqual(result["read"], {
            "basis": "caller_reported_native_read", "status_code": 200, "effective_url": ROSTER_URL,
            "research_started_at": RUN, "started_at": STARTED,
            "completed_at": DONE})
        self.assertEqual((fresh["retrieval_status"], fresh["retrieval_basis"]),
                         ("native_reported", "caller_reported_native_read"))
        self.assertEqual((fresh["response_checked_at"], fresh["content_retrieved_at"]), (DONE, DONE))
        self.assertEqual(fresh["policy"], freshness.DEFAULT_POLICY)
        self.assertEqual((fresh["event_window"], fresh["coverage"], fresh["date_observations"]),
                         ("not_requested", "bounded", []))
        self.assertEqual(result["freshness"], fresh)
        self.assertEqual(freshness.validate_source_freshness(fresh), fresh)
        self.assertTrue(freshness.current_source_eligibility(fresh, RUN)["eligible"])
        source = result["export_source"]
        self.assertEqual((source["checked_at"], source["tool"]["status"]), (DONE, "available"))
        for text in (source["provenance"], " ".join(fresh["limitations"])):
            self.assertIn("not proof of the read", text)
        self.assertIn("not content dates", " ".join(fresh["limitations"]))
        self.assertIn("last-updated date was not recorded", " ".join(fresh["limitations"]))
        for broken in (None, {}, {"effectiveUrl": ROSTER_URL}, {"metadata": None}):
            self.assertEqual(code(self, receipt, broken), "invalid_read_receipt")
        self.assertTrue(any("caller-reported receipt" in line
                            for row in pages.native_routes() for line in row["limitations"]))

    def test_bare_checked_at_is_an_archive_build_with_no_source_clock(self):
        result = self.roster(read_receipt=None, checked_at=CHECKED)
        fresh, source = result["freshness"], result["export_source"]
        self.assertEqual(result["read"], {"basis": "none"})
        self.assertEqual((fresh["retrieval_status"], fresh["retrieval_basis"]), ("unverified", "none"))
        self.assertIsNone(fresh["response_checked_at"])
        self.assertIsNone(fresh["content_retrieved_at"])
        self.assertEqual((source["checked_at"], source["tool"]["status"]), (CHECKED, "unverified"))
        self.assertIn("archive build", source["provenance"])
        verdict = freshness.current_source_eligibility(fresh, RUN)
        self.assertFalse(verdict["eligible"])
        self.assertIn("content_not_retrieved", verdict["reasons"])
        # Opting out of the default policy does not turn an archive build into a read.
        relaxed = self.roster(read_receipt=None, checked_at=CHECKED,
                              freshness={"require_current_fetch": False})
        self.assertEqual(relaxed["freshness"]["retrieval_status"], "unverified")
        self.assertEqual(code(self, self.roster, read_receipt=None), "invalid_checked_at")

    def test_receipt_must_be_ok_same_host_and_inside_the_run(self):
        def changed(**fields):
            return {**receipt(), **fields}
        cases = [
            (receipt({"effectiveUrl": ROSTER_URL, "metadata": {"statusCode": 404}}), "read_not_ok"),
            (changed(status_code="200"), "read_not_ok"),
            (changed(status_code=True), "read_not_ok"),
            (changed(effective_url="https://other.example.edu/people"), "read_left_permitted_host"),
            (changed(effective_url="https://lab.example.edu/people?email=a"), "unapproved_url"),
            (changed(effective_url="https://user:pw@lab.example.edu/people"), "unapproved_url"),
            (changed(effective_url=None), "unapproved_url"),
            # A future completion time, an old read reused in a later run, a reversed call.
            (changed(completed_at="2026-11-12T12:30:00Z"), "read_outside_research_run"),
            (changed(research_started_at="2026-11-12T12:00:02Z"), "read_outside_research_run"),
            (changed(started_at="2026-11-12T12:00:04Z"), "read_outside_research_run"),
            (changed(started_at="2026-11-12T12:00:01"), "invalid_read_receipt"),
            (changed(completed_at="2026-11-12 12:00:03+00:00"), "invalid_read_receipt"),
            (changed(completed_at="2026-11-12"), "invalid_read_receipt"),
            (changed(research_started_at=None), "invalid_read_receipt"),
            (changed(tool="WebSearch"), "invalid_read_receipt"),
            (changed(fetched_at=DONE), "invalid_read_receipt"),
            ({key: value for key, value in receipt().items() if key != "started_at"},
             "invalid_read_receipt"),
            ("FetchUrl", "invalid_read_receipt"),
        ]
        for made, expected in cases:
            self.assertEqual(code(self, self.roster, read_receipt=made), expected, made)
        self.assertEqual(code(self, self.roster, checked_at=CHECKED), "invalid_checked_at")
        self.assertEqual(self.roster(checked_at=DONE)["checked_at"], DONE)

    def test_a_redirect_to_another_page_on_the_same_host_is_not_a_permitted_read(self):
        def landed(url, **extra):
            return self.roster(read_receipt={**receipt(), "effective_url": url}, **extra)
        robots = {**ROBOTS_OK, "text": "User-agent: *\nDisallow: /private/\nDisallow: /people/\n"}
        allowed = decide("lab_roster_page", url=ROSTER_URL, robots=robots)
        self.assertEqual(allowed["decision"], "native_read_ok")
        # The server sent the permitted address on to pages robots.txt disallows.
        for url in ("https://lab.example.edu/private/people", ROSTER_URL + "/"):
            self.assertEqual(code(self, landed, url, decision=allowed), "read_left_permitted_page", url)
            again = decide("lab_roster_page", url=url, robots=robots)
            self.assertEqual(again["decision"], "robots_disallowed")
            self.assertEqual(code(self, landed, url, decision=again), "read_not_permitted")
        for url in (ROSTER_URL + "/all", ROSTER_URL + "?page=2", ROSTER_URL + "/",
                    "https://lab.example.edu/", "https://lab.example.edu/people/ada-quill"):
            self.assertEqual(code(self, landed, url), "read_left_permitted_page", url)
        # Only spellings of the same page pass: host case, default port, fragment.
        for url in ("https://LAB.example.edu/people", "https://lab.example.edu:443/people",
                    ROSTER_URL + "#current"):
            self.assertEqual(landed(url)["read"]["effective_url"], url)
        root = decide("lab_roster_page", url="https://lab.example.edu", robots=ROBOTS_OK)
        self.assertEqual(landed("https://lab.example.edu/", decision=root)["url"],
                         "https://lab.example.edu")
        # A separate decision for the exact final address is the only way to use it.
        other = decide("lab_roster_page", url=ROSTER_URL + "/all", robots=ROBOTS_OK)
        self.assertEqual(other["decision"], "native_read_ok")
        self.assertEqual(landed(ROSTER_URL + "/all", decision=other)["url"], ROSTER_URL + "/all")
        # An exact-URL terms review does not stretch to another page of that host.
        reviewed = decide("program_directory_page", "tto:mit")
        elsewhere = "https://" + reviewed["host"] + "/some/other/listing"
        self.assertEqual(reviewed["decision"], "native_read_ok")
        page = "# Startups\n\n[Acme Robotics](https://acme-robotics.example.com/)\n"
        self.assertEqual(code(
            self, pages.directory_source, page, [{"name": "Acme Robotics"}], decision=reviewed,
            source_id="S2", program_name="MIT TLO", page_title="Startups", now=NOW,
            read_receipt={**receipt(), "effective_url": elsewhere}), "read_left_permitted_page")
        self.assertEqual(decide("program_directory_page", "tto:mit", url=elsewhere)["decision"],
                         "needs_review")
        failed = pages.unavailable_source(reviewed, source_id="S2", title="MIT TLO startups",
                                          checked_at=DONE, reason="redirect_off_page",
                                          attempted=True, now=NOW)
        self.assertEqual((failed["status"], failed["evidence"],
                          failed["freshness"]["retrieval_status"]),
                         ("unavailable", None, "attempt_failed"))
        self.assertIn("redirect to another page", reviewed["stop_conditions"])

    def test_run_crossing_midnight_is_accepted_without_a_same_day_or_age_rule(self):
        for started, completed in (("2026-11-13T12:00:00Z", "2026-11-13T12:00:02Z"),
                                   ("2026-11-15T12:00:00Z", "2026-11-15T12:00:02Z")):
            result = self.roster(
                read_receipt=receipt(started_at=started, completed_at=completed,
                                     research_started_at="2026-11-12T20:00:00Z"),
                now=datetime.fromisoformat(completed.replace("Z", "+00:00")))
            self.assertEqual(result["freshness"]["retrieval_status"], "native_reported")
            self.assertEqual(result["checked_at"], completed)
            self.assertTrue(freshness.current_source_eligibility(
                result["freshness"], "2026-11-12T20:00:00Z")["eligible"])
            # The same read does not count for a run that began after it.
            self.assertIn("before_research_run", freshness.current_source_eligibility(
                result["freshness"], "2026-11-16T00:00:00Z")["reasons"])

    def test_permission_dates_gate_the_read_day_and_never_date_the_content(self):
        self.assertEqual(self.decision["permission_valid_through"], "2026-11-19")
        late = receipt(started_at="2026-11-21T12:00:00Z", completed_at="2026-11-21T12:00:02Z")
        self.assertEqual(code(self, self.roster, read_receipt=late,
                              now=datetime(2026, 11, 21, 13, tzinfo=timezone.utc)),
                         "permission_not_valid_at_read")
        early = receipt(started_at="2026-11-10T12:00:00Z", completed_at="2026-11-10T12:00:02Z",
                        research_started_at="2026-11-10T11:00:00Z")
        self.assertEqual(code(self, self.roster, read_receipt=early), "permission_not_valid_at_read")
        legacy = {key: value for key, value in self.decision.items()
                  if key != "permission_valid_through"}
        self.assertEqual(code(self, self.roster, decision=legacy), "permission_not_valid_at_read")
        self.assertEqual(self.roster(decision=legacy, read_receipt=None, checked_at=CHECKED)
                         ["freshness"]["retrieval_status"], "unverified")
        # A terms review lasts 30 days and a robots proof 7; the earlier limit wins.
        reviewed = decide("program_directory_page", "tto:mit", today=date(2026, 12, 10), robots={
            **ROBOTS_OK, "checked_at": "2026-12-10T12:00:00+00:00"})
        self.assertEqual((reviewed["decision"], reviewed["permission_valid_through"]),
                         ("native_read_ok", "2026-12-12"))
        self.assertEqual(code(self, pages.route, "program_directory_page", "tto:mit",
                              today=date(2026, 12, 10), robots=ROBOTS_OK), "invalid_robots_proof")
        expired = decide("program_directory_page", "tto:mit", today=date(2026, 12, 13), robots={
            **ROBOTS_OK, "checked_at": "2026-12-13T12:00:00+00:00"})
        self.assertEqual(expired["decision"], "needs_review")
        fresh = self.roster()["freshness"]
        self.assertEqual(fresh["date_observations"], [])
        self.assertNotIn("2026-11-19", json.dumps(fresh))

    def test_old_event_date_with_a_new_read_keeps_basis_and_precision(self):
        result = self.formation([FOUNDED, INCORPORATED, ROUND, COHORT])
        fresh = result["freshness"]
        seen = {row["source_field"]: (row["basis"], row["value"], row["precision"])
                for row in fresh["date_observations"]}
        self.assertEqual(seen, {
            "published_at": ("publication", "2026-11-03", "day"),
            "claims[0].event_date.founder_statement": ("formation", "2025", "year"),
            "claims[1].event_date.incorporation": ("formation", "2025-03", "month"),
            "claims[2].event_date.funding_announcement": ("funding", "2026-11", "month")})
        self.assertEqual((fresh["retrieval_status"], fresh["response_checked_at"]),
                         ("native_reported", DONE))
        rows = result["rows"]
        self.assertEqual([(row["claim_date"], row["event_date"]) for row in rows],
                         [("2026-11-03", "2025"), (None, "2025-03"), (None, "2026-11"),
                          ("2025", None)])
        # A statement, publication, funding or program date is never a formation date.
        formation = [row["value"] for row in fresh["date_observations"] if row["basis"] == "formation"]
        self.assertEqual(formation, ["2025", "2025-03"])
        self.assertIn("not a formation date", result["export_source"]["evidence"])
        self.assertEqual(result["export_source"]["published_at"], "2026-11-03")
        research.validate_bundle(self.bundle(result["export_source"]))

        def window(**policy):
            return self.formation([FOUNDED, INCORPORATED, ROUND], freshness=policy)[
                "freshness"]["event_window"]
        self.assertEqual(window(since="2025", until="2025"), "matches")
        self.assertEqual(window(since="2026-01-01"), "outside")
        self.assertEqual(window(since="2025-06"), "unknown")
        self.assertEqual(window(date_basis="publication", since="2026-11-01"), "matches")
        self.assertEqual(window(date_basis="award", since="2020"), "unknown")
        # With no stated event date the window stays unknown, whatever was published or read.
        plain = self.formation([{**FOUNDED, "event_date": None}], freshness={"since": "2026-11-01"})
        self.assertEqual(plain["freshness"]["event_window"], "unknown")
        self.assertEqual(plain["rows"][0]["event_date"], None)
        coarse = self.formation([FOUNDED], published_at="2026-11")
        self.assertIsNone(coarse["export_source"]["published_at"])
        self.assertIn({"basis": "publication", "source_field": "published_at", "value": "2026-11",
                       "precision": "month"}, coarse["freshness"]["date_observations"])
        research.validate_bundle(self.bundle(coarse["export_source"]))

    def test_dates_that_are_unstated_future_or_mislabelled_are_refused(self):
        cases = [({**FOUNDED, "event_date": "2024"}, "event_date_not_in_quote"),
                 ({**FOUNDED, "event_date": "2027"}, "invalid_event_date"),
                 ({**FOUNDED, "event_date": "last year"}, "invalid_event_date"),
                 ({**FOUNDED, "event_date": True}, "invalid_event_date"),
                 ({**FOUNDED, "claim_date": "2026-12"}, "invalid_claim_date"),
                 ({**FOUNDED, "claim_date": "soon"}, "invalid_claim_date"),
                 ({**COHORT, "event_date": "2025"}, "event_date_has_no_date_basis"),
                 ({**FOUNDED, "founded_on": "2025"}, "unsupported_row_field")]
        for claim, expected in cases:
            self.assertEqual(code(self, self.formation, [claim]), expected, claim)
        for value in ("2026-12", "2027", "2026-11-13", "recently"):
            self.assertEqual(code(self, self.formation, [FOUNDED], published_at=value),
                             "invalid_published_at", value)

    def test_page_update_note_is_verbatim_and_dated_as_a_provider_update(self):
        note = {"quote": "Last updated: November 5, 2026", "value": "2026-11-05"}
        result = self.formation([FOUNDED], page_updated=note)
        self.assertIn({"basis": "provider_update", "source_field": "page_last_updated_as_stated",
                       "value": "2026-11-05", "precision": "day"},
                      result["freshness"]["date_observations"])
        self.assertIn('Page\'s own update note: "Last updated: November 5, 2026"',
                      result["export_source"]["evidence"])
        self.assertNotIn("was not recorded", " ".join(result["freshness"]["limitations"]))
        cases = [({**note, "quote": "Last updated: November 6, 2026"}, "quote_not_on_page"),
                 ({**note, "value": "2025-11-05"}, "invalid_page_updated"),
                 ({**note, "value": "2026-11-20"}, "invalid_page_updated"),
                 ({**note, "value": None}, "invalid_page_updated"),
                 ({**note, "source": "footer"}, "invalid_page_updated"),
                 ({"quote": "Press: press@acme-robotics.example.com, updated 2026",
                   "value": "2026"}, "contact_in_quote"),
                 ("2026-11-05", "invalid_page_updated")]
        for value, expected in cases:
            self.assertEqual(code(self, self.formation, [FOUNDED], page_updated=value), expected, value)
        page = "# Past Teams\n\nUpdated October 2026\n\n## 2025\n\n[Acme Robotics](https://acme-robotics.example.com/)\n"
        listing = pages.directory_source(
            page, [{"name": "Acme Robotics", "section_as_stated": "2025"}],
            decision=decide("program_directory_page", "program:mit_delta_v"), checked_at=CHECKED,
            source_id="S2", program_name="MIT delta v", page_title="Past Teams",
            page_updated={"quote": "Updated October 2026", "value": "2026-10"})
        self.assertEqual([(row["basis"], row["value"], row["precision"])
                          for row in listing["freshness"]["date_observations"]],
                         [("provider_update", "2026-10", "month")])
        # A cohort heading is not a date observation, and an update note dates no event.
        self.assertEqual(listing["freshness"]["event_window"], "not_requested")

    def test_current_as_stated_carries_its_caveat_and_silence_stays_not_stated(self):
        result = self.roster()
        self.assertIn(pages.CURRENT_CAVEAT, result["limitations"])
        self.assertIn(pages.CURRENT_CAVEAT, result["export_source"]["evidence"])
        self.assertIn("not an employment or enrollment guarantee", pages.CURRENT_CAVEAT)
        quiet = self.roster([{"name": "Eli Stone", "role_as_stated": "Research Engineer"}])
        self.assertEqual(quiet["rows"][0]["listing_status"], "not_stated")
        self.assertNotIn(pages.CURRENT_CAVEAT, quiet["limitations"])
        self.assertNotIn("current_as_stated", quiet["export_source"]["evidence"])

    def test_refused_and_failed_reads_give_rows_that_cannot_be_cited(self):
        held = decide("lab_roster_page", "lab:wyss")
        blocked = decide("company_formation_page", url="https://www.linkedin.com/in/someone",
                         robots=ROBOTS_OK)
        self.assertEqual(code(self, self.roster, decision=held), "read_not_permitted")
        common = {"source_id": "S4", "title": "Roster page", "checked_at": DONE, "now": NOW}
        for decision, reason in ((held, "held"), (blocked, "blocked_host"),
                                 (self.decision, "not_attempted")):
            row = pages.unavailable_source(decision, reason=reason, attempted=False, **common)
            fresh = row["freshness"]
            self.assertEqual((row["status"], row["evidence"], row["tool"]["status"]),
                             ("unavailable", None, "unverified"))
            self.assertEqual((fresh["retrieval_status"], fresh["retrieval_basis"],
                              fresh["response_checked_at"], fresh["content_retrieved_at"]),
                             ("not_executed", "none", None, None))
            self.assertFalse(freshness.current_source_eligibility(fresh, RUN)["eligible"])
            self.assertEqual(code(self, pages.unavailable_source, decision, reason="http_403",
                                  attempted=decision is not self.decision, **common),
                             "invalid_unavailable_source")
        failed = pages.unavailable_source(self.decision, reason="http_403", attempted=True, **common)
        self.assertEqual((failed["freshness"]["retrieval_status"],
                          failed["freshness"]["response_checked_at"],
                          failed["freshness"]["content_retrieved_at"], failed["tool"]["status"]),
                         ("attempt_failed", DONE, None, "unavailable"))
        self.assertIn("no earlier snapshot was substituted", failed["provenance"])
        for extra, expected in (({"reason": "page_was_slow"}, "invalid_unavailable_source"),
                                ({"attempted": "yes"}, "invalid_unavailable_source"),
                                ({"source_id": "four"}, "invalid_unavailable_source"),
                                ({"checked_at": "2026-11-12 12:00:03+00:00"}, "invalid_checked_at"),
                                ({"checked_at": "2026-11-12T12:30:00Z"}, "invalid_checked_at"),
                                ({"freshness": {"max_age_days": 7}}, "invalid_freshness_policy")):
            self.assertEqual(code(self, pages.unavailable_source, self.decision, **{
                "reason": "http_403", "attempted": True, **common, **extra}), expected, extra)
        with self.assertRaises(ServiceError):
            research.validate_bundle(self.bundle(failed))
        read = self.roster()["export_source"]
        mixed = self.bundle(read)
        mixed["sources"].append(failed)
        research.validate_bundle(copy.deepcopy(mixed))
        mixed["sections"][0]["paragraphs"][0]["citations"] = ["S1", "S4"]
        with self.assertRaises(ServiceError):
            research.validate_bundle(mixed)

    def test_current_export_takes_a_receipt_read_and_refuses_an_archive_build(self):
        read = self.roster()["export_source"]
        research.validate_bundle(self.current(read))
        paper = research.render_markdown(self.current(read))
        self.assertIn("read basis: caller_reported_native_read", paper)
        archive = self.roster(read_receipt=None, checked_at=CHECKED)["export_source"]
        with self.assertRaises(ServiceError):
            research.validate_bundle(self.current(archive))
        research.validate_bundle(self.bundle(archive, freshness_context={"mode": "archive"}))
        research.validate_bundle(self.bundle(archive))
        # A receipt from before this run began does not make the read current.
        later = self.current(read)
        later["freshness_context"]["research_started_at"] = "2026-11-12T12:01:00Z"
        with self.assertRaises(ServiceError):
            research.validate_bundle(later)

    def test_read_and_freshness_blocks_hold_no_contacts_or_page_text(self):
        for result in (self.roster(), self.formation([FOUNDED, ROUND], page_updated={
                "quote": "Last updated: November 5, 2026", "value": "2026-11-05"})):
            text = json.dumps(result)
            for needle in ("@", "mailto", "markdown", "linkedUrls", "Photo of", "img/ada.jpg"):
                self.assertNotIn(needle, text)
            self.assertEqual(clean_output(result), result)
            self.assertEqual(set(result["read"]), {
                "basis", "status_code", "effective_url", "research_started_at",
                "started_at", "completed_at"})

    def test_robots_proof_age_uses_the_local_day_at_any_hour(self):
        for stamp in ("2026-11-13T03:00:00+00:00", "2026-11-12T21:00:00Z", "2026-11-12T12:00:00-11:00"):
            today = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date()
            result = pages.route("lab_roster_page", url=ROSTER_URL, today=today,
                                 robots={**ROBOTS_OK, "checked_at": stamp})
            self.assertEqual((result["decision"], result["robots"]["checked_on"]),
                             ("native_read_ok", today.isoformat()), stamp)
    def test_plan_echoes_the_policy_and_never_counts_as_a_read(self):
        query = {"identifier_kind": "discovery_target", "target": "lab:grasp"}
        plan = pages.research_plan("lab_roster_page", query, today=TODAY,
                                   freshness={"since": "2026-11-01"})
        fresh = plan["freshness"]
        self.assertEqual((plan["status"], fresh["retrieval_status"], fresh["retrieval_basis"],
                          fresh["response_checked_at"], fresh["content_retrieved_at"]),
                         ("requires_native_tools", "not_executed", "none", None, None))
        self.assertEqual(fresh["policy"], {**freshness.DEFAULT_POLICY, "since": "2026-11-01"})
        self.assertFalse(freshness.current_source_eligibility(fresh, RUN)["eligible"])
        recipe = plan["read_recipe"]
        self.assertEqual(recipe["receipt_fields"], sorted(receipt()))
        self.assertEqual(recipe["builder"], "scrapers.sources.research_pages.roster_source")
        self.assertIn("The tool reports no fetch time.", recipe["instructions"][0])
        self.assertEqual(pages.research_plan("lab_roster_page", query, today=TODAY)["freshness"]["policy"],
                         freshness.DEFAULT_POLICY)
        held = pages.research_plan("lab_roster_page", {**query, "target": "lab:wyss"}, today=TODAY)
        self.assertEqual((held["status"], held["freshness"]["retrieval_status"]),
                         ("not_permitted", "not_executed"))
        self.assertNotIn("read_recipe", held)
        self.assertEqual(code(self, pages.research_plan, "lab_roster_page", query, today=TODAY,
                              freshness={"max_age_days": 7}), "invalid_freshness_policy")
        from scrapers import research_sources
        result = research_sources.fetch("lab_roster_page", query, allow_network=True)
        self.assertEqual((result["status"], result["executed"]), ("requires_native_tools", False))

    def test_freshness_policy_is_the_shared_one(self):
        for policy in ({"max_age_days": 7}, {"since": "yesterday"}, {"date_basis": "founding"},
                       {"since": "2026", "until": "2025"}, {"require_current_fetch": "yes"}, "current"):
            self.assertEqual(code(self, self.roster, freshness=policy), "invalid_freshness_policy", policy)
        fresh = self.roster(freshness={"since": "2026-11-01"})["freshness"]
        self.assertEqual(fresh["policy"], {**freshness.DEFAULT_POLICY, "since": "2026-11-01"})
        # A roster has no event date: a requested window is unknown, never met by the read time.
        self.assertEqual(fresh["event_window"], "unknown")

if __name__ == "__main__":
    unittest.main()

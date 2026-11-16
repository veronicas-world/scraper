"""Offline fixture tests for the official program feed adapter. No network, no database.

Run: python3 -m unittest tests.test_source_official_pages -v
"""
import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

import yaml

from scrapers import scouting_discovery_targets as discovery
from scrapers.sources import official_pages
from scrapers.sources.registry import (
    CONTRACT_VERSION, SourceBudget, SourceContext, SourceError, SourceResponse,
    execute_source_plan, register_adapter,
)
from tests.test_source_contract import assert_adapter_conforms

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sources"
DOCUMENT = discovery.load_registry()
TARGETS = {row["id"]: row for row in DOCUMENT["targets"]}
ALLOWED = sorted(row["target_id"] for row in DOCUMENT["handoff"]["permitted_routes"])
CDL, NYU, USC = "program:cdl", "program:nyu_launchpad", "program:usc_garage"
CDL_HOST, NYU_HOST, USC_HOST = (
    "creativedestructionlab.com", "entrepreneur.nyu.edu", "viterbischool.usc.edu")
FEED = {target: TARGETS[target]["route"]["feed_url"] for target in (CDL, NYU, USC)}
RSS = (FIXTURES / "official_pages_feed_rss.xml").read_text(encoding="utf-8")
ATOM = (FIXTURES / "official_pages_feed_atom.xml").read_text(encoding="utf-8")
TERMS = ["Summer Launchpad", "Acme Robotics"]
ENTITY = "22222222-2222-4222-8222-222222222222"


def setUpModule():
    register_adapter(official_pages.SPEC, official_pages.collect, official_pages.plan_jobs)


def registry_robots(host):
    return "\n".join(DOCUMENT["hosts"][host]["directives"]) + "\n"


def feed_xml(items, host=CDL_HOST):
    """items: (number, title, day-of-November-2026)."""
    parts = ['<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>',
             "<title>Synthetic Program Feed</title>"]
    for number, title, day in items:
        stamp = format_datetime(datetime(2026, 11, day, 12, tzinfo=timezone.utc))
        parts.append(
            f"<item><title>{escape(title)}</title>"
            f"<link>https://{host}/blog/post-{number}/</link>"
            f"<guid>https://{host}/?p={number}</guid><pubDate>{stamp}</pubDate>"
            f"<description>Summary {number}</description></item>")
    parts.append("</channel></rss>")
    return "".join(parts)


def transport_for(feeds, *, robots=None, headers=None, calls=None):
    """feeds: host -> payload or SourceResponse. robots: host -> text or SourceResponse."""
    calls = calls if calls is not None else []

    def transport(url, **kwargs):
        calls.append((url, dict(kwargs.get("headers") or {})))
        host = urlsplit(url).hostname
        if url.endswith("/robots.txt"):
            return (robots or {}).get(host, registry_robots(host))
        payload = feeds[host]
        if isinstance(payload, SourceResponse):
            return payload
        return SourceResponse(payload, dict(headers or {}), 200)

    transport.calls = calls
    return transport


def job(target, *, linked=True, **extra):
    base = {"source": "program_cohorts", "person_id": None,
            "identifier_kind": "official_page", "target": target}
    if linked:
        base["tracked_entity"] = {"kind": "program", "id": ENTITY}
    base.update(extra)
    return base


def run(jobs, transport, *, mode="automatic", **plan_extra):
    plan = {"jobs": jobs, "max_requests": 20, "max_items": 50, **plan_extra}
    return execute_source_plan(plan, allow_network=True, transport=transport, mode=mode)


def size(fact):
    return len(json.dumps(fact, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":")).encode())


def facts(result, kind):
    return [row for row in result["observations"] if row["kind"] == kind]


def prior_of(result):
    data = facts(result, "official_feed_state")[0]["data"]
    return {"hash": data["hash"], "keys": list(data["keys"])}


def write_registry(document):
    handle = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8")
    with handle:
        yaml.safe_dump(document, handle, sort_keys=False)
    return Path(handle.name).resolve()


class FetchGateTests(unittest.TestCase):
    def assert_refused(self, target, code, **extra):
        transport = Mock(side_effect=AssertionError("unexpected IO"))
        result = run([job(target, **extra)], transport)
        transport.assert_not_called()
        self.assertEqual(result["requests_used"], 0)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["errors"][0]["code"], code)
        self.assertEqual(result["cursor"]["next_job"], 0)

    def test_registry_permits_exactly_three_program_feeds_on_declared_hosts(self):
        self.assertEqual(ALLOWED, [CDL, NYU, USC])
        hosts = {urlsplit(row["feed_url"]).hostname
                 for row in DOCUMENT["handoff"]["permitted_routes"]}
        self.assertEqual(hosts, set(official_pages.SPEC.hosts))
        self.assertEqual(DOCUMENT["handoff"]["lab_pages_discovery"],
                         "disabled_zero_permitted_lab_targets")
        self.assertTrue(official_pages.SPEC.page_fetch)
        self.assertEqual(official_pages.SPEC.robots_policy, "required")

    def test_every_held_or_manual_target_refused_before_any_http(self):
        refused = [target for target in TARGETS if target not in ALLOWED]
        self.assertEqual(len(refused), len(TARGETS) - 3)
        for target in refused:
            with self.subTest(target=target):
                self.assert_refused(target, "permission_hold")

    def test_every_lab_and_tech_transfer_target_refused(self):
        labs = [t for t, row in TARGETS.items() if row["kind"] == "lab"]
        ttos = [t for t, row in TARGETS.items() if row["kind"] == "tech_transfer"]
        self.assertEqual((len(labs), len(ttos)), (14, 3))
        for target in labs + ttos:
            with self.subTest(target=target):
                self.assert_refused(target, "permission_hold")

    def test_unknown_and_malformed_targets_refused_before_http(self):
        self.assert_refused("program:not_in_registry", "unknown_target")
        for target in ("https://creativedestructionlab.com/feed/", "", "program:../x",
                       "company:acme"):
            with self.subTest(target=target):
                self.assert_refused(target, "invalid_job")

    def test_person_linked_job_refused_before_http(self):
        self.assert_refused(CDL, "invalid_job", person_id="11111111-1111-4111-8111-111111111111")

    def test_invalid_job_fields_refused_before_http(self):
        for extra in ({"match_terms": "cohort"}, {"match_terms": ["ab"]},
                      {"match_terms": ["x" * 81]}, {"match_terms": ["term"] * 21},
                      {"prior_state": {"hash": "zz", "keys": []}},
                      {"prior_state": {"hash": "a" * 32, "keys": ["not-a-key"]}},
                      {"prior_state": "abc"}, {"etag": "bad\r\nX-Injected: 1"},
                      {"last_modified": 5}):
            with self.subTest(extra=list(extra)[0]):
                self.assert_refused(CDL, "invalid_job", **extra)

    def test_target_held_later_in_registry_is_honored(self):
        document = copy.deepcopy(DOCUMENT)
        target = next(row for row in document["targets"] if row["id"] == CDL)
        target.update(permission_status="held", automatic_fetch=False,
                      hold_reasons=["restrictive_published_terms"],
                      route={"type": "direct_html"}, storage_mode="link_only")
        target["terms"]["rights_status"] = "restricted"
        document["handoff"]["permitted_routes"] = [
            row for row in document["handoff"]["permitted_routes"] if row["target_id"] != CDL]
        path = write_registry(document)
        self.addCleanup(path.unlink)
        with patch.object(official_pages, "REGISTRY_PATH", path):
            self.assert_refused(CDL, "permission_hold")

    def test_invalid_or_missing_registry_blocks_every_fetch(self):
        document = copy.deepcopy(DOCUMENT)
        document["handoff"]["permitted_routes"][0]["feed_url"] = "https://example.org/feed/"
        path = write_registry(document)
        self.addCleanup(path.unlink)
        for broken in (path, Path("/nonexistent/macondo_discovery_targets.yaml")):
            with self.subTest(path=broken.name), \
                    patch.object(official_pages, "REGISTRY_PATH", broken):
                for target in ALLOWED:
                    self.assert_refused(target, "registry_invalid")

    def test_allowed_lab_target_is_rejected_by_validator_and_blocks_fetch(self):
        document = copy.deepcopy(DOCUMENT)
        next(row for row in document["targets"]
             if row["kind"] == "lab")["permission_status"] = "allowed_metadata"
        path = write_registry(document)
        self.addCleanup(path.unlink)
        with patch.object(official_pages, "REGISTRY_PATH", path):
            self.assert_refused(CDL, "registry_invalid")

    def test_gate_holds_without_validator_for_each_missing_condition(self):
        base = official_pages._load_registry()
        mutations = {
            "handoff_missing": lambda reg: reg["routes"].pop(CDL),
            "handoff_feed_differs": lambda reg: reg["routes"][CDL].update(
                feed_url="https://creativedestructionlab.com/other/"),
            "handoff_robots_false": lambda reg: reg["routes"][CDL].update(
                robots_allowed_for_production_user_agent=False),
            "target_robots_false": lambda reg: reg["targets"][CDL]["robots"].update(
                allowed_for_production_user_agent=False),
            "not_automatic": lambda reg: reg["targets"][CDL].update(automatic_fetch=False),
            "hold_reason_present": lambda reg: reg["targets"][CDL].update(
                hold_reasons=["restrictive_published_terms"]),
            "direct_html_route": lambda reg: reg["targets"][CDL]["route"].update(
                type="direct_html"),
            "lab_adapter": lambda reg: reg["targets"][CDL].update(adapter="lab_pages"),
            "tech_transfer_adapter": lambda reg: reg["targets"][CDL].update(
                adapter="tech_transfer"),
            "lab_kind": lambda reg: reg["targets"][CDL].update(kind="lab"),
            "feed_on_other_host": lambda reg: (
                reg["targets"][CDL]["route"].update(feed_url="https://example.org/feed/"),
                reg["routes"][CDL].update(feed_url="https://example.org/feed/")),
            "host_not_reviewed": lambda reg: (
                reg["targets"][CDL].update(host="skydeck.berkeley.edu"),
                reg["targets"][CDL]["route"].update(
                    feed_url="https://skydeck.berkeley.edu/feed/"),
                reg["routes"][CDL].update(feed_url="https://skydeck.berkeley.edu/feed/")),
            "no_interval": lambda reg: reg["targets"][CDL]["robots"].update(
                min_interval_seconds=None),
        }
        for name, mutate in mutations.items():
            registry = copy.deepcopy(base)
            mutate(registry)
            with self.subTest(condition=name), \
                    patch.object(official_pages, "_load_registry", return_value=registry):
                self.assert_refused(CDL, "permission_hold")


class RobotsTests(unittest.TestCase):
    def blocked(self, robots_value, code):
        transport = transport_for({CDL_HOST: ATOM}, robots={CDL_HOST: robots_value})
        result = run([job(CDL, match_terms=["cohort"])], transport)
        self.assertEqual([url for url, _ in transport.calls],
                         ["https://creativedestructionlab.com/robots.txt"])
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["errors"][0]["code"], code)
        return result

    def test_disallowed_feed_is_never_requested(self):
        self.blocked("User-agent: *\nDisallow: /feed/\n", "robots_disallowed")

    def test_disallow_for_our_user_agent_only_is_honored(self):
        self.blocked("User-agent: Macondo-public-metadata\nDisallow: /\n\n"
                     "User-agent: *\nAllow: /\n", "robots_disallowed")

    def test_unavailable_robots_fails_closed(self):
        for status in (403, 404, 500):
            with self.subTest(status=status):
                result = self.blocked(SourceResponse("", {}, status), "http_error")
                self.assertEqual(result["errors"][0]["http_status"], status)

    def test_robots_read_before_feed_and_only_feed_url_requested(self):
        transport = transport_for({NYU_HOST: RSS})
        run([job(NYU, match_terms=TERMS)], transport)
        self.assertEqual([url for url, _ in transport.calls],
                         ["https://entrepreneur.nyu.edu/robots.txt", FEED[NYU]])
        for url, headers in transport.calls:
            blob = (url + json.dumps(headers)).lower()
            for term in TERMS:
                self.assertNotIn(term.lower(), blob)
                self.assertNotIn(term.lower().replace(" ", "+"), blob)


class SpacingTests(unittest.TestCase):
    def interval(self, target, host, feed, robots_text=None):
        state = {}
        target_job = job(target)
        robots = {host: robots_text} if robots_text is not None else None
        ctx = SourceContext(official_pages.SPEC, target_job, SourceBudget(5, 10),
                            transport=transport_for({host: feed}, robots=robots),
                            allow_network=True, state=state, mode="automatic")
        official_pages.collect(target_job, ctx)
        self.assertEqual(set(state["last_request"]), {host})
        return state["next_request_at"][host] - state["last_request"][host]

    def test_registry_target_minimum_applies_without_crawl_delay(self):
        self.assertAlmostEqual(self.interval(CDL, CDL_HOST, ATOM), 3.05, places=6)
        self.assertAlmostEqual(self.interval(NYU, NYU_HOST, RSS), 3.05, places=6)
        # The USC file's Crawl-delay line precedes every User-agent group; the
        # registry target minimum of 10 seconds carries it.
        self.assertIn("Crawl-delay: 10", registry_robots(USC_HOST))
        self.assertAlmostEqual(self.interval(USC, USC_HOST, feed_xml([], USC_HOST)),
                               10.0, places=6)

    def test_wildcard_crawl_delay_applies_and_unrelated_groups_do_not(self):
        robots = ("User-agent: *\nCrawl-delay: 30\nDisallow: /search\n\n"
                  "User-agent: SemrushBot\nCrawl-delay: 120\nDisallow: /\n")
        self.assertAlmostEqual(self.interval(CDL, CDL_HOST, ATOM, robots), 30.0, places=6)

    def test_own_user_agent_group_wins_over_wildcard(self):
        robots = ("User-agent: *\nCrawl-delay: 5\n\n"
                  "User-agent: Macondo-public-metadata\nCrawl-delay: 45\nAllow: /\n")
        self.assertAlmostEqual(self.interval(CDL, CDL_HOST, ATOM, robots), 45.0, places=6)

    def test_short_crawl_delay_never_lowers_the_floor(self):
        robots = "User-agent: *\nCrawl-delay: 1\n"
        self.assertAlmostEqual(self.interval(CDL, CDL_HOST, ATOM, robots), 3.05, places=6)
        self.assertAlmostEqual(
            self.interval(USC, USC_HOST, feed_xml([], USC_HOST), robots), 10.0, places=6)

    def test_real_send_path_sleeps_for_the_crawl_delay(self):
        """No transport hook: the registry's own urllib path with a fake opener."""
        robots = "User-agent: *\nCrawl-delay: 30\n"
        opened, sleeps, clock = [], [], {"now": 1000.0}

        class FakeResponse:
            def __init__(self, text):
                self.status, self.headers, self._text = 200, {}, text

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, limit=-1):
                return self._text.encode()

        class FakeOpener:
            def open(self, request, timeout=None):
                opened.append((request.full_url, request.get_header("User-agent"),
                               clock["now"]))
                return FakeResponse(robots if request.full_url.endswith("/robots.txt")
                                    else ATOM)

        def fake_sleep(seconds):
            sleeps.append(seconds)
            clock["now"] += seconds

        with patch("scrapers.sources.registry.build_opener", return_value=FakeOpener()), \
                patch("scrapers.sources.registry.time.sleep", side_effect=fake_sleep), \
                patch("scrapers.sources.registry.time.monotonic",
                      side_effect=lambda: clock["now"]):
            result = execute_source_plan(
                {"jobs": [job(CDL, match_terms=["cohort"])], "max_requests": 5,
                 "max_items": 10}, allow_network=True, transport=None, mode="automatic")
        self.assertEqual(result["errors"], [])
        self.assertEqual([url for url, _, _ in opened],
                         ["https://creativedestructionlab.com/robots.txt", FEED[CDL]])
        self.assertTrue(all(agent.startswith("Macondo-public-metadata") for _, agent, _ in opened))
        self.assertAlmostEqual(opened[1][2] - opened[0][2], 30.0, places=6)
        self.assertAlmostEqual(max(sleeps), 30.0, places=6)
        self.assertEqual(result["requests_used"], 2)


class FeedFactTests(unittest.TestCase):
    def baseline(self, **extra):
        transport = transport_for({NYU_HOST: RSS},
                                  headers={"ETag": '"v1"',
                                           "Last-Modified": "Mon, 09 Nov 2026 15:00:00 GMT"})
        return run([job(NYU, match_terms=TERMS, **extra)], transport), transport

    def test_baseline_emits_state_and_relevant_linked_items(self):
        result, _ = self.baseline()
        self.assertEqual(result["status"], "observed")
        self.assertTrue(result["complete"])
        self.assertTrue(result["persistable"])
        self.assertEqual(result["requests_used"], 2)
        state = facts(result, "official_feed_state")
        items = facts(result, "official_feed_item")
        self.assertEqual((len(state), len(items)), (1, 3))
        data = state[0]["data"]
        self.assertEqual(state[0]["source_id"], "feed:program:nyu_launchpad")
        self.assertEqual(state[0]["source_url"], FEED[NYU])
        self.assertEqual((data["items"], data["skipped"], data["matched"]), (6, 2, 3))
        self.assertEqual(data["new_items"], 6)
        self.assertTrue(data["baseline"])
        self.assertEqual(len(data["keys"]), 6)
        self.assertRegex(data["hash"], r"^[0-9a-f]{32}$")
        self.assertEqual(data["registry"], DOCUMENT["registry_version"])
        self.assertEqual(data["etag"], '"v1"')
        self.assertEqual(data["last_modified"], "Mon, 09 Nov 2026 15:00:00 GMT")
        self.assertNotIn("deferred", data)
        self.assertEqual(
            [(row["data"]["title"], row["data"]["published"], row["data"]["matched_in"])
             for row in items],
            [("Summer Launchpad 2026 cohort announced", "2026-11-09", "title"),
             ("Acme Robotics raises a seed round", "2026-11-05", "title"),
             ("Founder spotlight for November", "2026-11-03", "summary")])
        for row in result["observations"]:
            self.assertEqual(row["storage_class"], "linked")
            self.assertEqual(row["tracked_entity"], {"kind": "program", "id": ENTITY})
            self.assertIsNone(row["person_id"])
            self.assertTrue(row["observed_at"])
        self.assertEqual([row["source_url"] for row in items], [
            "https://entrepreneur.nyu.edu/blog/2026/11/09/summer-launchpad-2026-cohort/",
            "https://entrepreneur.nyu.edu/blog/2026/11/05/acme-robotics-seed/",
            "https://entrepreneur.nyu.edu/blog/2026/11/03/founder-spotlight/"])
        for row in items:
            self.assertEqual(row["data"]["seen"], "baseline")
            self.assertEqual(row["data"]["basis"], "relevance_match_not_membership")

    def test_contacts_authors_summaries_and_bodies_never_stored(self):
        transport = transport_for({NYU_HOST: RSS})
        result = run([job(NYU, match_terms=TERMS + ["office hours", "demo day"])], transport)
        titles = {row["data"]["title"] for row in facts(result, "official_feed_item")}
        self.assertIn("Office hours: email or call today", titles)
        self.assertIn("Demo Day recap and campus roundup", titles)
        blob = json.dumps(result["observations"], ensure_ascii=False)
        for forbidden in ("example.invalid", "@", "555", "mailto", "Synthetic Author",
                          "Synthetic Editor", "FULL BODY MARKER", "nine teams", "<", "photo.jpg",
                          "example.org", "http://"):
            self.assertNotIn(forbidden, blob)
        allowed_keys = {"target", "title", "published", "matched_in", "term", "seen", "basis"}
        for row in facts(result, "official_feed_item"):
            self.assertLessEqual(set(row["data"]), allowed_keys)

    def test_whole_phrase_matching_only(self):
        result = run([job(NYU, match_terms=["ann", "launch", "robot"])],
                     transport_for({NYU_HOST: RSS}))
        self.assertEqual(facts(result, "official_feed_item"), [])
        self.assertEqual(facts(result, "official_feed_state")[0]["data"]["matched"], 0)

    def test_without_relevance_terms_only_the_state_fact_is_stored(self):
        result = run([job(NYU)], transport_for({NYU_HOST: RSS}))
        self.assertEqual([row["kind"] for row in result["observations"]], ["official_feed_state"])

    def test_unlinked_automatic_job_stores_state_only(self):
        result = run([job(NYU, linked=False, match_terms=TERMS)], transport_for({NYU_HOST: RSS}))
        self.assertEqual([row["kind"] for row in result["observations"]], ["official_feed_state"])
        self.assertEqual(result["observations"][0]["storage_class"], "unlinked_discovery")
        self.assertEqual(result["observations"][0]["data"]["matched"], 3)

    def test_unlinked_state_facts_fit_the_run_cap_for_all_three_feeds(self):
        transport = transport_for({NYU_HOST: RSS, CDL_HOST: ATOM,
                                   USC_HOST: feed_xml([(1, "News", 2)], USC_HOST)})
        result = run([job(target, linked=False) for target in ALLOWED], transport)
        self.assertEqual(len(result["observations"]), 3)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["requests_used"], 6)

    def test_lookup_returns_matches_without_linkage_and_is_not_persistable(self):
        transport = transport_for({NYU_HOST: RSS})
        result = run([job(NYU, linked=False, match_terms=TERMS)], transport, mode="lookup")
        self.assertFalse(result["persistable"])
        self.assertEqual(result["persistence_mode"], "lookup")
        self.assertEqual(len(facts(result, "official_feed_item")), 3)
        self.assertTrue(all(row["storage_class"] == "unlinked_discovery"
                            for row in result["observations"]))

    def test_lookup_lists_already_seen_matches_and_caps_at_ten(self):
        feed = feed_xml([(n, f"Cohort venture {n}", 1 + n % 20) for n in range(1, 15)])
        first = run([job(CDL, match_terms=["cohort venture"])], transport_for({CDL_HOST: feed}),
                    mode="lookup")
        self.assertEqual(len(facts(first, "official_feed_item")), official_pages.MAX_LOOKUP_ITEMS)
        self.assertEqual(first["status"], "bounded")
        state = facts(first, "official_feed_state")[0]["data"]
        changed = feed_xml([(n, f"Cohort venture {n}", 1 + n % 20) for n in range(1, 4)]
                           + [(99, "Other", 25)])
        again = run([job(CDL, match_terms=["cohort venture"],
                         prior_state={"hash": state["hash"], "keys": state["keys"]})],
                    transport_for({CDL_HOST: changed}), mode="lookup")
        self.assertEqual({row["data"]["seen"] for row in facts(again, "official_feed_item")},
                         {"listed"})

    def test_atom_feed_is_supported(self):
        result = run([job(CDL, match_terms=["Borealis Quantum"])], transport_for({CDL_HOST: ATOM}))
        state = facts(result, "official_feed_state")[0]["data"]
        self.assertEqual((state["items"], state["matched"]), (2, 1))
        item = facts(result, "official_feed_item")[0]["data"]
        self.assertEqual(item["title"], "Graduating ventures from the 2026 cohort")
        self.assertEqual(item["published"], "2026-11-10")
        self.assertEqual(item["matched_in"], "summary")
        blob = json.dumps(result["observations"])
        for forbidden in ("Borealis", "Synthetic Editor", "example.invalid", "FULL BODY"):
            self.assertNotIn(forbidden, blob.replace('"term": "borealis quantum"', ""))


class DiffTests(unittest.TestCase):
    WEEK1 = [(1, "Cohort venture Alpha", 2), (2, "Campus news", 3), (3, "Mentor update", 4)]

    def test_unchanged_feed_emits_nothing(self):
        feed = feed_xml(self.WEEK1)
        first = run([job(CDL, match_terms=["cohort venture"])], transport_for({CDL_HOST: feed}))
        second = run([job(CDL, match_terms=["cohort venture"], prior_state=prior_of(first))],
                     transport_for({CDL_HOST: feed}))
        self.assertEqual(second["observations"], [])
        self.assertEqual(second["status"], "empty")
        self.assertTrue(second["complete"])
        self.assertEqual(second["errors"], [])

    def test_reordered_feed_is_unchanged(self):
        first = run([job(CDL)], transport_for({CDL_HOST: feed_xml(self.WEEK1)}))
        second = run([job(CDL, prior_state=prior_of(first))],
                     transport_for({CDL_HOST: feed_xml(list(reversed(self.WEEK1)))}))
        self.assertEqual(second["observations"], [])

    def test_not_modified_sends_validators_and_emits_nothing(self):
        transport = transport_for({CDL_HOST: SourceResponse("", {"ETag": '"v1"'}, 304)})
        result = run([job(CDL, match_terms=["cohort venture"], etag='"v1"',
                          last_modified="Mon, 09 Nov 2026 15:00:00 GMT")], transport)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["status"], "empty")
        self.assertEqual(result["errors"], [])
        headers = transport.calls[-1][1]
        self.assertEqual(headers["If-None-Match"], '"v1"')
        self.assertEqual(headers["If-Modified-Since"], "Mon, 09 Nov 2026 15:00:00 GMT")
        self.assertEqual(transport.calls[0][1], {})

    def test_new_relevant_item_detected_and_old_items_not_repeated(self):
        first = run([job(CDL, match_terms=["cohort venture"])],
                    transport_for({CDL_HOST: feed_xml(self.WEEK1)}))
        self.assertEqual(len(facts(first, "official_feed_item")), 1)
        week2 = self.WEEK1 + [(4, "Cohort venture Beta joins", 9), (5, "Parking notice", 10)]
        second = run([job(CDL, match_terms=["cohort venture"], prior_state=prior_of(first))],
                     transport_for({CDL_HOST: feed_xml(week2)}))
        state = facts(second, "official_feed_state")[0]["data"]
        self.assertEqual((state["items"], state["new_items"], state["matched"]), (5, 2, 2))
        self.assertNotIn("baseline", state)
        items = facts(second, "official_feed_item")
        self.assertEqual([row["data"]["title"] for row in items], ["Cohort venture Beta joins"])
        self.assertEqual(items[0]["data"]["seen"], "new")
        self.assertEqual(items[0]["data"]["published"], "2026-11-09")
        self.assertEqual(second["status"], "observed")

    def test_same_source_ids_across_runs_so_storage_updates_in_place(self):
        first = run([job(CDL, match_terms=["cohort venture"])],
                    transport_for({CDL_HOST: feed_xml(self.WEEK1)}))
        again = run([job(CDL, match_terms=["cohort venture"])],
                    transport_for({CDL_HOST: feed_xml(self.WEEK1)}))
        self.assertEqual([row["source_id"] for row in first["observations"]],
                         [row["source_id"] for row in again["observations"]])

    def test_title_edit_changes_hash_without_new_items(self):
        first = run([job(CDL, match_terms=["cohort venture"])],
                    transport_for({CDL_HOST: feed_xml(self.WEEK1)}))
        edited = [(1, "Cohort venture Alpha", 2), (2, "Campus news updated", 3),
                  (3, "Mentor update", 4)]
        second = run([job(CDL, match_terms=["cohort venture"], prior_state=prior_of(first))],
                     transport_for({CDL_HOST: feed_xml(edited)}))
        self.assertEqual([row["kind"] for row in second["observations"]], ["official_feed_state"])
        state = second["observations"][0]["data"]
        self.assertEqual(state["new_items"], 0)
        self.assertNotEqual(state["hash"], prior_of(first)["hash"])

    def test_item_cap_defers_and_next_run_resumes_without_loss(self):
        feed = feed_xml([(n, f"Cohort venture {n}", n) for n in range(1, 9)])
        headers = {"ETag": '"v7"'}
        first = run([job(CDL, match_terms=["cohort venture"])],
                    transport_for({CDL_HOST: feed}, headers=headers))
        self.assertEqual(first["status"], "bounded")
        self.assertTrue(first["window_limited"])
        self.assertFalse(first["complete"])
        items = facts(first, "official_feed_item")
        self.assertEqual(len(items), official_pages.MAX_ITEM_FACTS)
        self.assertEqual([row["data"]["title"] for row in items],
                         [f"Cohort venture {n}" for n in (8, 7, 6, 5, 4)])
        state = facts(first, "official_feed_state")[0]["data"]
        self.assertEqual((state["deferred"], len(state["keys"])), (3, 5))
        self.assertNotIn("etag", state)
        second = run([job(CDL, match_terms=["cohort venture"], prior_state=prior_of(first))],
                     transport_for({CDL_HOST: feed}, headers=headers))
        self.assertEqual(second["status"], "observed")
        self.assertEqual([row["data"]["title"] for row in facts(second, "official_feed_item")],
                         [f"Cohort venture {n}" for n in (3, 2, 1)])
        state = facts(second, "official_feed_state")[0]["data"]
        self.assertEqual(len(state["keys"]), 8)
        self.assertNotIn("deferred", state)
        self.assertEqual(state["etag"], '"v7"')
        third = run([job(CDL, match_terms=["cohort venture"], prior_state=prior_of(second))],
                    transport_for({CDL_HOST: feed}, headers=headers))
        self.assertEqual(third["observations"], [])


class BoundsAndFailureTests(unittest.TestCase):
    def test_every_fact_stays_under_the_byte_cap_with_adversarial_input(self):
        feed = feed_xml([(n, "Cohort venture " + "\u636e" * 300, 1 + n % 28)
                         for n in range(1, 41)])
        transport = transport_for({CDL_HOST: feed}, headers={"ETag": '"' + "e" * 78 + '"'})
        result = run([job(CDL, match_terms=["cohort venture"])], transport)
        self.assertEqual(result["errors"], [])
        state = facts(result, "official_feed_state")[0]
        self.assertEqual(state["data"]["items"], official_pages.MAX_ITEMS)
        self.assertTrue(state["data"]["more"])
        self.assertNotIn("keys_truncated", state["data"])
        self.assertEqual(len(facts(result, "official_feed_item")), official_pages.MAX_ITEM_FACTS)
        for row in result["observations"]:
            self.assertLessEqual(size(row), official_pages.SPEC.max_fact_bytes)
            self.assertTrue(row["data"].get("title", "x"))
        self.assertEqual(result["bytes_emitted"], sum(size(row) for row in result["observations"]))

    def test_full_state_fact_keeps_every_key_under_the_cap(self):
        feed = feed_xml([(n, f"Program news headline {n}", 1 + n % 28) for n in range(1, 31)])
        feed = feed.replace("Synthetic Program Feed", "F" * 200)
        headers = {"ETag": '"' + "e" * 78 + '"', "Last-Modified": "Mon, 09 Nov 2026 15:00:00 GMT"}
        long_entity = {"kind": "institution", "id": "i" * 64}
        result = run([job(CDL, tracked_entity=long_entity)],
                     transport_for({CDL_HOST: feed}, headers=headers))
        self.assertEqual(result["errors"], [])
        state = result["observations"][0]
        self.assertLessEqual(size(state), official_pages.SPEC.max_fact_bytes)
        self.assertEqual(len(state["data"]["keys"]), official_pages.MAX_ITEMS)
        self.assertNotIn("keys_truncated", state["data"])
        self.assertEqual(len(set(state["data"]["keys"])), official_pages.MAX_ITEMS)
        second = run([job(CDL, tracked_entity=long_entity, prior_state=prior_of(result))],
                     transport_for({CDL_HOST: feed}, headers=headers))
        self.assertEqual(second["observations"], [])

    def test_non_feed_and_dtd_payloads_fail_closed(self):
        payloads = {
            "html": "<html><body><div>Not a feed</div></body></html>",
            "doctype": '<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaa">]>'
                       "<rss><channel><title>&a;</title></channel></rss>",
            "malformed": "<rss><channel><item>",
            "other_xml": "<sitemapindex></sitemapindex>",
        }
        for name, payload in payloads.items():
            with self.subTest(payload=name):
                result = run([job(CDL, match_terms=["cohort"])],
                             transport_for({CDL_HOST: payload}))
                self.assertEqual(result["observations"], [])
                self.assertEqual(result["errors"][0]["code"], "unexpected_response")
                self.assertEqual(result["cursor"]["next_job"], 0)

    def test_denied_or_rate_limited_feed_stops_without_facts(self):
        for status, headers in ((403, {}), (429, {"Retry-After": "120"}), (301, {}), (500, {})):
            with self.subTest(status=status):
                transport = transport_for({CDL_HOST: SourceResponse("", headers, status)})
                result = run([job(CDL, match_terms=["cohort"])], transport)
                self.assertEqual(result["observations"], [])
                self.assertEqual(result["status"], "failed")
                self.assertFalse(result["complete"])
                self.assertEqual(result["cursor"]["next_job"], 0)
                self.assertEqual(len(transport.calls), 2)
                if status >= 400:
                    self.assertEqual(result["errors"][0]["http_status"], status)
        self.assertEqual(result["errors"][0]["code"], "http_error")

    def test_rate_limit_keeps_earlier_valid_facts_and_backoff_metadata(self):
        transport = transport_for({NYU_HOST: RSS,
                                   CDL_HOST: SourceResponse("", {"Retry-After": "120"}, 429)})
        result = run([job(NYU, match_terms=TERMS), job(CDL)], transport)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["observations"]), 4)
        self.assertEqual(result["errors"][0]["http_status"], 429)
        self.assertEqual(result["errors"][0]["retry_after_seconds"], 120)
        self.assertEqual(result["cursor"]["next_job"], 1)

    def test_request_budget_is_respected(self):
        transport = transport_for({NYU_HOST: RSS})
        result = run([job(NYU, match_terms=TERMS)], transport, max_requests=1)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["status"], "bounded")
        self.assertEqual(len(transport.calls), 1)


class ProtocolTests(unittest.TestCase):
    def test_source_id_is_the_registry_adapter_label_of_every_permitted_target(self):
        self.assertEqual(official_pages.SPEC.name, "program_cohorts")
        self.assertEqual(official_pages.SPEC.identifier_kinds, ("official_page",))
        self.assertEqual({TARGETS[target]["adapter"] for target in ALLOWED}, {"program_cohorts"})
        self.assertEqual({TARGETS[target]["kind"] for target in ALLOWED}, {"program"})

    def test_conforms_to_adapter_contract(self):
        result = assert_adapter_conforms(self, official_pages, job(NYU, match_terms=TERMS),
                                         transport_for({NYU_HOST: RSS}))
        self.assertEqual(result["status"], "observed")
        self.assertEqual(official_pages.SPEC.contract_version, CONTRACT_VERSION)
        self.assertEqual(set(official_pages.SPEC.fact_kinds),
                         {"official_feed_state", "official_feed_item"})

    def test_plan_jobs_is_pure_and_only_for_tracked_entities(self):
        state = {"hash": "a" * 32, "keys": ["0123456789"], "etag": '"v1"',
                 "last_modified": "Mon, 09 Nov 2026 15:00:00 GMT"}
        record = {"id": None, "tracked_entity": {"kind": "program", "id": ENTITY},
                  "official_pages": [CDL, CDL, "bad id", 7, "lab:grasp"],
                  "match_terms": ["Acme Robotics"], "page_state": {CDL: state}}
        jobs = official_pages.plan_jobs(record)
        self.assertEqual([row["target"] for row in jobs], [CDL, "lab:grasp"])
        self.assertEqual(jobs[0]["prior_state"], {"hash": "a" * 32, "keys": ["0123456789"]})
        self.assertEqual(jobs[0]["etag"], '"v1"')
        self.assertEqual(jobs[0]["tracked_entity"], {"kind": "program", "id": ENTITY})
        self.assertTrue(all(row["person_id"] is None and row["source"] == "program_cohorts"
                            for row in jobs))
        self.assertNotIn("prior_state", jobs[1])
        for empty in (None, {}, {"id": "person-1", "official_pages": [CDL],
                                 "tracked_entity": {"kind": "program", "id": ENTITY}},
                      {"official_pages": [CDL]},
                      {"official_pages": [CDL], "tracked_entity": {"kind": "person", "id": "x"}},
                      {"official_pages": "program:cdl",
                       "tracked_entity": {"kind": "program", "id": ENTITY}}):
            self.assertEqual(official_pages.plan_jobs(empty), [])

    def test_planned_job_for_a_held_target_still_never_fetches(self):
        record = {"tracked_entity": {"kind": "lab", "id": ENTITY}, "official_pages": ["lab:grasp"]}
        transport = Mock(side_effect=AssertionError("unexpected IO"))
        result = run(official_pages.plan_jobs(record), transport)
        transport.assert_not_called()
        self.assertEqual(result["errors"][0]["code"], "permission_hold")

    def test_default_execution_is_offline(self):
        transport = Mock(side_effect=AssertionError("unexpected IO"))
        result = execute_source_plan({"jobs": [job(CDL)]}, transport=transport)
        transport.assert_not_called()
        self.assertEqual(result["status"], "planned")

    def test_gate_raises_fixed_codes(self):
        registry = official_pages._load_registry()
        with self.assertRaises(SourceError) as raised:
            official_pages._route(registry, "tto:stanford")
        self.assertEqual(raised.exception.code, "permission_hold")


class ResearchModeTests(unittest.TestCase):
    """Stateless research context: same gate and feed, identity-independent evidence."""

    ITEMS = [(1, "Summer Launchpad opens", 9), (2, "Acme Robotics joins", 8),
             (3, "Unrelated notice", 7), (4, "Summer Launchpad recap", 6)]

    def collect(self, query, *, max_items=10, calls=None, headers=None):
        from scrapers import research_sources
        prepared = official_pages.research_job(query)
        transport = transport_for({CDL_HOST: feed_xml(self.ITEMS)}, calls=calls, headers=headers)
        ctx = research_sources.ResearchContext(
            official_pages.SPEC, prepared, SourceBudget(4, max_items, max_bytes_per_run=16384),
            allow_network=True, transport=transport)
        official_pages.collect(prepared, ctx)
        return ctx

    def test_feed_listing_and_matches_without_identity_or_storage_fields(self):
        calls = []
        ctx = self.collect({"identifier_kind": "official_page", "target": CDL,
                            "match_terms": TERMS}, calls=calls,
                           headers={"Last-Modified": "Wed, 11 Nov 2026 10:00:00 GMT", "ETag": '"abc"'})
        self.assertEqual([url for url, _ in calls],
                         [f"https://{CDL_HOST}/robots.txt", FEED[CDL]])
        self.assertEqual(ctx.observations, [])
        self.assertEqual(ctx.candidates, [])
        state, items = ctx.evidence[0], ctx.evidence[1:]
        self.assertEqual(state["kind"], "official_feed_state")
        self.assertEqual(state["url"], FEED[CDL])
        self.assertEqual((state["data"]["items"], state["data"]["matched"], state["data"]["returned"]),
                         (4, 3, 3))
        self.assertEqual(state["data"]["basis"], "feed_listing_not_program_membership")
        self.assertFalse({"hash", "keys", "new_items", "baseline", "etag"} & state["data"].keys())
        self.assertEqual([item["data"]["title"] for item in items],
                         ["Summer Launchpad opens", "Acme Robotics joins", "Summer Launchpad recap"])
        for item in ctx.evidence:
            self.assertFalse({"person_id", "storage_class", "tracked_entity"} & item.keys())
            self.assertEqual(item["identity_status"], "source_record_not_person_identity")
            self.assertLessEqual(size(item), 1024)
        self.assertEqual(items[0]["data"]["published_at"], "2026-11-09")
        self.assertEqual(items[0]["data"]["basis"], "relevance_match_not_membership")
        self.assertNotIn("Summary", json.dumps(ctx.evidence))

    def test_listing_only_without_terms_and_item_budget_bound(self):
        ctx = self.collect({"identifier_kind": "official_page", "target": CDL})
        self.assertEqual([item["kind"] for item in ctx.evidence], ["official_feed_state"])
        bounded = self.collect({"identifier_kind": "official_page", "target": CDL,
                                "match_terms": TERMS}, max_items=2)
        self.assertEqual(len(bounded.evidence), 2)
        self.assertEqual(bounded.evidence[0]["data"]["returned"], 1)
        self.assertTrue(bounded.window_limited)

    def test_private_or_stored_fields_are_rejected_before_any_request(self):
        from scrapers import research_sources
        base = {"identifier_kind": "official_page", "target": CDL}
        for extra in ({"tracked_entity": {"kind": "program", "id": ENTITY}}, {"person_id": ENTITY},
                      {"prior_state": {"hash": "0" * 32, "keys": []}}, {"etag": '"abc"'},
                      {"match_terms": ["ab"]}, {"target": "program cdl"},
                      {"identifier_kind": "lab_page"}):
            with self.assertRaises(SourceError) as caught:
                official_pages.research_job({**base, **extra})
            self.assertEqual(caught.exception.code, "invalid_job")
        calls = []
        smuggled = {"source": "program_cohorts", "person_id": None, **base,
                    "tracked_entity": {"kind": "program", "id": ENTITY}}
        ctx = research_sources.ResearchContext(
            official_pages.SPEC, smuggled, SourceBudget(4, 10, max_bytes_per_run=16384),
            allow_network=True, transport=transport_for({CDL_HOST: feed_xml(self.ITEMS)}, calls=calls))
        with self.assertRaises(SourceError) as caught:
            official_pages.collect(smuggled, ctx)
        self.assertEqual(caught.exception.code, "invalid_job")
        self.assertEqual(calls, [])

    def test_held_manual_and_lab_targets_fail_closed_in_research_too(self):
        from scrapers import research_sources
        for target in ("tto:stanford", "tto:mit", "lab:grasp", "program:mit_delta_v",
                       "program:startx", "program:unknown_program"):
            calls = []
            prepared = official_pages.research_job({"identifier_kind": "official_page",
                                                    "target": target, "match_terms": TERMS})
            ctx = research_sources.ResearchContext(
                official_pages.SPEC, prepared, SourceBudget(4, 10, max_bytes_per_run=16384),
                allow_network=True, transport=transport_for({}, calls=calls))
            with self.assertRaises(SourceError) as caught:
                official_pages.collect(prepared, ctx)
            self.assertIn(caught.exception.code, {"permission_hold", "unknown_target"}, target)
            self.assertEqual(calls, [])
            self.assertEqual(ctx.evidence, [])

    def test_lookup_mode_output_is_unchanged_by_the_research_branch(self):
        result = run([job(CDL, linked=False, match_terms=TERMS)],
                     transport_for({CDL_HOST: feed_xml(self.ITEMS)}), mode="lookup")
        state = facts(result, "official_feed_state")[0]
        self.assertTrue({"hash", "keys", "new_items", "baseline"} <= state["data"].keys())
        self.assertEqual(state["storage_class"], "unlinked_discovery")
        self.assertIn("published", facts(result, "official_feed_item")[0]["data"])


if __name__ == "__main__":
    unittest.main()

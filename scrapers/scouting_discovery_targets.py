"""Pure, fail-closed official-page registry loading. No fetching or scheduling."""

from __future__ import annotations

import copy
from datetime import date, datetime
import ipaddress
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlsplit

import yaml


REGISTRY_PATH = Path(__file__).resolve().parent / "config/macondo_discovery_targets.yaml"
PRODUCTION_USER_AGENT = "Macondo-public-metadata"
MAX_REGISTRY_BYTES = 524_288
ROOT_FIELDS = {"schema_version", "registry_version", "checked_on", "scope",
               "research", "rules", "hosts", "targets", "handoff"}
TARGET_FIELDS = {"id", "kind", "name", "url", "catalog_source_url", "host",
                 "adapter", "permission_status", "automatic_fetch", "hold_reasons",
                 "route", "preferred_storage_mode", "storage_mode", "page_type",
                 "checked_on", "verification", "robots", "terms", "role_caveats"}
RIGHTS_STATUSES = {"official_feed_no_restrictive_terms_found", "restricted",
                   "no_metadata_grant_in_checked_terms", "privacy_policy_only",
                   "terms_unreachable", "terms_not_found"}
HOLD_REASONS = {"technical_http_denied", "technical_robots_unavailable",
                "technical_oversized_body", "technical_javascript_only",
                "technical_connect_timeout", "http_denied_no_retry",
                "robots_unavailable_manual", "robots_disallow",
                "restrictive_published_terms", "operator_terms_restrictive",
                "terms_not_found_in_checked_page", "terms_checked_no_metadata_grant",
                "terms_checked_privacy_only", "terms_unreachable",
                "official_feed_not_verified"}
FEED_EVIDENCE = {"parsed_xml", "content_type_rss"}


class _UniqueLoader(yaml.SafeLoader):
    pass


def _unique_mapping(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError("Duplicate registry key")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def _host_of(value, *, allow_query=False):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        raise ValueError("Invalid public registry URL")
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.username or parsed.password
            or parsed.port is not None or parsed.fragment
            or not re.fullmatch(r"[a-z0-9.-]+", host) or "." not in host
            or host.endswith((".local", ".internal", ".localhost"))
            or not re.search(r"[a-z]", host)):
        raise ValueError("Invalid public registry URL")
    if parsed.query:
        if not allow_query or dict(parse_qsl(parsed.query, keep_blank_values=True)) != {"format": "rss"}:
            raise ValueError("Unexpected registry URL query")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return host
    raise ValueError("Registry URL must use an official DNS host")


def _texts(value):
    return (isinstance(value, list) and 1 <= len(value) <= 20
            and all(isinstance(x, str) and 0 < len(x) <= 1200 for x in value))


def _validate_route(target):
    route = target["route"]
    if not isinstance(route, dict):
        raise ValueError("Invalid route")
    if route.get("type") == "direct_html":
        if set(route) != {"type"}:
            raise ValueError("Direct HTML route carries no feed evidence")
        return
    if route.get("type") != "rss":
        raise ValueError("Unknown route type")
    expected = {"type", "feed_url", "feed_checked_on", "feed_evidence",
                "feed_content_type", "feed_body_sha256", "feed_entry_count"}
    if set(route) != expected:
        raise ValueError("Invalid RSS route fields")
    if _host_of(route["feed_url"], allow_query=True) != target["host"]:
        raise ValueError("Feed must stay on the target host")
    date.fromisoformat(route["feed_checked_on"])
    if (route["feed_evidence"] not in FEED_EVIDENCE
            or not isinstance(route["feed_content_type"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", route["feed_body_sha256"] or "")
            or (route["feed_entry_count"] is not None
                and type(route["feed_entry_count"]) is not int)):
        raise ValueError("Invalid RSS feed evidence")
    if route["feed_evidence"] == "parsed_xml" and not route["feed_entry_count"]:
        raise ValueError("Parsed feeds must record entries")


def _validate_adapter_smoke(target):
    """Validate dated lookup evidence without granting additional permissions."""
    smoke = target["verification"].get("adapter_smoke")
    if smoke is None:
        return 0
    if (not isinstance(smoke, dict)
            or smoke.get("source") != target["adapter"]
            or smoke.get("identifier_kind") != "official_page"
            or smoke.get("mode") != "lookup" or smoke.get("persistable") is not False
            or smoke.get("feed_root") not in {"rss", "feed"}
            or smoke.get("doctype") is not False
            or type(smoke.get("feed_entry_count")) is not int
            or not 1 <= smoke["feed_entry_count"] <= 1000
            or smoke.get("feed_body_sha256") is not None
            or smoke.get("route_hash_scope") != "historical_research_only_not_measured_by_smoke"
            or smoke.get("sends_directly_timed") is not False
            or not isinstance(smoke.get("timing_caveat"), str)
            or "not directly timed" not in smoke["timing_caveat"]):
        raise ValueError("Invalid adapter smoke evidence or hash/timing provenance")
    if _host_of(smoke.get("feed_url"), allow_query=True) != target["host"]:
        raise ValueError("Adapter smoke feed must stay on the target host")
    # Historical success must survive a later permission hold without authorizing
    # another fetch. Match current route evidence only when it is still RSS.
    if target["route"]["type"] == "rss" and (
            target["route"]["feed_evidence"] != "parsed_xml"
            or smoke["feed_entry_count"] != target["route"]["feed_entry_count"]
            or smoke["feed_url"] != target["route"]["feed_url"]):
        raise ValueError("Adapter smoke and current RSS route disagree")
    checked_at = datetime.fromisoformat(smoke["checked_at"])
    if checked_at.utcoffset() is None or checked_at.date() > date.fromisoformat(target["checked_on"]):
        raise ValueError("Adapter smoke date disagrees with feed evidence")
    for key, maximum in (("facts", 30), ("max_fact_bytes", 2048), ("facts_total_bytes", 61440)):
        if type(smoke.get(key)) is not int or not 1 <= smoke[key] <= maximum:
            raise ValueError("Invalid adapter smoke fact bounds")
    for key in ("contact_pattern_hits", "database_writes", "redirects", "retries", "errors"):
        if type(smoke.get(key)) is not int or smoke[key] != 0:
            raise ValueError("Adapter smoke must remain read-only with no retry")
    requests = smoke.get("requests")
    if (not isinstance(requests, list) or len(requests) != 2
            or any(not isinstance(r, dict) for r in requests)
            or [r.get("path") for r in requests] != [
                "/robots.txt", urlsplit(smoke["feed_url"]).path]):
        raise ValueError("Invalid adapter smoke request ledger")
    for request in requests:
        at = datetime.fromisoformat(request["at"])
        if (at.utcoffset() is None or at.date() != checked_at.date()
                or type(request.get("status")) is not int or request["status"] != 200
                or type(request.get("bytes")) is not int or not 1 <= request["bytes"] <= 1_000_000):
            raise ValueError("Invalid adapter smoke response evidence")
    return len(requests)


def validate_registry(document):
    """Validate policy metadata, never infer permission from public reachability."""
    if (not isinstance(document, dict) or set(document) != ROOT_FIELDS
            or type(document["schema_version"]) is not int
            or document["schema_version"] != 1
            or document["scope"] != "definitions_and_policy_only"):
        raise ValueError("Unsupported discovery registry")
    date.fromisoformat(document["checked_on"])
    rules = document["rules"]
    if (not isinstance(rules, dict)
            or rules.get("production_user_agent") != PRODUCTION_USER_AGENT
            or any(rules.get(k) is not True for k in (
                "recheck_robots_before_fetch", "unknown_rights_block_fetch",
                "no_redirects_or_retries", "no_raw_pages_or_contacts"))):
        raise ValueError("Fail-closed discovery rules are required")
    research = document["research"]
    if (not isinstance(research, dict)
            or research.get("max_total_gets") != 200
            or research.get("max_gets_per_host") != 6
            or type(research.get("actual_gets")) is not int
            or not 0 <= research["actual_gets"] <= 200):
        raise ValueError("Invalid cumulative research budget")
    hosts = document["hosts"]
    if not isinstance(hosts, dict) or not 1 <= len(hosts) <= 120:
        raise ValueError("Bounded host evidence is required")
    requests = 0
    adapter_gets = 0
    for host, evidence in hosts.items():
        if _host_of(evidence["robots_url"]) != host:
            raise ValueError("Mismatched robots host")
        count = evidence.get("requests_used")
        if type(count) is not int or not 0 <= count <= 6:
            raise ValueError("Invalid host request total")
        additional = evidence.get("adapter_smoke_gets")
        cumulative = evidence.get("cumulative_requests")
        if (type(additional) is not int or not 0 <= additional <= 6
                or type(cumulative) is not int or cumulative != count + additional
                or cumulative > 6):
            raise ValueError("Invalid cumulative host adapter budget")
        requests += count
        adapter_gets += additional
    if requests != research["actual_gets"]:
        raise ValueError("Cumulative request totals disagree")
    if (type(research.get("adapter_smoke_gets")) is not int
            or research["adapter_smoke_gets"] != adapter_gets
            or type(research.get("cumulative_official_discovery_gets")) is not int
            or research["cumulative_official_discovery_gets"] != requests + adapter_gets
            or requests + adapter_gets > 200
            or type(research.get("cumulative_max_gets_per_host")) is not int
            or research["cumulative_max_gets_per_host"] != max(
                h["cumulative_requests"] for h in hosts.values())
            or type(research.get("network_after_final_checks")) is not int
            or research.get("network_after_final_checks") != adapter_gets):
        raise ValueError("Historical research and adapter cumulative budgets disagree")
    handoff = document["handoff"]
    if (not isinstance(handoff, dict)
            or handoff.get("lab_pages_discovery") != "disabled_zero_permitted_lab_targets"
            or not isinstance(handoff.get("lab_pages_detail"), str)
            or not isinstance(handoff.get("timing_limitation"), str)
            or "3.05" not in handoff["timing_limitation"]):
        raise ValueError("Handoff must record disabled lab discovery and the timing limitation")
    targets = document["targets"]
    if not isinstance(targets, list) or not 1 <= len(targets) <= 100:
        raise ValueError("Bounded targets are required")
    ids = set()
    smoke_gets_by_host = {}
    for target in targets:
        if not isinstance(target, dict) or set(target) != TARGET_FIELDS:
            raise ValueError("Invalid discovery target fields")
        identifier = target["id"]
        if (not isinstance(identifier, str)
                or not re.fullmatch(r"(lab|program|fellowship|tto):[a-z0-9_]+", identifier)
                or identifier in ids):
            raise ValueError("Invalid or duplicate target ID")
        ids.add(identifier)
        if (target["kind"] not in {"lab", "program", "fellowship", "tech_transfer"}
                or target["adapter"] not in {"lab_pages", "program_cohorts", "tech_transfer"}
                or not isinstance(target["name"], str) or not target["name"]):
            raise ValueError("Invalid target kind or name")
        if _host_of(target["url"]) != target["host"] or target["host"] not in hosts:
            raise ValueError("Mismatched target host")
        _host_of(target["catalog_source_url"])
        date.fromisoformat(target["checked_on"])
        if not _texts(target["role_caveats"]):
            raise ValueError("Role caveats are required")
        if target["preferred_storage_mode"] not in {"on_demand", "weekly_diff"}:
            raise ValueError("Invalid storage preference")
        permission = target["permission_status"]
        if permission not in {"allowed_metadata", "held", "manual"}:
            raise ValueError("Invalid target permission")
        if type(target["automatic_fetch"]) is not bool:
            raise ValueError("Invalid fetch gate")
        robots, terms, verification = target["robots"], target["terms"], target["verification"]
        if (not isinstance(robots, dict) or not isinstance(terms, dict)
                or not isinstance(verification, dict)):
            raise ValueError("Policy evidence is required")
        minimum = robots.get("min_interval_seconds")
        delay = robots.get("applicable_crawl_delay_seconds")
        if (type(minimum) not in (int, float) or not 3 <= minimum <= 86400
                or (delay is not None and (type(delay) not in (int, float)
                                          or not 0 <= delay <= minimum))):
            raise ValueError("Invalid robots spacing")
        if terms.get("rights_status") not in RIGHTS_STATUSES:
            raise ValueError("Unknown rights status")
        if terms.get("url") is not None:
            _host_of(terms["url"], allow_query=False)
        if not isinstance(terms.get("notes"), str) or not terms["notes"].strip():
            raise ValueError("Rights evidence notes are required")
        reasons = target["hold_reasons"]
        if (not isinstance(reasons, list) or any(r not in HOLD_REASONS for r in reasons)
                or len(reasons) != len(set(reasons))):
            raise ValueError("Unknown or duplicated hold reason")
        _validate_route(target)
        smoke_gets_by_host[target["host"]] = smoke_gets_by_host.get(
            target["host"], 0) + _validate_adapter_smoke(target)
        if permission == "allowed_metadata":
            if (target["automatic_fetch"] is not True or reasons != []
                    or target["storage_mode"] != target["preferred_storage_mode"]
                    or target["route"]["type"] != "rss"
                    or terms.get("rights_status") != "official_feed_no_restrictive_terms_found"
                    or robots.get("allowed_for_production_user_agent") is not True
                    or robots.get("evidence_complete") is not True
                    or verification.get("http_status") != 200
                    or verification.get("technical_access") != "public_html"):
                raise ValueError("Automatic fetch lacks a verified official feed route")
        elif (target["automatic_fetch"] is not False
              or target["storage_mode"] != "link_only"
              or not reasons
              or target["route"]["type"] != "direct_html"
              or terms.get("rights_status") == "official_feed_no_restrictive_terms_found"):
            raise ValueError("Held/manual target must remain non-fetchable with evidence codes")
    if any(smoke_gets_by_host.get(host, 0) != evidence["adapter_smoke_gets"]
           for host, evidence in hosts.items()):
        raise ValueError("Adapter smoke ledger and host accounting disagree")
    permitted = handoff.get("permitted_routes")
    expected = {t["id"]: t for t in targets if t["permission_status"] == "allowed_metadata"}
    if (not isinstance(permitted, list) or len(permitted) != len(expected)
            or any(not isinstance(r, dict) for r in permitted)):
        raise ValueError("Handoff permitted routes must match allowed targets")
    for route_summary in permitted:
        target = expected.get(route_summary.get("target_id"))
        if (target is None
                or route_summary.get("feed_url") != target["route"]["feed_url"]
                or route_summary.get("robots_allowed_for_production_user_agent") is not True
                or route_summary.get("feed_evidence") != target["route"]["feed_evidence"]
                or route_summary.get("feed_entry_count") != target["route"]["feed_entry_count"]
                or route_summary.get("adapter_smoke") != target["verification"].get("adapter_smoke")
                or route_summary.get("terms_rights_status") != "official_feed_no_restrictive_terms_found"
                or not route_summary.get("caveats")):
            raise ValueError("Handoff route summary inconsistent with target evidence")
    if any(t["kind"] == "lab" and t["permission_status"] == "allowed_metadata" for t in targets):
        raise ValueError("Handoff declares lab discovery disabled; no lab target may fetch")
    return copy.deepcopy(document)


def load_registry(path=REGISTRY_PATH):
    path = Path(path)
    if (not path.is_absolute() or path.is_symlink() or not path.is_file()
            or path.stat().st_size > MAX_REGISTRY_BYTES):
        raise ValueError("Expected a bounded absolute regular registry file")
    with path.open("rb") as handle:
        raw = handle.read(MAX_REGISTRY_BYTES + 1)
    if len(raw) > MAX_REGISTRY_BYTES:
        raise ValueError("Registry is too large")
    return validate_registry(yaml.load(raw, Loader=_UniqueLoader))


def get_fetchable_target(identifier, *, registry=None):
    """Return only a permission-approved target; do not perform HTTP."""
    data = load_registry() if registry is None else validate_registry(registry)
    for target in data["targets"]:
        if target["id"] == identifier:
            if target["permission_status"] != "allowed_metadata":
                raise ValueError("Discovery target is held or manual")
            return target
    raise ValueError("Unknown discovery target")

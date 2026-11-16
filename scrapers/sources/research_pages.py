"""Permission decisions and evidence builders for on-demand official page reads.

Pure helpers: no HTTP, no file writes, no database. The page read itself is a
single user-initiated native FetchUrl action performed by Factory chat; this
module decides beforehand whether that read is permitted and afterwards turns
the returned page text into temporary, cited research evidence.

Three native route kinds:
- lab_roster_page: names and roles exactly as an official roster page states
  them, with the listing status taken only from the page's own wording.
- program_directory_page: organizations an official program page lists.
  Participation is context, never company formation or a person's membership.
- company_formation_page: quoted first-party founder, incorporation, launch,
  funding or spinout statements with their own confidence label.

Permission authority stays with scrapers/config/macondo_discovery_targets.yaml.
A held target or host is never readable here, and the review overlay
(scrapers/config/stargate_research_routes.yaml) cannot lift a hold. A manual
target whose only recorded gap is the absence of a published reuse grant may
be read once on demand; that is "no restriction found", not a grant, and the
result says so. robots.txt is evaluated for the wildcard group because the
native tool's user agent is not disclosed.

Every kept value must occur verbatim in the page text. Contacts and photos
are dropped, the page text is never returned, and nothing links to a person.

Read times. The native tool reports an address and an HTTP status but no
fetch time, so a read is described by a caller-reported receipt (see
fetch_receipt): the tool's own fields plus the caller's clock around the
call and the start of the research run. The builders check that receipt for
consistency (status 200, the exact permitted page, inside the run, not in the
future, permission valid on the read day). The tool follows server redirects
before anyone can stop it, so a read that ends on any other address, even on
the same host, is refused as evidence: the caller stops, or asks route()
about that exact address and builds only if it is separately permitted. No
permission is inherited across a host. They cannot authenticate it: old page
text with an invented receipt is not detectable here, so making the actual
tool call stays the caller's responsibility. A build without a receipt is an
archive build and earns no read time. Permission dates (robots, terms
review) and read times never date the page's content.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from scrapers import research_freshness
from scrapers import scouting_discovery_targets as discovery

from .registry import SourceError

SCHEMA = "stargate.page_evidence.v1"
OVERLAY_PATH = Path(__file__).resolve().parents[1] / "config" / "stargate_research_routes.yaml"
ROUTE_KINDS = {
    "lab_roster_page": {
        "target_kinds": {"lab", "fellowship"},
        "page_types": {"roster", "staff_directory", "leadership_directory"},
        "builder": "roster_source",
        "fields": ["name", "role_as_stated", "section_as_stated", "listing_status",
                   "status_basis", "profile_url"],
    },
    "program_directory_page": {
        "target_kinds": {"program", "fellowship", "tech_transfer"},
        "page_types": {"cohort_list", "startup_directory"},
        "builder": "directory_source",
        "fields": ["name", "detail_as_stated", "section_as_stated", "basis"],
    },
    "company_formation_page": {
        "target_kinds": None, "page_types": None, "builder": "formation_source",
        "fields": ["company", "claim_type", "quote", "claim_date", "event_date", "stated_by",
                   "people_as_stated", "formation_signal", "formation_confidence",
                   "legal_entity_verified"],
    },
}
CLAIM_TYPES = {"founder_statement", "incorporation", "launch", "funding_announcement",
               "spinout", "program_participation"}
FORMATION_CLAIMS = CLAIM_TYPES - {"program_participation"}
# The date basis an event date stated in a quote may earn. A funding round is
# never a founding date, and a program cohort date has no basis at all.
EVENT_BASIS = {"founder_statement": "formation", "incorporation": "formation",
               "launch": "formation", "spinout": "formation",
               "funding_announcement": "funding"}
PUBLISHERS = {"company", "university", "program", "investor"}
UA_NOTE = ("The native FetchUrl user agent is not disclosed; robots.txt was evaluated for the "
           "wildcard group only and is not proof for the tool's actual user agent.")
AI_NOTE = ("A robots.txt group addressed to named AI agents disallows this path. The native "
           "FetchUrl user agent is not disclosed, so this tool is refused as a precaution. This "
           "is not a wildcard ban and says nothing about other readers or tools.")
STOP = ["login or paywall", "HTTP 401/403/429", "redirect to another host",
        "redirect to another page", "captcha",
        "no retry after a refusal"]
CURRENT_CAVEAT = ("current_as_stated means the page listed the person as current on the read date; "
                  "it is not an employment or enrollment guarantee.")
_RECEIPT_KEYS = {"tool", "effective_url", "status_code", "started_at", "completed_at",
                 "research_started_at"}
_FAILED_READS = {"http_401", "http_403", "http_404", "http_429", "http_error", "timeout",
                 "redirect_off_host", "redirect_off_page", "login_or_paywall", "captcha",
                 "tool_error"}
MAX_PAGE_CHARS = 400_000
MAX_ROWS = 60
MAX_CLAIMS = 10
MAX_EVIDENCE_CHARS = 11_000
_SOFT_REASONS = {"terms_not_found_in_checked_page", "terms_checked_no_metadata_grant",
                 "terms_checked_privacy_only"}
_BASIS = {
    "terms_not_found": "no_published_terms_found_not_a_grant",
    "no_metadata_grant_in_checked_terms": "terms_reviewed_no_grant_and_no_automation_ban",
    "privacy_policy_only": "privacy_policy_only_no_reuse_terms_found",
    "official_feed_no_restrictive_terms_found": "registry_allowed_host_no_restrictive_terms_found",
}
# A full-site Disallow addressed to these agents is a published signal against
# automated AI reads, and the native tool cannot show it is a different agent.
_AI_AGENTS = {"gptbot", "chatgpt-user", "oai-searchbot", "claudebot", "claude-web",
              "anthropic-ai", "ccbot", "google-extended", "perplexitybot", "bytespider",
              "amazonbot", "applebot-extended", "cohere-ai", "diffbot", "meta-externalagent"}
_NEWS_PATH = re.compile(r"(?i)/(?:news|blog|press|stories|story|articles?|events?|announcements?)(?:/|$)")
_EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
_PHONE = re.compile(r"(?<!\w)(?:\+?1[-.\s]?)?\(?[2-9]\d{2}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\w)"
                    r"|\+\d{1,3}(?:[ .()-]*\d){7,12}(?!\d)")
_CONTACT_WORD = re.compile(r"(?i)mailto:|tel:|https?://")
_CONTACT_KEY = re.compile(r"(?i)email|phone|address|photo|image|avatar|headshot|bio|contact")
_PERSON = re.compile(r"[^\W\d_][^\d@/\\|<>\[\]{}()=:;!?#*_]{1,79}")
_FORMER = re.compile(r"(?i)\b(?:alumni|alumnus|alumna|alumnae|former(?:ly)?|past|emerit\w*)\b")
_CURRENT = re.compile(r"(?i)\bcurrent(?:ly)?\b")
_HEADING = re.compile(r"^[ \t]*#{1,6}[ \t]+(.+)$", re.M)
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_INLINE_LINK = re.compile(r'\[([^\[\]]*)\]\([^()\s]*(?:\s+"[^"]*")?\)')
# One listing entry: a link alone on its line(s), optionally a list item or a
# linked heading; the link text may wrap an image and continue on later lines.
_ENTRY = re.compile(
    r'^[ \t]*(?:[-*+][ \t]+)?(?:#{1,6}[ \t]+)?\[((?:!\[[^\]]*\]\([^)]*\)|[^\[\]]){1,600}?)\]'
    r'\((https?://[^)\s]+)(?:\s+"[^"]*")?\)[ \t]*$', re.M)
_UNESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!&|~>$ ])")
_CACHE: dict = {}


def _fail(code, **metadata):
    raise SourceError(code, **metadata)


def _norm(value):
    """Visible text of FetchUrl markdown: images gone, links reduced to their text."""
    text = _INLINE_LINK.sub(r"\1", _IMAGE.sub("", str(value))).replace("**", "")
    return " ".join(_UNESCAPE.sub(r"\1", text).split())


def _has_contact(value):
    return bool(_EMAIL.search(value) or _PHONE.search(value) or _CONTACT_WORD.search(value))


def _stamp(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        _fail("invalid_checked_at")
    if parsed.tzinfo is None:
        _fail("invalid_checked_at")
    return parsed


def _day(value):
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _https(url):
    parsed = urlsplit(url) if isinstance(url, str) else None
    if (parsed is None or parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.port not in (None, 443) or len(url) > 500
            or re.search(r"[\s<>\"\\]", url)
            or re.search(r"(?i)(?:key|token|secret|password|signature|email|phone)=", parsed.query)):
        _fail("unapproved_url")
    return parsed


def load_overlay(path=None, registry=None):
    """Validated review overlay. It may confirm a manual target, never a held one."""
    try:
        document = yaml.safe_load((path or OVERLAY_PATH).read_text(encoding="utf-8"))
        reviews = {row["target"]: row for row in document["reviews"]}
        valid = (document["schema_version"] == 1 and len(reviews) == len(document["reviews"])
                 and type(document["robots_max_age_days"]) is int
                 and type(document["review_max_age_days"]) is int
                 and type(document["max_reads_per_host"]) is int
                 and 1 <= document["max_reads_per_host"] <= 6
                 and all(isinstance(host, str) for host in document["blocked_hosts"]))
    except Exception:
        _fail("overlay_invalid")
    if not valid:
        _fail("overlay_invalid")
    targets = (registry or _registry())["targets"]
    for target_id, review in reviews.items():
        row = targets.get(target_id)
        if row is None or set(review) - {"target", "url", "reviewed_on", "decision", "robots",
                                         "terms", "note"}:
            _fail("overlay_invalid")
        if row["permission_status"] != "manual":
            # Holds end only through the registry authority, never through a review note.
            _fail("overlay_cannot_change_registry_permission", target=target_id)
        if review.get("decision") not in {"native_read_ok", "needs_review"}:
            _fail("overlay_invalid")
        _https(review.get("url"))
        _day(review.get("reviewed_on"))
    document["reviews"] = reviews
    return document


def _registry(path=None):
    path = path or discovery.REGISTRY_PATH
    try:
        stat = path.stat()
        stamp = (str(path), stat.st_mtime_ns, stat.st_size)
        if _CACHE.get("registry", (None,))[0] != stamp:
            document = discovery.load_registry(path)
            _CACHE["registry"] = (stamp, {
                "version": str(document["registry_version"]),
                "targets": {row["id"]: row for row in document["targets"]},
                "hosts": document["hosts"]})
    except Exception:
        # The validator's rules stand; any rejection blocks every decision.
        _fail("registry_invalid")
    return _CACHE["registry"][1]


def robots_decision(robots_text, url, *, status=200):
    """Wildcard-group robots verdict for one exact URL (longest match, Allow wins ties)."""
    parsed = _https(url)
    path = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
    result = {"allowed": False, "basis": "robots_unavailable", "agent_group": "*",
              "matched_rule": None, "crawl_delay_seconds": None, "http_status": status,
              "user_agent_note": UA_NOTE}
    if status in (404, 410):
        return {**result, "allowed": True, "basis": "no_robots_file"}
    if status != 200 or not isinstance(robots_text, str) or len(robots_text) > 500_000:
        return result
    groups, agents, rules, open_agents = [], [], [], True
    for raw in robots_text.splitlines():
        line = _UNESCAPE.sub(r"\1", raw.split("#", 1)[0]).strip()
        field, _, value = line.partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if not open_agents:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
            open_agents = True
        elif field in {"allow", "disallow", "crawl-delay"} and agents:
            rules.append((field, value))
            open_agents = False
    groups.append((agents, rules))

    def verdict(selected):
        best = None
        for field, value in selected:
            if field == "crawl-delay" or not value:
                continue
            pattern = "".join(".*" if char == "*" else re.escape(char) for char in value.rstrip("$"))
            if re.match(pattern + ("$" if value.endswith("$") else ""), path):
                rank = (len(value), field == "allow")
                if best is None or rank > best[0]:
                    best = (rank, field, value)
        return best

    for names, selected in groups:
        if _AI_AGENTS & set(names):
            hit = verdict(selected)
            if hit and hit[1] == "disallow":
                return {**result, "basis": "ai_agent_disallowed", "agent_group": sorted(
                    _AI_AGENTS & set(names))[0], "matched_rule": "Disallow: " + hit[2],
                    "user_agent_note": AI_NOTE}
    wildcard = [rule for names, selected in groups if "*" in names for rule in selected]
    for field, value in wildcard:
        if field == "crawl-delay" and re.fullmatch(r"\d{1,4}(?:\.\d{1,3})?", value):
            result["crawl_delay_seconds"] = float(value)
    hit = verdict(wildcard)
    if hit and hit[1] == "disallow":
        return {**result, "basis": "robots_wildcard_group", "matched_rule": "Disallow: " + hit[2]}
    return {**result, "allowed": True, "basis": "robots_wildcard_group",
            "matched_rule": "Allow: " + hit[2] if hit else None}


def route(kind, target=None, *, url=None, robots=None, today=None, registry=None, overlay=None):
    """Decide whether one native page read is permitted. Makes no request.

    target: discovery registry id, or None for an unregistered page given by url.
    robots: {"status", "text", "checked_at"} from a fresh native robots.txt read.
    Returns a decision: native_read_ok, gateway_feed, robots_first, needs_review,
    robots_disallowed, held or blocked_host. Only native_read_ok carries a read step.
    """
    if kind not in ROUTE_KINDS:
        _fail("unsupported_route_kind")
    registry = registry or _registry()
    overlay = overlay or load_overlay(registry=registry)
    today = _day(today or date.today())
    row = None
    if target is not None:
        row = registry["targets"].get(target) if isinstance(target, str) else None
        if row is None:
            _fail("unknown_target")
        url = url or row["url"]
    parsed = _https(url)
    host = parsed.hostname.lower()
    if row is not None and host != row["host"]:
        _fail("url_host_mismatch")
    decision = {"schema": SCHEMA, "route_kind": kind, "target": target, "url": url, "host": host,
                "decision": "needs_review", "reasons": [], "steps": [],
                "registry_version": registry["version"], "decided_on": today.isoformat(),
                "execution": "native", "gateway_fetch": False,
                "persistence_mode": "research", "persistable": False}

    def done(name, *reasons, **extra):
        return {**decision, "decision": name, "reasons": list(reasons), **extra}

    if any(host == blocked or host.endswith("." + blocked) for blocked in overlay["blocked_hosts"]):
        return done("blocked_host", "host_on_standing_hold_list")
    # A hold on any registered page of a host covers the whole host.
    held = [item for item in registry["targets"].values()
            if item["host"] == host and item["permission_status"] == "held"]
    if held:
        return done("held", *sorted({reason for item in held for reason in item["hold_reasons"]}))
    rule = ROUTE_KINDS[kind]
    if kind == "lab_roster_page" and _NEWS_PATH.search(parsed.path):
        return done("needs_review", "news_page_is_not_a_roster")
    review = overlay["reviews"].get(target) if target else None
    if review is not None and (review["url"] != url or (
            today - _day(review["reviewed_on"])).days > overlay["review_max_age_days"]
            or _day(review["reviewed_on"]) > today):
        review = None
    basis, interval, caveats = "unregistered_host_site_terms_not_reviewed", 3.05, []
    if row is not None:
        if rule["target_kinds"] and (row["kind"] not in rule["target_kinds"] or (
                url == row["url"] and row["page_type"] not in rule["page_types"])):
            return done("needs_review", "target_is_not_this_route_kind")
        interval = max(interval, float(row["robots"].get("min_interval_seconds") or 0))
        caveats = list(row.get("role_caveats") or [])
        basis = _BASIS.get(row["terms"]["rights_status"], "rights_status_unclear")
        if row["permission_status"] == "allowed_metadata":
            if url == row["url"] or url == row["route"].get("feed_url"):
                return done("gateway_feed", "use_registered_feed_adapter", gateway={
                    "source": "program_cohorts", "identifier_kind": "official_page",
                    "target": target})
        elif row["permission_status"] != "manual":
            return done("held", "unknown_permission_status")
        else:
            hard = sorted(set(row["hold_reasons"]) - _SOFT_REASONS)
            reviewed = review is not None and review["decision"] == "native_read_ok"
            if (hard or row["kind"] == "tech_transfer") and not reviewed:
                return done("needs_review", *(hard or ["tech_transfer_requires_dated_review"]))
            if review is not None and review["decision"] != "native_read_ok":
                return done("needs_review", "review_overlay_withholds_read")
            if reviewed:
                basis = "reviewed_" + str(review["reviewed_on"]) + "_" + basis
    max_age = overlay["robots_max_age_days"]
    saved = registry["hosts"].get(host) if row is not None else None
    verdict = None
    if robots is not None:
        if not isinstance(robots, dict) or set(robots) != {"status", "text", "checked_at"}:
            _fail("invalid_robots_proof")
        # Local calendar day, like today: a UTC date is a day ahead in the evening.
        checked = _stamp(robots["checked_at"]).astimezone().date()
        if not 0 <= (today - checked).days <= max_age:
            _fail("invalid_robots_proof")
        verdict = {**robots_decision(robots["text"], url, status=robots["status"]),
                   "proof": "native_robots_read", "checked_on": checked.isoformat()}
    elif (review is not None and isinstance(review.get("robots"), dict)
          and 0 <= (today - _day(review["robots"]["checked_on"])).days <= max_age):
        saved_review = review["robots"]
        verdict = {"allowed": saved_review["allowed_for_wildcard"] is True,
                   "basis": saved_review["basis"], "agent_group": "*", "matched_rule": None,
                   "crawl_delay_seconds": saved_review.get("crawl_delay_seconds"),
                   "http_status": saved_review["status"], "user_agent_note": UA_NOTE,
                   "proof": "review_overlay", "checked_on": str(saved_review["checked_on"])}
    elif (isinstance(saved, dict) and saved.get("evidence_complete") is True
          and saved.get("interpretation") == "published"
          and 0 <= (today - _day(saved["checked_on"])).days <= max_age):
        verdict = {**robots_decision("\n".join(saved["directives"]), url,
                                     status=saved["http_status"]),
                   "proof": "saved_registry_directives", "checked_on": str(saved["checked_on"])}
    if verdict is None:
        return done("robots_first", "current_robots_proof_required", steps=[
            {"tool": "FetchUrl", "url": f"https://{host}/robots.txt",
             "purpose": "robots.txt for this host, then call route() again with the result"}])
    if not verdict["allowed"]:
        return done("robots_disallowed", verdict["basis"], robots=verdict)
    interval = max(interval, float(verdict["crawl_delay_seconds"] or 0))
    # Permission age only: the last day this decision may back a read. It says
    # nothing about how current the page content is.
    through = _day(verdict["checked_on"]) + timedelta(days=max_age)
    if review is not None:
        through = min(through, _day(review["reviewed_on"])
                      + timedelta(days=overlay["review_max_age_days"]))
    return done(
        "native_read_ok", permission_basis=basis, robots=verdict,
        permission_valid_through=through.isoformat(),
        min_interval_seconds=interval, max_reads_per_host=overlay["max_reads_per_host"],
        steps=[{"tool": "FetchUrl", "url": url, "purpose": rule["builder"]}],
        stop_conditions=list(STOP), role_caveats=caveats,
        conditions=["one user-initiated read of this exact URL", "cited facts only",
                    "no contacts, photos, biographies or page copy",
                    "no database record and no identity link"])


def research_plan(kind, query, *, today=None, freshness=None):
    """Gateway entry for an explicit fetch of a native route: plan only, no request.

    query: {"identifier_kind": "discovery_target", "target": id or {"target_id", "url"?}}
    or {"identifier_kind": "public_url", "target": "https://..."}.
    freshness: the request's shared freshness policy. It is echoed in a
    not_executed freshness block so the caller can hand the same policy to the
    builder; a plan never counts as a read.
    """
    if kind not in ROUTE_KINDS:
        _fail("unsupported_route_kind")
    blank = _assess(freshness, "not_executed", {"basis": "none"}, None, [],
                    research_freshness.DEFAULT_BASES.get(kind), "unknown",
                    ["No page was read: a permission decision or plan is not a read."])
    if not isinstance(query, dict) or set(query) != {"identifier_kind", "target"}:
        _fail("unsupported_research_query")
    target = query["target"]
    if query["identifier_kind"] == "discovery_target":
        target = {"target_id": target} if isinstance(target, str) else target
        if (not isinstance(target, dict) or set(target) - {"target_id", "url"}
                or not isinstance(target.get("target_id"), str)):
            _fail("unsupported_research_query")
        decision = route(kind, target["target_id"], url=target.get("url"), today=today)
    elif query["identifier_kind"] == "public_url" and isinstance(target, str):
        decision = route(kind, url=target, today=today)
    else:
        _fail("unsupported_research_query")
    ready = decision["decision"] in {"native_read_ok", "robots_first"}
    plan = {**decision, "status": "requires_native_tools" if ready else "not_permitted",
            "freshness": blank}
    if decision["decision"] == "native_read_ok":
        plan["read_recipe"] = {
            "receipt": "scrapers.sources.research_pages.fetch_receipt",
            "receipt_fields": sorted(_RECEIPT_KEYS),
            "builder": "scrapers.sources.research_pages." + ROUTE_KINDS[kind]["builder"],
            "builder_arguments": ["read_receipt", "freshness", "page_updated"],
            "instructions": [
                "Record research_started_at when the request begins, started_at just before "
                "the FetchUrl call and completed_at when it returns, as UTC timestamps from the "
                "caller's clock. The tool reports no fetch time.",
                "Pass the tool result to fetch_receipt, then give the builder that receipt as "
                "read_receipt together with this freshness policy.",
                "Read on or before permission_valid_through; after that day, decide again.",
                "The permission covers this exact URL only. If the tool reports any other "
                "final address, stop and do not use the text; it may be used only after "
                "route() separately permits that exact address.",
                "Without a receipt the builder makes an archive build that cannot support a "
                "current finding. A refused or failed read is recorded with unavailable_source; "
                "an earlier snapshot never stands in for it."]}
    return plan


def native_routes():
    """Inventory rows for the gateway's list_routes(); never runtime health."""
    return [{
        "source": kind, "execution": "native", "gateway_fetch": False, "tools": ["FetchUrl"],
        "identifier_kinds": ["discovery_target", "public_url"],
        "query_fields": ["identifier_kind", "target"],
        "structured_targets": {"discovery_target": {"required": ["target_id"], "optional": ["url"]}},
        "plan": "scrapers.sources.research_pages.research_plan",
        "permission_check": "scrapers.sources.research_pages.route",
        "evidence_builder": "scrapers.sources.research_pages." + rule["builder"],
        "read_receipt": "scrapers.sources.research_pages.fetch_receipt",
        "evidence_fields": list(rule["fields"]),
        "support_status": "supported", "readiness": "unverified",
        "limitations": [
            "One permitted page per read; never a complete or worldwide roster.",
            "Held targets and standing-hold hosts are refused; a review overlay cannot lift them.",
            "Absence of a published restriction is not a reuse grant. " + UA_NOTE,
            "Values are as stated on the page on the checked date; no identity or membership inference.",
            "A read time is a caller-reported receipt around the native call, not proof of the "
            "read; without a receipt the result is an archive build with no read time.",
        ],
    } for kind, rule in ROUTE_KINDS.items()]


def listing_rows(page_text, *, limit=400):
    """Entries of a FetchUrl markdown listing under its headings.

    A convenience parser for pages whose entries are a link on its own line
    ("[Label](link)", also as a list item, a linked heading, or wrapping an
    image with the label and a detail on following lines), with the detail
    otherwise taken from the next text line. Its rows still pass the verbatim
    guards of the evidence builders and it never decides who belongs on a
    roster: the researcher selects rows, for example by link pattern.
    """
    if not isinstance(page_text, str) or len(page_text) > MAX_PAGE_CHARS:
        _fail("invalid_page_text")
    entries = list(_ENTRY.finditer(page_text))
    spans = [(entry.start(), entry.end()) for entry in entries]
    marks = [(entry.start(), "entry", entry) for entry in entries]
    marks += [(heading.start(), "heading", heading) for heading in _HEADING.finditer(page_text)
              if not any(start <= heading.start() < end for start, end in spans)]
    rows, section = [], None
    for _, kind, match in sorted(marks, key=lambda mark: mark[0]):
        if kind == "heading":
            section = _norm(match.group(1).split("[", 1)[0]).strip("* ") or None
            continue
        parts = [_norm(part).strip("\\*_ ") for part in _IMAGE.sub("", match.group(1)).split("\n")]
        parts = [part for part in parts if part]
        if not parts:
            continue
        detail = parts[1][:300] if len(parts) > 1 else None
        if detail is None:
            for following in page_text[match.end():match.end() + 600].split("\n")[1:4]:
                following = following.strip()
                if not following:
                    continue
                # A following list item is a sibling entry, never this entry's detail.
                if (not following.startswith(("!", "|", "#", "- ", "* ", "+ "))
                        and "](" not in following
                        and re.search(r"[^\W\d_]{2}|^\d{4}$", following)):
                    detail = _norm(following)[:300]
                break
        rows.append({"label": parts[0][:200], "detail_as_stated": detail,
                     "section_as_stated": section, "link": match.group(2)})
        if len(rows) >= limit:
            break
    return rows


def fetch_receipt(fetch_result, *, started_at, completed_at, research_started_at):
    """Caller-reported receipt for one native FetchUrl call. Not proof of a read.

    fetch_result is the tool's own result ({effectiveUrl, metadata: {statusCode}}).
    The tool reports no fetch time, so the three times are the caller's clock:
    when this research run began and when this call started and returned.
    """
    metadata = fetch_result.get("metadata") if isinstance(fetch_result, dict) else None
    if not isinstance(metadata, dict):
        _fail("invalid_read_receipt")
    return {"tool": "FetchUrl", "effective_url": fetch_result.get("effectiveUrl"),
            "status_code": metadata.get("statusCode"), "started_at": started_at,
            "completed_at": completed_at, "research_started_at": research_started_at}


def _page_key(url):
    """Exact-page identity. Only host case, the default port, an empty root path
    and the fragment are ignored; a trailing slash or a query is a different page."""
    parsed = _https(url)
    return parsed.hostname.lower(), parsed.path or "/", parsed.query


def _receipt(decision, receipt, checked_at, now):
    if (not isinstance(receipt, dict) or set(receipt) != _RECEIPT_KEYS
            or receipt["tool"] != "FetchUrl"):
        _fail("invalid_read_receipt")
    if type(receipt["status_code"]) is not int or receipt["status_code"] != 200:
        _fail("read_not_ok")
    if _https(receipt["effective_url"]).hostname.lower() != decision["host"]:
        _fail("read_left_permitted_host")
    # Permission is for one exact page, never the whole host: another path can
    # have its own robots rule, terms review or hold.
    if _page_key(receipt["effective_url"]) != _page_key(decision["url"]):
        _fail("read_left_permitted_page")
    run, started, completed = (_machine(receipt[key], "invalid_read_receipt") for key in (
        "research_started_at", "started_at", "completed_at"))
    if not run <= started <= completed <= (now or datetime.now(timezone.utc)):
        _fail("read_outside_research_run")
    through = decision.get("permission_valid_through")
    # Local calendar days, like decided_on; a run may cross midnight.
    if through is None or not (_day(decision["decided_on"]) <= started.astimezone().date()
                               <= _day(through)):
        _fail("permission_not_valid_at_read")
    if checked_at is not None and _stamp(checked_at) != completed:
        _fail("invalid_checked_at")
    return receipt["completed_at"], {
        "basis": "caller_reported_native_read", "status_code": 200,
        "effective_url": receipt["effective_url"],
        **{key: receipt[key] for key in ("research_started_at", "started_at", "completed_at")}}


def _page(page_text, decision, kind, checked_at, receipt=None, now=None):
    if (not isinstance(decision, dict) or decision.get("schema") != SCHEMA
            or decision.get("decision") != "native_read_ok" or decision.get("route_kind") != kind):
        _fail("read_not_permitted")
    if not isinstance(page_text, str) or not page_text.strip() or len(page_text) > MAX_PAGE_CHARS:
        _fail("invalid_page_text")
    # Without a receipt this is an archive build from a bare caller date.
    read = {"basis": "none"}
    if receipt is not None:
        checked_at, read = _receipt(decision, receipt, checked_at, now)
    if _stamp(checked_at).astimezone().date() < _day(decision["decided_on"]):
        _fail("invalid_checked_at")
    return (_norm(page_text), hashlib.sha256(page_text.encode("utf-8")).hexdigest(),
            checked_at, read)


def _stated(value, page, limit, code):
    """A page value kept only if short, contact-free and verbatim in the page."""
    text = " ".join(str(value).split()) if isinstance(value, str) else ""
    if not text or len(text) > limit or text not in page:
        _fail(code)
    return text


def _title(value):
    text = " ".join(str(value or "").split())
    if not text or len(text) > 200 or _has_contact(text):
        _fail("invalid_title")
    return text


def _machine(value, code):
    """A caller clock reading in the shared timestamp form (ISO, "T", explicit zone)."""
    item = research_freshness.date_observation("activity", "time", value)
    if item is None or item["precision"] != "timestamp":
        _fail(code)
    return _stamp(value)


def _dated(basis, field, value, checked_at, code):
    """A date kept at its own precision (year, month, day), never later than the read day."""
    item = research_freshness.date_observation(
        basis, field, value if type(value) is int else str(value))
    if item is None or research_freshness.evaluate_window([item], {
            "date_basis": basis, "until": _stamp(checked_at).date().isoformat()}) == "outside":
        _fail(code)
    return item


def _updated(page_updated, page, checked_at, lines, observations):
    """Optional {"quote", "value"}: the page's own last-updated note, verbatim, and its date."""
    if page_updated is None:
        return
    if not isinstance(page_updated, dict) or set(page_updated) != {"quote", "value"}:
        _fail("invalid_page_updated")
    quote = _stated(page_updated["quote"], page, 200, "quote_not_on_page")
    if _has_contact(quote):
        _fail("contact_in_quote")
    item = _dated("provider_update", "page_last_updated_as_stated", page_updated["value"],
                  checked_at, "invalid_page_updated")
    if item["value"][:4] not in quote:
        _fail("invalid_page_updated")
    lines.append(f'Page\'s own update note: "{quote}" (recorded as {item["value"]}, '
                 f'{item["precision"]} precision).')
    observations.append(item)


def _assess(policy, status, read, checked_at, observations, basis, coverage, limitations):
    try:
        policy = research_freshness.normalize_policy(policy)
    except (ValueError, TypeError):
        _fail("invalid_freshness_policy")
    try:
        return research_freshness.build_freshness(
            retrieval_status=status, retrieval_basis=read["basis"],
            response_checked_at=checked_at, content_retrieved_at=read.get("completed_at"),
            policy=policy, date_observations=observations, coverage=coverage,
            limitations=limitations, default_basis=basis)
    except ValueError:
        _fail("invalid_freshness")


def _result(kind, decision, checked_at, digest, chars, rows, dropped, limitations, source, read):
    return {"schema": SCHEMA, "route_kind": kind, "target": decision["target"],
            "url": decision["url"], "checked_at": checked_at, "read": read,
            "freshness": source["freshness"], "page_sha256": digest,
            "page_chars": chars, "persistence_mode": "research", "persistable": False,
            "identity_status": "page_statement_not_person_identity",
            "permission_basis": decision["permission_basis"], "robots": decision["robots"],
            "rows": rows, "dropped": dropped, "limitations": limitations,
            "export_source": source}


def _export(decision, source_id, title, lines, checked_at, published_at, partial, what, read,
            policy, observations):
    if not isinstance(source_id, str) or not re.fullmatch(r"S[1-9]\d{0,5}", source_id):
        _fail("invalid_source_id")
    evidence, kept = [], 0
    for line in lines:
        if kept + len(line) + 1 > MAX_EVIDENCE_CHARS:
            partial = True
            evidence.append("[Further selected rows omitted to keep this evidence bounded.]")
            break
        evidence.append(line)
        kept += len(line) + 1
    robots = decision["robots"]
    reported = read["basis"] != "none"
    notes = (["The read time is the caller's clock around a native FetchUrl call: a "
              "caller-reported receipt, not proof of the read."] if reported else
             ["No read receipt was supplied: an archive build from a bare caller date, not a "
              "current-run read."])
    notes.append("A read time does not date the page's content, and permission dates (robots, "
                 "terms review) are not content dates.")
    if not any(item["basis"] == "provider_update" for item in observations):
        notes.append("The page's own last-updated date was not recorded.")
    # A bare caller date earns no source clock: both times stay empty.
    fresh = _assess(policy, "native_reported" if reported else "unverified", read,
                    checked_at if reported else None, observations,
                    research_freshness.DEFAULT_BASES.get(decision["route_kind"]),
                    "truncated" if partial else "bounded", notes)
    return {
        "freshness": fresh,
        "id": source_id, "title": title[:500], "url": decision["url"],
        "status": "partial" if partial else "retrieved", "content_kind": "web_page",
        "evidence": "\n".join(evidence), "checked_at": checked_at, "published_at": published_at,
        "provenance": (
            ("One user-initiated native FetchUrl read of an official page in this research run, "
             "reported by the caller with the tool's status and address and the caller's own "
             "clock. That is a caller-reported receipt, not proof of the read. " if reported else
             "Built from supplied page text with no read receipt: an archive build, not "
             "current-run evidence of a native read. ")
            + f"{what} Permission basis: {decision['permission_basis']} (no restriction found is "
            f"not a reuse grant). Robots: {robots['basis']}, proof {robots['proof']} dated "
            f"{robots['checked_on']}; permission dates are not content dates. {UA_NOTE} Contacts "
            "and photos were not kept and the page was not saved. Not a verified identity and "
            "not a database record."),
        "tool": {"name": "FetchUrl", "version": None,
                 "status": "available" if reported else "unverified",
                 "checked_at": checked_at, "support_status": "supported"},
    }


def unavailable_source(decision, *, source_id, title, checked_at, reason, attempted, freshness=None,
                       now=None):
    """Bundle source row for a page that was refused or could not be read.

    attempted: whether a native call was actually made and failed. The row has
    no evidence, so it cannot support a finding, and no earlier snapshot stands
    in for it.
    """
    if (not isinstance(decision, dict) or decision.get("schema") != SCHEMA
            or not isinstance(source_id, str) or not re.fullmatch(r"S[1-9]\d{0,5}", source_id)
            or type(attempted) is not bool):
        _fail("invalid_unavailable_source")
    name = decision["decision"]
    if attempted:
        valid = reason in _FAILED_READS and name in {"native_read_ok", "robots_first"}
    else:
        valid = reason == ("not_attempted" if name == "native_read_ok" else name)
    if not valid:
        _fail("invalid_unavailable_source")
    if _machine(checked_at, "invalid_checked_at") > (now or datetime.now(timezone.utc)):
        _fail("invalid_checked_at")
    detail = ", ".join(decision["reasons"])
    return {
        "freshness": _assess(
            freshness, "attempt_failed" if attempted else "not_executed", {"basis": "none"},
            checked_at if attempted else None, [], None, "unknown",
            ["No evidence was retrieved; unknown, not negative evidence."]),
        "id": source_id, "title": _title(title), "url": decision["url"], "status": "unavailable",
        "content_kind": "web_page", "evidence": None, "checked_at": checked_at,
        "published_at": None,
        "provenance": (
            ("A native read was attempted and failed" if attempted else "No read was made")
            + f": {reason}" + (f" ({detail})" if detail else "") + ". No evidence was retrieved "
            "and no earlier snapshot was substituted. Unknown, not negative evidence."),
        "tool": {"name": "FetchUrl", "version": None,
                 "status": "unavailable" if attempted else "unverified",
                 "checked_at": checked_at, "support_status": "supported"},
    }


def _rows(rows, allowed):
    if not isinstance(rows, list) or not rows:
        _fail("no_rows_selected")
    for row in rows:
        if not isinstance(row, dict) or any(_CONTACT_KEY.search(str(key)) for key in row):
            _fail("contact_or_photo_field_rejected")
        if set(row) - allowed:
            _fail("unsupported_row_field")
    return rows


def _section_status(section, role):
    for label, text in (("section", section), ("role", role)):
        if text and _FORMER.search(text):
            return "alumni_or_former_as_stated", label + "_wording"
    if section and _CURRENT.search(section):
        return "current_as_stated", "section_wording"
    return "not_stated", "page_does_not_say_current_or_former"


def roster_source(page_text, rows, *, decision, source_id, lab_name, page_title, checked_at=None,
                  read_receipt=None, now=None, scope_quote=None, partial_reason=None,
                  page_updated=None, freshness=None):
    """Roster rows as stated on one official page, as temporary cited evidence.

    rows: {name, role_as_stated?, section_as_stated?} chosen by the researcher,
    or listing_rows() output. Listing status comes only from the section or
    role wording; a page that does not say current or former yields not_stated.
    read_receipt (see fetch_receipt) marks a read reported for the current
    research run; a bare checked_at yields an archive build. page_updated is
    the page's own last-updated note ({"quote", "value"}); freshness is the
    shared research freshness policy for this request.
    """
    page, digest, checked_at, read = _page(page_text, decision, "lab_roster_page", checked_at,
                                           read_receipt, now)
    host = decision["host"]
    kept, seen = [], set()
    dropped = {"not_a_person_name": 0, "contact_in_role": 0, "duplicate": 0, "over_row_cap": 0}
    for row in _rows(rows, {"name", "label", "role_as_stated", "detail_as_stated",
                            "section_as_stated", "link"}):
        name = " ".join(str(row.get("name", row.get("label")) or "").split())
        tokens = name.split()
        # Navigation text ("Skip to main content") is lower case at its end; a
        # listed person's first and last name parts are not.
        if (not _PERSON.fullmatch(name) or not 2 <= len(tokens) <= 6 or _has_contact(name)
                or any(not token[0].isalpha() for token in tokens)
                or tokens[0][0].islower() or tokens[-1][0].islower()):
            dropped["not_a_person_name"] += 1
            continue
        name = _stated(name, page, 80, "name_not_on_page")
        role = row.get("role_as_stated", row.get("detail_as_stated"))
        if role is not None:
            role = _stated(role, page, 300, "role_not_on_page")
            if _has_contact(role):
                role = None
                dropped["contact_in_role"] += 1
        section = row.get("section_as_stated")
        if section is not None:
            section = _stated(section, page, 120, "section_not_on_page")
        key = (name, role, section)
        if key in seen:
            dropped["duplicate"] += 1
            continue
        seen.add(key)
        if len(kept) >= MAX_ROWS:
            dropped["over_row_cap"] += 1
            continue
        status, basis = _section_status(section, role)
        item = {"name": name, "role_as_stated": role, "section_as_stated": section,
                "listing_status": status, "status_basis": basis}
        link = row.get("link")
        if isinstance(link, str) and link in page_text and len(link) <= 300:
            parsed = urlsplit(link)
            if parsed.scheme == "https" and (parsed.hostname or "").lower() == host and not parsed.query:
                item["profile_url"] = link
        kept.append(item)
    if not kept:
        _fail("no_rows_selected")
    lab, title = _title(lab_name), _title(page_title)
    lines, observations = [f"Roster page read on demand for {lab}. Page title: {title}."], []
    _updated(page_updated, page, checked_at, lines, observations)
    if scope_quote is not None:
        quote = _stated(scope_quote, page, 300, "quote_not_on_page")
        if _has_contact(quote):
            _fail("contact_in_quote")
        lines.append(f'Scope as stated on the page: "{quote}"')
    lines.append("Entries (name | role as stated | section as stated | listing status):")
    lines += [" | ".join((row["name"], row["role_as_stated"] or "role not stated",
                          row["section_as_stated"] or "no section heading",
                          row["listing_status"])) for row in kept]
    partial = bool(partial_reason) or dropped["over_row_cap"] > 0
    lines.append(f"{len(kept)} selected entries. Listing status uses only the page's own section or "
                 "role wording; not_stated means the page does not say current or former."
                 + (f" Partial: {_title(partial_reason)}." if partial_reason else ""))
    limitations = ["One page on one date; not a complete roster and not a history.",
                   "A listed name is not a verified identity; same-name people are not merged.",
                   *decision.get("role_caveats", [])]
    if any(row["listing_status"] == "current_as_stated" for row in kept):
        lines.append(CURRENT_CAVEAT)
        limitations.append(CURRENT_CAVEAT)
    source = _export(decision, source_id, f"{lab}: {title}", lines, checked_at, None, partial,
                     "Names and roles are exactly as the page states them on the checked date.",
                     read, freshness, observations)
    return _result("lab_roster_page", decision, checked_at, digest, len(page_text), kept, dropped,
                   limitations, source, read)


def directory_source(page_text, rows, *, decision, source_id, program_name, page_title,
                     checked_at=None, read_receipt=None, now=None, partial_reason=None,
                     page_updated=None, freshness=None):
    """Organizations an official program page lists. Context, never formation."""
    page, digest, checked_at, read = _page(page_text, decision, "program_directory_page",
                                           checked_at, read_receipt, now)
    kept, seen = [], set()
    dropped = {"contact_in_value": 0, "duplicate": 0, "over_row_cap": 0}
    for row in _rows(rows, {"name", "label", "detail_as_stated", "section_as_stated", "link"}):
        name = _stated(row.get("name", row.get("label")), page, 120, "name_not_on_page")
        detail, section = row.get("detail_as_stated"), row.get("section_as_stated")
        detail = _stated(detail, page, 300, "detail_not_on_page") if detail is not None else None
        section = _stated(section, page, 120, "section_not_on_page") if section is not None else None
        if _has_contact(name) or (detail and _has_contact(detail)):
            dropped["contact_in_value"] += 1
            continue
        if (name, section) in seen:
            dropped["duplicate"] += 1
            continue
        seen.add((name, section))
        if len(kept) >= MAX_ROWS:
            dropped["over_row_cap"] += 1
            continue
        kept.append({"name": name, "detail_as_stated": detail, "section_as_stated": section,
                     "basis": "program_listing_not_formation_or_membership"})
    if not kept:
        _fail("no_rows_selected")
    program, title = _title(program_name), _title(page_title)
    lines, observations = [
        f"Program directory page read on demand for {program}. Page title: {title}."], []
    _updated(page_updated, page, checked_at, lines, observations)
    lines.append("Listed organizations (name | detail as stated | section as stated):")
    lines += [" | ".join((row["name"], row["detail_as_stated"] or "no detail",
                          row["section_as_stated"] or "no section heading")) for row in kept]
    partial = bool(partial_reason) or dropped["over_row_cap"] > 0
    lines.append(f"{len(kept)} selected entries. A program listing shows participation as the "
                 "program states it; it is not company formation, funding or a person's role."
                 + (f" Partial: {_title(partial_reason)}." if partial_reason else ""))
    limitations = ["Program participation is context, not evidence that a company was formed.",
                   "No people are taken from a program listing.",
                   *decision.get("role_caveats", [])]
    source = _export(decision, source_id, f"{program}: {title}", lines, checked_at, None, partial,
                     "Organization names and sections are exactly as the page states them.", read,
                     freshness, observations)
    return _result("program_directory_page", decision, checked_at, digest, len(page_text), kept,
                   dropped, limitations, source, read)


def formation_source(page_text, claims, *, decision, source_id, page_title, publisher,
                     publisher_name, checked_at=None, read_receipt=None, now=None,
                     published_at=None, page_updated=None, freshness=None):
    """Quoted first-party company-formation statements with their own confidence.

    claims: {company, claim_type, quote, claim_date?, event_date?, stated_by?,
    people_as_stated?}. publisher says whose official page this is (company,
    university, program, investor) and is the researcher's declaration,
    recorded as such. Program participation is context only. Nothing here
    verifies a legal entity.

    Dates keep the precision given (year, month or day). claim_date is when the
    statement was made and published_at when the page was published; neither is
    ever a formation date. event_date is the date the quote itself gives for
    the event, so its year must occur in the quote: a founding, incorporation,
    launch or spinout date counts as a formation date, a funding round date
    only as a funding date.
    """
    page, digest, checked_at, read = _page(page_text, decision, "company_formation_page",
                                           checked_at, read_receipt, now)
    if publisher not in PUBLISHERS:
        _fail("unsupported_publisher")
    if not isinstance(claims, list) or not 1 <= len(claims) <= MAX_CLAIMS:
        _fail("no_rows_selected")
    observations, published = [], None
    if published_at is not None:
        published = _dated("publication", "published_at", published_at, checked_at,
                           "invalid_published_at")
        observations.append(published)
    kept = []
    for index, claim in enumerate(claims):
        if not isinstance(claim, dict) or any(_CONTACT_KEY.search(str(key)) for key in claim):
            _fail("contact_or_photo_field_rejected")
        if (set(claim) - {"company", "claim_type", "quote", "claim_date", "event_date",
                          "stated_by", "people_as_stated"}
                or claim.get("claim_type") not in CLAIM_TYPES):
            _fail("unsupported_row_field")
        company = _stated(claim.get("company"), page, 120, "company_not_on_page")
        quote = _stated(claim.get("quote"), page, 240, "quote_not_on_page")
        if len(quote) < 20 or _has_contact(quote) or _has_contact(company):
            _fail("contact_in_quote")
        people = claim.get("people_as_stated") or []
        if not isinstance(people, list) or len(people) > 5:
            _fail("unsupported_row_field")
        for person in people:
            if not isinstance(person, str) or not _PERSON.fullmatch(person) or person not in quote:
                _fail("person_not_in_quote")
        claim_date = claim.get("claim_date")
        if claim_date is not None:
            claim_date = _dated("publication", "claim_date", claim_date, checked_at,
                                "invalid_claim_date")["value"]
        event = claim.get("event_date")
        if event is not None:
            basis = EVENT_BASIS.get(claim["claim_type"])
            if basis is None:
                _fail("event_date_has_no_date_basis")
            event = _dated(basis, f"claims[{index}].event_date.{claim['claim_type']}", event,
                           checked_at, "invalid_event_date")
            if event["value"][:4] not in quote:
                _fail("event_date_not_in_quote")
            observations.append(event)
        formation = claim["claim_type"] in FORMATION_CLAIMS
        kept.append({
            "company": company, "claim_type": claim["claim_type"], "quote": quote,
            "claim_date": claim_date, "event_date": event["value"] if event else None,
            "stated_by": _title(claim["stated_by"]) if claim.get("stated_by") else None,
            "people_as_stated": list(people), "formation_signal": formation,
            "formation_confidence": ("context_only_not_formation" if not formation else
                                     "first_party_company_statement" if publisher == "company"
                                     else "official_" + publisher + "_statement"),
            "legal_entity_verified": False})
    title, owner = _title(page_title), _title(publisher_name)
    lines = [f"Company-formation statements read on demand. Page title: {title}. "
             f"Publisher as declared by the researcher: {owner} ({publisher})."]
    _updated(page_updated, page, checked_at, lines, observations)
    lines += [f'{row["company"]} | {row["claim_type"]} | {row["formation_confidence"]} | '
              f'date as stated: {row["claim_date"] or "not stated"} | '
              f'event date in the quote: {row["event_date"] or "not recorded"} | "{row["quote"]}"'
              for row in kept]
    lines.append("Each quote is verbatim from the page. A statement is the publisher's own claim; "
                 "no legal entity, funding amount or founder role was independently verified. "
                 "A statement or publication date is not a formation date.")
    limitations = ["Formation confidence is separate from talent or research evidence.",
                   "Program participation, grants and repository popularity are not formation.",
                   "A missing formation statement is unknown, not negative evidence.",
                   "A statement or publication date is not a formation date, and a funding round "
                   "date is not a founding date; an event date is the researcher's reading of the "
                   "quoted statement."]
    # The bundle's published_at needs a full date; a coarser one stays in the freshness block.
    source = _export(decision, source_id, f"{owner}: {title}", lines, checked_at,
                     published["value"] if published
                     and published["precision"] in {"day", "timestamp"} else None, False,
                     "Quotes are verbatim statements by the page's publisher.", read, freshness,
                     observations)
    return _result("company_formation_page", decision, checked_at, digest, len(page_text), kept,
                   {}, limitations, source, read)

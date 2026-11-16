"""Official program feed reader driven by the discovery target registry.

Authority: scrapers/config/macondo_discovery_targets.yaml, loaded only
through the validating loader in scrapers.scouting_discovery_targets. A
target is fetchable only when the validated registry marks it
allowed_metadata with a verified official RSS route, the generated handoff
block lists the same feed URL, and the feed host is declared in SPEC.hosts.
Every other target (held, manual, unknown rights, every lab and
tech-transfer page, unknown ids, an invalid registry, a route/handoff
mismatch, a newly allowed host this adapter was not reviewed for) fails
closed before any HTTP request, including robots.txt.

Registry 2026-11-11.3 permits exactly three program feeds: program:cdl,
program:nyu_launchpad and program:usc_garage. The source id
"program_cohorts" is the registry adapter label of those targets, and the
gate requires it. Lab page discovery is disabled (0 of 14 lab targets
permitted) and no tech-transfer route is permitted.

The permitted feeds are program- or school-wide, so an item becomes a fact
only when it passes a stated relevance rule: a job-supplied term found as a
whole phrase in the item title, category or summary. Matching is local; the
terms are never sent to the provider. Storage is one compact state fact per
feed (content hash, item keys, validators) plus a bounded number of matched
item facts (title, link, date). Summaries, bodies, author names and contact
details are discarded at parse time and the feed is never mirrored.

A relevance match is not identity or membership evidence, so facts link to
the tracked program, lab, company or institution of the job and never to a
person; jobs carrying person_id are rejected before HTTP.

Job kind "official_page", target = registry target id. Optional job fields:
- tracked_entity {kind, id}: linkage. Persisted (automatic) runs emit item
  facts only for linked jobs; an unlinked automatic job stores the state
  fact alone. Lookup runs are ephemeral and may return matched items
  without linkage.
- match_terms [str]: relevance phrases (3-80 characters, at most 20).
  Without them only the state fact is emitted.
- etag / last_modified: stored validators for a conditional read; an
  unchanged feed (HTTP 304) emits nothing and existing facts stay.
- prior_state {"hash", "keys"}: the previous state fact's fields. An
  unchanged feed emits nothing; otherwise the state fact and the matched
  items not seen before are emitted, newest first, MAX_ITEM_FACTS per run.
  Items over that cap stay out of the stored keys so the next run emits
  them, and the run is flagged window_limited.

Stateless research (the research gateway's context) accepts only the public
query fields identifier_kind, target and match_terms. It reads the same
permitted feed through the same gate and returns the feed listing and matched
item titles as temporary evidence: no tracked entity, no stored validators or
prior state, and none of the diff bookkeeping kept for persisted runs.
"""
from __future__ import annotations

import hashlib
import html
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from scrapers import scouting_discovery_targets as discovery

from ._facts import clean, date_only, fit, strip_email, validators
from .registry import NOT_MODIFIED, AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="program_cohorts",
    identifier_kinds=("official_page",),
    hosts=("creativedestructionlab.com", "entrepreneur.nyu.edu", "viterbischool.usc.edu"),
    # No terms page was found for these hosts; the discovery registry records
    # official_feed_no_restrictive_terms_found and is the permission authority.
    terms_url="https://creativedestructionlab.com/feed/",
    terms_reviewed_on="2026-11-11",
    rate_limit={
        "min_interval_seconds": 3.05,
        "documented_limit": "No published limit. Spacing per host is the largest of this "
                            "floor, the registry target robots.min_interval_seconds and the "
                            "live Crawl-delay that applies to Macondo-public-metadata.",
        "requests_per_job": {"official_page": 2},
        "credential": "none",
        "permission": "scrapers/config/macondo_discovery_targets.yaml handoff.permitted_routes",
    },
    page_fetch=True,
    robots_policy="required",
    max_fact_bytes=1024,
    fact_kinds={"official_feed_state": "linked_or_discovery",
                "official_feed_item": "linked_or_discovery"},
    max_unlinked_per_run=3,
)

REGISTRY_PATH = discovery.REGISTRY_PATH
MAX_ITEMS = 30
MAX_ITEM_FACTS = 5
MAX_LOOKUP_ITEMS = 10
MAX_MATCH_TERMS = 20
MAX_PRIOR_KEYS = 200
_ATOM = "{http://www.w3.org/2005/Atom}"
_TARGET_ID = re.compile(r"(?:lab|program|fellowship|tto):[a-z0-9_]{1,60}")
_LINKABLE = {"lab", "program", "company", "institution"}
_KEY = re.compile(r"[0-9a-f]{10}")
_TAG = re.compile(r"<[^>]{0,300}>")
_US_PHONE = re.compile(r"(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}")
_VALIDATOR = re.compile(r"[\x20-\x7e]{1,80}")
_ITEM_BASIS = "relevance_match_not_membership"
_REGISTRY_CACHE: dict = {}


def _load_registry(path=None):
    """Validated registry reduced to what the fetch gate needs."""
    path = path or REGISTRY_PATH
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = _REGISTRY_CACHE.get(str(path))
        if cached and cached[0] == stamp:
            return cached[1]
        document = discovery.load_registry(path)
    except Exception:
        # The validator's rules stand; any rejection blocks every fetch.
        raise SourceError("registry_invalid") from None
    registry = {
        "version": str(document["registry_version"]),
        "targets": {row["id"]: row for row in document["targets"]},
        "routes": {row["target_id"]: row for row in document["handoff"]["permitted_routes"]},
    }
    _REGISTRY_CACHE[str(path)] = (stamp, registry)
    return registry


def _route(registry, target_id):
    """Resolve a target to (feed_url, min_interval) or fail closed before HTTP."""
    target = registry["targets"].get(target_id)
    if not isinstance(target, dict):
        raise SourceError("unknown_target")
    route = target.get("route") if isinstance(target.get("route"), dict) else {}
    handoff = registry["routes"].get(target_id)
    feed_url = route.get("feed_url")
    robots = target.get("robots") if isinstance(target.get("robots"), dict) else {}
    allowed = (
        target.get("permission_status") == "allowed_metadata"
        and target.get("automatic_fetch") is True
        and not target.get("hold_reasons")
        and target.get("kind") != "lab" and target.get("adapter") == "program_cohorts"
        and route.get("type") == "rss"
        and isinstance(feed_url, str)
        and isinstance(handoff, dict)
        and handoff.get("feed_url") == feed_url
        and handoff.get("robots_allowed_for_production_user_agent") is True
        and robots.get("allowed_for_production_user_agent") is True
        and urlsplit(feed_url).hostname == target.get("host")
        and target.get("host") in SPEC.hosts
    )
    if not allowed:
        raise SourceError("permission_hold")
    interval = robots.get("min_interval_seconds")
    if type(interval) not in (int, float) or not 0 < interval <= 86400:
        raise SourceError("permission_hold")
    return feed_url, float(interval)


def _plain(value, limit):
    """Visible text only: tags, emails and phone numbers removed, one line."""
    text = _TAG.sub(" ", html.unescape(str(value or "")))
    text = _US_PHONE.sub(" ", strip_email(text))
    return clean(text, limit).strip(" ,;")


def _rss_date(value):
    try:
        return parsedate_to_datetime(str(value or "").strip()).date().isoformat()
    except (TypeError, ValueError, AttributeError):
        return None


def _item(feed_host, title, link, published, guid, categories, summary):
    """One compact row plus transient match text, or None when unusable."""
    link = str(link or "").strip()
    parsed = urlsplit(link)
    if (parsed.scheme != "https" or parsed.username or parsed.password
            or parsed.port not in (None, 443) or len(link) > 300
            or (parsed.hostname or "").lower() != feed_host
            or re.search(r"(?:^|&)(?:api_key|key|token|access_token|email)=", parsed.query, re.I)):
        return None
    title = _plain(title, 160)
    if not title:
        return None
    key = hashlib.sha256(str(guid or link).strip().encode()).hexdigest()[:10]
    return {
        "key": key, "title": title, "url": link, "published": published,
        "match": {"title": title.casefold(),
                  "category": " | ".join(_plain(value, 80) for value in categories[:10]).casefold(),
                  "summary": _plain(summary, 2000).casefold()},
    }


def _parse_feed(payload, feed_host):
    """RSS 2.0 or Atom to compact rows; returns (feed title, rows, skipped, more)."""
    if not isinstance(payload, str) or re.search(r"<!\s*(?:DOCTYPE|ENTITY)", payload, re.I):
        # Feeds need no DTD; refusing one rules out entity-expansion payloads.
        raise SourceError("unexpected_response")
    try:
        root = ET.fromstring(payload.encode("utf-8"))
    except ET.ParseError:
        raise SourceError("unexpected_response") from None
    rows = []
    if root.tag == "rss" and root.find("channel") is not None:
        channel = root.find("channel")
        feed_title = _plain(channel.findtext("title"), 60)
        entries = channel.findall("item")
        for entry in entries[:MAX_ITEMS]:
            rows.append(_item(feed_host, entry.findtext("title"), entry.findtext("link"),
                              _rss_date(entry.findtext("pubDate")), entry.findtext("guid"),
                              [node.text or "" for node in entry.findall("category")],
                              entry.findtext("description")))
    elif root.tag == _ATOM + "feed":
        feed_title = _plain(root.findtext(_ATOM + "title"), 60)
        entries = root.findall(_ATOM + "entry")
        for entry in entries[:MAX_ITEMS]:
            link = next((node.get("href") for node in entry.findall(_ATOM + "link")
                         if node.get("rel") in (None, "alternate")), "")
            rows.append(_item(feed_host, entry.findtext(_ATOM + "title"), link,
                              date_only(entry.findtext(_ATOM + "published")
                                        or entry.findtext(_ATOM + "updated")) or None,
                              entry.findtext(_ATOM + "id"),
                              [node.get("term") or "" for node in entry.findall(_ATOM + "category")],
                              entry.findtext(_ATOM + "summary")))
    else:
        raise SourceError("unexpected_response")
    kept, seen = [], set()
    for row in rows:
        if row and row["key"] not in seen:
            seen.add(row["key"])
            kept.append(row)
    kept.sort(key=lambda row: (row["published"] or "", row["key"]), reverse=True)
    return feed_title, kept, len(rows) - len(kept), len(entries) > MAX_ITEMS


def _terms(job):
    values = job.get("match_terms")
    if values is None:
        return []
    if not isinstance(values, list) or len(values) > MAX_MATCH_TERMS:
        raise SourceError("invalid_job")
    patterns = []
    for value in values:
        if not isinstance(value, str) or not 3 <= len(value.strip()) <= 80:
            raise SourceError("invalid_job")
        term = " ".join(value.casefold().split())
        patterns.append((term, re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)")))
    return patterns


def _match(row, patterns):
    for field in ("title", "category", "summary"):
        for term, pattern in patterns:
            if pattern.search(row["match"][field]):
                return field, term
    return None


def _prior(job):
    state = job.get("prior_state")
    if state is None:
        return None, set()
    keys = state.get("keys") if isinstance(state, dict) else None
    digest = state.get("hash") if isinstance(state, dict) else None
    if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{32}", digest)
            or not isinstance(keys, list) or len(keys) > MAX_PRIOR_KEYS
            or any(not isinstance(key, str) or not _KEY.fullmatch(key) for key in keys)):
        raise SourceError("invalid_job")
    return digest, set(keys)


def _emit_state(ctx, source_id, feed_url, data):
    """Emit the state fact, shedding optional fields before stored keys."""
    while True:
        try:
            ctx.emit(source_id, feed_url, "official_feed_state", data)
            return
        except SourceError as error:
            if error.code != "fact_byte_cap_exceeded":
                raise
            for key in ("feed", "etag", "last_modified"):
                if key in data:
                    del data[key]
                    break
            else:
                if len(data["keys"]) <= 5:
                    raise
                # Oldest keys go first; a dropped key can only re-emit an item.
                data["keys"].pop()
                data["keys_truncated"] = True


def research_job(query):
    """Validate a public feed request for stateless research; never a tracked entity."""
    if (not isinstance(query, dict)
            or set(query) - {"identifier_kind", "target", "match_terms"}
            or query.get("identifier_kind") != "official_page"
            or not isinstance(query.get("target"), str)
            or not _TARGET_ID.fullmatch(query["target"])):
        raise SourceError("invalid_job")
    _terms(query)
    return {"source": SPEC.name, "person_id": None, **query}


def collect(job, ctx):
    if job.get("identifier_kind") != "official_page":
        raise SourceError("unsupported_identifier_kind")
    research = getattr(ctx, "persistence_mode", None) == "research"
    if research:
        if set(job) - {"source", "person_id", "identifier_kind", "target", "match_terms"}:
            raise SourceError("invalid_job")
        research_job({key: value for key, value in job.items()
                      if key not in ("source", "person_id")})
    target_id = str(job.get("target") or "")
    if not _TARGET_ID.fullmatch(target_id) or job.get("person_id"):
        raise SourceError("invalid_job")
    registry = ctx.state.get("official_pages_registry")
    if registry is None:
        registry = ctx.state["official_pages_registry"] = _load_registry()
    feed_url, interval = _route(registry, target_id)
    prior_hash, prior_keys = _prior(job)
    patterns = _terms(job)
    stored = validators(job)
    tracked = job.get("tracked_entity")
    linked = (isinstance(tracked, dict) and tracked.get("kind") in _LINKABLE
              and bool(tracked.get("id")))
    lookup = getattr(ctx, "mode", "automatic") == "lookup"

    payload = ctx.text(feed_url, min_interval=interval, **stored)
    if payload is NOT_MODIFIED:
        return
    fresh = ctx.response_validators
    feed_title, rows, skipped, more = _parse_feed(payload, urlsplit(feed_url).hostname)
    ctx.returned(len(rows))
    digest = hashlib.sha256("\n".join(sorted(
        f"{row['key']}|{row['title']}|{row['published'] or ''}" for row in rows
    )).encode()).hexdigest()[:32]
    current = {row["key"] for row in rows}
    baseline = prior_hash is None
    if not baseline and digest == prior_hash and current <= prior_keys:
        return
    matches = [(row, _match(row, patterns)) for row in rows]
    matches = [(row, found) for row, found in matches if found]
    if research:
        _emit_research(ctx, target_id, feed_url, feed_title, rows, matches, more, skipped,
                       registry["version"], fresh.get("last-modified"))
        return
    if lookup:
        chosen, deferred = matches[:MAX_LOOKUP_ITEMS], []
    elif linked:
        unseen = [pair for pair in matches if pair[0]["key"] not in prior_keys]
        chosen, deferred = unseen[:MAX_ITEM_FACTS], unseen[MAX_ITEM_FACTS:]
    else:
        chosen, deferred = [], []
    deferred_keys = {row["key"] for row, _ in deferred}
    data = {
        "target": target_id, "feed": feed_title, "items": len(rows),
        "new_items": len(current - prior_keys), "matched": len(matches),
        "hash": digest, "keys": [row["key"] for row in rows if row["key"] not in deferred_keys],
        "registry": registry["version"],
    }
    for flag, value in (("baseline", baseline), ("more", more)):
        if value:
            data[flag] = True
    for name, value in (("skipped", skipped), ("deferred", len(deferred))):
        if value:
            data[name] = value
    if not deferred:
        # A stored validator would turn the next read into a 304 and strand
        # deferred items, so validators are kept only for a fully emitted feed.
        for name, header in (("etag", "etag"), ("last_modified", "last-modified")):
            value = fresh.get(header)
            if isinstance(value, str) and _VALIDATOR.fullmatch(value):
                data[name] = value
    state_id = "feed:" + target_id
    _emit_state(ctx, state_id, feed_url, data)
    for row, (field, term) in chosen:
        source_id = f"{state_id}:{row['key']}"
        # The item link is the fact's source_url; it is not repeated in data.
        item = {"target": target_id, "title": row["title"],
                "published": row["published"], "matched_in": field, "term": term[:60],
                "seen": "baseline" if baseline else "listed" if row["key"] in prior_keys else "new",
                "basis": _ITEM_BASIS}
        fitted = fit(ctx, source_id, row["url"], "official_feed_item", item,
                     optional=["term"], text_key="title")
        ctx.emit(source_id, row["url"], "official_feed_item", fitted)
    if deferred or (lookup and len(matches) > MAX_LOOKUP_ITEMS):
        ctx.window_limited = True


def _emit_research(ctx, target_id, feed_url, feed_title, rows, matches, more, skipped,
                   version, last_modified):
    """Feed listing plus matched item titles; nothing a later stored run depends on."""
    room = max(0, ctx.remaining_items - 1)
    chosen = matches[:min(MAX_LOOKUP_ITEMS, room)]
    data = {"target": target_id, "title": (feed_title or target_id) + " (official feed)",
            "items": len(rows), "matched": len(matches), "returned": len(chosen),
            "newest": rows[0]["published"] if rows else None, "registry": version,
            "basis": "feed_listing_not_program_membership"}
    if more:
        data["more"] = True
    if skipped:
        data["skipped"] = skipped
    if isinstance(last_modified, str) and _VALIDATOR.fullmatch(last_modified):
        data["last_modified"] = last_modified
    state_id = "feed:" + target_id
    ctx.emit(state_id, feed_url, "official_feed_state",
             {key: value for key, value in data.items() if value is not None})
    for row, (field, term) in chosen:
        source_id = f"{state_id}:{row['key']}"
        item = {"target": target_id, "title": row["title"], "published_at": row["published"],
                "matched_in": field, "term": term[:60], "basis": _ITEM_BASIS}
        ctx.emit(source_id, row["url"], "official_feed_item",
                 fit(ctx, source_id, row["url"], "official_feed_item", item,
                     optional=["term"], text_key="title"))
    if len(chosen) < len(matches):
        ctx.window_limited = True


def plan_jobs(record):
    """Jobs for registry target ids a tracked entity already carries. Pure, no I/O.

    Recognized fields: ``tracked_entity`` {kind, id}, ``official_pages``
    [target ids], ``match_terms`` [str], ``page_state`` {target id: {hash,
    keys, etag, last_modified}} copied from stored state facts. Person
    records produce no jobs: a name appearing in a feed is not an identity.
    """
    if not isinstance(record, dict) or record.get("id"):
        return []
    targets = record.get("official_pages")
    tracked = record.get("tracked_entity")
    if (not isinstance(targets, list) or not isinstance(tracked, dict)
            or tracked.get("kind") not in _LINKABLE or not tracked.get("id")):
        return []
    states = record.get("page_state") if isinstance(record.get("page_state"), dict) else {}
    terms = record.get("match_terms") if isinstance(record.get("match_terms"), list) else []
    jobs = []
    for target_id in dict.fromkeys(target for target in targets if isinstance(target, str)):
        if not _TARGET_ID.fullmatch(target_id):
            continue
        job = {"source": SPEC.name, "person_id": None, "identifier_kind": "official_page",
               "target": target_id,
               "tracked_entity": {"kind": tracked["kind"], "id": tracked["id"]},
               "match_terms": list(terms[:MAX_MATCH_TERMS])}
        state = states.get(target_id)
        if isinstance(state, dict):
            if state.get("hash") and isinstance(state.get("keys"), list):
                job["prior_state"] = {"hash": state["hash"], "keys": list(state["keys"])}
            for key in ("etag", "last_modified"):
                if state.get(key):
                    job[key] = state[key]
        jobs.append(job)
    return jobs

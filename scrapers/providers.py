"""Bounded public-observation adapters. No database access or writes.

Planning and default execution are offline. Only explicit allow_network=True
permits provider reads, and permission holds cannot be bypassed by that flag.
The synchronous transport(url)->JSON hook is for offline fixtures.
"""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

_REGISTRY = (
    {"name": "hn", "query_enabled": True, "broad_discovery_paused": True,
     "permission_status": "allowed_metadata", "capabilities": ["enrich"],
     "reason": "Official API; minimal facts for already linked item IDs only."},
    {"name": "pypi", "query_enabled": True, "broad_discovery_paused": True,
     "permission_status": "allowed_metadata", "capabilities": ["enrich"],
     "reason": "Official package metadata; no maintainer personal data or downloads."},
    {"name": "github", "query_enabled": True, "broad_discovery_paused": True,
     "permission_status": "allowed_metadata", "capabilities": ["enrich"],
     "reason": "Selected public software artifact/org facts only; no profiles, contacts or employment inference."},
    {"name": "crossref", "query_enabled": True, "broad_discovery_paused": True,
     "permission_status": "allowed_metadata", "capabilities": ["enrich"],
     "reason": "Known DOI bibliographic facts only; no abstracts, author profiles or contact fields."},
    {"name": "europe_pmc", "query_enabled": True, "broad_discovery_paused": True,
     "permission_status": "allowed_metadata", "capabilities": ["enrich"],
     "reason": "Known DOI biomedical bibliographic facts only via official REST; no author strings, affiliations, abstracts or article text."},
    {"name": "devpost", "query_enabled": False, "broad_discovery_paused": True,
     "permission_status": "permission_hold", "capabilities": [],
     "reason": "Site extraction restriction; explicit provider permission not established."},
    {"name": "product_hunt", "query_enabled": False, "broad_discovery_paused": True,
     "permission_status": "permission_hold", "capabilities": [],
     "reason": "API prohibits commercial use by default; no commercial permission established."},
)
_HOSTS = {"hacker-news.firebaseio.com", "pypi.org", "api.github.com", "api.crossref.org", "www.ebi.ac.uk"}
_PACKAGE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
_GH_PART = re.compile(r"[A-Za-z0-9_.-]+")
_DOI = re.compile(r"10\.[0-9]{4,9}/[^\s?#]{1,200}", re.IGNORECASE)


def _doi(value: Any) -> str:
    text = str(value or "").strip()
    parsed = urlsplit(text)
    if parsed.hostname in {"doi.org", "dx.doi.org"}:
        text = unquote(parsed.path.lstrip("/"))
    return text.lower() if _DOI.fullmatch(text) else ""


def list_providers(*, include_adapters=False) -> list[dict[str, Any]]:
    """Return independent registry values safe for status/UI display."""
    docs = {
        "hn": "https://github.com/HackerNews/API",
        "pypi": "https://policies.python.org/pypi.org/Terms-of-Service/",
        "github": "https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies",
        "crossref": "https://www.crossref.org/documentation/retrieve-metadata/",
        "europe_pmc": "https://europepmc.org/Copyright",
        "devpost": "https://info.devpost.com/legal/devpost/terms-of-service",
        "product_hunt": "https://api.producthunt.com/v2/docs",
    }
    rows = [{**row, "capabilities": list(row["capabilities"]),
             "terms_url": docs[row["name"]], "reviewed_on": "2026-11-10"}
            for row in _REGISTRY]
    if include_adapters:
        from scrapers.sources import register_builtin_adapters, list_adapters
        register_builtin_adapters()
        indexed = {row["name"]: row for row in rows}
        for spec in list_adapters():
            # Test/custom adapters are registered explicitly, never discoverable
            # as approved production sources from the provider facade.
            if spec["name"] not in _BUILTIN_ADAPTER_NAMES:
                continue
            indexed[spec["name"]] = {
                **spec, "query_enabled": spec["access"] == "allowed_metadata",
                "permission_status": spec["access"], "broad_discovery_paused": True,
                "capabilities": ["lookup", "enrich"], "reviewed_on": spec["terms_reviewed_on"],
                "reason": "Opt-in compact metadata adapter; no database writes or automatic identity links.",
            }
            if spec["name"] == "sbir_sttr":
                indexed[spec["name"]].update(
                    query_enabled=False, permission_status="permission_hold",
                    reason="Official API access returned 403; held independently of cached health. No bulk fallback.")
        rows = list(indexed.values())
    return rows


_BUILTIN_ADAPTER_NAMES = {
    "github", "openalex", "ror", "crossref", "europe_pmc", "hn", "pypi",
    "huggingface", "nih_reporter", "nsf_awards", "sbir_sttr",
    "imo_official", "ioi_stats", "icpc_world_finals",
    "program_cohorts",
}


def _limit(value: int, maximum: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
        raise ValueError(f"{name} must be an integer from 0 to {maximum}")
    return value


@dataclass
class RequestBudget:
    """One shared budget across providers, including failed requests."""
    max_requests: int = 20
    max_items: int = 50
    requests_used: int = 0
    items_used: int = 0
    window_limited: bool = False

    def __post_init__(self) -> None:
        _limit(self.max_requests, 20, "max_requests")
        _limit(self.max_items, 50, "max_items")

    def request(self) -> None:
        if self.requests_used >= self.max_requests:
            raise BudgetExhausted
        self.requests_used += 1

    def item(self) -> None:
        if self.items_used >= self.max_items:
            raise BudgetExhausted
        self.items_used += 1


class BudgetExhausted(Exception):
    pass


class _DeadlineReached(Exception):
    def __init__(self, observations=None):
        self.observations = observations or []


class _PartialObservationError(Exception):
    def __init__(self, observations, http_metadata=None):
        self.observations = observations
        self.http_metadata = http_metadata or {}


def _bounded_integer(value: Any, maximum: int) -> int | None:
    if type(value) is int:
        return value if 0 <= value <= maximum else None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value.strip()):
        number = int(value.strip())
        return number if number <= maximum else None
    return None


def _http_failure_metadata(error: HTTPError) -> dict[str, Any]:
    """Keep only bounded numbers needed for a durable retry decision.

    An unusable timing hint requires review, not a silently shortened delay.
    Never persist the original headers, request URL, reason or response body.
    """
    metadata: dict[str, Any] = {}
    status = _bounded_integer(error.code, 599)
    if status is not None and status >= 100:
        metadata["http_status"] = status
    headers = error.headers
    if headers is None:
        return metadata
    allowed = {"retry-after", "x-ratelimit-reset", "x-ratelimit-remaining"}
    hints: dict[str, Any] = {}
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() in allowed:
            name = key.lower()
            # Conflicting repeated hints must not silently shorten backoff.
            hints[name] = None if name in hints else value
    now = time.time()
    max_delay = 7 * 24 * 60 * 60
    if "retry-after" in hints:
        value = hints["retry-after"]
        delay = _bounded_integer(value, max_delay)
        if delay is None and isinstance(value, str) and len(value) <= 128:
            try:
                date = parsedate_to_datetime(value)
                if date.tzinfo is not None:
                    delay = max(0, math.ceil(date.timestamp() - now))
            except (TypeError, ValueError, OverflowError):
                pass
        if delay is not None and delay <= max_delay:
            metadata["retry_after_seconds"] = delay
        else:
            metadata["backoff_requires_review"] = True
    if "x-ratelimit-reset" in hints:
        reset = _bounded_integer(hints["x-ratelimit-reset"], 4102444800)
        if reset is not None and reset <= now + max_delay:
            metadata["rate_limit_reset_at"] = reset
        else:
            metadata["backoff_requires_review"] = True
    remaining = _bounded_integer(hints.get("x-ratelimit-remaining"), 1_000_000_000)
    if remaining is not None:
        metadata["rate_limit_remaining"] = remaining
    return metadata


def _values(person: dict[str, Any], key: str) -> list[Any]:
    value = person.get(key) or []
    return value if isinstance(value, list) else []


def _targets(person: dict[str, Any], source: str) -> list[str]:
    links = _values(person, "source_urls") + [person.get("website_url") or ""]
    for project in _values(person, "projects"):
        if isinstance(project, dict):
            links.extend(project.get(key) or "" for key in ("url", "repo_url"))
    if source in {"crossref", "europe_pmc"}:
        dois = _values(person, "dois") + links
        for paper in _values(person, "papers"):
            if isinstance(paper, dict):
                dois.append(paper.get("doi"))
        return sorted({value for value in map(_doi, dois) if value})
    if source == "hn":
        items = [str(v) for v in _values(person, "hn_item_ids")]
        for link in links:
            parsed = urlsplit(str(link))
            if parsed.scheme == "https" and parsed.hostname == "news.ycombinator.com" and parsed.path == "/item":
                items.extend(parse_qs(parsed.query).get("id", []))
        return sorted({v for v in items if re.fullmatch(r"[1-9][0-9]{0,11}", v)})
    if source == "pypi":
        packages = [str(v) for v in _values(person, "pypi_packages")]
        for link in links:
            parsed = urlsplit(str(link))
            parts = parsed.path.strip("/").split("/")
            if parsed.scheme == "https" and parsed.hostname == "pypi.org" and len(parts) >= 2 and parts[0] == "project":
                packages.append(parts[1])
        return sorted({re.sub(r"[-_.]+", "-", v).lower() for v in packages if _PACKAGE.fullmatch(v) and len(v) <= 200})
    if source == "github":
        repos = [str(v) for v in _values(person, "github_repos")]
        for link in links:
            parsed = urlsplit(str(link))
            parts = parsed.path.strip("/").split("/")
            if parsed.scheme == "https" and parsed.hostname == "github.com" and len(parts) >= 2:
                repos.append("/".join(parts[:2]).removesuffix(".git"))
        targets = {v for v in repos if len(v.split("/")) == 2 and all(_GH_PART.fullmatch(p) and p not in {".", ".."} for p in v.split("/"))}
        # Only known selected identities. This is a bounded public software
        # list, never the user-profile/contact API or a people search.
        login = str(person.get("github_username") or "")
        if not targets and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", login):
            targets.add("user:" + login)
        for org in _values(person, "github_orgs"):
            if isinstance(org, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", org):
                targets.add("org:" + org)
        return sorted(targets)
    return []


def plan_refresh(
    people: list[dict[str, Any]], sources: list[str] | None = None, *,
    max_requests: int = 20, max_items: int = 50, adapter_mode: bool = False,
    max_bytes_per_run: int = 16384, max_cost_usd: float = 0.0,
    max_graphql_points: int = 5000, persistence_mode: str = "lookup",
) -> dict[str, Any]:
    """Describe bounded work from existing IDs/links, without I/O.

    Optional person fields: hn_item_ids, pypi_packages, github_repos,
    source_urls, website_url, projects[{url,repo_url}], dois, papers[{doi}].
    github_username is a fallback bounded public repository-list identifier.
    No name-only search or user-profile harvest.
    """
    _limit(max_requests, 20, "max_requests")
    # Ephemeral lookup plans may page up to 100 items; persisted automatic
    # plans keep the baseline 50-item ceiling.
    _limit(max_items, 100 if (adapter_mode and persistence_mode == "lookup") else 50, "max_items")
    if adapter_mode:
        return _plan_adapter_refresh(
            people, sources, max_requests=max_requests, max_items=max_items,
            max_bytes_per_run=max_bytes_per_run, max_cost_usd=max_cost_usd,
            max_graphql_points=max_graphql_points, persistence_mode=persistence_mode)
    registry = {row["name"]: row for row in list_providers()}
    chosen = list(dict.fromkeys(sources if sources is not None else ["github", "crossref", "europe_pmc", "hn", "pypi"]))
    unknown = [source for source in chosen if source not in registry]
    if unknown:
        raise ValueError("Unknown source: " + ", ".join(unknown))
    jobs: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for source in chosen:
        state = registry[source]
        if not state["query_enabled"]:
            skipped.append({"source": source, "status": "permission_hold", "reason": state["reason"]})
            continue
        for person in people:
            person_id = str(person.get("id") or "")
            if not person_id:
                continue
            for target in _targets(person, source):
                key = source, person_id, target
                if key not in seen:
                    seen.add(key)
                    jobs.append({"source": source, "person_id": person_id, "target": target})
        if not any(job["source"] == source for job in jobs):
            skipped.append({"source": source, "status": "no_identifiers", "reason": "No existing explicitly linked provider identifiers."})
    return {
        "schema_version": 1, "status": "planned", "sources": chosen,
        "jobs": jobs[:max_items], "jobs_total": len(jobs),
        "jobs_truncated": len(jobs) > max_items, "skipped": skipped,
        "max_requests": max_requests, "max_items": max_items,
        "cursor": {"next_job": 0},
        "note": "No network or writes. Execute requires explicit allow_network=True; permission holds remain.",
    }


def _plan_adapter_refresh(people, sources, **limits):
    """Explicit contract-v3 planning; baseline callers never enter this path."""
    from scrapers.sources import SourceBudget, get_adapter, register_builtin_adapters
    from scrapers.sources.registry import CONTRACT_VERSION
    from scrapers.sources.github_graphql import plan_batch
    register_builtin_adapters()
    SourceBudget(limits["max_requests"], limits["max_items"],
                 max_bytes_per_run=limits["max_bytes_per_run"],
                 max_cost_usd=limits["max_cost_usd"],
                 max_graphql_points=limits["max_graphql_points"])
    if limits["persistence_mode"] not in {"lookup", "automatic"}:
        raise ValueError("Unknown persistence mode.")
    if not isinstance(people, list) or len(people) > 100:
        raise ValueError("Adapter planning requires at most 100 records.")
    registry = {row["name"]: row for row in list_providers(include_adapters=True)}
    chosen = list(dict.fromkeys(sources if sources is not None else
                               ["github", "crossref", "europe_pmc", "hn", "pypi"]))
    jobs, skipped = [], []
    for source in chosen:
        if source not in registry:
            raise ValueError("Unknown source: " + str(source))
        if not registry[source]["query_enabled"]:
            skipped.append({"source": source, "status": "permission_hold"})
            continue
        before = len(jobs)
        _, _, planner = get_adapter(source)
        records = people
        if source == "github":
            # Reuse the existing URL/project parsing, with explicit repos taking
            # precedence over username fallback. Organizations are not people.
            records = [{**row, "github_repos": [target for target in _targets(row, "github")
                                                if not target.startswith(("user:", "org:"))]}
                       for row in people]
            for start in range(0, len(records), 20):
                job = plan_batch(records[start:start + 20])
                if job["target"]:
                    jobs.append(job)
        elif planner:
            for row in records:
                jobs.extend(job for job in planner(row) if job["source"] == source)
        if before == len(jobs):
            skipped.append({"source": source, "status": "no_identifiers",
                            "reason": "No approved stored identifier; missing coverage is not negative talent evidence."})
    return {"schema_version": 2, "adapter_contract_version": CONTRACT_VERSION,
            "status": "planned", "sources": chosen, "jobs": jobs[:50],
            "jobs_total": len(jobs), "jobs_truncated": len(jobs) > 50,
            "skipped": skipped, "cursor": {"next_job": 0}, **limits,
            "note": "No HTTP or database writes. Lookup output cannot be committed implicitly."}


def plan_lookup(query: dict[str, Any], *, max_requests=10, max_items=10,
                max_bytes_per_run=16384, max_cost_usd=0.0, max_graphql_points=100):
    """Typed, transient lookup: source + identifier_kind + target, no private extras.

    The adapter validates its declared target before the first provider request.
    Search routes (e.g. OpenAlex name_institution) return candidates, never links.
    """
    from scrapers.sources import SourceBudget, get_adapter, register_builtin_adapters
    from scrapers.sources.registry import CONTRACT_VERSION
    allowed = {"source", "identifier_kind", "target", "person_id", "expected_author_id", "tracked_entity"}
    if not isinstance(query, dict) or set(query) - allowed or not {"source", "identifier_kind", "target"} <= query.keys():
        raise ValueError("Lookup requires only a source, declared identifier kind and public target.")
    _limit(max_requests, 20, "max_requests")
    _limit(max_items, 100, "max_items")
    SourceBudget(max_requests, max_items, max_bytes_per_run=max_bytes_per_run,
                 max_cost_usd=max_cost_usd, max_graphql_points=max_graphql_points)
    register_builtin_adapters()
    if query["source"] not in _BUILTIN_ADAPTER_NAMES:
        raise ValueError("Source is not an approved lookup adapter.")
    spec, _, _ = get_adapter(query["source"])
    if query["source"] == "sbir_sttr":
        raise ValueError("SBIR source access remains held.")
    if spec.access != "allowed_metadata" or query["identifier_kind"] not in spec.identifier_kinds:
        raise ValueError("Unsupported or held lookup.")
    from scrapers.sources.registry import _compact_fields
    _compact_fields(query["target"])
    if len(json.dumps(query, allow_nan=False).encode()) > 4096:
        raise ValueError("Lookup query is too large.")
    return {"schema_version": 2, "adapter_contract_version": CONTRACT_VERSION,
            "status": "planned", "jobs": [dict(query)], "sources": [spec.name],
            "skipped": [], "cursor": {"next_job": 0}, "persistence_mode": "lookup",
            "max_requests": max_requests, "max_items": max_items,
            "max_bytes_per_run": max_bytes_per_run, "max_cost_usd": max_cost_usd,
            "max_graphql_points": max_graphql_points}


def materialize_person_candidates(result, *, observed_at=None):
    """Pure conversion of untracked lookup authors to reviewable complete facts.

    Keeping one records relevance, not confirmed identity. This never creates
    a builder, links an identifier or converts tracked-person identity proposals.
    """
    if (not isinstance(result, dict) or result.get("persistence_mode") != "lookup"
            or result.get("persistable") is not False):
        raise ValueError("Candidate materialization requires an ephemeral lookup result.")
    stamp = observed_at or datetime.now(timezone.utc).isoformat()
    try:
        date = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if date.utcoffset() != timezone.utc.utcoffset(date):
            raise ValueError
    except (AttributeError, ValueError, TypeError):
        raise ValueError("Candidate observation date must be aware UTC.") from None
    candidates = result.get("candidates", [])
    if not isinstance(candidates, list) or len(candidates) > 30:
        raise ValueError("Candidate response must be one bounded lookup page.")

    def safe_text(value, limit):
        return (isinstance(value, str) and 0 < len(value) <= limit
                and not re.search(r"[\x00-\x1f\x7f<>@]", value))

    facts, seen = [], set()
    for wrapper in candidates:
        if not isinstance(wrapper, dict) or wrapper.get("person_id") is not None:
            continue
        candidate = wrapper.get("candidate")
        if not isinstance(candidate, dict) or candidate.get("schema"):
            continue
        author = candidate.get("author")
        if not isinstance(author, dict):
            continue
        author_id, name = author.get("id"), author.get("display_name")
        if (not isinstance(author_id, str) or not re.fullmatch(r"A[0-9]{1,15}", author_id)
                or not safe_text(name, 160) or author_id in seen):
            continue
        works = []
        work_rows = candidate.get("works") or []
        if not isinstance(work_rows, list):
            continue
        for row in work_rows[:25]:
            if not isinstance(row, dict):
                continue
            work = {}
            work_id, doi = row.get("openalex_work_id"), row.get("doi")
            if isinstance(work_id, str) and re.fullmatch(r"W[0-9]{1,15}", work_id):
                work["openalex_work_id"] = work_id
            if isinstance(doi, str) and _doi(doi) == doi and safe_text(doi, 214):
                work["doi"] = doi
            if not work:
                continue
            year = row.get("publication_year")
            if type(year) is int and 1500 <= year <= 2100:
                work["publication_year"] = year
            if row.get("authorship_position") in {"first", "middle", "last"}:
                work["authorship_position"] = row["authorship_position"]
            works.append(work)
            if len(works) == 3:
                break
        # A provider name alone is not a useful professional evidence candidate.
        if not works:
            continue
        rors = []
        affiliations = candidate.get("affiliations") or []
        if not isinstance(affiliations, list):
            affiliations = []
        for row in affiliations[:25]:
            rid = row.get("ror_id") if isinstance(row, dict) else None
            if isinstance(rid, str) and re.fullmatch(r"0[a-z0-9]{8}", rid) and rid not in rors:
                rors.append(rid)
        data = {"openalex_author_id": author_id, "display_name": name,
                "identity_status": "unconfirmed_provider_candidate", "review_only": True,
                "institution_ror_ids": rors[:5], "works": works}
        orcid = author.get("orcid")
        if isinstance(orcid, str) and re.fullmatch(
                r"(?:https://orcid\.org/)?[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X]", orcid):
            data.update(orcid=orcid, orcid_status="provider_asserted")
        fact = {"source": "openalex", "source_id": "candidate:" + author_id,
                "source_url": "https://openalex.org/" + author_id, "observed_at": stamp,
                "person_id": None, "kind": "person_candidate",
                "storage_class": "unlinked_discovery", "data": data}
        def size():
            return len(json.dumps(fact, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":"), allow_nan=False).encode())
        while size() > 2048 and len(works) > 1:
            works.pop()
        if size() > 2048:
            continue
        facts.append(fact)
        seen.add(author_id)
    return facts


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Provider redirects are not followed")


def _public_json(url: str) -> Any:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in _HOSTS or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Unapproved provider URL")
    request = Request(url, headers={"User-Agent": "Macondo-public-metadata/1.0", "Accept": "application/json"})
    with build_opener(_NoRedirect).open(request, timeout=15) as response:
        body = response.read(1024 * 1024 + 1)
    if len(body) > 1024 * 1024:
        raise ValueError("Provider response exceeds metadata size cap")
    return json.loads(body)


def _observation(job: dict[str, Any], source_id: str, url: str, kind: str, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": job["source"], "source_id": source_id, "source_url": url,
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "person_id": job["person_id"], "kind": kind, "data": data,
    }


def _collect(job: dict[str, Any], fetch: Callable[[str], Any], budget: RequestBudget) -> list[dict[str, Any]]:
    source, target = job["source"], job["target"]
    if source == "hn":
        if not re.fullmatch(r"[1-9][0-9]{0,11}", target):
            raise ValueError("Invalid HN item ID")
        payload = fetch(f"https://hacker-news.firebaseio.com/v0/item/{target}.json")
        budget.item()
        if payload is None:
            return []
        if not isinstance(payload, dict) or str(payload.get("id")) != target:
            raise ValueError("Unexpected HN item schema/identity")
        if payload.get("deleted") or payload.get("dead"):
            return [_observation(job, f"item:{target}", f"https://news.ycombinator.com/item?id={target}",
                                 "source_unavailable", {"deleted": bool(payload.get("deleted")), "dead": bool(payload.get("dead"))})]
        if payload.get("type") != "story":
            return []
        data = {key: payload[key] for key in ("title", "url", "time", "score", "descendants") if key in payload}
        # Deliberately omit author/profile, comments, text, and contact data.
        kind = "project_launch" if str(payload.get("title", "")).startswith("Show HN:") else "public_artifact"
        return [_observation(job, f"item:{target}", f"https://news.ycombinator.com/item?id={target}", kind, data)]
    if source == "pypi":
        if not _PACKAGE.fullmatch(target):
            raise ValueError("Invalid PyPI package")
        payload = fetch(f"https://pypi.org/pypi/{quote(target, safe='')}/json")
        budget.item()
        if not isinstance(payload, dict) or not isinstance(payload.get("info"), dict):
            raise ValueError("Unexpected PyPI metadata schema")
        info = payload["info"]
        name = re.sub(r"[-_.]+", "-", str(info.get("name") or "")).lower()
        if name != target:
            raise ValueError("PyPI package identity mismatch")
        version = str(info.get("version") or "")
        if not version:
            raise ValueError("Missing package version")
        files = payload.get("releases", {}).get(version, []) if isinstance(payload.get("releases"), dict) else []
        times = [row["upload_time_iso_8601"] for row in files if isinstance(row, dict) and row.get("upload_time_iso_8601")]
        data = {"package": name, "version": version, "release_at": min(times) if times else None}
        return [_observation(job, f"package:{name}:{version}", f"https://pypi.org/project/{name}/", "package_release", data)]
    if source == "crossref":
        if _doi(target) != target:
            raise ValueError("Invalid DOI")
        payload = fetch("https://api.crossref.org/works/" + quote(target, safe=""))
        budget.item()
        message = payload.get("message") if isinstance(payload, dict) else None
        if not isinstance(message, dict) or _doi(message.get("DOI")) != target:
            raise ValueError("Unexpected Crossref metadata schema/identity")
        data = {key: message[key] for key in ("DOI", "title", "type", "published", "created", "deposited", "is-referenced-by-count", "relation") if key in message}
        # No abstracts or author/contact payloads retained.
        return [_observation(job, f"doi:{target}", "https://doi.org/" + target, "publication", data)]
    if source == "europe_pmc":
        if _doi(target) != target:
            raise ValueError("Invalid DOI")
        remaining = min(2, budget.max_items - budget.items_used)
        escaped = target.replace("\\", "\\\\").replace('"', '\\"')
        params = urlencode({"query": f'DOI:"{escaped}"', "format": "json",
                            "resultType": "lite", "pageSize": remaining})
        payload = fetch("https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + params)
        rows = (payload.get("resultList") or {}).get("result") if isinstance(payload, dict) else None
        if not isinstance(rows, list) or not isinstance(payload.get("hitCount"), int):
            raise ValueError("Unexpected Europe PMC metadata schema")
        budget.window_limited = payload["hitCount"] > remaining
        result = []
        for row in rows[:remaining]:
            budget.item()
            if not isinstance(row, dict) or _doi(row.get("doi")) != target:
                raise ValueError("Europe PMC DOI identity mismatch")
            source, identifier = str(row.get("source") or ""), str(row.get("id") or "")
            if not re.fullmatch(r"[A-Z]{2,6}", source) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", identifier):
                raise ValueError("Unexpected Europe PMC source identity")
            data = {key: row[key] for key in ("doi", "pmid", "pmcid", "title", "pubYear",
                    "firstPublicationDate", "citedByCount", "isOpenAccess", "pubType") if key in row}
            # Deliberately omit authorString, affiliations, grants' contacts,
            # abstract and fullTextUrlList; article access is not a reuse license.
            if row.get("firstPublicationDate"):
                data["published_at"] = row["firstPublicationDate"]
            result.append(_observation(job, f"{source}:{identifier}",
                          f"https://europepmc.org/article/{source}/{identifier}", "publication", data))
        return result
    if source == "github":
        remaining = budget.max_items - budget.items_used
        if target.startswith("user:"):
            login = target.removeprefix("user:")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", login):
                raise ValueError("Invalid GitHub login")
            payload = fetch(f"https://api.github.com/users/{login}/repos?type=owner&sort=updated&per_page={min(10, remaining)}")
            if not isinstance(payload, list):
                raise ValueError("Unexpected GitHub repository-list schema")
            budget.window_limited = len(payload) >= min(10, remaining)
            result = []
            for repo in payload[:min(10, remaining)]:
                budget.item()
                if not isinstance(repo, dict) or repo.get("private") is not False or not repo.get("id") or not repo.get("full_name"):
                    raise ValueError("Unexpected public GitHub repository schema")
                full_name = str(repo["full_name"])
                if len(full_name.split("/")) != 2 or full_name.split("/")[0].lower() != login.lower() or not all(_GH_PART.fullmatch(part) for part in full_name.split("/")):
                    raise ValueError("GitHub repository owner identity mismatch")
                data = {key: repo[key] for key in ("id", "full_name", "stargazers_count", "forks_count", "pushed_at", "updated_at", "created_at", "fork", "archived", "language", "topics") if key in repo}
                result.append(_observation(job, f"repo:{repo['id']}", f"https://github.com/{repo['full_name']}", "software_repository", data))
            return result
        if target.startswith("org:"):
            org = target.removeprefix("org:")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", org):
                raise ValueError("Invalid GitHub organization")
            payload = fetch(f"https://api.github.com/orgs/{org}")
            budget.item()
            if not isinstance(payload, dict) or payload.get("type") != "Organization" or not payload.get("id") or str(payload.get("login", "")).lower() != org.lower():
                raise ValueError("Unexpected GitHub organization schema")
            data = {key: payload[key] for key in ("id", "login", "created_at", "updated_at", "public_repos") if key in payload}
            return [_observation(job, f"org:{payload['id']}", f"https://github.com/{org}", "software_organization", data)]
        if len(target.split("/")) != 2 or not all(_GH_PART.fullmatch(part) and part not in {".", ".."} for part in target.split("/")):
            raise ValueError("Invalid GitHub repository")
        payload = fetch("https://api.github.com/repos/" + target)
        budget.item()
        if not isinstance(payload, dict) or payload.get("private") is not False or not payload.get("id") or str(payload.get("full_name", "")).lower() != target.lower():
            raise ValueError("Unexpected public GitHub repository schema/identity")
        data = {key: payload[key] for key in ("id", "full_name", "stargazers_count", "forks_count", "pushed_at", "updated_at", "created_at", "fork", "archived", "language", "topics") if key in payload}
        result = [_observation(job, f"repo:{payload['id']}", f"https://github.com/{target}", "software_repository", data)]
        # Releases are optional work under the SAME run budget. Lack of budget
        # is not a provider failure or an assertion that there are no releases.
        remaining = budget.max_items - budget.items_used
        if remaining and budget.requests_used < budget.max_requests:
            try:
                releases = fetch(f"https://api.github.com/repos/{target}/releases?per_page={min(5, remaining)}")
                if not isinstance(releases, list):
                    raise ValueError("Unexpected GitHub release-list schema")
                budget.window_limited = len(releases) >= min(5, remaining)
                for release in releases[:min(5, remaining)]:
                    budget.item()
                    if not isinstance(release, dict) or not release.get("id"):
                        raise ValueError("Unexpected GitHub release schema")
                    if release.get("draft"):
                        continue
                    data = {key: release[key] for key in ("id", "tag_name", "published_at", "prerelease") if key in release}
                    result.append(_observation(job, f"release:{release['id']}", f"https://github.com/{target}/releases/tag/{quote(str(release.get('tag_name') or ''), safe='')}", "software_release", data))
            except _DeadlineReached:
                raise _DeadlineReached(result) from None
            except Exception as exc:
                raise _PartialObservationError(result, _http_failure_metadata(exc) if isinstance(exc, HTTPError) else None) from None
        else:
            budget.window_limited = True
        return result
    raise ValueError("Unsupported or held provider")


def execute_refresh(
    plan: dict[str, Any], *, allow_network: bool = False,
    transport: Callable[[str], Any] | None = None,
    deadline_at: datetime | None = None,
) -> dict[str, Any]:
    """Execute an approved bounded plan, returning observations only.

    Plan contents are revalidated: editing a plan cannot bypass registry holds.
    No retries, background work, persistence, credentials or implicit discovery.
    deadline_at is an optional aware UTC datetime, already reduced by the
    caller's lease/day commit margin. It is checked before each HTTP call.
    """
    if "adapter_contract_version" in plan:
        from scrapers.sources import execute_source_plan, register_builtin_adapters
        from scrapers.sources.registry import CONTRACT_VERSION
        if plan["adapter_contract_version"] != CONTRACT_VERSION:
            raise ValueError("Adapter contract version mismatch.")
        _limit(plan.get("max_requests", 20), 20, "max_requests")
        _limit(plan.get("max_items", 50),
               100 if plan.get("persistence_mode", "lookup") == "lookup" else 50, "max_items")
        if any(job.get("source") == "sbir_sttr" for job in plan.get("jobs", [])
               if isinstance(job, dict)):
            raise ValueError("SBIR source access remains held; no provider execution.")
        register_builtin_adapters()
        return execute_source_plan(plan, allow_network=allow_network, transport=transport,
                                   deadline_at=deadline_at,
                                   mode=plan.get("persistence_mode", "lookup"))
    deadline_timestamp = None
    if deadline_at is not None:
        if not isinstance(deadline_at, datetime) or deadline_at.utcoffset() != timezone.utc.utcoffset(deadline_at):
            raise ValueError("deadline_at must be an aware UTC datetime.")
        deadline_timestamp = deadline_at.timestamp()
    budget = RequestBudget(plan.get("max_requests", 20), plan.get("max_items", 50))
    result: dict[str, Any] = {
        "status": "planned", "observations": [], "requests_used": 0, "items_used": 0,
        "cursor": {"next_job": 0}, "errors": [], "source_runs": list(plan.get("skipped", [])),
        "complete": False, "window_limited": bool(plan.get("jobs_truncated")),
    }
    if not allow_network:
        return result
    registry = {row["name"]: row for row in list_providers()}
    last_request = 0.0
    deadline_error = {"type": "DeadlineReached", "code": "deadline_reached",
                      "message": "Provider execution deadline reached."}

    def check_deadline(observations=None) -> None:
        if deadline_timestamp is not None and time.time() >= deadline_timestamp:
            raise _DeadlineReached(observations)

    def fetch(url: str) -> Any:
        nonlocal last_request
        check_deadline()
        if transport:
            budget.request()
            return transport(url)
        # Conservative serial reads, no concurrency or retry amplification.
        time.sleep(max(0, 1.0 - (time.monotonic() - last_request)))
        check_deadline()
        budget.request()
        last_request = time.monotonic()
        return _public_json(url)
    jobs = plan.get("jobs", [])
    if not isinstance(jobs, list) or len(jobs) > 50:
        raise ValueError("Invalid or oversized job plan")
    start = plan.get("cursor", {}).get("next_job", 0)
    if isinstance(start, bool) or not isinstance(start, int) or not 0 <= start <= len(jobs):
        raise ValueError("Invalid cursor")
    result["cursor"]["next_job"] = start
    result["status"] = "empty"
    for index, job in enumerate(jobs[start:], start):
        source = job.get("source")
        state = registry.get(source)
        if not state or not state["query_enabled"] or state["permission_status"] == "permission_hold":
            result["source_runs"].append({"source": source, "status": "permission_hold", "records_found": 0})
            result["cursor"]["next_job"] = index + 1
            continue
        if budget.requests_used >= budget.max_requests or budget.items_used >= budget.max_items:
            result["status"] = "bounded"
            break
        try:
            budget.window_limited = False
            observations = _collect(job, fetch, budget)
            # An in-flight read may return after the cutoff. Keep its facts
            # without claiming completion or advancing this job's cursor.
            check_deadline(observations)
            result["observations"].extend(observations)
            result["window_limited"] = result["window_limited"] or budget.window_limited
            result["source_runs"].append({"source": source, "status": "observed" if observations else "empty", "records_found": len(observations), "complete": not budget.window_limited})
        except BudgetExhausted:
            result["status"] = "bounded"
            break
        except _DeadlineReached as exc:
            result["observations"].extend(exc.observations)
            result["errors"].append({"source": source, **deadline_error})
            result["source_runs"].append({"source": source, "status": "partial" if exc.observations else "failed", "records_found": len(exc.observations), "complete": False})
            break
        except _PartialObservationError as exc:
            result["observations"].extend(exc.observations)
            result["errors"].append({"source": source, "type": "PartialRequestFailure", "message": "Artifact facts retained; optional release request failed.", **exc.http_metadata})
            result["source_runs"].append({"source": source, "status": "partial", "records_found": len(exc.observations)})
            if exc.http_metadata.get("http_status") in {403, 429}:
                break
        except HTTPError as exc:
            metadata = _http_failure_metadata(exc)
            result["errors"].append({"source": source, "type": "HTTPError", "message": "Provider read failed; response body omitted.", **metadata})
            result["source_runs"].append({"source": source, "status": "failed", "records_found": 0, "complete": False})
            if metadata.get("http_status") in {403, 429}:
                # Do not hammer an exhausted/denied provider, rotate identity,
                # or spend the rest of a run's budget on predictable failures.
                break
        except Exception as exc:
            # No raw response bodies, credentials, or user content in errors.
            result["errors"].append({"source": source, "type": type(exc).__name__, "message": "Provider request or schema validation failed."})
            result["source_runs"].append({"source": source, "status": "failed", "records_found": 0})
        if deadline_timestamp is not None and time.time() >= deadline_timestamp:
            # Failed in-flight reads also must not advance a late cursor.
            result["errors"].append({"source": source, **deadline_error})
            result["source_runs"][-1]["complete"] = False
            result["source_runs"][-1]["status"] = "partial" if result["source_runs"][-1]["records_found"] else "failed"
            break
        result["cursor"]["next_job"] = index + 1
    if result["errors"]:
        result["status"] = "partial" if result["observations"] else "failed"
    elif result["window_limited"]:
        result["status"] = "bounded"
    elif result["status"] != "bounded":
        result["status"] = "observed" if result["observations"] else "empty"
    result["requests_used"] = budget.requests_used
    result["items_used"] = budget.items_used
    result["complete"] = bool(budget.requests_used) and result["status"] in {"observed", "empty"}
    return result

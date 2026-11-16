"""Policy-budgeted adapter protocol, counted transport and offline registry.

Legacy provider defaults remain unchanged; adapter plans opt in explicitly.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener
from urllib.robotparser import RobotFileParser

from scrapers.providers import _NoRedirect, _http_failure_metadata

CONTRACT_VERSION = 3


class _NotModified:
    def __repr__(self):
        return "NOT_MODIFIED"


NOT_MODIFIED = _NotModified()


@dataclass(frozen=True)
class AdapterSpec:
    name: str
    identifier_kinds: tuple[str, ...]
    hosts: tuple[str, ...]
    terms_url: str
    terms_reviewed_on: str
    rate_limit: dict[str, Any]
    access: str = "allowed_metadata"
    page_fetch: bool = False
    robots_policy: str = "not_applicable_api"
    credential_env: tuple[str, ...] = ()
    max_fact_bytes: int = 1024
    fact_kinds: dict[str, str] = field(default_factory=dict)
    max_unlinked_per_run: int = 0
    contract_version: int = CONTRACT_VERSION
    claim_kinds: tuple[str, ...] = ()


class SourceError(Exception):
    """Only fixed codes and sanitized metadata cross the transport boundary."""
    def __init__(self, code: str, **metadata):
        self.code = code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", code) else "source_error"
        self.metadata = {
            key: value for key, value in metadata.items()
            if ((key == "http_status" and type(value) is int and 100 <= value <= 599)
                or (key == "retry_after_seconds" and type(value) is int and 0 <= value <= 604800)
                or (key == "rate_limit_reset_at" and type(value) is int and 0 <= value <= 4102444800)
                or (key == "rate_limit_remaining" and type(value) is int and 0 <= value <= 1_000_000_000)
                or (key == "backoff_requires_review" and type(value) is bool))
        }
        super().__init__(self.code)


@dataclass
class SourceResponse:
    payload: Any
    headers: dict[str, str] = field(default_factory=dict)
    status: int = 200


@dataclass
class SourceBudget:
    max_requests: int
    max_items: int
    max_graphql_points: int = 5000
    max_cost_usd: float = 0.0
    requests_used: int = 0
    items_used: int = 0
    returned_facts: int = 0
    graphql_cost: int = 0
    cost_usd: float = 0.0
    max_bytes_per_run: int = 16384
    bytes_emitted: int = 0

    def __post_init__(self):
        for value in (self.max_requests, self.max_items, self.max_graphql_points):
            if type(value) is not int or not 0 <= value <= 100000:
                raise ValueError("Source budget must use bounded nonnegative integers.")
        if type(self.max_cost_usd) not in (int, float) or not 0 <= self.max_cost_usd <= 100:
            raise ValueError("Source cost budget must be finite and bounded.")
        if type(self.max_bytes_per_run) is not int or not 0 <= self.max_bytes_per_run <= 10 * 1024 * 1024:
            raise ValueError("Source byte budget must be bounded.")


_ADAPTERS: dict[str, tuple[AdapterSpec, Callable, Callable | None]] = {}


def register_adapter(spec: AdapterSpec, collect: Callable, plan_jobs: Callable | None = None):
    if not isinstance(spec, AdapterSpec) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", spec.name):
        raise ValueError("Invalid adapter declaration.")
    if spec.contract_version != CONTRACT_VERSION:
        raise ValueError("Adapter contract version mismatch.")
    if not spec.hosts or not spec.identifier_kinds or not callable(collect):
        raise ValueError("Adapter requires identifiers, hosts and collect.")
    if not spec.terms_url.startswith("https://") or not spec.terms_reviewed_on or not spec.rate_limit:
        raise ValueError("Adapter requires terms and rate-limit declarations.")
    if spec.page_fetch and spec.robots_policy != "required":
        raise ValueError("Page adapters require robots checks.")
    if (not isinstance(spec.claim_kinds, tuple)
            or any(type(kind) is not str or kind not in {
                "published_name", "competition_result", "lab_membership"}
                for kind in spec.claim_kinds)
            or len(set(spec.claim_kinds)) != len(spec.claim_kinds)):
        raise ValueError("Adapter claim kinds must explicitly declare a unique approved subset.")
    if (type(spec.max_fact_bytes) is not int or not 1 <= spec.max_fact_bytes <= 2048 or
            not spec.fact_kinds or any(value not in {"linked", "unlinked_discovery", "linked_or_discovery"}
                                      for value in spec.fact_kinds.values()) or
            type(spec.max_unlinked_per_run) is not int or not 0 <= spec.max_unlinked_per_run <= 25):
        raise ValueError("Adapter requires compact fact and discovery limits.")
    current = _ADAPTERS.get(spec.name)
    if current and current != (spec, collect, plan_jobs):
        raise ValueError("Adapter already registered.")
    _ADAPTERS[spec.name] = (spec, collect, plan_jobs)
    return spec


def get_adapter(name: str):
    return _ADAPTERS[name]


def list_adapters() -> list[dict]:
    return [{"name": spec.name, "contract_version": CONTRACT_VERSION,
             "identifier_kinds": list(spec.identifier_kinds),
             "hosts": list(spec.hosts), "terms_url": spec.terms_url,
             "terms_reviewed_on": spec.terms_reviewed_on,
             "rate_limit": dict(spec.rate_limit), "access": spec.access,
             "page_fetch": spec.page_fetch, "robots_policy": spec.robots_policy,
             "max_fact_bytes": spec.max_fact_bytes, "fact_kinds": dict(spec.fact_kinds),
             "max_unlinked_per_run": spec.max_unlinked_per_run,
             "claim_kinds": list(spec.claim_kinds),
             "credential_env": list(spec.credential_env)}
            for spec, _, _ in sorted(_ADAPTERS.values(), key=lambda row: row[0].name)]


def credential(name: str, *, required=True) -> str | None:
    """Read environment/.env without printing or returning keys in results."""
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    value = os.environ.get(name)
    if required and not value:
        raise SourceError("credential_unavailable")
    return value


def _compact_fields(value):
    """Reject raw content, contact and credential fields on both output paths."""
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in {
                "html", "raw_html", "body", "raw", "response", "snapshot", "abstract",
                "full_text", "email", "phone", "address", "contacts", "authorization",
                "api_key", "access_token", "token", "password",
            }:
                raise SourceError("raw_or_contact_field_rejected")
            _compact_fields(item)
    elif isinstance(value, list):
        for item in value:
            _compact_fields(item)
    elif isinstance(value, str) and re.search(r"<\s*(?:html|body|script|div|p)\b", value, re.I):
        raise SourceError("raw_html_rejected")


class SourceContext:
    def __init__(self, spec, job, budget, *, transport=None, deadline_at=None,
                 allow_network=False, state=None, mode="automatic"):
        self.spec, self.job, self.budget = spec, job, budget
        self.transport, self.allow_network = transport, allow_network
        if mode not in {"automatic", "lookup"}:
            raise ValueError("Unknown source execution mode.")
        self.mode = mode
        self.output_skip = job.get("output_offset", 0) if mode == "lookup" else 0
        if type(self.output_skip) is not int or not 0 <= self.output_skip <= 100:
            raise ValueError("Invalid lookup output offset.")
        if deadline_at is not None and (
            not isinstance(deadline_at, datetime) or
            deadline_at.utcoffset() != timezone.utc.utcoffset(deadline_at)
        ):
            raise ValueError("deadline_at must be an aware UTC datetime.")
        self.deadline_at = deadline_at.timestamp() if deadline_at is not None else None
        self.observations: list[dict] = []
        self.candidates: list[dict] = []
        self.window_limited = False
        self.next_entry = None
        self.attempted_person_ids = None
        self.state = state if state is not None else {}
        self.last_response_headers: dict = {}
        # Read-only diagnostics for explicit research callers. Never request
        # bodies, authorization headers, credentialed URLs or persistence data.
        self.request_metrics: list[dict] = []

    @property
    def remaining_items(self):
        remaining = self.budget.max_items - self.budget.items_used
        if self.mode == "lookup":
            remaining -= self.state.get("outputs_before", 0) + self.state.get("candidate_count", 0)
            # A resumed job replays its bounded public read, skips the already
            # returned prefix, then emits the next page. No raw payload is kept.
            remaining += self.output_skip
        return max(0, remaining)

    def _output_gate(self):
        """Enforce lookup limits before mutating candidate/fact state."""
        if self.mode != "lookup":
            return True
        if self.output_skip:
            self.output_skip -= 1
            return False
        count = self.budget.items_used + self.state.get("candidate_count", 0)
        if self.state.get("outputs_before", 0) + count >= self.budget.max_items:
            raise SourceError("item_budget_exhausted")
        if count >= 30:
            raise SourceError("page_budget_exhausted")
        return True

    def check_deadline(self):
        if self.deadline_at is not None and time.time() >= self.deadline_at:
            raise SourceError("deadline_reached")

    def returned(self, count):
        if type(count) is not int or count < 0:
            raise ValueError("Invalid returned-fact count.")
        self.budget.returned_facts += count

    def graphql_points(self, count):
        if type(count) is not int or count < 0:
            raise SourceError("invalid_graphql_cost")
        self.budget.graphql_cost += count
        if self.budget.graphql_cost > self.budget.max_graphql_points:
            raise SourceError("graphql_budget_exhausted")

    def emit(self, source_id, source_url, kind, data, *, person_id=None):
        self._url(source_url, host_check=False)
        if not isinstance(data, dict) or "kind" in data:
            raise SourceError("invalid_observation")
        identifier = self.job.get("person_id") if person_id is None else person_id
        classification = self.spec.fact_kinds.get(kind)
        tracked = self.job.get("tracked_entity")
        linked = bool(identifier or (isinstance(tracked, dict) and
                      tracked.get("kind") in {"lab", "program", "company", "institution"}
                      and tracked.get("id")))
        storage_class = "linked" if linked else "unlinked_discovery"
        if classification not in {storage_class, "linked_or_discovery"}:
            raise SourceError("undeclared_fact_kind_or_linkage")
        unlinked = self.state.setdefault("unlinked", {}).get(self.spec.name, 0)
        # The unlinked cap protects persisted automatic runs. Lookup output is
        # ephemeral and bounded by the explicit lookup item/page budgets instead.
        if not linked and self.mode == "automatic" and unlinked >= self.spec.max_unlinked_per_run:
            raise SourceError("unlinked_budget_exhausted")
        _compact_fields(data)
        identity = (self.spec.name, identifier, str(tracked) if not identifier else None, str(source_id), kind)
        seen = self.state.setdefault("seen", set())
        if identity in seen:
            return
        if self.remaining_items <= 0:
            raise SourceError("item_budget_exhausted")
        observation = {
            "source": self.spec.name, "source_id": str(source_id),
            "source_url": source_url, "observed_at": datetime.now(timezone.utc).isoformat(),
            "person_id": identifier, "kind": kind, "data": data,
            "storage_class": storage_class,
            **({"tracked_entity": tracked} if linked and not identifier else {}),
        }
        try:
            size = len(json.dumps(observation, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":"), allow_nan=False).encode())
        except (TypeError, ValueError):
            raise SourceError("invalid_observation") from None
        if size > self.spec.max_fact_bytes:
            raise SourceError("fact_byte_cap_exceeded")
        if not self._output_gate():
            seen.add(identity)
            return
        if (self.budget.bytes_emitted + self.state.get("candidate_bytes", 0) + size
                > self.budget.max_bytes_per_run):
            raise SourceError("byte_budget_exhausted")
        self.observations.append(observation)
        self.budget.bytes_emitted += size
        if not linked:
            self.state["unlinked"][self.spec.name] = unlinked + 1
        seen.add(identity)
        self.budget.items_used += 1

    def propose(self, candidate):
        """OpenAlex-only transient authors, never a generic claim bypass."""
        if (self.spec.name != "openalex" or not isinstance(candidate, dict)
                or set(candidate) - {"author", "works", "affiliations", "coauthors"}
                or not isinstance(candidate.get("author"), dict)
                or not re.fullmatch(r"A[0-9]{1,15}", str(candidate["author"].get("id", "")))):
            raise SourceError("invalid_claim_proposal")
        self._append_candidate(candidate)

    def _append_candidate(self, candidate):
        """Count an already checked proposal without changing its schema."""
        try:
            encoded = json.dumps(candidate, allow_nan=False).encode()
        except (TypeError, ValueError):
            raise SourceError("invalid_claim_proposal") from None
        if (len(encoded) > 16384
                or (self.mode == "automatic" and
                    (len(self.candidates) >= 5 or self.state.get("candidate_count", 0) >= 25))):
            raise SourceError("candidate_budget_exhausted")
        _compact_fields(candidate)
        if not self._output_gate():
            return
        wrapped = {"person_id": self.job.get("person_id"), "candidate": candidate}
        size = len(json.dumps(wrapped, ensure_ascii=False, sort_keys=True,
                              separators=(",", ":"), allow_nan=False).encode())
        if (self.budget.bytes_emitted + self.state.get("candidate_bytes", 0) + size
                > self.budget.max_bytes_per_run):
            raise SourceError("byte_budget_exhausted")
        self.candidates.append(wrapped)
        self.state["candidate_bytes"] = self.state.get("candidate_bytes", 0) + size
        self.state["candidate_count"] = self.state.get("candidate_count", 0) + 1

    def propose_claim(self, kind, subject_ref, claims: dict, *, evidence_url,
                      observed_at=None):
        """Generic identity-claim proposal (identity_claim.v1), never auto-linked.

        The authoritative rules live in scrapers.identity_claims
        (validate_claim_candidate), owned by the identity-scorer owner. Until
        that module lands this boundary fails closed; it never falls back to a
        weaker local check. All claims stay review-only, never auto-linked.
        """
        if kind not in {"published_name", "competition_result", "lab_membership"}:
            raise SourceError("unsupported_claim_kind")
        if kind not in self.spec.claim_kinds:
            raise SourceError("undeclared_claim_kind")
        self._url(evidence_url)
        stamp = observed_at or datetime.now(timezone.utc).isoformat()
        try:
            observed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if observed.utcoffset() != timezone.utc.utcoffset(observed):
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise SourceError("invalid_claim_proposal") from None
        candidate = {"schema": "identity_claim.v1", "kind": kind,
                     "subject_ref": subject_ref, "claims": claims,
                     "evidence": {"url": evidence_url,
                                  "observed_at": stamp}}
        try:
            size = len(json.dumps(candidate, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":"), allow_nan=False).encode())
        except (TypeError, ValueError):
            raise SourceError("invalid_claim_proposal") from None
        if size > 2048:
            raise SourceError("invalid_claim_proposal")
        try:
            from scrapers.identity_claims import validate_claim_candidate
        except ImportError:
            raise SourceError("claim_validation_unavailable") from None
        try:
            candidate = validate_claim_candidate(
                candidate, as_of=datetime.now(timezone.utc),
                approved_hosts=tuple(self.spec.hosts) if kind == "lab_membership" else ())
            if not isinstance(candidate, dict):
                raise ValueError("Claim validator did not return normalized data.")
        except SourceError:
            raise
        except Exception:
            # The validator's strict rules stand; any rejection is a fixed code.
            raise SourceError("invalid_claim_proposal") from None
        self._append_candidate(candidate)

    def _url(self, url, *, host_check=True):
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.username or parsed.password or
                parsed.port not in (None, 443) or not parsed.hostname or
                (host_check and parsed.hostname not in self.spec.hosts) or
                re.search(r"(?:^|&)(?:api_key|key|token|access_token|email)=", parsed.query, re.I)):
            raise SourceError("unapproved_url")
        return parsed

    @property
    def response_validators(self) -> dict:
        """ETag/Last-Modified from the last real response, for compact revalidation."""
        return {key: self.last_response_headers[key]
                for key in ("etag", "last-modified") if key in self.last_response_headers
                and isinstance(self.last_response_headers[key], str)
                and re.fullmatch(r"[\x20-\x7e]{1,256}", self.last_response_headers[key])}

    def _request(self, url, *, method="GET", headers=None, body=None,
                 response_type="json", estimated_cost_usd=0.0, secret_query=None,
                 min_interval=None):
        self._url(url)
        if not self.allow_network:
            raise SourceError("network_not_enabled")
        self.check_deadline()
        if self.budget.requests_used >= self.budget.max_requests:
            raise SourceError("request_budget_exhausted")
        if (type(estimated_cost_usd) not in (int, float) or not math.isfinite(estimated_cost_usd)
                or estimated_cost_usd < 0
                or self.budget.cost_usd + estimated_cost_usd > self.budget.max_cost_usd + 1e-12):
            raise SourceError("cost_budget_exhausted")
        minimum = float(self.spec.rate_limit.get("min_interval_seconds", 1.0))
        if min_interval is not None:
            minimum = max(minimum, float(min_interval))
        if not math.isfinite(minimum) or minimum < 0:
            raise SourceError("invalid_request_interval")
        host = urlsplit(url).hostname
        last = self.state.setdefault("last_request", {}).get(host)
        earliest = self.state.setdefault("next_request_at", {}).get(host, 0.0)
        if last is not None:
            earliest = max(earliest, math.nextafter(last + minimum, math.inf) if minimum else last)
        if not self.transport:
            wait = max(0, earliest - time.monotonic())
            if self.deadline_at is not None and time.time() + wait >= self.deadline_at:
                raise SourceError("deadline_reached")
            time.sleep(wait)
        self.check_deadline()
        self.budget.requests_used += 1
        self.budget.cost_usd += estimated_cost_usd
        sent_at = time.monotonic()
        self.state["last_request"][host] = sent_at
        # Never round the minimum host interval down when adding float clocks.
        self.state["next_request_at"][host] = (
            math.nextafter(sent_at + minimum, math.inf) if minimum else sent_at)
        self.last_response_headers = {}
        headers = dict(headers or {})
        if (getattr(self, "persistence_mode", None) == "research"
                and getattr(self, "freshness_policy", {}).get("require_current_fetch", True)):
            # Request revalidation, without adding a cache or changing legacy reads.
            headers["Cache-Control"] = "no-cache"
        metric = {
            "method": method, "url": url,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "http_status": None, "response_bytes": None,
            "response_headers": {}, "body_decoded": False,
        }
        self.request_metrics.append(metric)

        def note_response(status, response_headers):
            metric["http_status"] = status
            metric["response_headers"] = {
                key.lower(): value for key, value in (response_headers or {}).items()
                if isinstance(key, str) and key.lower() in {
                    "x-ratelimit-reset", "x-ratelimit-remaining", "x-ratelimit-limit",
                    "x-ratelimit-credits-used", "retry-after", "ratelimit",
                    "ratelimit-policy", "x-rate-limit-limit", "x-rate-limit-interval",
                    "x-concurrency-limit", "deprecation", "sunset", "date", "age", "last-modified",
                } and isinstance(value, str) and len(value) <= 512
            }
        # The fixture hook receives public URLs and ephemeral headers/body only.
        # Providers requiring query credentials are appended only at real send.
        actual_url = url
        if secret_query:
            actual_url += ("&" if "?" in url else "?") + urlencode(secret_query)
        try:
            if self.transport:
                response = self.transport(url, method=method, headers=headers or {},
                                          body=body, response_type=response_type)
                if not isinstance(response, SourceResponse):
                    response = SourceResponse(response)
            else:
                payload = json.dumps(body).encode() if body is not None else None
                request = Request(actual_url, data=payload, method=method, headers={
                    "User-Agent": "Macondo-public-metadata/2.0",
                    "Accept": "application/json" if response_type == "json" else "text/plain",
                    **({"Content-Type": "application/json"} if body is not None else {}),
                    **(headers or {}),
                })
                timeout = (15 if self.deadline_at is None else
                           max(0.001, min(15, self.deadline_at - time.time())))
                with build_opener(_NoRedirect).open(request, timeout=timeout) as raw:
                    note_response(raw.status, raw.headers)
                    content = raw.read(2 * 1024 * 1024 + 1)
                    metric["response_bytes"] = len(content)
                    if len(content) > 2 * 1024 * 1024:
                        raise SourceError("response_too_large")
                    response = SourceResponse(
                        (None if raw.status == 304 else json.loads(content)) if response_type == "json"
                        else content.decode("utf-8", "replace"),
                        dict(raw.headers), raw.status)
            note_response(response.status, response.headers)
            if response.status >= 400:
                raise HTTPError(url, response.status, "", response.headers, None)
            self.last_response_headers = {
                key.lower(): value for key, value in response.headers.items()
                if key.lower() in {"x-ratelimit-reset", "x-ratelimit-remaining",
                                  "retry-after", "x-ratelimit-limit", "etag", "last-modified"}}
            if response.status == 304:
                return NOT_MODIFIED
            metric["body_decoded"] = True
            return response.payload
        except HTTPError as exc:
            note_response(exc.code, exc.headers)
            if exc.code == 304:
                self.last_response_headers = {
                    key.lower(): value for key, value in exc.headers.items()
                    if key.lower() in {"etag", "last-modified"}} if exc.headers else {}
                return NOT_MODIFIED
            raise SourceError("http_error", **_http_failure_metadata(exc)) from None
        except SourceError:
            raise
        except Exception:
            raise SourceError("transport_or_schema_error") from None
        finally:
            metric["completed_at"] = datetime.now(timezone.utc).isoformat()
            metric["elapsed_seconds"] = round(time.monotonic() - sent_at, 6)

    def json(self, url, **kwargs):
        return self._request(url, response_type="json", **kwargs)

    def text(self, url, *, etag=None, last_modified=None, min_interval=None, **kwargs):
        """Robots-checked page read with optional conditional GET.

        Pass stored etag/last_modified to revalidate cheaply; a 304 returns the
        NOT_MODIFIED sentinel (adapters keep their existing compact fact and emit
        nothing). Fresh validators are exposed via ctx.response_validators.
        Effective spacing is the max of spec, per-target and robots Crawl-delay.
        """
        parsed = self._url(url)
        if not self.spec.page_fetch or self.spec.robots_policy != "required":
            raise SourceError("page_permission_hold")
        for validator in (etag, last_modified):
            # Malformed validators (header injection, wrong types) are rejected
            # before any HTTP, including the robots read.
            if validator is not None and (
                    not isinstance(validator, str)
                    or not re.fullmatch(r"[\x20-\x7e]{1,256}", validator)):
                raise SourceError("invalid_validator")
        origin = f"https://{parsed.hostname}"
        robots = self.state.setdefault("robots", {})
        target_minimum = min_interval if min_interval is not None else self.job.get("min_interval_seconds")
        if origin not in robots:
            text = self._request(origin + "/robots.txt", response_type="text", min_interval=target_minimum)
            parser = RobotFileParser()
            parser.parse(text.splitlines())
            robots[origin] = parser
        parser = robots[origin]
        if not parser.can_fetch("Macondo-public-metadata", url):
            raise SourceError("robots_disallowed")
        crawl_delay = parser.crawl_delay("Macondo-public-metadata")
        if crawl_delay:
            target_minimum = max(float(target_minimum or 0), float(crawl_delay))
        validators = self.state.setdefault("validators", {})
        stored = validators.get(url, {})
        etag = etag or stored.get("etag")
        last_modified = last_modified or stored.get("last-modified")
        headers = dict(kwargs.pop("headers", {}) or {})
        if etag:
            headers["If-None-Match"] = str(etag)
        if last_modified:
            headers["If-Modified-Since"] = str(last_modified)
        payload = self._request(url, response_type="text", headers=headers,
                                min_interval=target_minimum, **kwargs)
        fresh = self.response_validators
        if payload is NOT_MODIFIED:
            fresh = {**stored, **({"etag": etag} if etag else {}),
                     **({"last-modified": last_modified} if last_modified else {}), **fresh}
        validators[url] = fresh
        self.last_response_headers.update(fresh)
        return payload


def execute_source_plan(plan, *, allow_network=False, transport=None,
                        deadline_at=None, budget=None, mode="lookup"):
    """Run registered jobs with the legacy provider-result envelope, no writes."""
    budget = budget or SourceBudget(plan.get("max_requests", 20), plan.get("max_items", 50),
                                    max_graphql_points=plan.get("max_graphql_points", 5000),
                                    max_cost_usd=plan.get("max_cost_usd", 0.0),
                                    max_bytes_per_run=plan.get("max_bytes_per_run", 16384))
    if mode not in {"automatic", "lookup"}:
        raise ValueError("Unknown source execution mode.")
    if mode == "lookup" and budget.max_items > 100:
        raise ValueError("Lookup plans allow at most 100 ephemeral items.")
    # Lookup responses are ephemeral pages: at most 30 emitted facts per call,
    # resumable through the cursor. Automatic runs use the full item budget.
    page_items = 30 if mode == "lookup" else budget.max_items
    result = {"status": "planned", "observations": [], "errors": [], "source_runs": list(plan.get("skipped", [])),
              "cursor": dict(plan.get("cursor") or {"next_job": 0}), "complete": False,
              "window_limited": bool(plan.get("jobs_truncated")), "requests_used": 0, "items_used": 0,
              "bytes_emitted": 0, "persistence_mode": mode,
              "persistable": mode == "automatic", "candidates": []}
    result["execution_groups"] = []
    if not allow_network:
        return result
    jobs = plan.get("jobs", [])
    if not isinstance(jobs, list) or len(jobs) > 1000:
        raise ValueError("Invalid or oversized source job plan.")
    start = result["cursor"].get("next_job", 0)
    if type(start) is not int or not 0 <= start <= len(jobs):
        raise ValueError("Invalid cursor.")
    before = result["cursor"].get("lookup_items_used", 0) if mode == "lookup" else 0
    if type(before) is not int or not 0 <= before <= budget.max_items:
        raise ValueError("Invalid cumulative lookup count.")
    state = {"outputs_before": before}
    for index, job in enumerate(jobs[start:], start):
        if not isinstance(job, dict):
            raise ValueError("Invalid source job.")
        try:
            spec, collect, _ = get_adapter(job.get("source"))
        except (KeyError, TypeError):
            result["source_runs"].append({"source": job.get("source"), "status": "permission_hold",
                                         "records_found": 0, "complete": False})
            result["cursor"] = {"next_job": index + 1}
            continue
        job = dict(job)
        if index == start and "entry_offset" in result["cursor"]:
            job["entry_offset"] = result["cursor"]["entry_offset"]
        if index == start and "output_offset" in result["cursor"]:
            job["output_offset"] = result["cursor"]["output_offset"]
        ctx = SourceContext(spec, job, budget, transport=transport,
                            deadline_at=deadline_at, allow_network=True, state=state,
                            mode=mode)
        request_start, item_start = budget.requests_used, len(result["observations"])
        graphql_start, cost_start = budget.graphql_cost, budget.cost_usd
        error = None
        try:
            if spec.access != "allowed_metadata":
                raise SourceError("permission_hold")
            if job.get("identifier_kind") not in spec.identifier_kinds:
                raise SourceError("unsupported_identifier_kind")
            if ctx.remaining_items <= 0:
                raise SourceError("item_budget_exhausted")
            collect(job, ctx)
            ctx.check_deadline()
        except SourceError as exc:
            error = exc
        except Exception:
            error = SourceError("adapter_schema_error")
        result["observations"].extend(ctx.observations)
        result["candidates"].extend(ctx.candidates)
        result["window_limited"] |= ctx.window_limited
        bounded = error and error.code.endswith("budget_exhausted")
        status = ("bounded" if bounded else "partial" if ctx.observations else "failed") if error else (
            "bounded" if ctx.window_limited else "observed" if ctx.observations else "empty")
        result["source_runs"].append({"source": spec.name, "status": status,
                                     "records_found": len(ctx.observations),
                                     "requests_used": budget.requests_used - request_start,
                                     "complete": not error and not ctx.window_limited,
                                     **({"person_ids": ctx.attempted_person_ids}
                                        if ctx.attempted_person_ids is not None else {})})
        target_ids = ([job["resource_target_id"]] if job.get("resource_target_id") else
                      ctx.attempted_person_ids if ctx.attempted_person_ids is not None else
                      [job["person_id"]] if job.get("person_id") else
                      [job["tracked_entity"]["id"]] if isinstance(job.get("tracked_entity"), dict)
                      and job["tracked_entity"].get("id") else [])
        result["execution_groups"].append({
            "job_index": index, "source": spec.name, "target_ids": target_ids,
            "observation_start": item_start, "observation_end": len(result["observations"]),
            "requests_used": budget.requests_used - request_start,
            "github_points": budget.graphql_cost - graphql_start,
            "openalex_cost_usd": budget.cost_usd - cost_start,
            "complete": not error and not ctx.window_limited,
        })
        if error:
            result["bound_code"] = error.code if bounded else None
            if mode == "lookup" and bounded and (
                    error.code in {"page_budget_exhausted", "item_budget_exhausted"}):
                result["window_limited"] = True
                result["cursor"]["output_offset"] = (
                    job.get("output_offset", 0) + len(ctx.observations) + len(ctx.candidates))
            if not bounded:
                result["errors"].append({"source": spec.name, "type": "SourceError",
                                         "code": error.code, "message": "Source read incomplete.",
                                         **error.metadata})
            result["status"] = "bounded" if bounded else "partial" if result["observations"] else "failed"
            break
        if ctx.window_limited:
            result["status"] = "bounded"
            result["window_limited"] = True
            if ctx.next_entry is not None:
                result["cursor"]["entry_offset"] = ctx.next_entry
            break
        result["cursor"] = {"next_job": index + 1}
        if budget.items_used + state.get("candidate_count", 0) >= page_items and index + 1 < len(jobs):
            result["status"] = "bounded"
            result["window_limited"] = True
            break
    else:
        result["status"] = "bounded" if result["window_limited"] else "observed" if result["observations"] else "empty"
        result["complete"] = bool(budget.requests_used) and bool(jobs) and not result["window_limited"]
    result.update(requests_used=budget.requests_used, items_used=budget.items_used,
                  bytes_emitted=budget.bytes_emitted,
                  candidate_bytes=state.get("candidate_bytes", 0),
                  telemetry={"graphql_cost": budget.graphql_cost, "cost_usd": budget.cost_usd,
                             "graphql_cost_unknown": state.get("graphql_cost_unknown", False),
                             "github_rate_limit": state.get("github_rate_limit"),
                             "openalex_actual_cost_usd": state.get("openalex_actual_cost_usd"),
                             "openalex_rate_headers": state.get("openalex_rate_headers"),
                             "returned_facts": budget.returned_facts,
                             "saved_facts": budget.items_used})
    if mode == "lookup" and (before or result["window_limited"]):
        result["cursor"]["lookup_items_used"] = (
            before + budget.items_used + state.get("candidate_count", 0))
    return result

"""Stargate research: offline plan/export, explicit stateless source fetch.

Bundle v1: {schema_version, question, title, sources, sections, limitations, usage,
selected_names?, freshness_context?}. Unmarked bundles are archive/as-of exports.
Current contexts bind every selected source to an explicit outcome and current
citations to actual same-run retrieval metadata. Paragraph claim_scope defaults
to current in a current context; historical_context permits dated background.
Reprinting retains that original question/run, not currentness at export time.
A new external question needs a new plan/run; export cannot infer a new task.
Sources carry id/title/url, status/content_kind/evidence,
checked_at/published_at/provenance and tool{name,version,status,checked_at,
official_docs_url?,docs_checked_at?,api_version?,endpoint?}, optional freshness.
Sections contain heading and paragraphs{text,
citations:[source ids], basis}. Names contain name/affiliation/citations and
public_professional:true. No plan is evidence. Only fetch_research enables the
source gateway's network reads; no function saves database records. Offline
validation cannot authenticate a claimed tool result.

Explicit fetch input file: {"source": SOURCE, "query": {"identifier_kind": KIND,
"target": PUBLIC_STRING_OR_SOURCE_VALIDATED_OBJECT, ...APPROVED_PUBLIC_FIELDS}, "freshness"?: POLICY}.
The source gateway owns all route fields, bounds, evidence mapping and metrics.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

from scrapers.scouting_service import (
    ServiceError, clean_output, public_url, since_date,
)
from scrapers.research_freshness import (
    DEFAULT_BASES, current_source_eligibility, evaluate_window, normalize_policy,
    validate_source_freshness,
)

SCHEMA = "stargate.research.v1"
ACCEPTED_SCHEMAS = (SCHEMA, "macondo.research.v1")
KINDS = {"metadata", "abstract", "full_text", "web_page"}
STATUSES = {"retrieved", "metadata_only", "partial", "stale", "unavailable"}
TOOL_STATUSES = {"available", "unverified", "stale", "unavailable", "unsupported"}
SOURCE_OUTCOMES = {"checked_this_run", "checked_empty", "failed", "blocked", "not_checked"}
HELD = ("devpost", "product_hunt", "sbir_sttr", "linkedin", "contact_harvesting")


def _require(condition, message):
    if not condition:
        raise ServiceError("invalid_input", message)


def _shape(value, required, optional=()):
    _require(isinstance(value, dict) and set(required) <= value.keys()
             and not set(value) - set(required) - set(optional),
             "Research data has missing or unsupported fields; use the research bundle v1 contract.")


def _text(value, maximum=12000, *, prose=False):
    _require(isinstance(value, str) and value.strip() and len(value) <= maximum
             and not re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value),
             "Research text must be nonempty, bounded and free of control characters.")
    _require(clean_output(value) == value and not re.search(
        r"(?i)\b(?:bearer\s+\S+|sk-[a-z0-9_-]{16,}|AKIA[A-Z0-9]{16}|"
        r"(?:api[_ -]?key|access[_ -]?token|password|authorization|secret)\s*[:=]\s*\S+)"
        r"|-----BEGIN[\w ]*PRIVATE KEY", value),
        "Contacts and credentials are not accepted in research inputs.")
    _require(not re.search(r"(?i)(?<![a-z])drf(?![a-z])|dorm\s*room\s*fund", value),
             "Research exports must use public Factory scouting framing.")
    if prose:
        _require(not re.search(r"(?i)https?://", value),
                 "Put evidence URLs in sources and bind prose using citation IDs.")
    return value.strip()


def _url(value):
    value = _text(value, 2000)
    _require(not re.search(r"[\s<>\"\\]", value), "Evidence URLs must be plain public HTTP(S) URLs.")
    public_url(value)
    decoded = unquote(value)
    public_url(decoded)
    _text(decoded, 2000)
    parsed = urlsplit(decoded)
    _require(not re.search(r"(?i)(?:token|secret|password|api[_-]?key|email|phone)[=:]", parsed.fragment),
             "Evidence URL fragments must not carry contacts or credentials.")
    return value


def _date(value, *, timestamp=False):
    _text(value, 100)
    since_date(value)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _require(not timestamp or parsed.tzinfo is not None,
             "Retrieval and tool-check timestamps must include a timezone.")
    return value


def _policy(value=None):
    try:
        return normalize_policy(value)
    except (ValueError, TypeError, OverflowError):
        raise ServiceError("invalid_input", "Invalid research freshness policy.") from None


def _source_freshness(value):
    try:
        row = validate_source_freshness(value)
    except (ValueError, TypeError, KeyError, OverflowError):
        raise ServiceError("invalid_input", "Invalid source freshness evidence.") from None
    for limitation in row["limitations"]:
        _text(limitation, 1000, prose=True)
    return row


def _retrieval_this_run(value, context, *, empty=False):
    row = _source_freshness(value)
    try:
        result = current_source_eligibility(
            row, context["research_started_at"], allow_empty=empty, check_event_window=False)
    except (ValueError, TypeError, KeyError, OverflowError):
        raise ServiceError("invalid_input", "Invalid current-source retrieval evidence.") from None
    _require(result["eligible"], "Current evidence needs an actual eligible retrieval during this research run.")
    if empty:
        _require(row["retrieval_status"] == "checked_empty",
                 "checked_empty requires an actual empty response, not a handoff or source finding.")
    return row


def _requested_window(row, context, source):
    try:
        return evaluate_window(
            row["date_observations"], _policy(context.get("policy")),
            default_basis=row["policy"]["date_basis"] or DEFAULT_BASES.get(source),
            as_of=row["response_checked_at"])
    except (ValueError, TypeError, KeyError, OverflowError):
        raise ServiceError("invalid_input", "Cannot assess the requested source date window.") from None


def _current_claim(row, context, source):
    policy = _policy(context.get("policy"))
    if policy["date_basis"] is None:
        policy = {**policy, "date_basis": row["policy"]["date_basis"] or DEFAULT_BASES.get(source)}
    try:
        result = current_source_eligibility(
            row, context["research_started_at"], policy=policy, check_event_window=True)
    except (ValueError, TypeError, KeyError, OverflowError):
        raise ServiceError("invalid_input", "Cannot assess current-claim source eligibility.") from None
    _require(result["eligible"],
             "Current claims need evidence matching the requested event window; "
             "out-of-window or unknown dates are historical context only.")


def plan_research(question, *, sources=None, identifier_kind=None, identifier=None,
                  max_actions=None):
    """Describe work only. Tool presence, API versions and quota are not checked."""
    question = _text(question, 500, prose=True)
    _require((identifier_kind is None) == (identifier is None),
             "Supply both --identifier-kind and --identifier, or neither.")
    if max_actions is not None:
        _require(type(max_actions) is int and max_actions > 0,
                 "A question-specific native action budget must be a positive integer.")
    if identifier is not None:
        identifier = _text(identifier, 2000)
        identifier_kind = _text(identifier_kind, 80)
    from scrapers.research_sources import list_routes
    catalog = list_routes()  # Pure registry, never a fetch or credential check.
    _require(isinstance(catalog, list) and all(
        isinstance(row, dict) and isinstance(row.get("source"), str)
        and row.get("execution") in {"local", "native"}
        and isinstance(row.get("identifier_kinds"), list)
        and isinstance(row.get("query_fields"), list) for row in catalog),
        "The research gateway must expose its authoritative flat route catalog.")
    registry = {row["source"]: row for row in catalog}
    _require(len(registry) == len(catalog), "Research route source IDs must be unique.")
    default = ["pubmed", "web"] if re.search(
        r"(?i)\b(biomedical|medicine|medical|clinical|cancer|genomics|pubmed|nih)\b", question) else ["web"]
    if identifier_kind and sources is None:
        matches = [row["source"] for row in catalog if identifier_kind in row["identifier_kinds"]]
        _require(matches, "No registered research route supports this identifier kind.")
        default = matches[:1]
    _require(sources is None or (isinstance(sources, list) and sources),
             "Select at least one registered research source.")
    selected = default if sources is None else sources
    _require(all(isinstance(source, str) and source in registry for source in selected),
             "Unknown research source; choose a source from the current gateway route catalog.")
    routes = []
    for source in dict.fromkeys(selected):
        info = registry[source]
        route = {**info, "plan_status": "unexecuted"}
        route.setdefault("readiness", "unverified")
        route.setdefault("status", "unexecuted")
        kind = identifier_kind or info.get("default_identifier_kind")
        if kind is not None:
            _require(kind in info["identifier_kinds"],
                     "The selected source does not support this identifier kind.")
            target = identifier if identifier is not None else question
            fields = info.get("structured_targets", {}).get(kind, {}).get("required", [])
            if identifier is None and len(fields) == 1:
                target = {fields[0]: question}
            route["query"] = {"identifier_kind": kind, "target": target}
            route["input_validation"] = "Source-specific fields and target are validated by the gateway before explicit fetch."
        else:
            route["required_input"] = {"identifier_kinds": info["identifier_kinds"],
                                       "query_fields": info["query_fields"]}
        routes.append(route)
    return {
        "status": "planned", "project": "Stargate", "title": "Stargate research plan",
        "execution": "UNEXECUTED", "research_schema": SCHEMA,
        "question": question, "routes": routes, "database_requests": 0,
        "freshness_context": {
            "mode": "current", "research_started_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "scope": question, "selected_sources": [route["source"] for route in routes],
            "policy": _policy(),
            "source_outcomes": [
                {"source": route["source"], "status": "not_checked", "source_ids": [],
                 "reason": "Offline plan only; no source read has executed."} for route in routes],
        },
        "provider_requests": 0, "native_actions": 0, "writes": 0,
        "directory_first": {
            "status": "unexecuted", "required": False, "via": "authorized Factory bridge",
            "when": "Only when the question needs stored context about existing people, cohorts, coverage "
                    "or runtime; not a dependency for public-only research.",
            "bootstrap": {"include_candidates": False, "candidate_limit": 20},
            "professional_search": {"query": question, "limit": 20},
            "exclude": ["notes", "lists", "outreach", "contacts"],
            "instruction": "Public-only research needs no private database access. If using private stored "
                           "context, obtain live private bootstrap before using that state, and request only "
                           "the bounded professional-directory read needed for the question. Disclose "
                           "unavailable access; never substitute a local seed as live state.",
        },
        "budget": {"max_native_actions": max_actions, "paid_spend_usd": 0,
                   "instruction": "Agree a finite question-appropriate action budget before execution. "
                                  "Count failed calls, retries and pages. Stop and explain limits. "
                                  "Native actions are not upstream HTTP telemetry; existing adapter caps remain."},
        "freshness": "Resolve current native tool schemas and supported official API routes before use. "
                     "Record tool availability/version when exposed, docs check and actual retrieval time. "
                     "Disclose unknown/stale checks or quota; no silent cached fallback or new paid service.",
        "holds": list(HELD),
        "next_step": "Factory chat executes only eligible current tools, assembles temporary evidence and prose, "
                     "then uses research --export. This plan is not evidence. No claim/finish/keep/refresh apply. "
                     "Names are exported only by explicit choice; PDF uses the native document skill on request. "
                     "For held/unavailable routes, choose a permitted same-category alternative explicitly "
                     "within the question budget, disclose the gap, and never retry around a hold.",
    }


def _citations(value, sources):
    _require(isinstance(value, list) and value and all(isinstance(x, str) for x in value)
             and len(value) == len(set(value)) and all(x in sources for x in value),
             "Every paragraph or selected name needs unique, existing citation IDs.")
    _require(all(sources[x]["status"] != "unavailable" for x in value),
             "Unavailable or unretrieved sources cannot support findings or names.")
    return value


def _freshness_context(bundle, sources):
    """Validate the per-answer plan ledger, never infer source checks from prose."""
    if "freshness_context" not in bundle:
        return None, {}
    context = bundle["freshness_context"]
    _require(isinstance(context, dict), "Freshness context must be an object.")
    if context.get("mode") == "archive":
        _shape(context, ("mode",))
        return None, {}
    _shape(context, ("mode", "research_started_at", "scope", "selected_sources", "source_outcomes"),
           ("policy",))
    _require(context["mode"] == "current", "Freshness mode must be current or archive.")
    _require(_policy(context.get("policy"))["require_current_fetch"],
             "Current-answer context cannot disable current retrieval checks.")
    _date(context["research_started_at"], timestamp=True)
    _text(context["scope"], 500, prose=True)
    _require(context["scope"] == bundle["question"], "Freshness scope must match the public research question.")
    selected = context["selected_sources"]
    _require(isinstance(selected, list) and selected and all(
        isinstance(source, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", source) for source in selected)
        and len(selected) == len(set(selected)), "List each planned selected source exactly once.")
    outcomes = context["source_outcomes"]
    _require(isinstance(outcomes, list), "Record an outcome for every planned selected source.")
    seen, bindings = set(), {}
    for outcome in outcomes:
        _shape(outcome, ("source", "status", "source_ids"), ("reason", "freshness"))
        source = outcome["source"]
        _require(isinstance(source, str) and source in selected and source not in seen,
                 "Source outcomes must cover exactly the planned selected sources, without duplicates.")
        seen.add(source)
        status = outcome["status"]
        _require(isinstance(status, str) and status in SOURCE_OUTCOMES,
                 "Use checked_this_run, checked_empty, failed, blocked or not_checked source outcomes.")
        ids = outcome["source_ids"]
        _require(isinstance(ids, list) and all(isinstance(key, str) and key in sources for key in ids)
                 and len(ids) == len(set(ids)) and not bindings.keys() & set(ids),
                 "Outcome source IDs must be unique, existing and bound to only one selected source.")
        if status == "checked_this_run":
            _require(ids, "A checked_this_run outcome needs actual retrieved source evidence.")
            for key in ids:
                evidence = sources[key]
                _require(evidence["status"] in {"retrieved", "metadata_only", "partial"},
                         "Stale or unavailable sources cannot count as checked_this_run findings.")
                _retrieval_this_run(evidence.get("freshness"), context)
                checked = datetime.fromisoformat(evidence["checked_at"].replace("Z", "+00:00"))
                started = datetime.fromisoformat(context["research_started_at"].replace("Z", "+00:00"))
                _require(checked >= started, "Source checked_at predates this research run.")
                bindings[key] = outcome
        else:
            _require(not ids, "Empty, failed, blocked and not-checked outcomes cannot supply findings.")
            _text(outcome.get("reason"), 2000, prose=True)
        if "reason" in outcome:
            _text(outcome["reason"], 2000, prose=True)
        if "freshness" in outcome:
            _source_freshness(outcome["freshness"])
        if status == "checked_empty":
            _retrieval_this_run(outcome.get("freshness"), context, empty=True)
    _require(seen == set(selected), "Every planned selected source must have a recorded outcome.")
    return context, bindings


def validate_bundle(bundle):
    _shape(bundle, ("schema_version", "question", "title", "sources", "sections", "limitations", "usage"),
           ("selected_names", "freshness_context"))
    _require(bundle["schema_version"] in ACCEPTED_SCHEMAS,
             "Expected a retrieved Stargate research bundle, not a plan.")
    _require(clean_output(bundle) == bundle, "Remove contacts, credentials and private fields before export.")
    _text(bundle["question"], 500, prose=True)
    _text(bundle["title"], 300, prose=True)
    _require(isinstance(bundle["sources"], list) and bundle["sources"], "A paper needs retrieved evidence.")
    sources = {}
    for source in bundle["sources"]:
        _shape(source, ("id", "title", "url", "status", "content_kind", "evidence",
                        "checked_at", "published_at", "provenance", "tool"), ("freshness",))
        _require(isinstance(source["id"], str) and re.fullmatch(r"S[1-9]\d{0,5}", source["id"])
                 and source["id"] not in sources, "Use unique source IDs such as S1.")
        _text(source["title"], 500, prose=True)
        _url(source["url"])
        _require(isinstance(source["status"], str) and source["status"] in STATUSES
                 and isinstance(source["content_kind"], str) and source["content_kind"] in KINDS,
                 "Use explicit retrieval status and metadata/abstract/full_text/web_page content kind.")
        _date(source["checked_at"], timestamp=True)
        if source["published_at"] is not None:
            _date(source["published_at"])
        _text(source["provenance"], 2000)
        if source["status"] == "unavailable":
            _require(source["evidence"] is None, "Unavailable sources must not contain claimed evidence.")
        else:
            _text(source["evidence"])
        _require(source["status"] != "metadata_only" or source["content_kind"] == "metadata",
                 "Metadata-only evidence cannot be labeled as full text or an abstract.")
        _require(source["status"] != "retrieved" or source["content_kind"] != "metadata",
                 "Label metadata-only retrieval honestly.")
        tool = source["tool"]
        _shape(tool, ("name", "version", "status", "checked_at"),
               ("official_docs_url", "docs_checked_at", "api_version", "endpoint",
                "last_adapter_verified_at", "verification_kind", "support_status"))
        _require(isinstance(tool["name"], str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,99}", tool["name"]),
                 "Record the actual tool name, not free-form instructions.")
        _require(isinstance(tool["status"], str) and tool["status"] in TOOL_STATUSES,
                 "Record actual tool availability; unknown version is null, not an invented version.")
        _date(tool["checked_at"], timestamp=True)
        if tool["version"] is not None:
            _text(tool["version"], 100)
        for key in ("official_docs_url", "endpoint"):
            if tool.get(key) is not None:
                _url(tool[key])
        if tool.get("api_version") is not None:
            _text(tool["api_version"], 100)
        if tool.get("docs_checked_at") is not None:
            _require(tool.get("official_docs_url") is not None, "A docs check needs its official source URL.")
            _date(tool["docs_checked_at"])  # Preserve documented date precision; do not invent a clock time.
        if tool.get("last_adapter_verified_at") is not None:
            _date(tool["last_adapter_verified_at"])
        if "verification_kind" in tool:
            _require(isinstance(tool["verification_kind"], str) and tool["verification_kind"] in {
                "code_review", "fixture", "dated_live_adapter", "connector_schema"},
                "Use the actual verification kind, not a claim that docs prove live readiness.")
        if "support_status" in tool:
            _require(isinstance(tool["support_status"], str) and tool["support_status"] in {
                "supported", "unknown", "unsupported"}, "Record exact-route support status.")
            _require(tool["support_status"] != "unsupported" or source["status"] in {"unavailable", "stale"},
                     "An unsupported route cannot be presented as current evidence.")
        _require(source["status"] in {"unavailable", "stale"} or tool["status"] in {"available", "unverified"},
                 "Unavailable or stale tools cannot be presented as current successful retrievals.")
        if "freshness" in source:
            row = _source_freshness(source["freshness"])
            if row["content_retrieved_at"] is not None:
                checked = datetime.fromisoformat(source["checked_at"].replace("Z", "+00:00"))
                retrieved = datetime.fromisoformat(row["content_retrieved_at"].replace("Z", "+00:00"))
                _require(checked >= retrieved,
                         "Source checked_at cannot precede its actual content retrieval.")
        sources[source["id"]] = source
    context, bindings = _freshness_context(bundle, sources)
    _require(isinstance(bundle["sections"], list) and bundle["sections"], "Supply cited prose, not a source list.")
    for section in bundle["sections"]:
        _shape(section, ("heading", "paragraphs"))
        _text(section["heading"], 200, prose=True)
        _require(isinstance(section["paragraphs"], list) and section["paragraphs"], "Sections need cited prose.")
        for paragraph in section["paragraphs"]:
            _shape(paragraph, ("text", "citations", "basis"), ("claim_scope",))
            _require(isinstance(paragraph.get("claim_scope", "current"), str)
                     and paragraph.get("claim_scope", "current") in {"current", "historical_context"},
                     "Claim scope must be current or historical_context.")
            _text(paragraph["text"], 30000, prose=True)
            ids = _citations(paragraph["citations"], sources)
            if context and paragraph.get("claim_scope", "current") == "current":
                for key in ids:
                    _require(key in bindings,
                             "Current claims require citations bound to a checked_this_run source outcome.")
                    row = _source_freshness(sources[key].get("freshness"))
                    _current_claim(row, context, bindings[key]["source"])
            basis = paragraph["basis"]
            _require(isinstance(basis, str) and basis in KINDS, "Declare each paragraph's evidence basis.")
            allowed = {"metadata": KINDS, "abstract": {"abstract", "full_text"},
                       "web_page": {"web_page", "full_text"}, "full_text": {"full_text"}}[basis]
            _require(all(sources[x]["content_kind"] in allowed for x in ids),
                     "Prose evidence basis exceeds what the cited sources supplied.")
    _require(isinstance(bundle["limitations"], list), "Limitations must be a list, including an empty list.")
    for limitation in bundle["limitations"]:
        _text(limitation, 3000, prose=True)
    usage = bundle["usage"]
    _shape(usage, ("native_actions",), ("max_native_actions", "provider_requests"))
    _require(type(usage["native_actions"]) is int and usage["native_actions"] >= 0,
             "Report native tool actions as nonnegative integers, not invented upstream HTTP counts.")
    if usage.get("max_native_actions") is not None:
        _require(type(usage["max_native_actions"]) is int and usage["max_native_actions"] > 0
                 and usage["native_actions"] <= usage["max_native_actions"],
                 "Declared native actions exceed the question's stated action budget.")
    if "provider_requests" in usage:
        _require(type(usage["provider_requests"]) is int and usage["provider_requests"] >= 0,
                 "Source HTTP counts must be nonnegative measured gateway request counts.")
    names = bundle.get("selected_names", [])
    _require(isinstance(names, list), "Selected names must be a separate explicit list.")
    for name in names:
        _shape(name, ("name", "affiliation", "citations", "public_professional"))
        _require(name["public_professional"] is True, "Only explicitly selected public professional names may export.")
        text = _text(name["name"], 150)
        _require(text[0].isalpha() and all(c.isalpha() or c in " .'-’" for c in text),
                 "Use a professional name, not contacts, formulas or profile payloads.")
        _text(name["affiliation"], 300)
        _require("\n" not in name["affiliation"], "Affiliation must be one professional label.")
        _citations(name["citations"], sources)
    return sources


def _md(value):
    return re.sub(r"([\\`*_\[\]<>#!|])", r"\\\1", value)


def render_markdown(bundle):
    sources = validate_bundle(bundle)
    lines = ["# " + _md(bundle["title"]), "", "**Stargate research brief**", "",
             "**Question:** " + _md(bundle["question"]), "",
             "Compiled from supplied tool evidence. Offline validation checks structure, not live execution "
             "or whether the prose correctly interprets each source.", ""]
    current = bundle.get("freshness_context", {}).get("mode") == "current"
    if current:
        context = bundle["freshness_context"]
        lines += ["**Current-answer context.**",
                  "**As of original research run: " + context["research_started_at"] + " (run started).**",
                  "Statements belong to the original question/run, not evidence of conditions at re-export time.",
                  "Export time is not a new source check. For a new question, create a new plan/run "
                  "and retrieve evidence again. The exporter cannot infer a new research task from a reprint.",
                  "Currentness is measured against this run boundary, not a same-day or fixed-age rule.",
                  "Native retrieval declarations are caller-reported, not machine-attested.", "",
                  "Requested date scope: " + _md(json.dumps(_policy(context.get("policy")), sort_keys=True)) + ".",
                  "Selection remains bounded. Matching a date window does not establish exhaustive coverage.", "",
                  "## Source-check summary", ""]
        if not any(paragraph.get("claim_scope", "current") == "current"
                   for section in bundle["sections"] for paragraph in section["paragraphs"]):
            lines += ["**No current findings are supported.** The supplied prose is historical context only; "
                      "it does not establish current conditions.", ""]
        outcomes = context["source_outcomes"]
        for label, statuses in [
                ("Checked this run", {"checked_this_run", "checked_empty"}),
                ("Could not verify", {"failed", "blocked"}), ("Not checked", {"not_checked"})]:
            entries = []
            for row in outcomes:
                if row["status"] in statuses:
                    entry = f"{row['source']} ({row['status']})"
                    if row.get("reason"):
                        entry += ": " + row["reason"]
                    entries.append(_md(entry))
            lines.append(f"- {label}: " + ("; ".join(entries) or "none") + ".")
        lines.append("")
    else:
        lines += ["**Archive / as-of export.** Original evidence dates are preserved. "
                  "This offline re-export does not refresh sources or establish current conditions.", ""]
    for section in bundle["sections"]:
        lines += ["## " + _md(section["heading"]), ""]
        for paragraph in section["paragraphs"]:
            citations = " ".join(f"[{key}](#source-{key.lower()})" for key in paragraph["citations"])
            lines += [_md(paragraph["text"]) + " " + citations,
                      f"*Evidence basis: {paragraph['basis']}.*", ""]
            if current and paragraph.get("claim_scope") == "historical_context":
                lines += ["*Historical context, not evidence of current conditions.*", ""]
    lines += ["## Limits and freshness", "",
              "Publication dates and retrieval times are separate. Missing dates or unknown tool versions "
              "are not proof of recency. Content read during this run can still describe old or unknown events. "
              "Metadata is not full-text analysis.", ""]
    lines += ["- " + _md(text) for text in bundle["limitations"]]
    for source in sources.values():
        if source["status"] != "retrieved" or source["tool"]["status"] != "available":
            lines.append(f"- {source['id']}: {source['status']}; tool {source['tool']['status']}.")
    lines += ["", f"Native research tool actions (supplied, not independently verified): "
              f"{bundle['usage']['native_actions']}."]
    if "provider_requests" in bundle["usage"]:
        lines.append(f"Measured source HTTP requests (supplied gateway metrics): "
                     f"{bundle['usage']['provider_requests']}.")
    lines += ["Native-tool upstream HTTP counts are not measured here.", "", "## Sources", ""]
    for key, source in sources.items():
        tool = source["tool"]
        lines += [f'<a id="source-{key.lower()}"></a>',
                  f"### {key}. {_md(source['title'])}", "", f"<{source['url']}>",
                  f"- Published: {source['published_at'] or 'unknown'}; checked: {source['checked_at']}.",
                  f"- Status: {source['status']}; content: {source['content_kind']}.",
                  f"- Tool: {_md(tool['name'])}; version: {_md(tool['version'] or 'not exposed')}; "
                  f"status: {tool['status']}; checked: {tool['checked_at']}.",
                  f"- Documented API version: {_md(tool.get('api_version') or 'unverified')}; "
                  f"route support: {tool.get('support_status', 'unknown')}.",
                  f"- Tool docs checked: {tool.get('docs_checked_at') or 'unverified'}."
                  + (f" <{tool['official_docs_url']}>" if tool.get("official_docs_url") else ""),
                  f"- Adapter verified: {tool.get('last_adapter_verified_at') or 'unverified'}; "
                  f"verification kind: {tool.get('verification_kind', 'unverified')}.",
                  "- Provenance: " + _md(source["provenance"]), ""]
        if tool.get("endpoint"):
            lines += [f"- Endpoint: <{tool['endpoint']}>", ""]
        freshness = source.get("freshness")
        if freshness:
            lines += [
                f"- Retrieval: {freshness['retrieval_status']}; read basis: {freshness['retrieval_basis']}.",
                f"- Response checked: {freshness['response_checked_at'] or 'unknown'}; "
                f"content retrieved: {freshness['content_retrieved_at'] or 'unknown'}.",
                "- Coverage: " + _md(str(freshness["coverage"])) + ".",
                f"- Effective source event window: {freshness['event_window']}.",
            ]
            if current and freshness["policy"] != _policy(bundle["freshness_context"].get("policy")):
                lines.append("- Effective source date scope (may differ from the requested scope): "
                             + _md(json.dumps(freshness["policy"], sort_keys=True)) + ".")
            if current:
                outcome = next((row for row in bundle["freshness_context"]["source_outcomes"]
                                if key in row["source_ids"]), None)
                if outcome:
                    window = _requested_window(freshness, bundle["freshness_context"], outcome["source"])
                    lines.append(f"- Answer-requested event window: {window}.")
            for observation in freshness["date_observations"]:
                lines.append(f"- Observed {observation['basis']} date: {observation['value']} "
                             f"({observation['precision']}; field {_md(observation['source_field'])}).")
            lines += ["- Retrieval limit: " + _md(limit) for limit in freshness["limitations"]]
            lines.append("")
    return "\n".join(lines)


def _output_path(filename, suffix):
    path = Path(filename)
    _require(path.is_absolute() and path.suffix.lower() == suffix and path.parent.is_dir()
             and not path.exists() and not path.is_symlink(),
             f"Use a new absolute output path with the requested {suffix} extension; never overwrite.")
    return path


def _write_new(path, text):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
    except OSError:
        raise ServiceError("invalid_input", "Cannot create the new owner-only export. A partial new output "
                           "may remain; existing files were not overwritten.") from None


def _private_json(filename):
    """Owner-only local input, without constructing a service or touching a store."""
    path = Path(filename)
    _require(path.is_absolute(), "Use an absolute owner-only JSON input path.")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                     and not info.st_mode & 0o077 and info.st_size <= 4 * 1024 * 1024,
                     "Research input must be a regular owner-only JSON file, at most 4 MiB.")
            raw = stream.read(4 * 1024 * 1024 + 1)
        _require(len(raw) <= 4 * 1024 * 1024, "Research input exceeds 4 MiB.")
        data = json.loads(raw)
    except (OSError, ValueError):
        raise ServiceError("invalid_input", "Research input is not readable owner-only JSON.") from None
    _require(isinstance(data, dict), "Research JSON input must be an object.")
    return data


def fetch_research(*, sources=None, identifier_kind=None, identifier=None, question=None,
                   input_file=None, output_file=None, budget=None):
    """Explicit single-source READ; gateway owns routes, validation and normalization."""
    freshness = None
    if input_file is not None:
        _require(not sources and identifier_kind is None and identifier is None and question is None,
                 "Structured fetch input cannot be combined with source, identifier or question flags.")
        public_input = _private_json(input_file)
        _shape(public_input, ("source", "query"), ("freshness",))
        source, query = public_input["source"], public_input["query"]
        freshness = public_input.get("freshness")
    else:
        _require(isinstance(sources, list) and len(sources) == 1,
                 "Explicit fetch requires exactly one --source or a typed --input-file.")
        source = sources[0]
        _require(identifier_kind is not None and identifier is not None,
                 "Explicit fetch requires --identifier-kind and --identifier, or typed public input.")
        query = {"identifier_kind": _text(identifier_kind, 80), "target": _text(identifier, 2000)}
    source = _text(source, 80)
    freshness = _policy(freshness)
    _require(isinstance(query, dict) and {"identifier_kind", "target"} <= query.keys(),
             "Fetch query requires identifier_kind and target; source-specific fields are gateway validated.")
    _require(clean_output(query) == query, "Fetch accepts public query fields, not contacts or credentials.")
    if question is not None:
        question = _text(question, 500, prose=True)
    limits = dict(budget or {})
    _require(not set(limits) - {"max_requests", "max_items", "max_bytes_per_run",
                               "max_seconds", "max_graphql_points"},
             "Fetch budget accepts request/item/byte/time/GraphQL limits only.")
    _require(all(type(value) in (int, float) and math.isfinite(value) and value >= 0
                 for value in limits.values()), "Fetch budget values must be finite nonnegative numbers.")
    limits["max_cost_usd"] = 0  # Never authorize paid spend or invent a live free allowance.
    output = _output_path(output_file, ".json") if output_file is not None else None
    from scrapers.research_sources import as_export_sources, fetch
    result = fetch(source, query, budget=limits, allow_network=True, freshness=freshness)
    _require(isinstance(result, dict) and result.get("persistable") is False
             and result.get("persistence_mode") == "research",
             "Source gateway must return nonpersistable research evidence, never a storage envelope.")
    export_sources = as_export_sources(result)
    _require(isinstance(export_sources, list), "Source gateway must supply its canonical export-source list.")
    response = {**result, "project": "Stargate", "export_sources": export_sources,
                "database_requests": 0, "writes": 0, "native_actions": 0}
    if question is not None:
        response["question"] = question
    _require(clean_output(response) == response,
             "Source gateway returned contacts, credentials or private fields; no evidence was exported.")
    serialized = json.dumps(response, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    if output:
        _write_new(output, serialized)
        response["evidence_file"] = str(output)
    return response


def export_research(input_file, output_file, *, names_file=None):
    bundle = _private_json(input_file)
    paper = render_markdown(bundle)  # Validate everything before opening any output.
    output = _output_path(output_file, ".md")
    names = bundle.get("selected_names", [])
    csv_path = _output_path(names_file, ".csv") if names_file is not None else None
    if csv_path:
        _require(names, "Explicit names export requires selected_names; never derive names from the paper.")
    names_text = io.StringIO(newline="")
    if csv_path:
        writer = csv.writer(names_text)
        writer.writerow(["name", "affiliation", "source_urls", "source_checked_at", "identity_status"])
        sources = {source["id"]: source for source in bundle["sources"]}
        for name in names:
            cells = [name["name"], name["affiliation"],
                     " ; ".join(sources[key]["url"] for key in name["citations"]),
                     " ; ".join(sources[key]["checked_at"] for key in name["citations"]),
                     "candidate; identity and membership not inferred"]
            writer.writerow(["'" + cell if cell.lstrip().startswith(("=", "+", "-", "@")) else cell
                             for cell in cells])
    _write_new(output, paper)
    if csv_path:
        _write_new(csv_path, names_text.getvalue())
    return {"status": "exported", "project": "Stargate", "research_schema": SCHEMA,
            "paper_file": str(output),
            "names_file": str(csv_path) if csv_path else None,
            "selected_names_exported": len(names) if csv_path else 0,
            "local_files_written": 2 if csv_path else 1, "writes": 0,
            "database_requests": 0, "provider_requests": 0, "native_actions": 0,
            "validation": "Offline structural validation only; actual tool-result assembly is chat's responsibility."}

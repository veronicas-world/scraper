"""Pure, explainable evidence ranking. No I/O, prediction, or builder_score writes.

rank_people preserves each input person and adds ``scouting_rank``. Missing
lanes are None, not a claim of zero ability. The numbers are sorting heuristics,
not outcome probabilities, enrollment verification, or estimates of human worth.
"""
from __future__ import annotations

import copy
import json
import math
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlsplit

LANES = ("talent", "research", "affiliation", "formation")
DEFAULT_WEIGHTS = {"talent": .45, "research": .45, "affiliation": .10, "formation": 0.0}
HALF_LIFE_DAYS = {"talent": 3650, "research": 730, "affiliation": 90, "formation": 365}
ARTIFACT_KINDS = {"software_repository", "software_release", "project_launch",
                  "public_artifact", "package_release", "software_organization",
                  "hub_artifact", "software_summary"}
# Explicit claim types, not keyword guesses from biographies or school names.
SIGNALS = {
    "olympiad_medal": {"talent": 60}, "medal": {"talent": 60},
    "competition_award": {"talent": 40}, "hackathon_win": {"talent": 35},
    "public_project": {"talent": 30}, "project": {"talent": 30},
    "repository": {"talent": 25}, "shipping_activity": {"talent": 20},
    "software_repository": {"talent": 25}, "software_release": {"talent": 20},
    "software_organization": {"affiliation": 100},
    "project_launch": {"talent": 30}, "public_artifact": {"talent": 10},
    "professional_activity": {"talent": 15}, "package_release": {"talent": 20},
    "package": {"talent": 20}, "discussion": {"talent": 8},
    "paper": {"research": 30}, "publication": {"research": 30},
    "research": {"research": 25}, "grant_award": {"research": 20},
    "patent": {"research": 20},
    "research_translation": {"research": 20, "formation": 20},
    "lab_affiliation": {"affiliation": 100},
    "affiliation": {"affiliation": 100}, "current_affiliation": {"affiliation": 100},
    "role": {"affiliation": 100},
    "founder_language": {"formation": 35}, "founder_role": {"formation": 35},
    "company_affiliation": {"formation": 25},
    "accelerator_participation": {"formation": 22},
    "team_formation": {"formation": 15}, "product_launch": {"talent": 25, "formation": 20},
    "customer_evidence": {"formation": 25}, "funding_round": {"formation": 20},
    "hiring_signal": {"formation": 15},
}


def _time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return (result.replace(tzinfo=timezone.utc) if result.tzinfo is None
            else result.astimezone(timezone.utc))


def _as_of(value=None) -> datetime:
    result = _time(value) if value is not None else datetime.now(timezone.utc)
    if result is None:
        raise ValueError("as_of must be an ISO date/timestamp")
    return result


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _number(value, default=None):
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
        return number if math.isfinite(number) else default
    except (TypeError, ValueError):
        return default


def _url(value):
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    # Do not echo credentials, tokenized URLs or non-web schemes in citations.
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    sensitive = {"token", "access_token", "api_key", "apikey", "key", "secret",
                 "password", "authorization", "signature", "email"}
    if parsed.username or parsed.password or any(
            key.lower() in sensitive for key, _ in parse_qsl(parsed.query)):
        return None
    return value


def _citation(row):
    observed = row.get("observed_at") or row.get("detected_at")
    return {
        "url": _url(row.get("evidence_url") or row.get("source_url") or row.get("url")),
        "source": str(row.get("source_platform") or row.get("source") or "unspecified"),
        "observed_at": _iso(_time(observed)) if _time(observed) else observed,
    }


def _evidence_rows(people, evidence):
    grouped = {str(person.get("id") or person.get("person_id")): [] for person in people}
    if isinstance(evidence, dict):
        for key, rows in evidence.items():
            grouped.setdefault(str(key), []).extend(rows or [])
    elif evidence:
        for row in evidence:
            key = row.get("person_id") or row.get("builder_id")
            if key is not None:
                grouped.setdefault(str(key), []).append(row)
    return grouped


def _normalize(row):
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    result = {**metadata, **data, **row}
    result["kind"] = str(row.get("signal_type") or row.get("evidence_type") or row.get("kind")
                         or data.get("signal_type") or data.get("evidence_type")
                         or data.get("kind") or row.get("type") or data.get("type") or "").lower()
    candidate = result.get("candidate")
    if (any(key in result for key in ("schema", "subject_ref", "claims")) or
            (isinstance(candidate, dict) and any(
                key in candidate for key in ("schema", "subject_ref", "claims")))):
        result["kind"] = "identity_claim.v1" if result.get("schema") == "identity_claim.v1" else "identity_claim"
    if result.get("release_at") and not result.get("occurred_at"):
        result["occurred_at"] = result["release_at"]
    if not result.get("occurred_at"):
        fields = {
            "grant_award": ("award_notice_date", "award_date", "proposal_award_date", "project_start_date", "start_date"),
            "hub_artifact": ("modified", "created"),
            "hub_paper_artifacts": ("published",),
            "official_feed_item": ("published",),
        }.get(result["kind"], ())
        date = next((result[key] for key in fields if result.get(key)), None)
        if date:
            result["occurred_at"] = date
        if not result.get("occurred_at") and result["kind"] in {
                "competition_result", "olympiad_medal", "medal", "authorship_evidence", "grant_award"}:
            year = result.get("year", result.get("publication_year", result.get("award_year", result.get("edition"))))
            if type(year) is int and 1900 <= year <= 2100:
                # Year precision is explicit; Jan 1 avoids rejuvenating an old
                # result/paper with the date it happened to be collected.
                result["occurred_at"] = f"{year}-01-01"
    if result["kind"] in ("project_launch", "public_artifact") and result.get("time") is not None:
        seconds = _number(result["time"])
        if seconds is not None:
            try:
                if not result.get("occurred_at"):
                    result["occurred_at"] = _iso(datetime.fromtimestamp(seconds, timezone.utc))
            except (OverflowError, OSError, ValueError):
                pass
    return result


def _work_ids(row):
    doi = row.get("doi")
    source_id = str(row.get("source_id") or "")
    url = _url(row.get("source_url") or row.get("evidence_url"))
    if not doi and source_id.lower().startswith("doi:"):
        doi = source_id[4:]
    if not doi and source_id.startswith("10."):
        doi = source_id
    if not doi and url and urlsplit(url).hostname in {"doi.org", "dx.doi.org"}:
        doi = urlsplit(url).path.lstrip("/")
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", str(doi or ""), flags=re.I).lower().strip()
    doi = doi if re.fullmatch(r"10\.\d{4,9}/[^\s?#]+", doi) else None
    work = row.get("openalex_work_id") or row.get("work_id")
    if not work and re.fullmatch(r"W\d+", source_id, flags=re.I):
        work = source_id
    if not work and url and urlsplit(url).hostname == "openalex.org":
        work = urlsplit(url).path.strip("/")
    work = str(work or "").rsplit("/", 1)[-1].upper()
    return doi, work if re.fullmatch(r"W\d+", work) else None


def _competition(row):
    value = str(row.get("competition") or "").upper()
    return "ICPC" if value.startswith("ICPC") else value


def _hub_key(row):
    if row["kind"] == "hub_artifact" and row.get("repo_id"):
        return json.dumps(["hub", row.get("type"), row["repo_id"]])
    if row["kind"] not in {"public_artifact", "software_repository", "repository"}:
        return None
    url = _citation(row)["url"]
    if not url or urlsplit(url).hostname != "huggingface.co":
        return None
    parts = urlsplit(url).path.strip("/").split("/")
    kind = "model"
    if parts and parts[0] == "datasets":
        kind, parts = "dataset", parts[1:]
    if len(parts) == 2 and parts[0] not in {"papers", "spaces", "organizations"}:
        return json.dumps(["hub", kind, "/".join(parts)])
    return None


def _expanded_rows(rows):
    """A compact GitHub summary contains actual repositories, not star credit."""
    for raw in rows:
        row = _normalize(raw)
        if row["kind"] == "software_summary" and row.get("rule") == "top2_public_original_by_stars":
            repos = row.get("top_repos")
            emitted = False
            for repo in repos[:2] if isinstance(repos, list) else []:
                name = repo.get("name") if isinstance(repo, dict) else None
                if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name):
                    emitted = True
                    yield {**row, "full_name": name, "source_url": "https://github.com/" + name,
                           "occurred_at": repo.get("release_at"),
                           "evidence": "Public original repository summary: " + name}
            # Keep an empty/count-only summary as context, not invented repos.
            if not emitted:
                yield row
        else:
            yield row


def _deduplicate(rows, as_of=None, person=None):
    rows = list(_expanded_rows(rows))
    work_aliases, result_aliases = {}, {}
    for row in rows:
        doi, work = _work_ids(row)
        if doi and work:
            work_aliases.setdefault(work, set()).add(doi)
        if row["kind"] == "competition_result" and row.get("source_id"):
            result_aliases.setdefault((_competition(row), row.get("year")), set()).add(str(row["source_id"]))
    unique = {}
    for row in rows:
        kind = row["kind"]
        identity = row.get("fingerprint") or row.get("source_id") or row.get("evidence_id")
        if not identity:
            identity = (row.get("source_url") or row.get("evidence_url")
                        or row.get("url") or row.get("value") or row.get("evidence")
                        or row.get("title") or row.get("description") or row.get("kind"))
        key = json.dumps([row["kind"], row.get("source") or row.get("source_platform"), identity],
                         sort_keys=True, default=str)
        if kind in {"paper", "publication", "authorship_evidence"}:
            doi, work = _work_ids(row)
            aliases = work_aliases.get(work, set())
            if not doi and len(aliases) == 1:
                doi = next(iter(aliases))
            if doi or work:
                key = "work:" + (doi or work)
        elif kind == "grant_award":
            funder = str(row.get("funder") or row.get("source") or row.get("source_platform") or "").lower()
            funder = {"nih_reporter": "nih", "nsf_awards": "nsf"}.get(funder, funder)
            award = (row.get("core_project_num") or row.get("award_id") or
                     row.get("agency_tracking_number") or row.get("award_number") or row.get("source_id"))
            if award and funder:
                award = re.sub(r"^(?:core|award|sbir):", "", str(award), flags=re.I).upper()
                key = json.dumps(["grant", funder, row.get("agency") if funder == "sbir_sttr" else None, award])
        elif kind in {"competition_result", "olympiad_medal", "medal", "competition_award"}:
            competition, year = _competition(row), row.get("year")
            native = result_aliases.get((competition, year), set())
            result_id = row.get("source_id") if kind == "competition_result" else None
            if not result_id and len(native) == 1:
                result_id = next(iter(native))
            if competition and (result_id or year):
                key = json.dumps(["result", competition, result_id or year], sort_keys=True)
        elif _hub_key(row):
            key = _hub_key(row)
        elif kind in {"software_repository", "software_summary", "repository"}:
            url = _url(row.get("source_url") or row.get("evidence_url"))
            name = row.get("full_name")
            if not name and url and urlsplit(url).hostname == "github.com":
                name = "/".join(urlsplit(url).path.strip("/").split("/")[:2])
            if name:
                key = "repository:" + str(name).lower()
        stamp = _time(row.get("observed_at") or row.get("detected_at"))
        # A later crawl from outside a historical as_of must not replace the
        # earlier usable observation. Keep it separate so the warning survives.
        event = _time(row.get("occurred_at") or row.get("published_at") or row.get("event_date"))
        if as_of and ((stamp and stamp > as_of) or (event and event > as_of)):
            key += ":future"
        prior = unique.get(key)
        priority = (bool(_strengths(row, person)[0]) if person else True,
                    bool(_citation(row)["url"]), stamp or datetime.min.replace(tzinfo=timezone.utc),
                    json.dumps(row, sort_keys=True, default=str))
        previous = (bool(_strengths(prior, person)[0]) if person else True,
                    bool(_citation(prior)["url"]),
                    _time(prior.get("observed_at") or prior.get("detected_at")) or datetime.min.replace(tzinfo=timezone.utc),
                    json.dumps(prior, sort_keys=True, default=str)) if prior else None
        if prior is None or priority > previous:
            unique[key] = row
    return [unique[key] for key in sorted(unique)]


def _strengths(row, person):
    """Reuse existing evidence groups only; no new point values."""
    kind = row["kind"]
    linked = row.get("person_id") or row.get("builder_id")
    if linked and str(linked) != str(person.get("id") or person.get("person_id")):
        return {}, "Evidence is linked to a different person"
    if kind in {"competition_result", "authorship_evidence"} or (
            kind == "grant_award" and row.get("source") in {"nih_reporter", "nsf_awards", "sbir_sttr"}):
        citation = _citation(row)
        if not citation["url"] or not _time(citation["observed_at"]):
            return {}, "New source fact lacks a usable citation or observation date"
    if kind == "competition_result":
        if (_competition(row) == "ICPC" or row.get("team") or
                str(row.get("source_id") or "").startswith("icpc-wf:")):
            return {}, "Team results do not establish person membership"
        if not linked or not row.get("name") or row.get("storage_class") == "unlinked_discovery":
            return {}, "Unlinked competition result is not verified person evidence"
        if _competition(row) not in {"IOI", "IMO"}:
            return {}, "Competition has no approved equivalent person-result mapping"
        award = str(row.get("award") or "").lower().replace(" ", "_")
        if award in {"g", "s", "b", "gold", "silver", "bronze", "gold_medal", "silver_medal", "bronze_medal"}:
            return SIGNALS["olympiad_medal"], None
        if award in {"hm", "honorable_mention", "honourable_mention"}:
            return SIGNALS["competition_award"], None
        return {}, "Participation has no approved numeric equivalent"
    if kind == "grant_award" and (
            row.get("company_recipient") is True or row.get("tracked_entity") or
            row.get("source") == "sbir_sttr"):
        return {}, "Company/resource award does not establish a person's role or financing"
    if kind == "grant_award" and row.get("source") in {"nih_reporter", "nsf_awards"} and not linked:
        return {}, "PI labels alone do not establish a tracked person's identity or role"
    if kind == "hub_artifact":
        if row.get("disabled") is True:
            return {}, "Disabled artifact retained as context, not new talent credit"
        return SIGNALS["public_artifact"], None
    if kind == "software_summary":
        if row.get("full_name"):
            return SIGNALS["software_repository"], None
        return {}, "Repository counts alone have no approved summary weight"
    if kind == "authorship_evidence":
        identifiers = person.get("identifiers")
        author = str(person.get("openalex_author_id") or
                     (identifiers.get("openalex") if isinstance(identifiers, dict) else None)
                     or "").rsplit("/", 1)[-1].upper()
        authorships = row.get("authorships")
        if (author and isinstance(authorships, list) and any(
                isinstance(entry, dict) and
                str(entry.get("openalex_author_id") or "").rsplit("/", 1)[-1].upper() == author
                for entry in authorships)):
            return SIGNALS["paper"], None
        return {}, "Authorship needs a matching already-known author identifier"
    reasons = {
        "hub_author_summary": "Account summary has no approved person-role or aggregate weight",
        "hub_paper_artifacts": "Paper artifact links do not independently establish person authorship",
        "scholar_profile": "Scholar counts and historical affiliations have no new summary weight",
        "institution_identity": "Institution metadata does not establish a person's membership",
        "source_unavailable": "Source unavailable is unknown coverage, not negative talent evidence",
        "official_feed_state": "Feed freshness/hash is not person membership or talent",
        "official_feed_item": "Official listing is context, not role, founder or license proof",
        "tech_transfer_listing": "Tech-transfer listing is not license or founder proof",
        "identity_claim.v1": "Identity assertions are review-only, never ranking evidence",
        "identity_claim": "Identity assertions are review-only, never ranking evidence",
    }
    return SIGNALS.get(kind, {}), reasons.get(kind)


def _aggregates(person):
    """Positive existing rollups are weaker evidence, never fresh by updated_at."""
    rows = []
    specs = (
        ("paper_count", "research", 20, 20, "Existing paper-count rollup"),
        ("recent_paper_count", "research", 15, 10, "Existing recent-paper rollup"),
        ("total_citations", "research", 8, 1000, "Existing citation-count rollup"),
        ("github_total_repos", "talent", 12, 20, "Existing repository-count rollup"),
        ("github_total_commits", "talent", 18, 1000, "Existing commit-count rollup"),
    )
    for field, lane, cap, scale, label in specs:
        value = _number(person.get(field))
        if value is not None and value > 0:
            rows.append({"kind": "aggregate_" + field, "lane": lane,
                         "strength": cap * min(1, math.log1p(value) / math.log1p(scale)),
                         "confidence": .5, "source": "existing_person_record",
                         "evidence": label + "; event dates/source detail not provided",
                         "value": value})
    if person.get("current_organization"):
        rows.append({
            "kind": "current_affiliation", "source": person.get("current_organization_source"),
            "source_url": person.get("current_organization_source"),
            "observed_at": person.get("current_organization_seen_at"),
            "confidence": .5, "value": person["current_organization"],
            "evidence": "Dated existing current-organization claim, not enrollment verification",
        })
    return rows


def _weights(context, lane):
    result = {key: float(key == lane) for key in LANES} if lane != "people" else dict(DEFAULT_WEIGHTS)
    overrides = context.get("weights") or {}
    if set(overrides) - set(LANES):
        raise ValueError("Unknown lane weight")
    for key, value in overrides.items():
        number = _number(value)
        if number is None or number < 0:
            raise ValueError("Weights must be finite and nonnegative")
        result[key] = number
    total = sum(result.values())
    if total <= 0:
        raise ValueError("At least one lane weight must be positive")
    return {key: value / total for key, value in result.items()}


def _matches(person, filters):
    allowed = {"school", "sector", "degree", "min_affiliation_confidence"}
    if set(filters) - allowed:
        raise ValueError("Unknown scouting filter")
    for key, field in (("school", "university"), ("sector", "sector"), ("degree", "degree_level")):
        if filters.get(key) is not None:
            if str(person.get(field) or "").casefold() != str(filters[key]).casefold():
                return False
    return True


def _relationship(row, person):
    """Artifact association is not authorship. Stars/forks never add credit."""
    declared = row.get("relationship")
    proof = _url(row.get("relationship_source_url") or row.get("contribution_source_url"))
    verified = row.get("relationship_verified") is True and proof is not None
    contribution = row.get("contribution_verified") is True and _url(row.get("contribution_source_url"))
    copied = row.get("fork") is True or row.get("mirror") is True or bool(row.get("mirror_url"))
    if copied and not contribution:
        return "fork_or_mirror_without_contribution_evidence", 0.0, None
    if contribution:
        return "explicit_contribution_evidence", .8, row["contribution_source_url"]
    if verified and declared in ("owner", "author", "maintainer", "contributor"):
        return "explicit_" + declared + "_evidence", 1.0 if declared in ("owner", "author") else .8, proof
    # Existing username + matching public namespace is evidence of association,
    # not proof of who wrote code or authored a specific release.
    username = str(person.get("github_username") or "").casefold()
    namespace = str(row.get("full_name") or "").split("/", 1)[0].casefold()
    url = _url(row.get("source_url") or row.get("evidence_url"))
    if not namespace and url and urlsplit(url).hostname == "github.com":
        namespace = urlsplit(url).path.strip("/").split("/", 1)[0].casefold()
    if row["kind"] == "hub_artifact":
        username = str(person.get("huggingface_username") or "").casefold()
        website = _url(person.get("website_url"))
        if not username and website and urlsplit(website).hostname == "huggingface.co":
            path = urlsplit(website).path.strip("/")
            if path and "/" not in path:
                username = path.casefold()
        namespace = str(row.get("repo_id") or "").split("/", 1)[0].casefold()
    if not declared and username and namespace == username:
        return "matching_known_namespace_not_authorship", .5, None
    return "linked_unknown_not_authorship", .1, None


def rank_people(people, evidence_by_person=None, context=None, *, lane=None):
    """Rank only the supplied candidate pool; never claim global coverage.

    ``context`` supports as_of, lane, weights, sort, filters, source_weights,
    half_life_days, candidate_pool_complete, evidence_complete, evidence_coverage.
    Flat evidence lists and ``lane=`` retain compatibility with the chat service.
    """
    context = dict(context or {})
    lane = lane or context.get("lane", "people")
    if lane == "current_affiliation":
        lane = "affiliation"
    if lane not in ("people", *LANES):
        raise ValueError("Unknown scouting lane")
    sort = context.get("sort", "evidence")
    if sort not in ("evidence", "review_priority"):
        raise ValueError("Unknown scouting sort")
    as_of = _as_of(context.get("as_of"))
    weights = _weights(context, lane)
    half_lives = {**HALF_LIFE_DAYS, **(context.get("half_life_days") or {})}
    if set(half_lives) != set(LANES) or any(
            _number(value, 0) <= 0 for value in half_lives.values()):
        raise ValueError("Half lives must be positive days for known lanes")
    source_weights = context.get("source_weights") or {}
    if any(_number(value, -1) < 0 or _number(value, 2) > 1 for value in source_weights.values()):
        raise ValueError("Source weights must be between zero and one")
    filters = context.get("filters") or {}
    minimum = _number(filters.get("min_affiliation_confidence"))
    if filters.get("min_affiliation_confidence") is not None and (
            minimum is None or not 0 <= minimum <= 1):
        raise ValueError("Affiliation filter must be between zero and one")
    people = list(people)
    identifiers = [str(person.get("id") or person.get("person_id") or "") for person in people]
    if any(not value for value in identifiers) or len(set(identifiers)) != len(identifiers):
        raise ValueError("People must have unique stable IDs")
    grouped = _evidence_rows(people, evidence_by_person)
    result = []
    for person in people:
        if not _matches(person, filters):
            continue
        identifier = str(person.get("id") or person.get("person_id"))
        warnings = []
        excluded = []
        unscored = []
        contributions = {key: [] for key in LANES}
        rows = _deduplicate(grouped.get(identifier, []), as_of, person)
        # Only credited concrete evidence replaces a lane's weaker rollups.
        concrete_lanes = set()
        rows += _aggregates(person)
        for row in rows:
            kind = row["kind"]
            strengths, unscored_reason = _strengths(row, person)
            if row.get("lane") and kind.startswith("aggregate_"):
                if row["lane"] in concrete_lanes:
                    continue
                strengths = {row["lane"]: row["strength"]}
            citation = _citation(row)
            observed = _time(citation["observed_at"])
            dated = row.get("occurred_at") or row.get("published_at") or row.get("event_date")
            event_time = _time(dated)
            if (observed and observed > as_of) or (event_time and event_time > as_of):
                warnings.append("Future-dated evidence excluded: " + kind)
                continue
            if not strengths:
                reason = unscored_reason or "No approved equivalent evidence weight"
                warnings.append("Unscored evidence type: " + kind)
                unscored.append({"kind": kind, "reason": reason, "event_date": dated,
                                 "summary": str(row.get("title") or row.get("evidence") or kind)[:512],
                                 "observed_at": citation["observed_at"], "citations": [citation]})
                continue
            if kind == "software_organization":
                role_url = _url(row.get("role_evidence_url") or row.get("ownership_evidence_url"))
                if not row.get("role") or role_url is None:
                    warnings.append("Organization metadata is not person-role or founder evidence")
                    continue
                citation = {**citation, "url": role_url}
            if kind in ARTIFACT_KINDS and (citation["url"] is None or observed is None):
                warnings.append("Artifact lacks a usable citation or observation date: " + kind)
                continue
            relationship, relationship_weight, relation_url = ("explicit_claim", 1.0, None)
            if kind in ARTIFACT_KINDS - {"software_organization"}:
                relationship, relationship_weight, relation_url = _relationship(row, person)
                if relationship_weight == 0:
                    reason = "Fork/mirror link does not prove a contribution; no talent credit"
                    warnings.append(reason)
                    excluded.append({"kind": kind, "reason": reason, "citations": [citation]})
                    continue
                if relationship_weight < .8:
                    warnings.append("Artifact association only, not verified authorship: " + kind)
            confidence = _number(row.get("confidence"), .5)
            if not 0 <= confidence <= 1:
                warnings.append("Invalid confidence excluded: " + kind)
                continue
            if row.get("confidence") is None:
                warnings.append("Confidence unspecified; heuristic 0.5 used: " + kind)
            if observed is None:
                warnings.append("Observation date unknown: " + kind)
            if dated is not None and event_time is None:
                warnings.append("Event date invalid; freshness unknown: " + kind)
            source_weight = source_weights.get(citation["source"], 1.0)
            for lens, strength in strengths.items():
                if lens == "affiliation" and (
                        observed is None or row.get("is_current") is False
                        or (kind != "current_affiliation" and row.get("is_current") is not True)
                        or row.get("end_date") or row.get("ended_at")):
                    warnings.append("Undated/ended affiliation is not current evidence")
                    continue
                clock = event_time or observed
                freshness = .5 if clock is None or (dated is not None and event_time is None) else (
                    1 / (1 + (as_of - clock).total_seconds() / 86400 / float(half_lives[lens])))
                amount = strength * confidence * float(source_weight) * freshness * relationship_weight
                if not kind.startswith("aggregate_") and round(amount, 6) > 0:
                    concrete_lanes.add(lens)
                citations = [citation]
                if relation_url:
                    citations.append({**citation, "url": relation_url})
                contributions[lens].append({
                    "lane": lens, "kind": kind,
                    "evidence_group": next((key for key in (
                        "olympiad_medal", "competition_award", "public_artifact",
                        "software_repository", "paper") if strengths is SIGNALS[key]), kind),
                    "reason": str(row.get("evidence") or row.get("title")
                                  or row.get("description") or kind),
                    "contribution": round(amount, 6), "base_strength": strength,
                    "confidence": confidence, "source_weight": float(source_weight),
                    "freshness": round(freshness, 6), "citations": citations,
                    "relationship": relationship, "relationship_weight": relationship_weight,
                    "event_date": dated, "value": copy.deepcopy(row.get("value")),
                })
        explanations = []
        scores = {}
        for lens in LANES:
            # At most the three strongest claims of one kind; duplicate URLs/IDs
            # were removed above. A hundred repeated refreshes do not add weight.
            groups = {}
            for item in contributions[lens]:
                group = {"publication": "paper", "repository": "software_repository",
                         "medal": "olympiad_medal"}.get(item["evidence_group"], item["evidence_group"])
                groups.setdefault(group, []).append(item)
            selected = []
            for kind in sorted(groups):
                selected.extend(sorted(groups[kind], key=lambda item: (
                    -item["contribution"], json.dumps(item["citations"], sort_keys=True)))[:3])
            explanations.extend(selected)
            amounts = [item["contribution"] for item in selected]
            scores[lens] = (round(min(100, max(amounts) if lens == "affiliation" else sum(amounts)), 4)
                            if amounts else None)
        if minimum is not None and (scores["affiliation"] is None
                                     or scores["affiliation"] < minimum * 100):
            continue
        active = [key for key in LANES if weights[key] > 0 and scores[key] is not None]
        score = round(sum(weights[key] * scores[key] for key in active), 4) if active else None
        citations = {json.dumps(c, sort_keys=True, default=str): c
                     for item in explanations + excluded + unscored for c in item["citations"]}
        supplied = (context.get("evidence_coverage") or {}).get(identifier, {})
        complete = supplied.get("complete", context.get("evidence_complete", False))
        if not complete:
            warnings.append("Evidence coverage incomplete or unknown; missing is not negative evidence")
        if context.get("candidate_pool_complete") is not True:
            warnings.append("Ranked supplied candidates only; not a global best-person claim")
        augmented = copy.deepcopy(person)
        augmented["scouting_rank"] = {
            "rank": None, "score": score, "lane": lane, "lane_scores": scores,
            "weights": weights, "explanations": explanations,
            "excluded_evidence": excluded,
            "unscored_evidence": unscored,
            "citations": [citations[key] for key in sorted(citations)],
            "coverage": {**copy.deepcopy(supplied),
                         "candidate_pool_complete": context.get("candidate_pool_complete"),
                         "candidate_count": len(people), "evidence_complete": bool(complete),
                         "known_lanes": [key for key in LANES if scores[key] is not None],
                         "missing_lanes": [key for key in LANES if scores[key] is None],
                         "unscored_evidence_count": len(unscored),
                         "warnings": sorted(set(warnings))},
            "as_of": _iso(as_of), "heuristic": True,
            "method": "Capped explicit claims × confidence × source weight × relationship weight × freshness; "
                      "unknown lanes remain unknown. Not an outcome probability or enrollment check.",
        }
        result.append(augmented)
    def sort_key(person):
        ranking = person["scouting_rank"]
        value = ranking["score"]
        base = (value is None, -(value or 0), str(person.get("id") or person.get("person_id") or ""))
        priority = _number(person.get("scouting_priority"))
        if sort == "review_priority":
            return (priority if priority in (1, 2, 3, 4) else 5, *base)
        return base
    result.sort(key=sort_key)
    for index, person in enumerate(result, 1):
        person["scouting_rank"]["rank"] = index
    return result

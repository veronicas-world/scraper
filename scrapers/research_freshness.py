"""Pure research date policy. Dates describe evidence, never upstream truth."""
from calendar import monthrange
from datetime import datetime, timedelta, timezone
import re

SCHEMA = "stargate.freshness.v1"
BASES = frozenset({"publication", "revision", "activity", "release", "formation",
                   "funding", "award", "competition", "provider_update"})
DEFAULT_POLICY = {"require_current_fetch": True, "date_basis": None, "since": None, "until": None}
DEFAULT_BASES = {"openalex": "publication", "arxiv": "publication", "crossref": "publication",
                 "europe_pmc": "publication", "semantic_scholar": "publication",
                 "preprints": "revision", "github": "activity", "huggingface": "activity",
                 "pypi": "release", "hn": "publication", "nih_reporter": "award",
                 "nsf_awards": "award", "ioi_stats": "competition", "imo_official": "competition",
                 "icpc_world_finals": "competition", "company_formation_page": "formation",
                 "program_cohorts": "publication"}


def date_observation(basis, source_field, value):
    """Return a valid date with its original precision, or None. Never fill gaps."""
    if not isinstance(basis, str) or basis not in BASES or not isinstance(source_field, str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_.\[\]-]{0,159}", source_field):
        return None
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        if re.fullmatch(r"\d{4}", value):
            datetime(int(value), 1, 1)
            precision = "year"
        elif re.fullmatch(r"\d{4}-\d{2}", value):
            datetime.strptime(value, "%Y-%m")
            precision = "month"
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            datetime.strptime(value, "%Y-%m-%d")
            precision = "day"
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", value):
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                return None
            precision = "timestamp"
        else:
            return None
    except (ValueError, OverflowError):
        return None
    return {"basis": basis, "source_field": source_field, "value": value, "precision": precision}


def _interval(observation):
    value, precision = observation["value"], observation["precision"]
    if precision == "timestamp":
        moment = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        return moment, moment
    parts = [int(part) for part in value.split("-")]
    year, month = parts[0], parts[1] if len(parts) > 1 else 1
    start = datetime(year, month, parts[2] if len(parts) > 2 else 1, tzinfo=timezone.utc)
    if year == 9999 and (precision == "year" or month == 12 and (
            precision == "month" or len(parts) == 3 and parts[2] == 31)):
        return start, datetime.max.replace(tzinfo=timezone.utc)
    if precision == "year":
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    elif precision == "month":
        end = start + timedelta(days=monthrange(year, month)[1])
    else:
        end = start + timedelta(days=1)
    return start, end - timedelta(microseconds=1)


def normalize_policy(freshness=None):
    """One home for defaults. Window dates retain caller precision."""
    if freshness is None:
        freshness = {}
    if not isinstance(freshness, dict) or set(freshness) - DEFAULT_POLICY.keys():
        raise ValueError("Invalid research freshness policy.")
    policy = {**DEFAULT_POLICY, **freshness}
    if type(policy["require_current_fetch"]) is not bool:
        raise ValueError("require_current_fetch must be boolean.")
    if policy["date_basis"] is not None and (
            not isinstance(policy["date_basis"], str) or policy["date_basis"] not in BASES):
        raise ValueError("Unknown freshness date basis.")
    for key in ("since", "until"):
        if policy[key] is not None and (not isinstance(policy[key], str)
                or date_observation("publication", key, policy[key]) is None):
            raise ValueError("Freshness windows need ISO dates with known precision.")
    try:
        lower, upper = _policy_bounds(policy)
        if lower is not None and upper is not None and lower > upper:
            raise ValueError("Freshness window is reversed.")
    except OverflowError:
        raise ValueError("Freshness window is out of range.") from None
    return policy


def _policy_bounds(policy):
    lower = (_interval(date_observation("publication", "since", policy["since"]))[0]
             if policy["since"] is not None else None)
    upper = (_interval(date_observation("publication", "until", policy["until"]))[1]
             if policy["until"] is not None else None)
    return lower, upper


def window_bounds(policy):
    """Return inclusive UTC bounds, or None when that side is open.

    A year/month bound spans that entire interval. These are query bounds,
    never invented precision for an observed event. Timestamp bounds are exact.
    """
    return _policy_bounds(normalize_policy(policy))


def evaluate_window(observations, policy, *, default_basis=None, as_of=None):
    """Match a fully contained date interval; partial overlap stays unknown."""
    policy = normalize_policy(policy)
    if policy["since"] is None and policy["until"] is None:
        return "not_requested"
    basis = policy["date_basis"] or default_basis
    if basis is None:
        return "unknown"
    lower, upper = window_bounds(policy)
    lower = lower or datetime.min.replace(tzinfo=timezone.utc)
    upper = upper or datetime.max.replace(tzinfo=timezone.utc)
    if as_of is not None:
        now = date_observation(basis, "as_of", as_of)
        if now is None:
            return "unknown"
        upper = min(upper, _interval(now)[1])
    outcomes = []
    for supplied in observations:
        if not isinstance(supplied, dict) or supplied.get("basis") != basis:
            continue
        item = date_observation(basis, supplied.get("source_field"), supplied.get("value"))
        if item is None:
            outcomes.append("unknown")
            continue
        try:
            start, end = _interval(item)
        except (ValueError, OverflowError):
            outcomes.append("unknown")
            continue
        outcomes.append("outside" if end < lower or start > upper else
                        "matches" if lower <= start and end <= upper else "unknown")
    return "matches" if "matches" in outcomes else "unknown" if not outcomes or "unknown" in outcomes else "outside"


def policy_for_query(source, query, policy=None):
    """Reuse existing source windows without adding fields to its strict query."""
    policy = normalize_policy(policy)
    if policy["date_basis"] is None and isinstance(source, str):
        policy["date_basis"] = DEFAULT_BASES.get(source)
    target = query.get("target") if isinstance(query, dict) else None
    fields = {**query, **(target if isinstance(target, dict) else {})} if isinstance(query, dict) else {}
    if policy["since"] is None and policy["until"] is None:
        if source == "preprints" and fields.get("date_from") and fields.get("date_to"):
            policy.update(since=fields["date_from"], until=fields["date_to"])
        elif source == "semantic_scholar" and isinstance(fields.get("year"), str):
            years = fields["year"].split("-")
            policy.update(since=years[0], until=years[-1])
    return normalize_policy(policy)


def _parts(value):
    if not isinstance(value, dict):
        return None
    rows = value.get("date-parts")
    if isinstance(rows, list) and rows and isinstance(rows[0], list) and 1 <= len(rows[0]) <= 3:
        if all(type(part) is int for part in rows[0]):
            return "-".join(str(part).zfill(4 if i == 0 else 2) for i, part in enumerate(rows[0]))
    return None


def source_date_observations(source, data):
    """Read reviewed compact data fields. Never mistake transport dates for events."""
    if not isinstance(data, dict):
        return []
    observations = []

    def add(basis, key, value):
        item = date_observation(basis, key, value)
        if item is not None and item not in observations:
            observations.append(item)

    for basis, keys in (
        ("publication", ("original_posted_at",) if source == "preprints" else
         ("published_at", "publication_date", "firstPublicationDate")),
        ("revision", ("updated_at",) if source == "arxiv" else ()),
        ("revision", ("version_posted_at", "publication_date") if source == "preprints" else ()),
        ("provider_update", ("updated_date",)),
        ("release", ("release_at",)),
    ):
        for key in keys:
            if data.get(key) is not None:
                add(basis, key, data[key])
                break
    if source == "crossref":
        add("publication", "published.date-parts", _parts(data.get("published")))
        for key in ("created", "deposited"):
            add("provider_update", key + ".date-time", (data.get(key) or {}).get("date-time")
                if isinstance(data.get(key), dict) else None)
    if source == "github":
        for i, repo in enumerate(data.get("top_repos", [])[:2]):
            if isinstance(repo, dict):
                for basis, key in (("activity", "pushed_at"), ("activity", "default_branch_committed_at"),
                                   ("provider_update", "updated_at"), ("release", "release_at")):
                    add(basis, "top_repos[" + str(i) + "]." + key, repo.get(key))
    if source == "huggingface":
        add("activity", "modified", data.get("modified"))
        add("activity", "last_modified", data.get("last_modified"))
    if source == "hn" and type(data.get("time")) is int:
        try:
            add("publication", "time", datetime.fromtimestamp(data["time"], timezone.utc).isoformat())
        except (ValueError, OverflowError, OSError):
            pass
    if source in {"openalex", "semantic_scholar"} and not any(o["basis"] == "publication" for o in observations):
        add("publication", "publication_year" if source == "openalex" else "year",
            data.get("publication_year", data.get("year")))
    for key in ("works",):
        for i, row in enumerate(data.get(key, [])[:10]):
            if isinstance(row, dict):
                field = next((name for name in ("publication_date", "published_at", "publication_year")
                              if row.get(name) is not None), None)
                if field is not None:
                    add("publication", key + "[" + str(i) + "]." + field, row[field])
    if source in {"ioi_stats", "imo_official", "icpc_world_finals"}:
        add("competition", "year", data.get("year"))
    if source in {"nih_reporter", "nsf_awards"}:
        for key in ("award_notice_date", "award_date", "award_date_effective"):
            add("award", key, data.get(key))
    if source == "company_formation_page":
        claims = data.get("claims")
        nested = isinstance(claims, list)
        for index, claim in enumerate(claims[:30] if nested else [data]):
            if not isinstance(claim, dict):
                continue
            claim_type = claim.get("claim_type")
            basis = {"founder_statement": "formation", "incorporation": "formation",
                     "launch": "formation", "spinout": "formation",
                     "funding_announcement": "funding"}.get(claim_type) if isinstance(claim_type, str) else None
            if basis is not None:
                field = ("claims[" + str(index) + "]." if nested else "") + "event_date." + claim_type
                add(basis, field, claim.get("event_date"))
    return observations[:30]


def assessment(policy=None, *, retrieval_status="not_executed", retrieval_basis="none",
               response_checked_at=None, content_retrieved_at=None, observations=(),
               default_basis=None, coverage="unknown", limitations=()):
    """Build the agreed flat sidecar; no dates or execution proof are invented."""
    policy = normalize_policy(policy)
    return {"schema": SCHEMA, "retrieval_status": retrieval_status, "retrieval_basis": retrieval_basis,
            "response_checked_at": response_checked_at, "content_retrieved_at": content_retrieved_at,
            "policy": policy, "date_observations": list(observations),
            "event_window": evaluate_window(observations, policy, default_basis=default_basis,
                                            as_of=response_checked_at),
            "coverage": coverage, "limitations": list(limitations)}


def _machine_time(value):
    item = date_observation("activity", "retrieval_time", value)
    if item is None or item["precision"] != "timestamp":
        raise ValueError("Retrieval times need timezone-aware ISO timestamps.")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def validate_source_freshness(sidecar):
    """Return a normalized flat sidecar; raise ValueError on invalid input.

    This validates reported metadata, not an authenticity attestation.
    """
    keys = {"schema", "retrieval_status", "retrieval_basis", "response_checked_at",
            "content_retrieved_at", "policy", "date_observations", "event_window",
            "coverage", "limitations"}
    if not isinstance(sidecar, dict) or set(sidecar) != keys or sidecar.get("schema") != SCHEMA:
        raise ValueError("Invalid source freshness shape.")
    status, basis = sidecar["retrieval_status"], sidecar["retrieval_basis"]
    allowed = {"retrieved_this_fetch": {"gateway_http"}, "checked_empty": {"gateway_http",
               "caller_reported_native_read"}, "attempt_failed": {"gateway_http", "none"},
               "not_executed": {"none"}, "fixture": {"none"},
               "native_reported": {"caller_reported_native_read"}, "unverified": {"none"}}
    if (not isinstance(status, str) or status not in allowed or not isinstance(basis, str)
            or basis not in allowed[status]):
        raise ValueError("Invalid source retrieval status or basis.")
    checked, retrieved = sidecar["response_checked_at"], sidecar["content_retrieved_at"]
    now = datetime.now(timezone.utc)
    for value in (checked, retrieved):
        if value is not None and _machine_time(value) > now:
            raise ValueError("Future retrieval timestamps are not valid.")
    if status in {"retrieved_this_fetch", "native_reported"} and (checked is None or retrieved is None):
        raise ValueError("Retrieved content needs response and content timestamps.")
    if status == "checked_empty" and (checked is None or retrieved is not None):
        raise ValueError("An empty check is an outcome, not retrieved source evidence.")
    if status not in {"retrieved_this_fetch", "native_reported"} and retrieved is not None:
        raise ValueError("This retrieval status cannot claim retrieved source content.")
    if status in {"not_executed", "unverified"} and checked is not None:
        raise ValueError("An unexecuted source cannot claim a checked response.")
    if retrieved is not None and _machine_time(retrieved) > _machine_time(checked):
        raise ValueError("Content retrieval cannot follow the reported response check.")
    if (not isinstance(sidecar["coverage"], str) or not isinstance(sidecar["event_window"], str)
            or sidecar["coverage"] not in {"bounded", "truncated", "unknown"} or sidecar["event_window"] not in {
            "matches", "outside", "unknown", "not_requested"}):
        raise ValueError("Invalid freshness window or coverage.")
    policy = normalize_policy(sidecar["policy"])
    if sidecar["policy"] != policy:
        raise ValueError("The freshness policy must include its explicit defaults.")
    observations = sidecar["date_observations"]
    if not isinstance(observations, list) or len(observations) > 100:
        raise ValueError("Invalid date observations.")
    normalized = []
    for row in observations:
        if not isinstance(row, dict) or set(row) != {"basis", "source_field", "value", "precision"}:
            raise ValueError("Invalid date observation.")
        item = date_observation(row["basis"], row["source_field"], row["value"])
        if item is None or item != row:
            raise ValueError("Invalid date value or precision.")
        normalized.append(item)
    limitations = sidecar["limitations"]
    if (not isinstance(limitations, list) or len(limitations) > 30 or
            any(not isinstance(row, str) or len(row) > 1000 for row in limitations)):
        raise ValueError("Invalid freshness limitations.")
    requested = policy["since"] is not None or policy["until"] is not None
    if (not requested) != (sidecar["event_window"] == "not_requested"):
        raise ValueError("Freshness window assessment does not match the policy.")
    return {**sidecar, "policy": policy, "date_observations": normalized, "limitations": list(limitations)}


def build_freshness(*, retrieval_status, retrieval_basis, response_checked_at,
                    content_retrieved_at, policy=None, date_observations=(),
                    coverage="unknown", limitations=(), as_of=None, default_basis=None):
    """Build and validate the shared flat block for gateway and native callers."""
    row = assessment(policy, retrieval_status=retrieval_status, retrieval_basis=retrieval_basis,
                     response_checked_at=response_checked_at, content_retrieved_at=content_retrieved_at,
                     observations=date_observations, default_basis=default_basis,
                     coverage=coverage, limitations=limitations)
    if as_of is not None:
        row["event_window"] = evaluate_window(date_observations, row["policy"],
                                              default_basis=default_basis, as_of=as_of)
    return validate_source_freshness(row)


def current_source_eligibility(sidecar, research_started_at, *, policy=None, as_of=None,
                               allow_empty=False, check_event_window=True):
    """Return {eligible: bool, reasons: [codes]} for THIS research run.

    Empty checks require allow_empty=True and are outcomes only, never findings.
    check_event_window=False checks retrieval for the ledger, not current findings.
    Opting out of the default policy does not relabel historical data current.
    """
    try:
        row = validate_source_freshness(sidecar)
        started = _machine_time(research_started_at)
        now = _machine_time(as_of) if as_of is not None else datetime.now(timezone.utc)
        requested = normalize_policy(policy) if policy is not None else row["policy"]
        effective = {**requested, "date_basis": requested["date_basis"] or row["policy"]["date_basis"]}
        if requested["since"] is None and requested["until"] is None:
            effective.update(since=row["policy"]["since"], until=row["policy"]["until"])
        if started > now:
            return {"eligible": False, "reasons": ["future_research_start"]}
    except (ValueError, TypeError, KeyError):
        return {"eligible": False, "reasons": ["invalid_freshness"]}
    reasons = []
    status = row["retrieval_status"]
    if status not in {"retrieved_this_fetch", "native_reported"} and not (allow_empty and status == "checked_empty"):
        reasons.append("content_not_retrieved")
    for key in ("response_checked_at", "content_retrieved_at"):
        value = row[key]
        if key == "content_retrieved_at" and allow_empty and status == "checked_empty":
            continue
        if value is None:
            reasons.append("missing_" + key)
        else:
            moment = _machine_time(value)
            if moment < started:
                reasons.append("before_research_run")
            if moment > now:
                reasons.append("future_retrieval")
    window = evaluate_window(row["date_observations"], effective, as_of=now.isoformat())
    if (check_event_window and status != "checked_empty"
            and window in {"outside", "unknown"}):
        reasons.append("event_window_" + window)
    return {"eligible": not reasons, "reasons": list(dict.fromkeys(reasons))}

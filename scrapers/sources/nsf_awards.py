"""NSF Awards API adapter (api.nsf.gov/services/v1, official docs at
resources.research.gov, checked 2026-11-11).

Read-only public award metadata, no account or key. Documented bounds: rpp
1-25, at most 3000 results per query; printFields is no longer functional, so
contact fields always come back and are dropped at parse time (awardee phone
and address, pi list with embedded emails, piEmail, poEmail, poPhone, zip
codes, abstractText, projectOutComesReport HTML, jrnl/publicationResearch).

Job kinds:
- "nsf_award_id": target = numeric award id. Linked refresh.
- "nsf_pi_name": target = published PI name; optional job fields awardee,
  date_start (YYYY-MM-DD). Name search is lookup/discovery only (person_id
  must be None); facts carry pi_id and awardee so the identity matcher can
  propose links. Linked refresh uses stored nsf_award_ids.
- "nsf_org_program": target = awardee name; job fields program (for example
  "I-Corps") and date_start required. Institution+program discovery, for
  example new I-Corps awards at a catalog university. Unlinked, capped.

An NSF award to a university is research evidence; an I-Corps award is
commercialization exploration, not company financing or a founder role.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

from ._facts import as_int, clean, date_only, strip_email, us_date
from ._grant_facts import fit_grant
from ._scholarly import public_text, research_query, target_fields
from .registry import AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="nsf_awards",
    identifier_kinds=("nsf_award_id", "nsf_pi_name", "nsf_org_program"),
    hosts=("api.nsf.gov",),
    terms_url="https://resources.research.gov/common/webapi/awardapisearch-v1.htm",
    terms_reviewed_on="2026-11-11",
    rate_limit={
        "min_interval_seconds": 2.0,
        "documented_limit": "unspecified; conservative serial reads",
        "rpp_max": 25,
        "result_window_max": 3000,
    },
    max_fact_bytes=1024,
    fact_kinds={"grant_award": "linked_or_discovery"},
    max_unlinked_per_run=25,
)

_BASE = "https://api.nsf.gov/services/v1/awards"
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_OPTIONAL = ["program", "parent_uei", "div_abbr", "dir_abbr", "trans_type", "awardee_city"]


def prepare_research_job(query):
    """Translate source-validated public target objects, never private fields."""
    kind, target = research_query(query, SPEC.identifier_kinds)
    if kind == "nsf_award_id":
        return {"identifier_kind": kind, "target": public_text(target)}
    if kind == "nsf_pi_name":
        if isinstance(target, str):
            return {"identifier_kind": kind, "target": public_text(target, 100)}
        fields = target_fields(target, required=("name",), optional=("awardee", "date_start"))
        return {"identifier_kind": kind, "target": public_text(fields.pop("name"), 100), **fields}
    fields = target_fields(target, required=("org", "program", "date_start"))
    return {"identifier_kind": kind, "target": public_text(fields.pop("org"), 120), **fields}


research_job = prepare_research_job


def _mmddyyyy(value):
    parts = str(value).split("-")
    if len(parts) != 3:
        raise SourceError("invalid_job")
    return f"{parts[1]}/{parts[2]}/{parts[0]}"


def _url(job, ctx):
    kind = job["identifier_kind"]
    target = str(job.get("target") or "").strip()
    if kind == "nsf_award_id":
        if not re.fullmatch(r"[0-9]{5,10}", target):
            raise SourceError("invalid_job")
        return f"{_BASE}/{target}.json"
    if kind == "nsf_pi_name":
        if job.get("person_id"):
            raise SourceError("invalid_job")
        if not target or len(target) > 100:
            raise SourceError("invalid_job")
        params = {"pdPIName": f'"{target}"', "rpp": 25, "offset": 0}
        awardee = clean(job.get("awardee"), 100)
        if awardee:
            params["awardeeName"] = f'"{awardee}"'
        start = str(job.get("date_start") or "")
        if start:
            if not _DATE.fullmatch(start):
                raise SourceError("invalid_job")
            params["dateStart"] = _mmddyyyy(start)
        return f"{_BASE}.json?{urlencode(params)}"
    if kind == "nsf_org_program":
        if job.get("person_id"):
            raise SourceError("invalid_job")
        program = clean(job.get("program"), 80)
        start = str(job.get("date_start") or "")
        if not target or len(target) > 120 or not program or not _DATE.fullmatch(start):
            raise SourceError("invalid_job")
        params = {
            "awardeeName": f'"{target}"',
            "fundProgramName": f'"{program}"',
            "dateStart": _mmddyyyy(start),
            "rpp": 25,
            "offset": 0,
        }
        return f"{_BASE}.json?{urlencode(params)}"
    raise SourceError("unsupported_identifier_kind")


def _co_pis(value):
    names = []
    for entry in value if isinstance(value, list) else []:
        name = strip_email(entry)
        if name:
            names.append(clean(name, 80))
    return names[:3]


def _fact_data(award):
    program = clean(award.get("fundProgramName"), 60)
    data = {
        "award_id": clean(award.get("id"), 12),
        "title": clean(award.get("title"), 160),
        "awardee_name": clean(award.get("awardeeName"), 100),
        "awardee_city": clean(award.get("awardeeCity"), 50),
        "awardee_state": clean(award.get("awardeeStateCode"), 4),
        "awardee_country": clean(award.get("awardeeCountryCode"), 6),
        "uei": clean(award.get("ueiNumber"), 20),
        "parent_uei": clean(award.get("parentUeiNumber"), 20),
        "pi_name": clean(strip_email(award.get("pdPIName")), 90),
        "pi_id": clean(award.get("piId"), 12),
        "co_pis": _co_pis(award.get("coPDPI")),
        "fund_program_name": program,
        "program": clean(award.get("program"), 80),
        "start_date": us_date(award.get("startDate")),
        "exp_date": us_date(award.get("expDate")),
        "award_date": us_date(award.get("date")),
        "estimated_total_amt": as_int(award.get("estimatedTotalAmt")),
        "funds_obligated_amt": as_int(award.get("fundsObligatedAmt")),
        "trans_type": clean(award.get("transType"), 40),
        "cfda": clean(award.get("cfdaNumber"), 10),
        "dir_abbr": clean(award.get("dirAbbr"), 8),
        "div_abbr": clean(award.get("divAbbr"), 8),
        "active": str(award.get("activeAwd")).lower() == "true",
        "historical": str(award.get("histAwd")).lower() == "true",
    }
    if "i-corps" in program.lower():
        data["commercialization_exploration"] = True
    return data


def collect(job, ctx):
    payload = ctx.json(_url(job, ctx))
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), dict):
        raise SourceError("unexpected_response")
    response = payload["response"]
    if response.get("serviceNotification"):
        raise SourceError("provider_rejected")
    metadata = response.get("metadata")
    awards = response.get("award")
    if not isinstance(metadata, dict) or type(metadata.get("totalCount")) is not int:
        raise SourceError("unexpected_response")
    if awards is None:
        awards = []
    if not isinstance(awards, list):
        raise SourceError("unexpected_response")
    ctx.returned(len(awards))
    if metadata["totalCount"] > metadata.get("offset", 0) + len(awards):
        ctx.window_limited = True
    if len(awards) > ctx.remaining_items:
        ctx.window_limited = True
    for award in awards[: ctx.remaining_items]:
        if not isinstance(award, dict) or not str(award.get("id") or "").isdigit():
            raise SourceError("unexpected_response")
        source_id = f"award:{award['id']}"
        url = f"https://www.nsf.gov/awardsearch/show-award?AWD_ID={award['id']}"
        data = fit_grant(ctx, source_id, url, _fact_data(award),
                         optional=_OPTIONAL,
                         text_fields=("title", "awardee_name", "pi_name",
                                      "fund_program_name"))
        ctx.emit(source_id, url, "grant_award", data)


def plan_jobs(record):
    jobs = []
    person_id = record.get("id")
    for award_id in record.get("nsf_award_ids") or []:
        jobs.append({"source": SPEC.name, "person_id": person_id,
                     "identifier_kind": "nsf_award_id", "target": str(award_id)})
    return jobs

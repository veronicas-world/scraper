"""SBIR/STTR awards adapter (api.www.sbir.gov public API).

UNVERIFIED LIVE ROUTE. The official API documentation at www.sbir.gov/api
(checked 2026-11-11) carries an "APIs currently undergoing maintenance"
banner, and both documented example routes returned HTTP 403
{"message":"Forbidden"} on 2026-11-11. This module implements the documented
request/response shape and is covered by offline fixtures; the live smoke
test records the 403. If the API stays down, the fallback is the documented
bulk CSV on www.sbir.gov/data-resources, which is out of scope for the
storage-budgeted adapter design.

Company-recipient awards only. An SBIR/STTR award to a small business is
company-activity evidence; it is not proof of a founder role for any person.
Contact fields the API returns (poc_name/poc_title/poc_phone/poc_email,
pi_phone/pi_email, ri_poc_name/ri_poc_phone, address1/address2/zip) and
ownership/demographic classifications (hubzone_owned,
socially_economically_disadvantaged, women_owned) are dropped at parse time.

Job kinds:
- "firm_awards": target = company name substring. For a tracked company,
  planner attaches tracked_entity {"kind": "company", "id": ...} and facts
  are linked to it; otherwise unlinked discovery.
- "agency_year_awards": target = agency code (DOW, HHS, NASA, NSF, DOE,
  USDA, EPA, DOC, ED, DOT, DHS); job field year (int) required.
- "ri_awards": target = research institution name (STTR partners).
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

from ._facts import as_int, clean, fit
from .registry import AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="sbir_sttr",
    identifier_kinds=("firm_awards", "agency_year_awards", "ri_awards"),
    hosts=("api.www.sbir.gov",),
    terms_url="https://www.sbir.gov/api",
    terms_reviewed_on="2026-11-11",
    rate_limit={
        "min_interval_seconds": 2.0,
        "documented_limit": "unspecified; API banner says under maintenance 2026-11-11",
        "rows_default": 100,
        "status": "unverified_live_route_403",
    },
    max_fact_bytes=1024,
    fact_kinds={"grant_award": "linked_or_discovery"},
    max_unlinked_per_run=25,
)

_BASE = "https://api.www.sbir.gov/public/api/awards"
_AGENCIES = {"DOW", "HHS", "NASA", "NSF", "DOE", "USDA", "EPA", "DOC", "ED", "DOT", "DHS"}
_OPTIONAL = ["keywords", "branch", "city", "number_employees"]

# Documented response fields that must never reach a fact.
_DROPPED = {
    "poc_name", "poc_title", "poc_phone", "poc_email", "pi_phone", "pi_email",
    "ri_poc_name", "ri_poc_phone", "address1", "address2", "zip", "duns",
    "hubzone_owned", "socially_economically_disadvantaged", "women_owned",
    "abstract", "solicitation_number", "solicitation_year", "topic_code",
    "contract_end_date", "proposal_award_date_raw",
}


def _url(job, ctx):
    kind = job["identifier_kind"]
    target = str(job.get("target") or "").strip()
    rows = min(100, max(25, ctx.remaining_items * 2))
    if kind == "firm_awards":
        if not target or len(target) > 100:
            raise SourceError("invalid_job")
        params = {"firm": target, "rows": rows}
    elif kind == "agency_year_awards":
        year = job.get("year")
        if target not in _AGENCIES or type(year) is not int or not 1983 <= year <= 2100:
            raise SourceError("invalid_job")
        params = {"agency": target, "year": year, "rows": rows}
    elif kind == "ri_awards":
        if not target or len(target) > 120:
            raise SourceError("invalid_job")
        params = {"ri": target, "rows": rows}
    else:
        raise SourceError("unsupported_identifier_kind")
    return f"{_BASE}?{urlencode(params)}"


def _fact_data(row):
    program = clean(row.get("program"), 10)
    return {
        "firm": clean(row.get("firm"), 100),
        "title": clean(row.get("award_title"), 160),
        "agency": clean(row.get("agency"), 8),
        "branch": clean(row.get("branch"), 40),
        "phase": clean(row.get("phase"), 12),
        "program": program,
        "company_recipient": True,
        "agency_tracking_number": clean(row.get("agency_tracking_number"), 40),
        "contract": clean(row.get("contract"), 40),
        "proposal_award_date": clean(row.get("proposal_award_date"), 12),
        "award_year": as_int(row.get("award_year")),
        "award_amount": as_int(row.get("award_amount")),
        "uei": clean(row.get("uei"), 20),
        "company_url": clean(row.get("company_url"), 120)
        if str(row.get("company_url") or "").startswith("https://") else "",
        "city": clean(row.get("city"), 50),
        "state": clean(row.get("state"), 4),
        "number_employees": as_int(row.get("number_employees")),
        "ri_name": clean(row.get("ri_name"), 100),
        "pi_name": clean(row.get("pi_name"), 90),
        "keywords": clean(row.get("research_area_keywords"), 120),
    }


def collect(job, ctx):
    payload = ctx.json(_url(job, ctx))
    if not isinstance(payload, list):
        raise SourceError("unexpected_response")
    rows = [row for row in payload if isinstance(row, dict) and row.get("firm")]
    ctx.returned(len(rows))
    if len(payload) > len(rows):
        ctx.window_limited = True
    if len(rows) >= 100:
        ctx.window_limited = True
    firm_filter = ""
    if job["identifier_kind"] == "firm_awards":
        firm_filter = str(job.get("target") or "").strip().lower()
    matched = [row for row in rows
               if not firm_filter or firm_filter in str(row.get("firm") or "").lower()]
    if len(matched) > ctx.remaining_items:
        ctx.window_limited = True
    for row in matched[: ctx.remaining_items]:
        tracking = clean(row.get("agency_tracking_number"), 40) or clean(row.get("contract"), 40)
        if not tracking:
            tracking = f"{clean(row.get('agency'), 8)}-{as_int(row.get('award_year')) or 0}-{clean(row.get('phase'), 12)}"
        source_id = f"sbir:{tracking}"
        link = str(row.get("award_link") or "")
        source_url = link if link.startswith("https://") else "https://www.sbir.gov/awards"
        data = fit(ctx, source_id, source_url, "grant_award", _fact_data(row),
                   optional=_OPTIONAL)
        ctx.emit(source_id, source_url, "grant_award", data)


def plan_jobs(record):
    jobs = []
    firm = record.get("sbir_firm")
    if firm:
        job = {"source": SPEC.name, "person_id": None,
               "identifier_kind": "firm_awards", "target": str(firm)}
        tracked = record.get("tracked_entity")
        if isinstance(tracked, dict) and tracked.get("kind") == "company" and tracked.get("id"):
            job["tracked_entity"] = tracked
        jobs.append(job)
    return jobs


# Kept for tests and handoff documentation: the fields this adapter drops.
DROPPED_FIELDS = frozenset(_DROPPED)

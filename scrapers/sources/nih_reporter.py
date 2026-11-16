"""NIH RePORTER project adapter (api.reporter.nih.gov, Project API V2).

Read-only public award metadata. No account or key. Documented etiquette
(checked 2026-11-11): at most one request per second; large jobs off-peak.
POST /v2/projects/search with criteria; max limit 500, max offset 14999.

Job kinds (identifier_kind):
- "nih_profile_id": target = numeric RePORTER PI profile id. Linked refresh
  for a person whose profile link was already established elsewhere.
- "project_num": target = exact known project number (e.g. 5R01DK102815-05
  or core R01DK102815). Linked refresh for a tracked person/lab/project.
- "pi_name_org": published PI first/last name plus organization (job fields
  first_name, last_name, org; optional fiscal_years). Lookup/discovery only:
  person_id must be None; results stay unlinked for the identity matcher.
- "org_recent_awards": target = exact organization name; job field
  since_date (YYYY-MM-DD) required. Relevance rule: new (type 1) parent
  awards at that exact organization with award notice on/after since_date.
  Unlinked discovery, capped by spec.max_unlinked_per_run.

One fact per core project (latest fiscal-year row, preferring the parent row
over subprojects and supplements). A PI's university grant is research
evidence, never company financing. RePORTER returns no contact fields in the
requested include_fields; PIs are name + profile id only.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from ._facts import as_int, clean, date_only
from ._grant_facts import fit_grant
from ._scholarly import public_text, research_query, target_fields
from .registry import AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="nih_reporter",
    identifier_kinds=("nih_profile_id", "project_num", "pi_name_org", "org_recent_awards"),
    hosts=("api.reporter.nih.gov",),
    terms_url="https://api.reporter.nih.gov/",
    terms_reviewed_on="2026-11-11",
    rate_limit={
        "min_interval_seconds": 1.2,
        "documented_limit": "1 request/second recommended; large jobs weekends or 21:00-05:00 Eastern",
        "page_limit_max": 500,
        "offset_max": 14999,
    },
    max_fact_bytes=1024,
    fact_kinds={"grant_award": "linked_or_discovery"},
    max_unlinked_per_run=25,
)

_SEARCH = "https://api.reporter.nih.gov/v2/projects/search"
_INCLUDE_FIELDS = [
    "ApplId", "SubprojectId", "FiscalYear", "ProjectNum", "CoreProjectNum",
    "ProjectTitle", "ActivityCode", "AwardType", "AwardAmount",
    "AwardNoticeDate", "ProjectStartDate", "ProjectEndDate",
    "Organization", "OrganizationType", "PrincipalInvestigators",
    "ContactPiName", "AgencyIcAdmin", "FundingMechanism", "IsActive",
    "IsNew", "ProjectDetailUrl",
]
_PROJECT_NUM = re.compile(r"[0-9A-Za-z][0-9A-Za-z-]{3,29}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_OPTIONAL = ["org_type", "funding_mechanism", "org_state", "is_new"]


def prepare_research_job(query):
    """Expand only approved public target fields for the stateless gateway."""
    kind, target = research_query(query, SPEC.identifier_kinds)
    if kind in {"nih_profile_id", "project_num"}:
        return {"identifier_kind": kind, "target": public_text(target)}
    if kind == "pi_name_org":
        fields = target_fields(target, required=("first_name", "last_name", "org"),
                               optional=("fiscal_years",))
        for key in ("first_name", "last_name", "org"):
            fields[key] = public_text(fields[key], 120)
        return {"identifier_kind": kind,
                "target": fields["first_name"] + " " + fields["last_name"], **fields}
    fields = target_fields(target, required=("org", "since_date"))
    return {"identifier_kind": kind, "target": public_text(fields["org"], 150),
            "since_date": fields["since_date"]}


research_job = prepare_research_job


def _criteria(job, ctx):
    kind = job["identifier_kind"]
    target = str(job.get("target") or "").strip()
    if kind == "nih_profile_id":
        if not re.fullmatch(r"[0-9]{1,10}", target):
            raise SourceError("invalid_job")
        limit = min(500, max(50, ctx.remaining_items * 4))
        criteria = {"pi_profile_ids": [int(target)]}
    elif kind == "project_num":
        if not _PROJECT_NUM.fullmatch(target):
            raise SourceError("invalid_job")
        limit = min(500, max(50, ctx.remaining_items * 4))
        criteria = {"project_nums": [target]}
    elif kind == "pi_name_org":
        if job.get("person_id"):
            raise SourceError("invalid_job")
        first = clean(job.get("first_name"), 60)
        last = clean(job.get("last_name"), 60)
        org = clean(job.get("org"), 120)
        if not first or not last or not org:
            raise SourceError("invalid_job")
        limit = min(100, max(25, ctx.remaining_items * 4))
        criteria = {"pi_names": [{"first_name": first, "last_name": last}],
                    "org_names": [org]}
        years = job.get("fiscal_years")
        if years:
            if (not isinstance(years, list) or
                    any(type(y) is not int or not 1980 <= y <= 2100 for y in years)):
                raise SourceError("invalid_job")
            criteria["fiscal_years"] = years
    elif kind == "org_recent_awards":
        if job.get("person_id"):
            raise SourceError("invalid_job")
        if not target or len(target) > 150:
            raise SourceError("invalid_job")
        since = str(job.get("since_date") or "")
        if not _DATE.fullmatch(since):
            raise SourceError("invalid_job")
        limit = min(50, max(25, ctx.remaining_items * 2))
        criteria = {
            "org_names_exact_match": [target],
            "award_notice_date": {"from_date": since, "to_date": ""},
            "award_types": ["1"],
            "exclude_subprojects": True,
        }
    else:
        raise SourceError("unsupported_identifier_kind")
    return criteria, limit


def _best_rows(results):
    """One row per core project: latest fiscal year, parent over subproject."""
    best = {}
    for row in results:
        if not isinstance(row, dict) or type(row.get("appl_id")) is not int:
            raise SourceError("unexpected_response")
        key = row.get("core_project_num") or row.get("project_num") or row["appl_id"]
        score = (
            row.get("fiscal_year") or 0,
            row.get("subproject_id") is None,
            str(row.get("award_type") or "") != "3",
            as_int(row.get("award_amount")) or 0,
        )
        if key not in best or score > best[key][0]:
            best[key] = (score, row)
    return [row for _, row in sorted(best.values(), key=lambda pair: pair[0], reverse=True)]


def _detail_url(row):
    url = str(row.get("project_detail_url") or "")
    parsed = urlsplit(url)
    if parsed.scheme == "https" and parsed.hostname == "reporter.nih.gov":
        return url
    return f"https://reporter.nih.gov/project-details/{row['appl_id']}"


def _fact_data(row):
    org = row.get("organization") if isinstance(row.get("organization"), dict) else {}
    org_type = row.get("organization_type") if isinstance(row.get("organization_type"), dict) else {}
    agency = row.get("agency_ic_admin") if isinstance(row.get("agency_ic_admin"), dict) else {}
    pis = row.get("principal_investigators")
    if not isinstance(pis, list):
        pis = []
    investigators = []
    for pi in pis[:3]:
        if not isinstance(pi, dict):
            continue
        investigators.append({
            "name": clean(pi.get("full_name"), 80),
            "profile_id": as_int(pi.get("profile_id")),
            "contact": bool(pi.get("is_contact_pi")),
        })
    return {
        "core_project_num": clean(row.get("core_project_num"), 30),
        "project_num": clean(row.get("project_num"), 30),
        "appl_id": row["appl_id"],
        "fiscal_year": as_int(row.get("fiscal_year")),
        "title": clean(row.get("project_title"), 160),
        "activity_code": clean(row.get("activity_code"), 10),
        "award_type": clean(row.get("award_type"), 4),
        "award_amount": as_int(row.get("award_amount")),
        "award_notice_date": date_only(row.get("award_notice_date")),
        "project_start_date": date_only(row.get("project_start_date")),
        "project_end_date": date_only(row.get("project_end_date")),
        "org_name": clean(org.get("org_name"), 100),
        "org_state": clean(org.get("org_state"), 4),
        "org_country": clean(org.get("org_country"), 40),
        "org_uei": clean(org.get("primary_uei"), 20),
        "org_type": clean(org_type.get("name"), 40),
        "contact_pi": clean(row.get("contact_pi_name"), 90),
        "pis": investigators,
        "pi_count": len(pis),
        "agency_ic": clean(agency.get("abbreviation"), 12),
        "funding_mechanism": clean(row.get("funding_mechanism"), 30),
        "is_active": bool(row.get("is_active")),
        "is_new": bool(row.get("is_new")),
    }


def collect(job, ctx):
    criteria, limit = _criteria(job, ctx)
    payload = {
        "criteria": criteria,
        "include_fields": list(_INCLUDE_FIELDS),
        "offset": 0,
        "limit": limit,
        "sort_field": "award_notice_date",
        "sort_order": "desc",
    }
    response = ctx.json(_SEARCH, method="POST", body=payload)
    if not isinstance(response, dict):
        raise SourceError("unexpected_response")
    meta = response.get("meta")
    results = response.get("results")
    if (not isinstance(meta, dict) or type(meta.get("total")) is not int
            or not isinstance(results, list)):
        raise SourceError("unexpected_response")
    ctx.returned(len(results))
    if meta["total"] > len(results):
        ctx.window_limited = True
    rows = _best_rows(results)
    if len(rows) > ctx.remaining_items:
        ctx.window_limited = True
    for row in rows[: ctx.remaining_items]:
        key = (clean(row.get("core_project_num"), 30) or clean(row.get("project_num"), 40)
               or row["appl_id"])
        source_id = f"core:{key}"
        raw_data = _fact_data(row)
        if hasattr(ctx, "persistence_mode") and ctx.persistence_mode == "research":
            raw_data["amount_scope"] = "selected_project_row_not_core_total"
            if row.get("subproject_id") is not None:
                raw_data["subproject_id"] = as_int(row["subproject_id"])
        data = fit_grant(ctx, source_id, _detail_url(row), raw_data,
                         optional=_OPTIONAL,
                         text_fields=("title", "org_name", "contact_pi"))
        ctx.emit(source_id, _detail_url(row), "grant_award", data)


def plan_jobs(record):
    jobs = []
    person_id = record.get("id")
    for profile in record.get("nih_profile_ids") or []:
        jobs.append({"source": SPEC.name, "person_id": person_id,
                     "identifier_kind": "nih_profile_id", "target": str(profile)})
    for project in record.get("nih_project_nums") or []:
        jobs.append({"source": SPEC.name, "person_id": person_id,
                     "identifier_kind": "project_num", "target": str(project)})
    org = record.get("nih_org_exact")
    since = record.get("since_date") or record.get("last_checked")
    if org and since:
        job = {"source": SPEC.name, "person_id": None,
               "identifier_kind": "org_recent_awards", "target": str(org),
               "since_date": str(since)}
        if isinstance(record.get("tracked_entity"), dict):
            job["tracked_entity"] = record["tracked_entity"]
        jobs.append(job)
    return jobs

"""IOI official statistics adapter (stats.ioinformatics.org).

This is the statistics site linked from ioinformatics.org as "Statistics";
the data is owned by the IOI. robots.txt checked 2026-11-11:
- Disallowed for all agents: /results, /search, /contestants, /delegations,
  /halloffame, /people/<A-Z> indexes, and person pages /people/874,
  /people/1412, /people/3783.
- Numeric person pages /people/<id> are the only allowed result-bearing
  route, so the adapter refreshes known IOI person ids only. There is no
  permitted year-results or search route; no discovery jobs exist. Explicit
  stateless research may read a known public id without a database identity.

Privacy: many contestants were minors. Facts store exactly what the official
page states per year row - name, country (Member), year, award - and nothing
more. Contact links, photos, alternative names, per-task scores and ranks on
the page are not extracted.

Job kinds:
- "ioi_person_id": target = numeric person id from an already-established
  link. Linked refresh; one fact per published contestant year row. Optional
  etag / last_modified job fields make the read conditional; an unchanged
  page (HTTP 304) emits nothing.
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone

from ._countries import country_code
from ._facts import clean, emit_with_claims, fit, result_claim, validators
from .registry import NOT_MODIFIED, AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="ioi_stats",
    identifier_kinds=("ioi_person_id",),
    hosts=("stats.ioinformatics.org",),
    terms_url="https://stats.ioinformatics.org/",
    terms_reviewed_on="2026-11-11",
    rate_limit={
        "min_interval_seconds": 2.0,
        "documented_limit": "unspecified; single page per known person",
        "robots": "/results, /search, /contestants, /delegations, /halloffame "
                  "and /people/874,1412,3783 disallowed 2026-11-11",
    },
    page_fetch=True,
    robots_policy="required",
    max_fact_bytes=1024,
    fact_kinds={"competition_result": "linked"},
    max_unlinked_per_run=0,
    claim_kinds=("competition_result",),
)

_PAGE = "https://stats.ioinformatics.org/people/"
_ROW = re.compile(r"<tr>(.*?)</tr>", re.S)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_TAG = re.compile(r"<[^>]+>")
_NAME = re.compile(r'<div class="participantname"><div>(.*?)</div>', re.S)
_YEAR = re.compile(r'href="olympiads/(\d{4})"')
_MEMBER = re.compile(r'href="delegations/([A-Z]{3})/\d{4}">([^<]+)</a>')
_AWARDS = {"Gold", "Silver", "Bronze"}
_AWARD_SHAPE = re.compile(r"^(Gold|Silver|Bronze)\*?$")
# Asterisked awards are left out of the claim: only plain published medals map.
_CLAIM_AWARD = {"Gold": "gold", "Silver": "silver", "Bronze": "bronze", "": "participant"}


def _text(cell):
    return clean(html.unescape(_TAG.sub("", cell)), 120)


def research_job(query):
    """Validate a public known-id request, never infer or attach a person."""
    if (not isinstance(query, dict)
            or set(query) - {"identifier_kind", "target", "year"}
            or query.get("identifier_kind") != "ioi_person_id"
            or not isinstance(query.get("target"), str)
            or not re.fullmatch(r"[1-9][0-9]{0,6}", query["target"])):
        raise SourceError("invalid_job")
    year = query.get("year")
    if "year" in query and (type(year) is not int
                            or not 1989 <= year <= datetime.now(timezone.utc).year):
        raise SourceError("invalid_job")
    return {"source": SPEC.name, "person_id": None, **query}


def collect(job, ctx):
    research = getattr(ctx, "persistence_mode", None) == "research"
    if job["identifier_kind"] != "ioi_person_id" or not (job.get("person_id") or research):
        raise SourceError("invalid_job")
    if research:
        research_job({key: job[key] for key in ("identifier_kind", "target", "year")
                      if key in job})
    target = str(job.get("target") or "")
    if not re.fullmatch(r"[0-9]{1,7}", target):
        raise SourceError("invalid_job")
    page = ctx.text(_PAGE + target, **validators(job))
    if page is NOT_MODIFIED:
        return
    match = _NAME.search(page)
    if not match:
        raise SourceError("unexpected_response")
    name = _text(match.group(1))
    rows = []
    for raw in _ROW.findall(page):
        cells = _CELL.findall(raw)
        if len(cells) < 10:
            continue
        year = _YEAR.search(cells[0])
        member = _MEMBER.search(cells[1]) if len(cells) > 1 else None
        award = _text(cells[-1])
        if not year or not member or not (award == "" or _AWARD_SHAPE.fullmatch(award)):
            continue
        rows.append({"year": int(year.group(1)),
                     "code": member.group(1),
                     "member": clean(html.unescape(member.group(2)), 60),
                     "award": award})
    ctx.returned(len(rows))
    outputs = []
    for row in rows:
        if research and job.get("year") is not None and row["year"] != job["year"]:
            continue
        source_id = f"ioi:{target}:{row['year']}"
        data = {
            "competition": "IOI",
            "name": name,
            "country": row["member"],
            "year": row["year"],
            "award": row["award"],
        }
        if research:
            # These source fields are already bounded. The research sink owns
            # its 4096-byte envelope, not the legacy observation's 1024 bytes.
            data = {key: value for key, value in data.items() if value != ""}
        else:
            data = fit(ctx, source_id, _PAGE + target, "competition_result",
                       data, text_key="name")
        claim = None if research else result_claim(
            "IOI", f"{target}:{row['year']}", data.get("name"), row["year"],
            award=_CLAIM_AWARD.get(row["award"]),
            country_code=country_code("iso3", row["code"], row["member"]))
        outputs.append((source_id, _PAGE + target, "competition_result", data, claim))
    emit_with_claims(ctx, outputs)


def plan_jobs(record):
    person = record.get("ioi_person_id")
    if not person or not record.get("id"):
        return []
    return [{"source": SPEC.name, "person_id": record["id"],
             "identifier_kind": "ioi_person_id", "target": str(person)}]

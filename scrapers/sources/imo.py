"""IMO official results adapter (www.imo-official.org).

Route (verified 2026-11-11): the official annual individual results table
https://www.imo-official.org/results/individual/year/{year}/. robots.txt
(checked 2026-11-11) contains only content-signal comments - no User-agent
rules and no Disallow, so the results pages are fetchable. IMO General
Regulation 5.10: participants consent to publication of names on the IMO
website; results may be anonymised on request at least two years after a
contestant's final participation. Stored facts must therefore be refreshed
and removable, and rows the official page no longer names are skipped.

Privacy: many contestants were minors. Facts store exactly what the official
page states - name, country, year, award - plus the contestant id that the
page itself publishes as the stable source id. Points, ranks and per-problem
scores on the page are not stored.

Job kinds (identifier_kind "imo_year"):
- target = 4-digit year. Optional job fields:
  - contestant_id (digits): linked refresh for a person whose IMO link is
    already established (job carries person_id); only that row is emitted.
    The separate research gateway permits a public id without identity linkage.
  - country_iso (3 letters): filter rows to one team.
  - awards (subset of ["G","S","B","HM"]): medal filter.
  - include_non_medalists (bool): also emit rows the page shows without an
    award. Default false.
  - etag / last_modified (str): stored validators for a conditional read; an
    unchanged page (HTTP 304) emits nothing and existing facts stay as they are.
- Without filters, medal rows are emitted strongest-first and the run's
  unlinked/byte caps bound the set (window is flagged by the runner).
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone

from ._countries import country_code
from ._facts import clean, emit_with_claims, fit, result_claim, validators
from .registry import NOT_MODIFIED, AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="imo_official",
    identifier_kinds=("imo_year",),
    hosts=("www.imo-official.org",),
    terms_url="https://www.imo-official.org/regulations/",
    terms_reviewed_on="2026-11-11",
    rate_limit={
        "min_interval_seconds": 2.0,
        "documented_limit": "unspecified; one page per year per run",
        "robots": "no User-agent rules or Disallow; content-signal comments only 2026-11-11",
    },
    page_fetch=True,
    robots_policy="required",
    max_fact_bytes=1024,
    fact_kinds={"competition_result": "linked_or_discovery"},
    max_unlinked_per_run=25,
    claim_kinds=("competition_result",),
)

_ROW = re.compile(r"<tr>(.*?)</tr>", re.S)
_CONTESTANT = re.compile(r'href="/results/contestant/(\d+)/"')
_NAME = re.compile(r'<span data-person-name data-name="([^"]*)" data-surname="([^"]*)">([^<]*)</span>')
_VALUES = re.compile(r'data-value="([^"]*)"')
_ISO = re.compile(r'data-table__country-iso">([^<]+)<')
_AWARD_BY_VALUE = {"5": "G", "4": "S", "3": "B", "2": "HM"}
_AWARD_NAME = {"G": "Gold Medal", "S": "Silver Medal", "B": "Bronze Medal",
               "HM": "Honorable Mention"}
_AWARD_ORDER = {"G": 0, "S": 1, "B": 2, "HM": 3}
_CLAIM_AWARD = {"G": "gold", "S": "silver", "B": "bronze", "HM": "honorable_mention",
                None: "participant"}


def _parse_rows(page, year):
    rows = []
    for raw in _ROW.findall(page):
        contestant = _CONTESTANT.search(raw)
        name = _NAME.search(raw)
        if not contestant or not name or not clean(html.unescape(name.group(3)), 90):
            # Rows the site anonymised no longer publish a name; store nothing.
            continue
        values = _VALUES.findall(raw)
        if len(values) < 2:
            continue
        country, award_value = values[0], values[1]
        iso = _ISO.search(raw)
        award = _AWARD_BY_VALUE.get(award_value)
        if award_value not in _AWARD_BY_VALUE and award_value != "0":
            continue
        rows.append({
            "competition": "IMO",
            "year": year,
            "contestant_id": int(contestant.group(1)),
            "name": clean(html.unescape(name.group(3)), 90),
            "given_name": clean(html.unescape(name.group(1)), 60),
            "surname": clean(html.unescape(name.group(2)), 60),
            "country": clean(html.unescape(country), 60),
            "country_iso": clean(html.unescape(iso.group(1)), 4) if iso else "",
            "award": award,
        })
    return rows


def research_job(query):
    """Strict public year/contestant/country filters for the research gateway."""
    if isinstance(query, dict) and isinstance(query.get("target"), dict):
        target = query["target"]
        if (set(query) != {"identifier_kind", "target"}
                or set(target) - {"year", "contestant_id", "country_iso",
                                  "awards", "include_non_medalists"}
                or type(target.get("year")) is not int):
            raise SourceError("invalid_job")
        query = {"identifier_kind": query["identifier_kind"],
                 "target": str(target["year"]),
                 **{key: value for key, value in target.items() if key != "year"}}
    allowed = {"identifier_kind", "target", "contestant_id", "country_iso",
               "awards", "include_non_medalists"}
    if (not isinstance(query, dict) or set(query) - allowed
            or query.get("identifier_kind") != "imo_year"
            or not isinstance(query.get("target"), str)
            or not re.fullmatch(r"[0-9]{4}", query["target"])
            or not 1959 <= int(query["target"]) <= datetime.now(timezone.utc).year):
        raise SourceError("invalid_job")
    contestant = query.get("contestant_id")
    if "contestant_id" in query and (not isinstance(contestant, str)
                                     or not re.fullmatch(r"[1-9][0-9]{0,6}", contestant)):
        raise SourceError("invalid_job")
    country = query.get("country_iso")
    if "country_iso" in query and (not isinstance(country, str)
                                   or not re.fullmatch(r"[A-Z]{3}", country)):
        raise SourceError("invalid_job")
    if "awards" in query and (not isinstance(query["awards"], list)
                              or not query["awards"]
                              or len(query["awards"]) > 4
                              or any(not isinstance(a, str) or a not in _AWARD_NAME
                                     for a in query["awards"])):
        raise SourceError("invalid_job")
    if ("include_non_medalists" in query
            and type(query["include_non_medalists"]) is not bool):
        raise SourceError("invalid_job")
    return {"source": SPEC.name, "person_id": None, **query}


def collect(job, ctx):
    research = getattr(ctx, "persistence_mode", None) == "research"
    if research:
        research_job({key: job[key] for key in (
            "identifier_kind", "target", "contestant_id", "country_iso", "awards",
            "include_non_medalists") if key in job})
    if job["identifier_kind"] != "imo_year":
        raise SourceError("unsupported_identifier_kind")
    target = str(job.get("target") or "")
    if not re.fullmatch(r"(19|20)\d{2}", target):
        raise SourceError("invalid_job")
    year = int(target)
    contestant_id = str(job.get("contestant_id") or "")
    if contestant_id and not re.fullmatch(r"\d{1,7}", contestant_id):
        raise SourceError("invalid_job")
    if contestant_id and not (job.get("person_id") or research):
        raise SourceError("invalid_job")
    country_iso = str(job.get("country_iso") or "").upper()
    if country_iso and not re.fullmatch(r"[A-Z]{3}", country_iso):
        raise SourceError("invalid_job")
    awards = job.get("awards")
    if awards is not None and (not isinstance(awards, list)
                               or any(a not in _AWARD_NAME for a in awards)):
        raise SourceError("invalid_job")
    url = f"https://www.imo-official.org/results/individual/year/{year}/"
    # One year page serves every job for that year in a run; a repeat fetch
    # would be answered 304 from the run's own validators and carry no rows.
    cache = ctx.state.setdefault("imo_rows", {})
    rows = cache.get(year)
    if rows is None:
        page = ctx.text(url, **validators(job))
        if page is NOT_MODIFIED:
            return
        rows = _parse_rows(page, year)
        if not rows and "<tbody" not in page:
            raise SourceError("unexpected_response")
        cache[year] = rows
    ctx.returned(len(rows))
    selected = []
    for row in rows:
        if contestant_id and str(row["contestant_id"]) != contestant_id:
            continue
        if country_iso and row["country_iso"] != country_iso:
            continue
        if awards is not None and row["award"] not in awards:
            continue
        if row["award"] is None and not job.get("include_non_medalists"):
            continue
        selected.append(row)
    selected.sort(key=lambda row: _AWARD_ORDER.get(row["award"], 4))
    outputs = []
    for row in selected:
        data = dict(row)
        data["award"] = _AWARD_NAME.get(row["award"]) if row["award"] else None
        source_id = f"imo:{year}:{row['contestant_id']}"
        fitted = fit(ctx, source_id, url, "competition_result", data,
                     optional=["given_name", "surname"], text_key="name")
        claim = None if research else result_claim(
            "IMO", f"{year}:{row['contestant_id']}", fitted.get("name"), year,
            award=_CLAIM_AWARD[row["award"]],
            country_code=country_code("imo", row["country_iso"], row["country"]))
        outputs.append((source_id, url, "competition_result", fitted, claim))
    emit_with_claims(ctx, outputs)


def plan_jobs(record):
    contestant = record.get("imo_contestant_id")
    if not contestant or not record.get("id"):
        return []
    years = record.get("imo_years") or []
    return [{"source": SPEC.name, "person_id": record["id"],
             "identifier_kind": "imo_year", "target": str(year),
             "contestant_id": str(contestant)}
            for year in years if isinstance(year, int) and 1959 <= year <= 2100]

"""ICPC World Finals official results adapter (icpc.global).

Route (verified 2026-11-11): the public results page
https://icpc.global/worldfinals/results is rendered from the site's own CMS
JSON endpoint https://icpc.global/api/help/cms/virtpublic/worldfinals/results
(no account, no key). icpc.global/robots.txt is HTTP 200 with an empty body
(no restrictions). The content is the official DOMjudge results export
("Results for 48th ICPC World Finals"). This generic page is historical,
not the latest completed edition. On 2026-11-12 the official results-2025
page publishes the 49th finals (September 2025); the 50th finals are upcoming
in April 2027. Research requires an explicitly, independently resolved year
and cites that year's official page. The CMS route is an internal website
endpoint, not a documented or guaranteed stable public API.

Official published results are team-level only: university, place, award,
solved problems. The page publishes no contestant names, so this adapter
emits institution facts only. Facts are unlinked_discovery until the planner
can attach a tracked institution; 12 medal rows per edition fits the
per-run discovery cap.

Job kinds:
- "wf_results": target "current" (the single published edition). Optional
  job field include_honors (bool) adds Highest/High/Honors rows after all
  medal rows, subject to the run caps.
- In the stateless research gateway, year is required (four-digit integer).
  Native official-link discovery must resolve the latest completed edition;
  the collector does not guess it from the calendar or a historical fixture.
"""
from __future__ import annotations

import html
import re
import json
from dataclasses import replace
from datetime import datetime, timezone
from html.parser import HTMLParser

from ._facts import as_int, clean, fit
from .registry import AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="icpc_world_finals",
    identifier_kinds=("wf_results",),
    hosts=("icpc.global",),
    terms_url="https://icpc.global/worldfinals/results",
    terms_reviewed_on="2026-11-11",
    rate_limit={
        "min_interval_seconds": 2.0,
        "documented_limit": "unspecified; single CMS read per run",
        "robots": "icpc.global/robots.txt 200, empty (no restrictions) 2026-11-11",
    },
    max_fact_bytes=1024,
    fact_kinds={"competition_result": "linked_or_discovery"},
    max_unlinked_per_run=25,
)

# Only the explicit research binding may fetch the robots-checked CMS text.
# The existing generic JSON/maintenance specification remains unchanged.
RESEARCH_SPEC = replace(SPEC, page_fetch=True, robots_policy="required")

_CMS = "https://icpc.global/api/help/cms/virtpublic/worldfinals/results"
_PAGE = "https://icpc.global/worldfinals/results"
_HONORS = ("Highest Honors", "High Honors", "Honors")
_SLUG = re.compile(r"[^a-z0-9]+")


class _ResultsParser(HTMLParser):
    """Extracts the h1 edition and table rows grouped by their h2 section."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.sections = []
        self._capture = None
        self._skip = 0
        self._cell = None
        self._row = None

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self._skip += 1
        elif self._skip:
            return
        elif tag == "h1":
            self._capture = "h1"
        elif tag == "h2":
            self._capture = "h2"
            self.sections.append({"heading": "", "rows": []})
        elif tag == "tr" and self.sections:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = ""

    def handle_endtag(self, tag):
        if tag in ("style", "script") and self._skip:
            self._skip -= 1
        elif self._skip:
            return
        elif tag == "h1" and self._capture == "h1":
            self._capture = None
        elif tag == "h2" and self._capture == "h2":
            self._capture = None
        elif tag in ("td", "th") and self._cell is not None:
            self._row.append(clean(self._cell, 120))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.sections[-1]["rows"].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._cell is not None:
            self._cell += data
        elif self._capture == "h1":
            self.title += data
        elif self._capture == "h2" and self.sections:
            self.sections[-1]["heading"] += data


def _edition(title):
    match = re.search(r"Results for\s+(?:the\s+)?(\d+(?:st|nd|rd|th))\s+ICPC World Finals", title)
    if not match:
        raise SourceError("unexpected_response")
    return match.group(1)


def research_job(query):
    """Public team results only; a resolved year prevents stale 'current' data."""
    if isinstance(query, dict) and isinstance(query.get("target"), dict):
        target = query["target"]
        if (set(query) != {"identifier_kind", "target"}
                or set(target) - {"year", "include_honors"}):
            raise SourceError("invalid_job")
        query = {"identifier_kind": query["identifier_kind"],
                 "target": "current", **target}
    if (not isinstance(query, dict)
            or set(query) - {"identifier_kind", "target", "year", "include_honors"}
            or query.get("identifier_kind") != "wf_results"
            or query.get("target") != "current"):
        raise SourceError("invalid_job")
    if "year" not in query:
        raise SourceError("latest_edition_requires_official_year")
    year = query["year"]
    if type(year) is not int or not 1977 <= year <= datetime.now(timezone.utc).year:
        raise SourceError("invalid_job")
    if "include_honors" in query and type(query["include_honors"]) is not bool:
        raise SourceError("invalid_job")
    return {"source": SPEC.name, "person_id": None, **query}


def collect(job, ctx):
    if job["identifier_kind"] != "wf_results" or str(job.get("target") or "") != "current":
        raise SourceError("invalid_job")
    research = getattr(ctx, "persistence_mode", None) == "research"
    page_url = _PAGE
    if research:
        research_job({key: job[key] for key in (
            "identifier_kind", "target", "year", "include_honors") if key in job})
        page_url = _PAGE + "-" + str(job["year"])
        raw = ctx.text(_CMS + "-" + str(job["year"]),
                       headers={"Accept": "application/json"})
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            raise SourceError("unexpected_response") from None
    else:
        payload = ctx.json(_CMS)
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), str):
        raise SourceError("unexpected_response")
    parser = _ResultsParser()
    parser.feed(html.unescape(payload["content"]))
    edition = _edition(clean(parser.title, 80))
    sections = {row["heading"].strip(): row["rows"] for row in parser.sections}
    medal_rows = [cells for cells in sections.get("Awards", [])
                  if cells and cells[0] != "Place"]
    if not medal_rows:
        raise SourceError("unexpected_response")
    ctx.returned(sum(len(rows) for rows in sections.values()))
    facts = []
    for cells in medal_rows:
        if len(cells) < 4:
            continue
        facts.append({
            "competition": "ICPC World Finals",
            "edition": edition,
            "team": cells[1],
            "place": as_int(cells[0]),
            "award": cells[2],
            "solved": as_int(cells[3]),
            "total_time": as_int(cells[4]) if len(cells) > 4 else None,
            "last_accepted": as_int(cells[5]) if len(cells) > 5 else None,
        })
    if job.get("include_honors"):
        for heading in _HONORS:
            for cells in sections.get(heading, []):
                if len(cells) < 3 or cells[0] == "Rank":
                    continue
                facts.append({
                    "competition": "ICPC World Finals",
                    "edition": edition,
                    "team": cells[1],
                    "rank": as_int(cells[0]),
                    "award": heading,
                    "solved": as_int(cells[2]),
                })
    for data in facts:
        slug = _SLUG.sub("-", data["team"].lower()).strip("-")[:40]
        ordinal = data.get("place") or data.get("rank") or 0
        source_id = f"icpc-wf:{edition}:{ordinal}:{slug}"
        fitted = fit(ctx, source_id, page_url, "competition_result", data,
                     optional=["total_time", "last_accepted"], text_key="team")
        ctx.emit(source_id, page_url, "competition_result", fitted)

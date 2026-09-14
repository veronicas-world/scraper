"""Lab roster collector — finds researchers affiliated with top university
research labs (MIT CSAIL, Berkeley BAIR, Mila, etc.) via OpenAlex.

Uses OpenAlex works search filtered on `raw_affiliation_strings.search`, which
matches the affiliation text printed on publications. That is the only free
API surface that resolves below the institution level, so it is what makes
lab-level rosters possible.

Semantic Scholar cannot do this job: its `author/search` endpoint matches
author *names*, so querying it with lab names returned people surnamed "Bair"
for Berkeley BAIR and authors named "Mila" for Mila.

Strategy:
1. Load lab definitions from config (labs.yaml). Each lab lists affiliation
   aliases under `openalex_affiliations` (falling back to `s2_affiliations`).
2. For each alias, page through recent works whose affiliation strings match.
3. Keep an authorship only when that author's own raw affiliation string
   contains every significant token of the alias, and the author sits at a
   US/Canada institution. This is what keeps co-authors elsewhere out.
4. Batch-fetch author metrics (works, citations, h-index, ORCID).
5. Emit RawRecords carrying lab membership plus research signals.

Including a contact email joins OpenAlex's polite pool; set it via the
`openalex.email` config key or the OPENALEX_EMAIL env var.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

API_BASE = "https://api.openalex.org"

WORK_SELECT = "id,title,publication_year,authorships,cited_by_count,topics"
AUTHOR_SELECT = (
    "id,display_name,orcid,works_count,cited_by_count,summary_stats,"
    "last_known_institutions"
)

# Words dropped from alias token matching so "Lab" and "Laboratory", or
# "Institute of X" and "X Institute", still match the same affiliation text.
ALIAS_STOPWORDS = {
    "the", "of", "and", "for", "at", "in", "on", "lab", "labs",
    "laboratory", "laboratories", "group", "center", "centre", "institute",
    "department", "dept", "school",
}


class LabRosterCollector(BaseCollector):
    """Collect lab members from OpenAlex by publication affiliation string."""

    @property
    def platform_name(self) -> str:
        return "lab_roster"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        cfg = self.config.get("lab_rosters", {}) or {}
        self.email = (
            cfg.get("email")
            or (self.config.get("openalex", {}) or {}).get("email")
            or os.environ.get("OPENALEX_EMAIL", "")
        )
        self.from_year = cfg.get("from_year", 2021)
        self.max_pages_per_alias = cfg.get("max_pages_per_alias", 2)
        self.per_page = cfg.get("per_page", 200)
        # Without a contact email OpenAlex serves the anonymous pool, which
        # throttles hard; pace requests and retry longer in that case.
        self.request_delay = cfg.get(
            "request_delay", 0.2 if self.email else 1.5
        )
        self.max_retries = cfg.get("max_retries", 4 if self.email else 7)
        self.max_members_per_lab = cfg.get("max_members_per_lab", 300)

    async def _api_get(
        self, client: httpx.AsyncClient, endpoint: str, params: dict
    ) -> dict | None:
        """GET with polite-pool mailto and retry/backoff for 429/5xx."""
        url = f"{API_BASE}/{endpoint}"
        if self.email:
            params = {**params, "mailto": self.email}
        max_retries = self.max_retries
        for attempt in range(max_retries):
            try:
                resp = await client.get(url, params=params)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in (429, 500, 502, 503, 504):
                    wait = min(5 * (2 ** attempt), 120)
                    logger.warning(
                        f"LabRoster: OpenAlex {resp.status_code} on {endpoint}, "
                        f"waiting {wait}s (attempt {attempt + 1}/{max_retries})"
                    )
                    await asyncio.sleep(wait)
                    continue
                logger.warning(
                    f"LabRoster: OpenAlex {endpoint} returned "
                    f"{resp.status_code}: {resp.text[:200]}"
                )
                return None
            except Exception as e:
                logger.warning(f"LabRoster: request failed for {endpoint}: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(5)
        logger.error(f"LabRoster: exhausted retries for {endpoint}")
        return None

    async def collect(self) -> list[RawRecord]:
        """Search OpenAlex for each configured lab and build RawRecords."""
        # labs.yaml exposes a top-level `labs:` key; a nested `lab_rosters.labs`
        # key is also accepted for symmetry with other source configs.
        labs = (
            (self.config.get("lab_rosters", {}) or {}).get("labs")
            or self.config.get("labs", [])
        )
        if not labs:
            logger.warning("LabRoster: no labs configured, skipping")
            return []

        records: list[RawRecord] = []
        async with httpx.AsyncClient(timeout=60) as client:
            for lab in labs:
                lab_records = await self._collect_lab(client, lab)
                records.extend(lab_records)
                logger.info(
                    f"LabRoster: lab '{lab.get('name', 'Unknown')}' "
                    f"yielded {len(lab_records)} records "
                    f"(running total: {len(records)})"
                )

        logger.info(f"LabRoster: {len(records)} total author records from lab rosters")
        return records

    async def _collect_lab(
        self, client: httpx.AsyncClient, lab: dict[str, Any]
    ) -> list[RawRecord]:
        """Collect matching authors for a single lab definition."""
        lab_name = lab.get("name", "Unknown Lab")
        lab_slug = self._slugify(lab_name)
        university = lab.get("university", "")
        aliases = [
            alias
            for alias in (
                lab.get("openalex_affiliations")
                or lab.get("s2_affiliations")
                or []
            )
            if alias
        ]
        if not aliases:
            logger.warning(
                f"LabRoster: lab '{lab_name}' has no affiliation aliases, skipping"
            )
            return []

        # author_id -> accumulated signals across this lab's aliases
        signals: dict[str, dict[str, Any]] = {}

        for index, alias in enumerate(aliases, start=1):
            patterns = self._alias_patterns(alias)
            if not patterns:
                continue
            logger.info(
                f"LabRoster: searching works for '{alias}' "
                f"({index}/{len(aliases)}) at {lab_name}"
            )
            cursor = "*"
            works_seen = 0
            matched_before = len(signals)
            for _ in range(self.max_pages_per_alias):
                data = await self._api_get(client, "works", {
                    "filter": (
                        f"raw_affiliation_strings.search:{alias},"
                        f"from_publication_date:{self.from_year}-01-01"
                    ),
                    "per-page": self.per_page,
                    "cursor": cursor,
                    "select": WORK_SELECT,
                })
                if not data:
                    break
                results = data.get("results") or []
                for work in results:
                    self._process_work(work, patterns, signals)
                works_seen += len(results)
                cursor = (data.get("meta") or {}).get("next_cursor")
                if not results or len(results) < self.per_page or not cursor:
                    break
                await asyncio.sleep(self.request_delay)

            logger.info(
                f"LabRoster: '{alias}' scanned {works_seen} works, "
                f"{len(signals) - matched_before} new authors "
                f"(unique so far: {len(signals)})"
            )
            await asyncio.sleep(self.request_delay)

        if not signals:
            logger.info(f"LabRoster: lab '{lab_name}' matched 0 authors")
            return []

        # Large labs can match well over a thousand authors; keep the most
        # recently active ones so rosters stay current and pages stay light.
        ranked = sorted(
            signals.items(),
            key=lambda kv: (
                max(kv[1]["paper_years"] or [0]),
                len(kv[1]["paper_years"]),
            ),
            reverse=True,
        )[:self.max_members_per_lab]
        signals = dict(ranked)

        details = await self._fetch_author_details(client, list(signals.keys()))

        lab_records: list[RawRecord] = []
        for author_id, signal in signals.items():
            record = self._build_record(
                author_id,
                signal,
                details.get(author_id, {}),
                university,
                lab_name,
                lab_slug,
                lab.get("focus_areas", []),
            )
            if record:
                lab_records.append(record)

        logger.info(
            f"LabRoster: lab '{lab_name}' matched {len(lab_records)} unique authors"
        )
        return lab_records

    def _process_work(
        self,
        work: dict[str, Any],
        alias_patterns: list[re.Pattern[str]],
        signals: dict[str, dict[str, Any]],
    ) -> None:
        """Accumulate signals for authors of this work who match the alias.

        OpenAlex matches the filter against every affiliation on the work, so
        a co-author elsewhere can pull an unrelated work into the result set.
        Checking each author's own affiliation text is what keeps them out.
        """
        year = work.get("publication_year")
        citations = work.get("cited_by_count", 0) or 0
        topic_names = [
            t.get("display_name", "")
            for t in (work.get("topics") or [])
            if isinstance(t, dict)
        ]
        work_topics = canonicalize_topics(topic_names, known_only=True)

        for authorship in work.get("authorships") or []:
            author = authorship.get("author") or {}
            author_id = (author.get("id") or "").rsplit("/", 1)[-1]
            name = author.get("display_name") or ""
            if not author_id or len(name) < 3:
                continue

            raw_strings = authorship.get("raw_affiliation_strings") or []
            if not self._affiliation_matches(raw_strings, alias_patterns):
                continue

            institutions = authorship.get("institutions") or []
            if institutions and not any(
                inst.get("country_code") in ("US", "CA")
                for inst in institutions
                if isinstance(inst, dict)
            ):
                continue

            signal = signals.setdefault(author_id, {
                "name": name,
                "orcid": author.get("orcid"),
                "affiliations": [],
                "paper_years": [],
                "topics": [],
            })
            for raw in raw_strings:
                if raw and raw not in signal["affiliations"]:
                    signal["affiliations"].append(raw)
            if isinstance(year, int):
                signal["paper_years"].append(year)
            signal["topics"].extend(work_topics)

    async def _fetch_author_details(
        self, client: httpx.AsyncClient, author_ids: list[str]
    ) -> dict[str, dict]:
        """Batch-fetch author metrics, 50 IDs per request."""
        details: dict[str, dict] = {}
        batch_size = 50
        for i in range(0, len(author_ids), batch_size):
            batch = author_ids[i:i + batch_size]
            data = await self._api_get(client, "authors", {
                "filter": f"id:{'|'.join(batch)}",
                "per-page": batch_size,
                "select": AUTHOR_SELECT,
            })
            if not data:
                continue
            for author in data.get("results", []):
                short_id = (author.get("id") or "").rsplit("/", 1)[-1]
                if short_id:
                    details[short_id] = author
            await asyncio.sleep(self.request_delay)
        return details

    def _build_record(
        self,
        author_id: str,
        signal: dict[str, Any],
        detail: dict[str, Any],
        university: str,
        lab_name: str,
        lab_slug: str,
        focus_areas: list[str],
    ) -> RawRecord | None:
        """Build a RawRecord for one matched lab member."""
        name = signal.get("name") or ""
        if len(name) < 3:
            return None

        paper_count = detail.get("works_count", 0) or 0
        citation_count = detail.get("cited_by_count", 0) or 0
        h_index = (detail.get("summary_stats") or {}).get("h_index", 0) or 0
        orcid = detail.get("orcid") or signal.get("orcid")

        paper_years = sorted(set(signal.get("paper_years") or []))
        current_year = datetime.now().year
        recent_paper_count = sum(1 for y in paper_years if y >= current_year - 2)

        is_likely_student = self._is_likely_student(
            paper_count, h_index, citation_count
        )
        bio = self._build_bio(
            university, paper_count, citation_count, h_index, is_likely_student
        )

        record = RawRecord(
            name=name,
            university=university,
            bio=bio,
            source_platform=self.platform_name,
            source_url=f"https://openalex.org/{author_id}",
            extra={
                "openalex_author_id": author_id,
                "orcid": orcid,
                "affiliations": signal.get("affiliations", []),
                "paper_count": paper_count,
                "citation_count": citation_count,
                "h_index": h_index,
                "latest_paper_year": max(paper_years) if paper_years else None,
                "recent_paper_count": recent_paper_count,
                "lab_name": lab_name,
                "lab_slug": lab_slug,
                "research_topics": canonicalize_topics(
                    (signal.get("topics") or []) + focus_areas
                ),
                "degree_level": "phd" if is_likely_student else None,
            },
        )
        record.project_name = f"{lab_name} research ({paper_count} papers)"
        record.project_description = (
            f"{paper_count} papers, {citation_count} citations, h-index: {h_index}"
        )
        record.project_url = f"https://openalex.org/{author_id}"
        return record

    def _alias_patterns(self, alias: str) -> list[re.Pattern[str]]:
        """Word-boundary patterns for the significant tokens of an alias."""
        parts = re.split(r"[^a-z0-9]+", (alias or "").lower())
        tokens = [p for p in parts if len(p) > 1 and p not in ALIAS_STOPWORDS]
        return [re.compile(rf"\b{re.escape(token)}\b") for token in tokens]

    def _affiliation_matches(
        self, raw_strings: list[str], patterns: list[re.Pattern[str]]
    ) -> bool:
        """True when one raw affiliation string contains every alias token.

        Tokens match on word boundaries, otherwise "Mila" matches
        "Politecnico di Milano" and "MIT" matches "Summit".
        """
        for raw in raw_strings:
            if not raw:
                continue
            text = raw.lower()
            if all(pattern.search(text) for pattern in patterns):
                return True
        return False

    def _is_likely_student(
        self, paper_count: int, h_index: int, citation_count: int
    ) -> bool:
        """Heuristic: authors with few papers and low h-index are likely students."""
        if paper_count <= 5 and h_index <= 5:
            return True
        if paper_count <= 15 and h_index <= 10 and citation_count <= 200:
            return True
        return False

    def _build_bio(
        self,
        university: str,
        paper_count: int,
        citation_count: int,
        h_index: int,
        is_likely_student: bool,
    ) -> str:
        """Bio string with student signals the StudentDetector reads."""
        parts = [
            f"PhD student at {university}"
            if is_likely_student
            else f"Researcher at {university}"
        ]
        if paper_count:
            parts.append(f"{paper_count} publications")
        if citation_count:
            parts.append(f"{citation_count} citations")
        if h_index:
            parts.append(f"h-index: {h_index}")
        return " | ".join(parts)

    def _slugify(self, name: str) -> str:
        """Convert a lab name to a URL-friendly slug ('MIT CSAIL' -> 'mit-csail')."""
        return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")

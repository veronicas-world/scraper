"""Lab roster collector — searches Semantic Scholar for authors affiliated
with top university research labs (MIT CSAIL, Berkeley BAIR, Stanford SAIL, etc.)

Uses the S2 author search API to find researchers by affiliation string,
then creates RawRecords for each matching author.

Strategy:
1. Load lab definitions from config (labs.yaml) — each lab lists one or more
   `s2_affiliations` strings (aliases/abbreviations of the lab's name)
2. For each affiliation string, query the S2 author search endpoint
3. Verify each returned author really matches one of the lab's affiliation
   strings (case-insensitive substring match) — the search endpoint alone
   isn't sufficient, since affiliation strings can be shared by many labs
4. Deduplicate authors by S2 author ID across all affiliation searches per lab
5. Create RawRecords with lab membership + publication stats in `extra`

An API key can be set via SEMANTIC_SCHOLAR_API_KEY env var for higher rate limits.
Request one at: https://www.semanticscholar.org/product/api#api-key-form
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

API_BASE = "https://api.semanticscholar.org/graph/v1"


class LabRosterCollector(BaseCollector):
    """Collect researcher data from Semantic Scholar by research lab affiliation."""

    @property
    def platform_name(self) -> str:
        return "lab_roster"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.api_key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "")
        self.headers = {}
        if self.api_key:
            self.headers["x-api-key"] = self.api_key
        # Rate limit: be conservative — 1 request per 2 seconds unauthenticated
        self.rate_limit_delay = 1.2 if self.api_key else 2.0

    async def _api_get(
        self, client: httpx.AsyncClient, endpoint: str, params: dict
    ) -> dict | None:
        """Make a GET request with retry/backoff for rate limiting."""
        url = f"{API_BASE}/{endpoint}"
        max_retries = 5
        for attempt in range(max_retries):
            try:
                resp = await client.get(url, params=params, headers=self.headers)
                if resp.status_code == 200:
                    return resp.json()
                elif resp.status_code == 429:
                    wait = min(10 * (2 ** attempt), 120)
                    logger.warning(
                        f"S2: rate limited (429), waiting {wait}s "
                        f"(attempt {attempt + 1}/{max_retries})"
                    )
                    await asyncio.sleep(wait)
                    continue
                else:
                    logger.warning(
                        f"S2: {endpoint} returned {resp.status_code}: "
                        f"{resp.text[:200]}"
                    )
                    return None
            except Exception as e:
                logger.warning(f"S2: request failed for {endpoint}: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(5)
        logger.error(f"S2: exhausted retries for {endpoint}")
        return None

    async def collect(self) -> list[RawRecord]:
        """Search S2 for authors at each configured lab and build RawRecords."""
        # labs.yaml exposes a top-level `labs:` key; a nested `lab_rosters.labs`
        # key is also accepted for symmetry with other source configs.
        labs = self.config.get("lab_rosters", {}).get("labs") or self.config.get("labs", [])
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
        lab_affiliations = lab.get("s2_affiliations", []) or []
        if not lab_affiliations:
            logger.warning(f"LabRoster: lab '{lab_name}' has no s2_affiliations, skipping")
            return []

        # Dedupe authors by S2 author ID across all affiliation searches for this lab
        seen_authors: dict[str, dict[str, Any]] = {}
        searched = 0

        for affiliation in lab_affiliations:
            if not affiliation:
                continue
            searched += 1
            logger.info(
                f"LabRoster: searching authors for '{affiliation}' "
                f"({searched}/{len(lab_affiliations)})"
            )
            data = await self._api_get(client, "author/search", {
                "searchstr": affiliation,
                "fields": "name,affiliations,paperCount,citationCount,hIndex,homepage",
                "limit": 100,
            })

            if not data or "data" not in data:
                logger.info(f"LabRoster: no results for '{affiliation}'")
                continue

            authors = data.get("data", []) or []
            matches = 0
            for author in authors:
                if not isinstance(author, dict):
                    continue
                if not author.get("name"):
                    continue
                author_affiliations = author.get("affiliations", []) or []
                # Some Semantic Scholar author-search responses omit the
                # optional affiliations field. The search itself is still
                # scoped to this lab alias, so retain those authors rather
                # than dropping the entire roster.
                if author_affiliations and not self._match_affiliation(
                    author_affiliations, lab_affiliations
                ):
                    continue
                author_id = author.get("authorId")
                if author_id:
                    seen_authors[author_id] = author
                    matches += 1

            logger.info(
                f"LabRoster: '{affiliation}' returned {len(authors)} authors, "
                f"{matches} matched lab affiliations "
                f"(unique so far: {len(seen_authors)})"
            )
            await asyncio.sleep(self.rate_limit_delay)

        lab_records: list[RawRecord] = []
        for author in seen_authors.values():
            record = self._build_record(
                author,
                university,
                lab_name,
                lab_slug,
                lab.get("focus_areas", []),
            )
            if record:
                lab_records.append(record)

        logger.info(
            f"LabRoster: lab '{lab_name}' matched {len(seen_authors)} unique authors"
        )
        return lab_records

    def _build_record(
        self,
        author: dict[str, Any],
        university: str,
        lab_name: str,
        lab_slug: str,
        focus_areas: list[str],
    ) -> RawRecord | None:
        """Build a RawRecord from a matched S2 author, or None if unusable."""
        name = author.get("name", "") or ""
        if not name or len(name) < 3:
            return None

        paper_count = author.get("paperCount", 0) or 0
        citation_count = author.get("citationCount", 0) or 0
        h_index = author.get("hIndex", 0) or 0
        homepage = author.get("homepage", "") or ""
        author_id = author.get("authorId", "") or ""

        is_likely_student = self._is_likely_student(paper_count, h_index, citation_count)
        github_username = self._extract_github_username(homepage)
        bio = self._build_bio(author, university, is_likely_student)

        return RawRecord(
            name=name,
            github_username=github_username,
            university=university,
            bio=bio,
            source_platform=self.platform_name,
            source_url=f"https://www.semanticscholar.org/author/{author_id}",
            extra={
                "s2_author_id": author_id,
                "s2_paper_count": paper_count,
                "s2_citation_count": citation_count,
                "s2_h_index": h_index,
                "lab_name": lab_name,
                "lab_slug": lab_slug,
                "research_topics": canonicalize_topics(focus_areas + [lab_name]),
                "degree_level": "phd" if is_likely_student else None,
            },
        )

    def _match_affiliation(
        self, author_affiliations: list[str], lab_affiliations: list[str]
    ) -> bool:
        """Check if any author affiliation matches any lab affiliation string.

        Case-insensitive substring matching — catches variant spellings and
        abbreviations (e.g. "MIT CSAIL" inside "MIT CSAIL and CSAIL MIT").
        """
        if not author_affiliations or not lab_affiliations:
            return False

        author_terms = [a.lower() for a in author_affiliations if a]
        lab_terms = [t.lower() for t in lab_affiliations if t]
        if not author_terms or not lab_terms:
            return False

        for affil in author_terms:
            for term in lab_terms:
                if term in affil:
                    return True
        return False

    def _is_likely_student(
        self, paper_count: int, h_index: int, citation_count: int
    ) -> bool:
        """Heuristic: authors with few papers and low h-index are likely students."""
        # Very early-career: strong student signal
        if paper_count <= 5 and h_index <= 5:
            return True
        # Early-career: moderate student signal
        if paper_count <= 15 and h_index <= 10 and citation_count <= 200:
            return True
        return False

    def _extract_github_username(self, homepage: str) -> str | None:
        """Try to extract a GitHub username from a homepage URL."""
        if not homepage:
            return None
        # Match github.com/username
        match = re.search(r"github\.com/([a-zA-Z0-9][a-zA-Z0-9-]{0,38})", homepage)
        if match:
            username = match.group(1)
            # Filter out org-only paths
            if username.lower() not in ("orgs", "topics", "explore", "about"):
                return username
        return None

    def _build_bio(
        self, author: dict[str, Any], university: str, is_likely_student: bool
    ) -> str:
        """Build a bio string from author data, with student signals for the detector."""
        parts = []
        paper_count = author.get("paperCount", 0) or 0
        citation_count = author.get("citationCount", 0) or 0
        h_index = author.get("hIndex", 0) or 0

        # Include student-like keywords so the StudentDetector can pick them up
        if is_likely_student:
            parts.append(f"PhD student at {university}")
        else:
            parts.append(f"Researcher at {university}")

        if paper_count:
            parts.append(f"{paper_count} publications")
        if citation_count:
            parts.append(f"{citation_count} citations")
        if h_index:
            parts.append(f"h-index: {h_index}")
        return " | ".join(parts)

    def _slugify(self, name: str) -> str:
        """Convert a lab name to a URL-friendly slug (e.g. 'MIT CSAIL' -> 'mit-csail')."""
        slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
        return slug

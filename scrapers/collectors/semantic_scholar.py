"""Semantic Scholar collector for discovering researchers with affiliations.

Uses the Semantic Scholar Academic Graph API (free, no auth required).
The API has proper author affiliation data that arXiv doesn't expose,
giving us much better university coverage.

API docs: https://api.semanticscholar.org/api-docs/
Rate limits: 1000 RPS shared (unauthenticated) or 1 RPS (with free API key)

Strategy:
1. Search papers by CS/AI/ML keywords (broad, recent) with pagination
2. Collect unique author IDs from all papers
3. Batch fetch author details (up to 1000 per call) — gets affiliations, h-index
4. Filter to authors at target universities (US + international)
5. Normalize raw affiliations to canonical university names
6. Create RawRecords for each matching author, with student-signal bios

An API key can be set via SEMANTIC_SCHOLAR_API_KEY env var for higher rate limits.
Request one at: https://www.semanticscholar.org/product/api#api-key-form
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

API_BASE = "https://api.semanticscholar.org/graph/v1"

# CS/AI/ML keyword searches — broad terms that find papers across many universities
# Used as fallback when config doesn't specify paper_queries
PAPER_SEARCH_QUERIES = [
    "machine learning",
    "deep learning",
    "natural language processing",
    "computer vision",
    "reinforcement learning",
    "large language models",
    "robotics manipulation",
    "graph neural networks",
    "diffusion models",
    "AI safety alignment",
    "human-computer interaction",
    "software engineering AI",
    "systems machine learning",
    "federated learning",
    "biotechnology machine learning",
    "bioinformatics",
    "computational biology",
    "multimodal learning",
]

# University keyword → canonical name mapping.
# Matches against the author's affiliations list (case-insensitive substring).
# Covers US target universities + top international CS/AI programs.
UNIVERSITY_MAP: list[tuple[str, str]] = [
    # US — target universities
    ("massachusetts institute of technology", "Massachusetts Institute of Technology"),
    ("mit ", "Massachusetts Institute of Technology"),
    ("mit csail", "Massachusetts Institute of Technology"),
    ("mit ee", "Massachusetts Institute of Technology"),
    ("stanford", "Stanford University"),
    ("harvard", "Harvard University"),
    ("berkeley", "University of California, Berkeley"),
    ("university of california", "University of California"),
    ("carnegie mellon", "Carnegie Mellon University"),
    ("cmu ", "Carnegie Mellon University"),
    ("university of illinois", "University of Illinois Urbana-Champaign"),
    ("uiuc", "University of Illinois Urbana-Champaign"),
    ("university of michigan", "University of Michigan"),
    ("georgia tech", "Georgia Institute of Technology"),
    ("georgia institute of technology", "Georgia Institute of Technology"),
    ("university of texas", "University of Texas at Austin"),
    ("ut austin", "University of Texas at Austin"),
    ("caltech", "California Institute of Technology"),
    ("california institute of technology", "California Institute of Technology"),
    ("princeton", "Princeton University"),
    ("cornell", "Cornell University"),
    ("columbia university", "Columbia University"),
    ("georgetown", "Georgetown University"),
    ("university of pennsylvania", "University of Pennsylvania"),
    ("upenn", "University of Pennsylvania"),
    ("yale", "Yale University"),
    ("university of chicago", "University of Chicago"),
    ("uchicago", "University of Chicago"),
    ("northwestern", "Northwestern University"),
    ("johns hopkins", "Johns Hopkins University"),
    ("ucla", "University of California, Los Angeles"),
    ("ucsd", "University of California, San Diego"),
    ("university of washington", "University of Washington"),
    ("new york university", "New York University"),
    ("nyu ", "New York University"),
    ("university of southern california", "University of Southern California"),
    ("usc ", "University of Southern California"),
    ("purdue", "Purdue University"),
    ("duke university", "Duke University"),
    ("university of wisconsin", "University of Wisconsin-Madison"),
    ("boston university", "Boston University"),
    ("northeastern", "Northeastern University"),
    ("university of maryland", "University of Maryland"),
    ("virginia tech", "Virginia Tech"),
    ("rice university", "Rice University"),
    ("brown university", "Brown University"),
    ("dartmouth", "Dartmouth College"),
    ("vanderbilt", "Vanderbilt University"),
    ("washington university", "Washington University in St. Louis"),
    ("university of florida", "University of Florida"),
    ("arizona state", "Arizona State University"),
    ("university of colorado", "University of Colorado Boulder"),
    # Canada
    ("university of toronto", "University of Toronto"),
    ("university of waterloo", "University of Waterloo"),
    ("université de montréal", "Université de Montréal"),
    ("mila", "Mila"),
]


class SemanticScholarCollector(BaseCollector):
    """Collect researcher data from Semantic Scholar API."""

    @property
    def platform_name(self) -> str:
        return "semantic_scholar"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.api_key = self.config.get("semantic_scholar", {}).get("api_key") or os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "")
        self.headers = {}
        if self.api_key:
            self.headers["x-api-key"] = self.api_key
        # Rate limit: be conservative — 1 request per 2 seconds unauthenticated
        self.rate_limit_delay = 1.2 if self.api_key else 2.0
        # Collected papers for storage by main.py
        self.collected_papers: list[dict] = []
        self.author_paper_signals: dict[str, list[dict[str, Any]]] = {}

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

    async def _api_post(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        json_body: dict,
        params: dict[str, str] | None = None,
    ) -> dict | None:
        """Make a POST request with retry/backoff."""
        url = f"{API_BASE}/{endpoint}"
        max_retries = 5
        for attempt in range(max_retries):
            try:
                resp = await client.post(
                    url,
                    params=params,
                    json=json_body,
                    headers=self.headers,
                )
                if resp.status_code == 200:
                    return resp.json()
                elif resp.status_code == 429:
                    wait = min(10 * (2 ** attempt), 120)
                    logger.warning(f"S2: rate limited (429), waiting {wait}s")
                    await asyncio.sleep(wait)
                    continue
                else:
                    logger.warning(
                        f"S2: POST {endpoint} returned {resp.status_code}: "
                        f"{resp.text[:200]}"
                    )
                    return None
            except Exception as e:
                logger.warning(f"S2: POST failed for {endpoint}: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(5)
        return None

    async def collect(self) -> list[RawRecord]:
        cfg = self.config.get("semantic_scholar", {})
        queries = cfg.get("paper_queries", PAPER_SEARCH_QUERIES)
        max_per_query = cfg.get("max_results_per_query", 100)
        year_range = cfg.get("year_range", "2020-2026")
        max_pages = cfg.get("max_pages_per_query", 5)

        records: list[RawRecord] = []
        page_size = 100  # API max per page

        async with httpx.AsyncClient(timeout=60) as client:
            # Phase 1: Search papers by keyword with pagination
            all_author_ids: set[str] = set()
            papers_found = 0

            for query in queries:
                query_papers = 0
                for page in range(max_pages):
                    offset = page * page_size
                    logger.info(
                        f"S2: searching papers for '{query}' "
                        f"(page {page + 1}/{max_pages}, offset {offset})"
                    )
                    data = await self._api_get(client, "paper/search", {
                        "query": query,
                        "fields": (
                            "paperId,title,authors.name,authors.authorId,year,"
                            "citationCount,influentialCitationCount,referenceCount,"
                            "venue,publicationVenue,fieldsOfStudy,"
                            "externalIds,isOpenAccess"
                        ),
                        "year": year_range,
                        "limit": page_size,
                        "offset": offset,
                    })

                    if not data or "data" not in data:
                        break

                    papers = data["data"]
                    if not papers:
                        break

                    papers_found += len(papers)
                    query_papers += len(papers)
                    for paper in papers:
                        paper_topics = canonicalize_topics(
                            (paper.get("fieldsOfStudy") or []) + [query]
                        )
                        paper_year = paper.get("year")
                        for author in paper.get("authors", []):
                            aid = author.get("authorId")
                            if aid:
                                all_author_ids.add(aid)
                                self.author_paper_signals.setdefault(aid, []).append({
                                    "paper_id": paper.get("paperId"),
                                    "topics": paper_topics,
                                    "year": paper_year,
                                })
                        # Collect paper metadata for storage
                        self._collect_paper(paper)

                    # Stop if we've hit the per-query cap or ran out of results
                    if query_papers >= max_per_query or len(papers) < page_size:
                        break

                    await asyncio.sleep(self.rate_limit_delay)

                logger.info(
                    f"S2: query '{query}' found {query_papers} papers, "
                    f"total unique authors: {len(all_author_ids)}"
                )
                await asyncio.sleep(self.rate_limit_delay)

            logger.info(
                f"S2: Phase 1 complete — {papers_found} papers, "
                f"{len(all_author_ids)} unique author IDs"
            )

            if not all_author_ids:
                logger.warning("S2: no author IDs found, skipping author detail fetch")
                return records

            # Phase 2: Batch fetch author details
            # Fetch core fields (name, affiliations, metrics) in large batches.
            # Skip the papers field here — we already have paper titles from search.
            # This lets us use batch_size=1000 instead of 100.
            author_ids_list = list(all_author_ids)
            all_authors: list[dict] = []
            batch_size = 1000

            for i in range(0, len(author_ids_list), batch_size):
                batch = author_ids_list[i:i + batch_size]
                batch_num = i // batch_size + 1
                total_batches = (len(author_ids_list) + batch_size - 1) // batch_size
                logger.info(
                    f"S2: fetching author details batch {batch_num}/{total_batches} "
                    f"({len(batch)} authors)"
                )

                data = await self._api_post(client, "author/batch", {
                    "ids": batch,
                }, params={
                    "fields": (
                        "name,affiliations,paperCount,citationCount,hIndex,"
                        "homepage"
                    ),
                })

                if data:
                    authors = data.get("data", []) if isinstance(data, dict) else data
                    all_authors.extend(authors)

                await asyncio.sleep(self.rate_limit_delay)

            logger.info(f"S2: fetched details for {len(all_authors)} authors")

            # Phase 3: Filter to university-affiliated authors and create records
            for author in all_authors:
                if not isinstance(author, dict):
                    continue

                name = author.get("name", "")
                if not name or len(name) < 3:
                    continue

                affiliations = author.get("affiliations", []) or []
                paper_count = author.get("paperCount", 0) or 0
                citation_count = author.get("citationCount", 0) or 0
                h_index = author.get("hIndex", 0) or 0
                homepage = author.get("homepage", "") or ""
                author_id = author.get("authorId")
                paper_signals = self.author_paper_signals.get(author_id, [])
                unique_signals = {
                    signal.get("paper_id"): signal
                    for signal in paper_signals
                    if signal.get("paper_id")
                }
                paper_signals = list(unique_signals.values())
                paper_years = [
                    signal["year"]
                    for signal in paper_signals
                    if isinstance(signal.get("year"), int)
                ]
                current_year = datetime.now().year
                recent_paper_count = sum(
                    1
                    for year in paper_years
                    if year >= current_year - 2
                )
                research_topics = canonicalize_topics(
                    topic
                    for signal in paper_signals
                    for topic in signal.get("topics", [])
                )

                # Check if any affiliation matches a target university
                matched_university = self._match_university(affiliations)
                if not matched_university:
                    continue

                # Detect likely student status from publication trajectory
                is_likely_student = self._is_likely_student(paper_count, h_index, citation_count)

                # Try to extract GitHub username from homepage URL
                github_username = self._extract_github_username(homepage)

                # Build a bio that includes student signals for the detector
                bio = self._build_bio(
                    author, matched_university, is_likely_student
                )

                record = RawRecord(
                    name=name,
                    github_username=github_username,
                    university=matched_university,
                    bio=bio,
                    source_platform=self.platform_name,
                    source_url=f"https://www.semanticscholar.org/author/{author_id or ''}",
                    extra={
                        "s2_author_id": author_id,
                        "s2_paper_count": paper_count,
                        "s2_citation_count": citation_count,
                        "s2_h_index": h_index,
                        "s2_affiliations": affiliations,
                        "s2_homepage": homepage,
                        "s2_likely_student": is_likely_student,
                        "research_topics": research_topics,
                        "latest_paper_year": max(paper_years) if paper_years else None,
                        "recent_paper_count": recent_paper_count,
                        "paper_ids": [
                            signal["paper_id"]
                            for signal in paper_signals
                            if signal.get("paper_id")
                        ],
                    },
                )

                # Use the most recent paper info as the project
                record.project_name = f"Academic publications ({paper_count} papers)"
                record.project_description = (
                    f"{paper_count} papers, {citation_count} citations, "
                    f"h-index: {h_index}"
                )
                record.project_url = (
                    f"https://www.semanticscholar.org/author/{author_id or ''}"
                )

                records.append(record)

        logger.info(
            f"S2: {len(records)} author records at target universities "
            f"(from {len(all_authors)} total authors)"
        )
        return records

    def _collect_paper(self, paper: dict) -> None:
        """Extract and store paper metadata for later database storage."""
        paper_id = paper.get("paperId")
        if not paper_id:
            return

        # Deduplicate by paperId
        if any(p.get("s2_paper_id") == paper_id for p in self.collected_papers):
            return

        pub_venue = paper.get("publicationVenue") or {}
        venue_name = pub_venue.get("name", "") or paper.get("venue", "") or ""
        venue_type = pub_venue.get("type", "") or ""

        authors = [
            {
                "name": a.get("name", ""),
                "s2_author_id": a.get("authorId"),
            }
            for a in paper.get("authors", [])
            if a.get("name")
        ]

        importance = self._compute_importance_score(paper, venue_name, venue_type)

        self.collected_papers.append({
            "s2_paper_id": paper_id,
            "title": paper.get("title", ""),
            "year": paper.get("year"),
            "venue": venue_name,
            "venue_type": venue_type,
            "citation_count": paper.get("citationCount", 0) or 0,
            "influential_citation_count": paper.get("influentialCitationCount", 0) or 0,
            "reference_count": paper.get("referenceCount", 0) or 0,
            "authors": authors,
            "fields_of_study": paper.get("fieldsOfStudy") or [],
            "importance_score": importance,
            "is_open_access": paper.get("isOpenAccess", False) or False,
            "s2_url": f"https://www.semanticscholar.org/paper/{paper_id}",
            "external_ids": paper.get("externalIds") or {},
        })

    def _compute_importance_score(
        self, paper: dict, venue_name: str, venue_type: str
    ) -> float:
        """Compute a 0-100 importance score from citation and venue data."""
        import datetime
        current_year = datetime.datetime.now().year
        year = paper.get("year") or current_year
        citations = paper.get("citationCount", 0) or 0
        influential = paper.get("influentialCitationCount", 0) or 0

        # Citations per year (normalize for age)
        age = max(1, current_year - year)
        cites_per_year = citations / age

        # Venue prestige
        top_venues = {
            "neurips", "nips", "icml", "iclr", "cvpr", "iccv", "acl",
            "emnlp", "corl", "rss", "icra", "iros", "aaai", "ijcai",
            "kdd", "www", "siggraph", "osdi", "sosp", "nsdi", "stoc",
            "focs", "pldi", "popl", "ccs", "s&p",
        }
        second_venues = {
            "wacv", "eccv", "naacl", "coling", "findings",
            "workshop", "tcsvt", "tpami", "ijcv",
        }
        venue_lower = venue_name.lower()
        venue_score = 0.0
        if any(v in venue_lower for v in top_venues):
            venue_score = 15.0
        elif any(v in venue_lower for v in second_venues):
            venue_score = 8.0
        elif venue_type == "journal":
            venue_score = 7.0
        elif venue_type == "conference":
            venue_score = 5.0

        # Recency bonus: slight boost for recent papers already getting cited
        recency_bonus = 0.0
        if age <= 2 and citations > 10:
            recency_bonus = min(citations / 5.0, 10.0)

        # Weighted raw score
        raw = (
            influential * 2.0 +          # 40% — formative impact
            cites_per_year * 1.5 +       # 30% — citation velocity
            venue_score +                # 20% — venue prestige
            recency_bonus                # 10% — recency
        )

        return round(min(raw, 100.0), 1)

    def _match_university(self, affiliations: list[str]) -> str | None:
        """Check if any affiliation matches a target university.

        Returns the canonical university name (not the raw affiliation string).
        """
        if not affiliations:
            return None

        for affil in affiliations:
            if not affil:
                continue
            affil_lower = affil.lower()
            for keyword, canonical_name in UNIVERSITY_MAP:
                if keyword in affil_lower:
                    return canonical_name

        return None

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
        self, author: dict, university: str, is_likely_student: bool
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

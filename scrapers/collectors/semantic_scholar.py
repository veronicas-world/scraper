"""Semantic Scholar collector for discovering researchers with affiliations.

Uses the Semantic Scholar Academic Graph API (free, no auth required).
The API has proper author affiliation data that arXiv doesn't expose,
giving us much better university coverage.

API docs: https://api.semanticscholar.org/api-docs/
Rate limits: 1000 RPS shared (unauthenticated) or 1 RPS (with free API key)

Strategy:
1. Search papers by CS/AI/ML keywords (broad, recent)
2. Collect unique author IDs from all papers
3. Batch fetch author details (up to 1000 per call) — gets affiliations, h-index
4. Filter to authors at US universities
5. Create RawRecords for each matching author

An API key can be set via SEMANTIC_SCHOLAR_API_KEY env var for higher rate limits.
Request one at: https://www.semanticscholar.org/product/api#api-key-form
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord

logger = logging.getLogger(__name__)

API_BASE = "https://api.semanticscholar.org/graph/v1"

# CS/AI/ML keyword searches — broad terms that find papers across many universities
# Each search returns up to 100 papers with all authors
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
    " federated learning",
    "multimodal learning",
]

# US university names for filtering authors by affiliation
# Matches against the author's affiliations list
US_UNIVERSITY_KEYWORDS = [
    "massachusetts institute of technology", "mit ",
    "stanford",
    "harvard",
    "berkeley", "university of california",
    "carnegie mellon", "cmu",
    "university of illinois", "uiuc",
    "university of michigan",
    "georgia tech", "georgia institute of technology",
    "university of texas", "ut austin",
    "caltech", "california institute of technology",
    "princeton",
    "cornell",
    "columbia",
    "georgetown",
    "university of pennsylvania", "upenn", "penn ",
    "yale",
    "university of chicago", "uchicago",
    "northwestern",
    "johns hopkins",
    "ucla",
    "ucsd",
    "university of washington",
    "new york university", "nyu",
    "university of southern california", "usc ",
    "purdue",
    "duke",
    "university of wisconsin",
    "boston university",
    "northeastern",
    "university of maryland",
    "virginia tech",
    "rice university",
    "brown university",
    "dartmouth",
    "vanderbilt",
    "washington university",
    "university of florida",
    "arizona state",
    "university of colorado",
    "university of waterloo",
    "university of toronto",
]


class SemanticScholarCollector(BaseCollector):
    """Collect researcher data from Semantic Scholar API."""

    @property
    def platform_name(self) -> str:
        return "semantic_scholar"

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
        year_range = cfg.get("year_range", "2024-2026")

        records: list[RawRecord] = []

        async with httpx.AsyncClient(timeout=60) as client:
            # Phase 1: Search papers by keyword
            all_author_ids: set[str] = set()
            papers_found = 0

            for query in queries:
                logger.info(f"S2: searching papers for '{query}'")
                data = await self._api_get(client, "paper/search", {
                    "query": query,
                    "fields": "title,authors.name,authors.authorId,year,citationCount,venue",
                    "year": year_range,
                    "limit": max_per_query,
                })

                if data and "data" in data:
                    papers = data["data"]
                    papers_found += len(papers)
                    for paper in papers:
                        for author in paper.get("authors", []):
                            aid = author.get("authorId")
                            if aid:
                                all_author_ids.add(aid)

                logger.info(
                    f"S2: query '{query}' found {len(data.get('data', [])) if data else 0} papers, "
                    f"total unique authors: {len(all_author_ids)}"
                )
                await asyncio.sleep(self.rate_limit_delay)

            logger.info(
                f"S2: Phase 1 complete — {papers_found} papers, "
                f"{len(all_author_ids)} unique author IDs"
            )

            # Phase 2: Batch fetch author details
            # The batch endpoint accepts up to 1000 IDs per call
            author_ids_list = list(all_author_ids)
            all_authors: list[dict] = []
            # The API rejects requests larger than 100 when paper fields are requested.
            batch_size = 100

            for i in range(0, len(author_ids_list), batch_size):
                batch = author_ids_list[i:i + batch_size]
                logger.info(
                    f"S2: fetching author details batch {i // batch_size + 1}/"
                    f"{(len(author_ids_list) + batch_size - 1) // batch_size} "
                    f"({len(batch)} authors)"
                )

                data = await self._api_post(client, "author/batch", {
                    "ids": batch,
                }, params={
                    "fields": (
                        "name,affiliations,paperCount,citationCount,hIndex,"
                        "papers.title,papers.year"
                    ),
                })

                if data:
                    authors = data.get("data", []) if isinstance(data, dict) else data
                    all_authors.extend(authors)

                await asyncio.sleep(self.rate_limit_delay)

            logger.info(f"S2: fetched details for {len(all_authors)} authors")

            # Phase 3: Filter to US university authors and create records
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

                # Check if any affiliation matches a US university
                matched_university = self._match_university(affiliations)
                if not matched_university:
                    continue

                # Get top papers for this author
                papers = author.get("papers", []) or []
                top_papers = sorted(
                    papers,
                    key=lambda p: p.get("year", 0) or 0,
                    reverse=True,
                )[:5]

                # Create a record for the author
                record = RawRecord(
                    name=name,
                    university=matched_university,
                    bio=self._build_bio(author, matched_university),
                    source_platform=self.platform_name,
                    source_url=f"https://www.semanticscholar.org/author/{author.get('authorId', '')}",
                    extra={
                        "s2_author_id": author.get("authorId"),
                        "s2_paper_count": paper_count,
                        "s2_citation_count": citation_count,
                        "s2_h_index": h_index,
                        "s2_affiliations": affiliations,
                        "s2_top_papers": [
                            {"title": p.get("title", ""), "year": p.get("year")}
                            for p in top_papers
                        ],
                    },
                )

                # Add the top paper as a project
                if top_papers:
                    best_paper = top_papers[0]
                    record.project_name = best_paper.get("title", "")
                    record.project_description = (
                        f"Published {best_paper.get('year', '')} — "
                        f"{paper_count} papers, {citation_count} citations, "
                        f"h-index: {h_index}"
                    )
                    record.project_url = (
                        f"https://www.semanticscholar.org/author/{author.get('authorId', '')}"
                    )

                records.append(record)

        logger.info(
            f"S2: {len(records)} author records at US universities "
            f"(from {len(all_authors)} total authors)"
        )
        return records

    def _match_university(self, affiliations: list[str]) -> str | None:
        """Check if any affiliation matches a US university. Returns the university name."""
        if not affiliations:
            return None

        for affil in affiliations:
            if not affil:
                continue
            affil_lower = affil.lower()

            # Direct match against known university names
            for keyword in US_UNIVERSITY_KEYWORDS:
                if keyword in affil_lower:
                    # Return a cleaned-up version
                    return affil.strip()

        return None

    def _build_bio(self, author: dict, university: str) -> str:
        """Build a bio string from author data."""
        parts = []
        parts.append(f"Researcher at {university}")
        paper_count = author.get("paperCount", 0) or 0
        citation_count = author.get("citationCount", 0) or 0
        h_index = author.get("hIndex", 0) or 0
        if paper_count:
            parts.append(f"{paper_count} publications")
        if citation_count:
            parts.append(f"{citation_count} citations")
        if h_index:
            parts.append(f"h-index: {h_index}")
        return " | ".join(parts)

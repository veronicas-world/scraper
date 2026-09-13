"""OpenAlex collector for scholarly identity and research signals.

Uses the OpenAlex API (free, no key required). Including a contact email
joins the "polite pool" with more reliable throughput; set it via the
`openalex.email` config key or the OPENALEX_EMAIL env var.

API docs: https://developers.openalex.org/api-reference/introduction

Strategy:
1. Search works by curated topic queries (AI/ML/robotics + biotech),
   cursor-paginated, recent years only.
2. From each work's authorships, keep authors whose institution is in the
   US or Canada (education/healthcare/nonprofit institutions only, so
   company affiliations do not pollute the builder graph).
3. Batch-fetch author details (works_count, citations, h-index, ORCID,
   last-known institutions) for matched authors.
4. Emit RawRecords with research signals plus paper metadata for storage.

Papers dedupe on their OpenAlex work ID (see migration 016).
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
from scrapers.collectors.semantic_scholar import UNIVERSITY_MAP
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

API_BASE = "https://api.openalex.org"

# Institution types we accept. "education" covers universities; "healthcare"
# and "nonprofit" catch teaching hospitals and research institutes where
# biotech students and postdocs commonly publish.
ACCEPTED_INSTITUTION_TYPES = {"education", "healthcare", "nonprofit"}

# Fallback topic queries when config does not specify them. Spans the AI/ML
# core plus the biotech modalities from the research intelligence buildout.
DEFAULT_TOPICS = [
    "machine learning",
    "large language models",
    "computer vision",
    "robotics",
    "reinforcement learning",
    "protein design",
    "protein structure prediction",
    "single-cell RNA sequencing",
    "spatial transcriptomics",
    "gene editing CRISPR",
    "RNA therapeutics",
    "synthetic biology",
    "computational biology",
    "laboratory automation",
    "drug discovery machine learning",
]

WORK_SELECT = (
    "id,doi,title,publication_year,authorships,cited_by_count,"
    "primary_location,topics,open_access"
)
AUTHOR_SELECT = (
    "id,display_name,orcid,works_count,cited_by_count,summary_stats,"
    "last_known_institutions"
)


class OpenAlexCollector(BaseCollector):
    """Collect researchers and papers from the OpenAlex scholarly graph."""

    @property
    def platform_name(self) -> str:
        return "openalex"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        cfg = self.config.get("openalex", {})
        self.email = cfg.get("email") or os.environ.get("OPENALEX_EMAIL", "")
        self.collected_papers: list[dict] = []
        self._paper_ids: set[str] = set()
        # author_id -> accumulated signals from sampled works
        self._author_signals: dict[str, dict[str, Any]] = {}

    async def _api_get(
        self, client: httpx.AsyncClient, endpoint: str, params: dict
    ) -> dict | None:
        """GET with polite-pool mailto and retry/backoff for 429/5xx."""
        url = f"{API_BASE}/{endpoint}"
        if self.email:
            params = {**params, "mailto": self.email}
        max_retries = 4
        for attempt in range(max_retries):
            try:
                resp = await client.get(url, params=params)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in (429, 500, 502, 503, 504):
                    wait = min(5 * (2 ** attempt), 60)
                    logger.warning(
                        f"OpenAlex: {resp.status_code} on {endpoint}, "
                        f"waiting {wait}s (attempt {attempt + 1}/{max_retries})"
                    )
                    await asyncio.sleep(wait)
                    continue
                logger.warning(
                    f"OpenAlex: {endpoint} returned {resp.status_code}: "
                    f"{resp.text[:200]}"
                )
                return None
            except Exception as e:
                logger.warning(f"OpenAlex: request failed for {endpoint}: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(5)
        logger.error(f"OpenAlex: exhausted retries for {endpoint}")
        return None

    def _match_university(
        self, institutions: list[dict]
    ) -> tuple[str, list[str]] | None:
        """Return (canonical university, raw institution names) for the first
        US/Canada institution of an accepted type, else None."""
        for inst in institutions:
            if not isinstance(inst, dict):
                continue
            if inst.get("country_code") not in ("US", "CA"):
                continue
            if inst.get("type") not in ACCEPTED_INSTITUTION_TYPES:
                continue
            display = inst.get("display_name") or ""
            if not display:
                continue
            canonical = None
            display_lower = display.lower()
            for keyword, canonical_name in UNIVERSITY_MAP:
                if keyword in display_lower:
                    canonical = canonical_name
                    break
            names = [i.get("display_name") for i in institutions if i.get("display_name")]
            return canonical or display, names
        return None

    def _process_work(self, work: dict, topic_query: str) -> None:
        """Accumulate author signals and paper metadata from one work."""
        work_id = work.get("id") or ""
        short_id = work_id.rsplit("/", 1)[-1]
        title = work.get("title") or ""
        year = work.get("publication_year")
        citations = work.get("cited_by_count", 0) or 0

        topic_names = [
            t.get("display_name", "")
            for t in (work.get("topics") or [])
            if isinstance(t, dict)
        ]
        paper_topics = canonicalize_topics(topic_names + [topic_query])

        # Paper storage (dedupe within this run by OpenAlex ID)
        if short_id and title and short_id not in self._paper_ids:
            self._paper_ids.add(short_id)
            source = (work.get("primary_location") or {}).get("source") or {}
            doi = (work.get("doi") or "").replace("https://doi.org/", "") or None
            oa = work.get("open_access") or {}
            self.collected_papers.append({
                "openalex_work_id": short_id,
                "doi": doi,
                "title": title,
                "year": year,
                "venue": source.get("display_name") or "",
                "venue_type": source.get("type") or "",
                "citation_count": citations,
                "authors": [
                    {
                        "name": (a.get("author") or {}).get("display_name", ""),
                        "openalex_author_id": (
                            (a.get("author") or {}).get("id") or ""
                        ).rsplit("/", 1)[-1],
                    }
                    for a in (work.get("authorships") or [])
                    if (a.get("author") or {}).get("display_name")
                ],
                "fields_of_study": paper_topics,
                "importance_score": self._importance(year, citations),
                "is_open_access": bool(oa.get("is_oa")),
                "external_ids": {"openalex": short_id, "doi": doi},
            })

        # Author signals, filtered to US/Canada academic institutions
        for authorship in work.get("authorships") or []:
            author = authorship.get("author") or {}
            author_id = (author.get("id") or "").rsplit("/", 1)[-1]
            name = author.get("display_name") or ""
            if not author_id or len(name) < 3:
                continue
            match = self._match_university(authorship.get("institutions") or [])
            if not match:
                continue
            university, institution_names = match
            signal = self._author_signals.setdefault(author_id, {
                "name": name,
                "orcid": author.get("orcid"),
                "university": university,
                "institutions": institution_names,
                "paper_years": [],
                "topics": [],
                "sample_citations": 0,
            })
            if isinstance(year, int):
                signal["paper_years"].append(year)
            signal["topics"].extend(paper_topics)
            signal["sample_citations"] += citations

    def _importance(self, year: int | None, citations: int) -> float:
        """Simple 0-100 importance from citation velocity."""
        current_year = datetime.now().year
        age = max(1, current_year - (year or current_year))
        cites_per_year = citations / age
        recency_bonus = min(citations / 5.0, 10.0) if age <= 2 and citations > 10 else 0.0
        raw = cites_per_year * 1.5 + recency_bonus
        return round(min(raw, 100.0), 1)

    async def _fetch_author_details(
        self, client: httpx.AsyncClient, author_ids: list[str]
    ) -> dict[str, dict]:
        """Batch-fetch author metrics. OpenAlex OR-filters accept up to
        100 values; we stay conservative at 50 per request."""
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
            await asyncio.sleep(0.15)
        return details

    async def collect(self) -> list[RawRecord]:
        cfg = self.config.get("openalex", {})
        topics = cfg.get("topics", DEFAULT_TOPICS)
        max_works_per_topic = cfg.get("max_works_per_topic", 400)
        max_pages = cfg.get("max_pages_per_topic", 2)
        from_year = cfg.get("from_year", 2022)
        max_authors = cfg.get("max_authors", 3000)
        per_page = 200

        async with httpx.AsyncClient(timeout=60) as client:
            # Phase 1: sample recent works per topic
            for topic in topics:
                cursor = "*"
                works_seen = 0
                for page in range(max_pages):
                    data = await self._api_get(client, "works", {
                        "search": topic,
                        "filter": f"from_publication_date:{from_year}-01-01",
                        "per-page": per_page,
                        "cursor": cursor,
                        "select": WORK_SELECT,
                    })
                    if not data:
                        break
                    results = data.get("results") or []
                    for work in results:
                        self._process_work(work, topic)
                    works_seen += len(results)
                    cursor = (data.get("meta") or {}).get("next_cursor")
                    if not results or len(results) < per_page or not cursor:
                        break
                    if works_seen >= max_works_per_topic:
                        break
                    await asyncio.sleep(0.15)
                logger.info(
                    f"OpenAlex: topic '{topic}' sampled {works_seen} works, "
                    f"{len(self._author_signals)} matched authors so far"
                )
                await asyncio.sleep(0.15)

            logger.info(
                f"OpenAlex: {len(self.collected_papers)} papers, "
                f"{len(self._author_signals)} candidate authors"
            )

            if not self._author_signals:
                return []

            # Phase 2: author metrics for the most promising candidates
            ranked = sorted(
                self._author_signals.items(),
                key=lambda kv: kv[1]["sample_citations"],
                reverse=True,
            )[:max_authors]
            details = await self._fetch_author_details(
                client, [author_id for author_id, _ in ranked]
            )
            logger.info(f"OpenAlex: fetched details for {len(details)} authors")

            # Phase 3: build records
            records: list[RawRecord] = []
            current_year = datetime.now().year
            for author_id, signal in ranked:
                detail = details.get(author_id, {})
                works_count = detail.get("works_count", 0) or 0
                citation_count = detail.get("cited_by_count", 0) or 0
                summary = detail.get("summary_stats") or {}
                h_index = summary.get("h_index", 0) or 0
                orcid = detail.get("orcid") or signal.get("orcid")

                paper_years = sorted(set(signal["paper_years"]))
                recent_paper_count = sum(
                    1 for y in paper_years if y >= current_year - 2
                )
                research_topics = canonicalize_topics(signal["topics"])
                university = signal["university"]

                is_likely_student = (
                    (works_count <= 5 and h_index <= 5)
                    or (
                        works_count <= 15
                        and h_index <= 10
                        and citation_count <= 200
                    )
                )

                bio_parts = [
                    f"PhD student at {university}"
                    if is_likely_student
                    else f"Researcher at {university}"
                ]
                if works_count:
                    bio_parts.append(f"{works_count} publications")
                if citation_count:
                    bio_parts.append(f"{citation_count} citations")
                if h_index:
                    bio_parts.append(f"h-index: {h_index}")

                record = RawRecord(
                    name=signal["name"],
                    university=university,
                    bio=" | ".join(bio_parts),
                    source_platform=self.platform_name,
                    source_url=f"https://openalex.org/{author_id}",
                    extra={
                        "openalex_author_id": author_id,
                        "orcid": orcid,
                        "affiliations": signal["institutions"],
                        "paper_count": works_count,
                        "citation_count": citation_count,
                        "h_index": h_index,
                        "research_topics": research_topics,
                        "latest_paper_year": max(paper_years) if paper_years else None,
                        "recent_paper_count": recent_paper_count,
                    },
                )
                record.project_name = f"Academic publications ({works_count} papers)"
                record.project_description = (
                    f"{works_count} papers, {citation_count} citations, "
                    f"h-index: {h_index}"
                )
                record.project_url = f"https://openalex.org/{author_id}"
                records.append(record)

        logger.info(
            f"OpenAlex: {len(records)} author records at US/Canada institutions"
        )
        return records


def extract_github_username(url: str | None) -> str | None:
    """Shared helper retained for parity with other collectors."""
    if not url:
        return None
    match = re.search(r"github\.com/([a-zA-Z0-9][a-zA-Z0-9-]{0,38})", url)
    return match.group(1) if match else None

"""arXiv paper collector for discovering grad student researchers.

Searches arXiv for recent CS/AI/ML papers and extracts author lists.
Many PhD students publish papers — this collector finds them by:
1. Searching for papers in target CS categories
2. Extracting author names and affiliations from the paper metadata
3. Searching for papers that mention target university labs

The arXiv API is free and doesn't require authentication.
API docs: https://info.arxiv.org/help/api/index.html

Usage in main.py: add "arxiv" to the collectors map.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any

import httpx
import feedparser

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

ARXIV_API = "https://export.arxiv.org/api/query"

# University lab names to search for in arXiv
# These help find papers from specific university research groups
UNIVERSITY_LAB_QUERIES = [
    "BAIR Berkeley",  # Berkeley AI Research
    "Stanford AI Lab",
    "MIT CSAIL",
    "CMU Language Technologies",
    "MIT-IBM Watson AI Lab",
    "Princeton NLP",
    "UW NLP",
    "Michigan AI Lab",
    "Georgia Tech ML",
    "UIUC AI",
    "Columbia NLP",
    "Cornell Tech",
    "NYU Center for Data Science",
    "Toronto Vector Institute",
]


class ArxivCollector(BaseCollector):
    """Scrape arXiv for recent papers and extract author info."""

    @property
    def platform_name(self) -> str:
        return "arxiv"

    async def collect(self) -> list[RawRecord]:
        cfg = self.config.get("arxiv", {})
        records: list[RawRecord] = []

        categories = cfg.get("categories", ["cs.AI", "cs.ML", "cs.CL"])
        max_results = cfg.get("max_results", 50)
        days_back = cfg.get("days_back", 365)

        # Search by category
        for category in categories:
            self.logger.info(f"arXiv: searching category {category}")
            cat_records = await self._search_by_category(category, max_results, days_back)
            records.extend(cat_records)
            await asyncio.sleep(3)  # arXiv rate limit: 1 request per 3 seconds

        # Search by university lab names (finds papers from target schools)
        lab_queries = cfg.get("lab_queries", UNIVERSITY_LAB_QUERIES)
        max_lab_results = cfg.get("max_lab_results", max_results // 2)
        for lab_query in lab_queries:
            self.logger.info(f"arXiv: searching for lab '{lab_query}'")
            lab_records = await self._search_by_query(lab_query, max_lab_results, days_back)
            records.extend(lab_records)
            await asyncio.sleep(3)

        # Deduplicate by paper URL
        seen_urls: set[str] = set()
        unique_records: list[RawRecord] = []
        for record in records:
            url = record.source_url
            if url not in seen_urls:
                seen_urls.add(url)
                unique_records.append(record)

        # Create one record per author per paper
        author_records: list[RawRecord] = []
        for record in unique_records:
            authors = record.extra.get("authors", [])
            for author in authors:
                author_record = RawRecord(
                    name=author.get("name"),
                    university=author.get("affiliation"),
                    project_name=record.project_name,
                    project_url=record.source_url,
                    project_description=record.project_description,
                    source_platform=self.platform_name,
                    source_url=record.source_url,
                    extra={
                        "paper_title": record.project_name,
                        "paper_abstract": record.project_description,
                        "paper_categories": record.extra.get("categories", []),
                        "research_topics": canonicalize_topics(
                            record.extra.get("categories", [])
                            + [record.project_name or ""]
                        ),
                        "paper_id": record.source_url,
                        "paper_published": record.extra.get("published"),
                        "latest_paper_year": self._paper_year(
                            record.extra.get("published")
                        ),
                        "recent_paper_count": 1,
                        "author_affiliation": author.get("affiliation"),
                        "co_authors": [a["name"] for a in authors if a["name"] != author.get("name")],
                    },
                )
                author_records.append(author_record)

        self.logger.info(
            f"arXiv: {len(unique_records)} papers -> {len(author_records)} author records"
        )
        return author_records

    def _paper_year(self, published: str | None) -> int | None:
        if not published:
            return None
        try:
            return int(published[:4])
        except (TypeError, ValueError):
            return None

    async def _search_by_category(
        self, category: str, max_results: int, days_back: int
    ) -> list[RawRecord]:
        """Search arXiv by category (e.g., cs.AI)."""
        query = f"cat:{category}"
        return await self._search_arxiv(query, max_results, days_back)

    async def _search_by_query(
        self, query: str, max_results: int, days_back: int
    ) -> list[RawRecord]:
        """Search arXiv for papers matching a text query (e.g., lab name)."""
        # Search in abstract for the query — don't use quote(), httpx handles encoding
        arxiv_query = f"abs:{query}"
        return await self._search_arxiv(arxiv_query, max_results, days_back)

    async def _search_arxiv(
        self, query: str, max_results: int, days_back: int
    ) -> list[RawRecord]:
        """Execute an arXiv API search and return parsed records."""
        cutoff = datetime.now() - timedelta(days=days_back)

        params = {
            "search_query": query,
            "start": 0,
            "max_results": max_results,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(ARXIV_API, params=params)
                resp.raise_for_status()
        except Exception as e:
            self.logger.warning(f"arXiv: search failed for '{query}': {e}")
            return []

        # Parse Atom feed
        feed = feedparser.parse(resp.text)
        records: list[RawRecord] = []

        for entry in feed.entries:
            # Parse published date
            published_str = entry.get("published", "")
            try:
                published = datetime.strptime(published_str[:10], "%Y-%m-%d")
            except (ValueError, TypeError):
                published = datetime.now()

            if published < cutoff:
                continue

            # Extract paper info
            title = entry.get("title", "").replace("\n", " ").strip()
            summary = entry.get("summary", "").replace("\n", " ").strip()
            arxiv_url = entry.get("id", "")
            pdf_url = ""
            for link in entry.get("links", []):
                if link.get("type") == "application/pdf":
                    pdf_url = link.get("href", "")

            # Extract authors with affiliations
            authors = []
            for author in entry.get("authors", []):
                author_name = author.get("name", "").strip()
                # arXiv API doesn't always expose affiliations, but sometimes
                # they're in the name field as "Name (University)"
                affiliation = None
                paren_match = re.search(r"\(([^)]+)\)", author_name)
                if paren_match:
                    affiliation = paren_match.group(1)
                    author_name = author_name[: paren_match.start()].strip()

                if author_name:
                    authors.append({
                        "name": author_name,
                        "affiliation": affiliation,
                    })

            # Try to extract university from abstract
            university_from_abstract = self._extract_university_from_text(summary)

            # If no authors have affiliations, use the university from abstract
            if university_from_abstract:
                for author in authors:
                    if not author["affiliation"]:
                        author["affiliation"] = university_from_abstract

            # Extract categories
            categories = []
            for tag in entry.get("tags", []):
                term = tag.get("term", "")
                if term:
                    categories.append(term)

            record = RawRecord(
                project_name=title,
                project_description=summary[:2000],
                project_url=arxiv_url,
                source_platform=self.platform_name,
                source_url=arxiv_url,
                extra={
                    "authors": authors,
                    "categories": categories,
                    "published": published_str,
                    "pdf_url": pdf_url,
                    "university_from_abstract": university_from_abstract,
                },
            )
            records.append(record)

        self.logger.info(f"arXiv: query '{query[:40]}' found {len(records)} papers")
        return records

    def _extract_university_from_text(self, text: str) -> str | None:
        """Try to find a university name in the abstract text."""
        text_lower = text.lower()

        # Common patterns in abstracts
        patterns = [
            r"department of .*?,?\s+(.+?)(?:\.|,|;|$)",
            r"school of .*?,?\s+(.+?)(?:\.|,|;|$)",
            r"college of .*?,?\s+(.+?)(?:\.|,|;|$)",
            r"institute of .*?,?\s+(.+?)(?:\.|,|;|$)",
            r"laboratory at (.+?)(?:\.|,|;|$)",
            r"lab at (.+?)(?:\.|,|;|$)",
            r"researcher at (.+?)(?:\.|,|;|$)",
            r"student at (.+?)(?:\.|,|;|$)",
            r"phd (?:candidate|student) at (.+?)(?:\.|,|;|$)",
        ]

        # Known university keywords to look for directly
        # Covers all 41 target universities (US + Canada in prospecting list)
        uni_keywords = [
            # US universities (alphabetical by common name)
            "arizona state", "asu",
            "brown university",
            "caltech", "california institute of technology",
            "carnegie mellon", "cmu",
            "columbia university", "columbia nlp",
            "cornell university", "cornell tech",
            "dartmouth",
            "duke university",
            "georgia tech", "georgia institute of technology",
            "georgetown university",
            "harvard university", "harvard seas",
            "johns hopkins", "jhu",
            "mit", "massachusetts institute of technology",
            "michigan", "university of michigan",
            "northwestern university",
            "nyu", "new york university",
            "pennsylvania", "upenn", "university of pennsylvania",
            "princeton university",
            "purdue university",
            "rice university",
            "stanford university", "stanford ai",
            "ucla", "university of california los angeles",
            "ucsd", "university of california san diego",
            "umass", "university of massachusetts",
            "umd", "university of maryland",
            "university of chicago",
            "university of colorado boulder", "cu boulder",
            "university of florida",
            "university of illinois", "uiuc",
            "university of texas austin", "ut austin",
            "university of washington", "uw seattle",
            "university of wisconsin madison",
            "usc", "university of southern california",
            "vanderbilt",
            "virginia tech",
            "washington university st louis", "washu",
            "yale university",
            # Canadian schools in prospecting list
            "waterloo", "university of waterloo",
            "toronto", "university of toronto",
        ]

        for keyword in uni_keywords:
            if keyword in text_lower:
                # Return the keyword as-is (the student detector will match it)
                return keyword

        return None

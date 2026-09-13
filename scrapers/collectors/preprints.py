"""bioRxiv / medRxiv preprint collector.

Uses the public preprint API (free, no auth) to capture early biotech and
biomedical research months before journal publication.

API docs: https://api.biorxiv.org/

Scope note: the details endpoint does not expose author affiliations, so
this collector powers paper/topic momentum (the Papers page and research
topics) rather than new identity discovery. Papers dedupe on DOI
(see migration 016).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

API_BASE = "https://api.biorxiv.org/details"

SERVER_NAMES = {
    "biorxiv": "bioRxiv",
    "medrxiv": "medRxiv",
}

# Default categories skewed toward the biotech lane.
DEFAULT_CATEGORIES = [
    "bioinformatics",
    "genomics",
    "neuroscience",
    "synthetic_biology",
    "bioengineering",
    "systems_biology",
]


class PreprintCollector(BaseCollector):
    """Collect recent preprints from bioRxiv and medRxiv."""

    @property
    def platform_name(self) -> str:
        return "preprints"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.collected_papers: list[dict] = []
        self._dois: set[str] = set()

    def _categories_for(self, cfg: dict, server: str) -> set[str]:
        """Categories may be a flat list (applies to all servers) or a
        per-server mapping, since each server uses its own vocabulary."""
        categories = cfg.get("categories", DEFAULT_CATEGORIES)
        if isinstance(categories, dict):
            categories = categories.get(server, DEFAULT_CATEGORIES)
        return {c.lower() for c in categories}

    async def collect(self) -> list[RawRecord]:
        cfg = self.config.get("preprints", {})
        servers = cfg.get("servers", ["biorxiv", "medrxiv"])
        days_back = cfg.get("days_back", 30)
        max_pages = cfg.get("max_pages_per_server", 10)

        to_date = datetime.now().date()
        from_date = to_date - timedelta(days=days_back)
        interval = f"{from_date.isoformat()}/{to_date.isoformat()}"

        async with httpx.AsyncClient(timeout=60) as client:
            for server in servers:
                server_label = SERVER_NAMES.get(server, server)
                categories = self._categories_for(cfg, server)
                found = 0
                for page in range(max_pages):
                    cursor = page * 100
                    url = f"{API_BASE}/{server}/{interval}/{cursor}"
                    data = await self._api_get(client, url)
                    if not data:
                        break
                    collection = data.get("collection") or []
                    if not collection:
                        break
                    for item in collection:
                        if (item.get("category") or "").lower() not in categories:
                            continue
                        self._collect_preprint(item, server_label)
                        found += 1
                    messages = data.get("messages") or []
                    total = messages[0].get("total") if messages else None
                    if total is not None and cursor + 100 >= int(total):
                        break
                    await asyncio.sleep(0.5)
                logger.info(
                    f"Preprints: {server_label} collected {found} papers "
                    f"in categories {sorted(categories)}"
                )

        logger.info(
            f"Preprints: {len(self.collected_papers)} papers total"
        )
        # No identity records: affiliations are not exposed by this API.
        return []

    async def _api_get(self, client: httpx.AsyncClient, url: str) -> dict | None:
        max_retries = 3
        for attempt in range(max_retries):
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(min(5 * (2 ** attempt), 30))
                    continue
                logger.warning(
                    f"Preprints: {url} returned {resp.status_code}: "
                    f"{resp.text[:200]}"
                )
                return None
            except Exception as e:
                logger.warning(f"Preprints: request failed for {url}: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(5)
        logger.error(f"Preprints: exhausted retries for {url}")
        return None

    def _collect_preprint(self, item: dict, server_label: str) -> None:
        doi = item.get("doi") or ""
        title = item.get("title") or ""
        if not doi or not title or doi in self._dois:
            return
        self._dois.add(doi)

        date_str = item.get("date") or ""
        try:
            year = int(date_str[:4])
        except (ValueError, TypeError):
            year = datetime.now().year

        category = (item.get("category") or "").replace("_", " ")
        topics = canonicalize_topics([category, title], known_only=True)

        authors = [
            {"name": name.strip(), "preprint_server": server_label}
            for name in (item.get("authors") or "").split(";")
            if name.strip()
        ]

        self.collected_papers.append({
            "doi": doi,
            "title": title,
            "year": year,
            "venue": server_label,
            "venue_type": "preprint",
            "citation_count": 0,
            "authors": authors,
            "fields_of_study": topics,
            # Flat, low importance: preprints have no citation history yet,
            # but must stay above 0 to appear in get_top_papers.
            "importance_score": 5.0,
            "is_open_access": True,
            "external_ids": {"doi": doi, "preprint_server": server_label},
        })

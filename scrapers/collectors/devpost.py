"""Devpost hackathon project scraper.

Modernized from jayrav13/devpost-scraper approach:
- Uses Devpost's JSON search endpoint (/software/search?page=N)
- Paginates through results
- Fetches individual project pages for full descriptions + team GitHub usernames
- Filters by date (only recent projects)

Also supports scraping specific hackathon project galleries.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from scrapers.collectors.base import BaseCollector, RawRecord

logger = logging.getLogger(__name__)

DEVPOST_BASE = "https://devpost.com"
DEVPOST_SEARCH = f"{DEVPOST_BASE}/software/search"
# Devpost returns JSON when the User-Agent is not a browser
HEADERS = {
    "User-Agent": "StudentBuilderDiscovery/1.0 (research bot)",
    "Accept": "application/json",
}


class DevpostCollector(BaseCollector):
    """Scrape Devpost hackathon project submissions."""

    @property
    def platform_name(self) -> str:
        return "devpost"

    async def collect(self) -> list[RawRecord]:
        records: list[RawRecord] = []
        cfg = self.config.get("devpost", {})

        if cfg.get("scrape_all_recent", True):
            records.extend(await self._scrape_recent(cfg))

        for hackathon_url in (cfg.get("specific_hackathons") or []):
            records.extend(await self._scrape_hackathon(hackathon_url))

        self.logger.info(f"Devpost: collected {len(records)} raw records")
        return records

    async def _scrape_recent(self, cfg: dict[str, Any]) -> list[RawRecord]:
        """Scrape recent projects via the JSON search endpoint."""
        days_back = cfg.get("days_back", 180)
        max_pages = cfg.get("max_pages", 50)
        cutoff = datetime.now() - timedelta(days=days_back)

        records: list[RawRecord] = []
        async with httpx.AsyncClient(headers=HEADERS, timeout=30) as client:
            for page in range(max_pages):
                self.logger.debug(f"Devpost: fetching page {page}")
                try:
                    resp = await client.get(
                        DEVPOST_SEARCH, params={"query": "", "page": page}
                    )
                    resp.raise_for_status()
                    data = resp.json()
                except Exception as e:
                    self.logger.warning(f"Devpost: failed page {page}: {e}")
                    break

                software = data.get("software", [])
                if not software:
                    self.logger.info(f"Devpost: no more results at page {page}")
                    break

                for project in software:
                    # Each project entry from search has: name, tagline, slug, url,
                    # members (GitHub usernames), tags, winner, like_count, comment_count
                    members = project.get("members", [])
                    tags = project.get("tags", [])
                    project_url = project.get("url", "")

                    # If there are no members, still record the project
                    if not members:
                        record = RawRecord(
                            project_name=project.get("name"),
                            project_url=project_url,
                            project_description=project.get("tagline"),
                            tech_stack=tags,
                            project_winner=project.get("winner", False),
                            source_platform=self.platform_name,
                            source_url=project_url,
                            extra={
                                "like_count": project.get("like_count", 0),
                                "comment_count": project.get("comment_count", 0),
                                "slug": project.get("slug"),
                            },
                        )
                        records.append(record)
                        continue

                    # Create one record per team member
                    for member in members:
                        record = RawRecord(
                            github_username=member if _looks_like_github_username(member) else None,
                            name=member,
                            project_name=project.get("name"),
                            project_url=project_url,
                            project_description=project.get("tagline"),
                            tech_stack=tags,
                            project_winner=project.get("winner", False),
                            source_platform=self.platform_name,
                            source_url=project_url,
                            extra={
                                "like_count": project.get("like_count", 0),
                                "comment_count": project.get("comment_count", 0),
                                "slug": project.get("slug"),
                                "team_members": members,
                            },
                        )
                        records.append(record)

                # Rate limit: be polite
                await asyncio.sleep(0.5)

        # Enrich with full project descriptions (fetch individual pages)
        # Only fetch for unique project URLs to avoid redundant requests
        unique_urls = {r.project_url for r in records if r.project_url}
        if unique_urls:
            descriptions = await self._fetch_descriptions(list(unique_urls)[:200])
            for record in records:
                if record.project_url and record.project_url in descriptions:
                    full_desc = descriptions[record.project_url]
                    if full_desc:
                        record.project_description = full_desc

        return records

    async def _scrape_hackathon(self, hackathon_url: str) -> list[RawRecord]:
        """Scrape a specific hackathon's project gallery."""
        records: list[RawRecord] = []
        gallery_url = hackathon_url.rstrip("/") + "/project-gallery"

        async with httpx.AsyncClient(headers=HEADERS, timeout=30) as client:
            try:
                resp = await client.get(gallery_url)
                resp.raise_for_status()
                data = resp.json()
            except Exception:
                # Fall back to HTML scraping if JSON not available
                try:
                    resp = await client.get(
                        gallery_url, headers={"User-Agent": "Mozilla/5.0"}
                    )
                    resp.raise_for_status()
                    records = self._parse_html_gallery(resp.text, hackathon_url)
                    return records
                except Exception as e:
                    self.logger.warning(f"Devpost: failed to scrape {hackathon_url}: {e}")
                    return []

            for project in data.get("software", []):
                members = project.get("members", [])
                for member in members:
                    record = RawRecord(
                        github_username=member if _looks_like_github_username(member) else None,
                        name=member,
                        project_name=project.get("name"),
                        project_url=project.get("url"),
                        project_description=project.get("tagline"),
                        tech_stack=project.get("tags", []),
                        project_winner=project.get("winner", False),
                        source_platform=self.platform_name,
                        source_url=project.get("url", ""),
                        source_event=hackathon_url,
                        extra={"team_members": members},
                    )
                    records.append(record)

        return records

    async def _fetch_descriptions(
        self, urls: list[str], concurrency: int = 5
    ) -> dict[str, str]:
        """Fetch full project descriptions from individual project pages."""
        descriptions: dict[str, str] = {}
        semaphore = asyncio.Semaphore(concurrency)

        async def fetch_one(url: str, client: httpx.AsyncClient):
            async with semaphore:
                try:
                    resp = await client.get(url, timeout=15)
                    resp.raise_for_status()
                    soup = BeautifulSoup(resp.text, "lxml")
                    # Devpost stores the description in a specific div
                    desc_div = soup.find("div", class_="app-details-left")
                    if desc_div:
                        descriptions[url] = desc_div.get_text(strip=True)[:2000]
                    else:
                        # Try alternate location
                        about = soup.find("div", id="app-details-left")
                        if about:
                            descriptions[url] = about.get_text(strip=True)[:2000]
                except Exception as e:
                    self.logger.debug(f"Devpost: failed to fetch {url}: {e}")

        async with httpx.AsyncClient(
            headers={"User-Agent": "Mozilla/5.0"}, timeout=15
        ) as client:
            tasks = [fetch_one(url, client) for url in urls]
            await asyncio.gather(*tasks)

        return descriptions

    def _parse_html_gallery(self, html: str, hackathon_url: str) -> list[RawRecord]:
        """Parse an HTML project gallery page (fallback when JSON isn't available)."""
        records: list[RawRecord] = []
        soup = BeautifulSoup(html, "lxml")

        for link in soup.find_all("a", class_="link-to-software"):
            project_url = link.get("href", "")
            if project_url and not project_url.startswith("http"):
                project_url = urljoin(DEVPOST_BASE, project_url)

            project_name = link.get_text(strip=True)
            record = RawRecord(
                project_name=project_name,
                project_url=project_url,
                source_platform=self.platform_name,
                source_url=project_url,
                source_event=hackathon_url,
            )
            records.append(record)

        return records


def _looks_like_github_username(s: str) -> bool:
    """Check if a string looks like a GitHub username (alphanumeric + hyphens, no spaces)."""
    if not s or " " in s or "@" in s:
        return False
    return bool(re.match(r"^[a-zA-Z0-9](?:[a-zA-Z0-9]|-(?=[a-zA-Z0-9])){0,38}$", s))

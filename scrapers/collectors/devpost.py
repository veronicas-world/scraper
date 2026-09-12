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
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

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
HTML_HEADERS = {
    "User-Agent": "StudentBuilderDiscovery/1.0 (research bot)",
    "Accept": "text/html,application/xhtml+xml",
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

        profile_budget = cfg.get("max_profile_lookups_total", 1000)
        for event in (cfg.get("specific_hackathons") or []):
            # Keep accepting plain URLs for backwards-compatible config.
            event_config = {"url": event} if isinstance(event, str) else event
            if not isinstance(event_config, dict) or not event_config.get("url"):
                self.logger.warning(f"Devpost: invalid event config: {event!r}")
                continue
            event_config = {
                **event_config,
                "max_profile_lookups": min(
                    event_config.get("max_profile_lookups", profile_budget),
                    profile_budget,
                ),
            }
            event_records = await self._scrape_hackathon(event_config, cfg)
            records.extend(event_records)
            profiles_seen = {
                record.extra.get("devpost_profile_url")
                for record in event_records
                if record.extra.get("devpost_profile_url")
            }
            profile_budget = max(0, profile_budget - len(profiles_seen))

        winners = sum(1 for record in records if record.project_winner)
        self.logger.info(
            f"Devpost: collected {len(records)} raw records "
            f"({winners} winner records)"
        )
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
                    project_prize = _extract_prize(project)

                    # If there are no members, still record the project
                    if not members:
                        record = RawRecord(
                            project_name=project.get("name"),
                            project_url=project_url,
                            project_description=project.get("tagline"),
                            tech_stack=tags,
                            project_winner=_is_winner(project),
                            project_prize=project_prize,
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
                            project_winner=_is_winner(project),
                            project_prize=project_prize,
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

    async def _scrape_hackathon(
        self, event_config: dict[str, Any], cfg: dict[str, Any]
    ) -> list[RawRecord]:
        """Scrape a specific hackathon's project gallery."""
        records: list[RawRecord] = []
        hackathon_url = event_config["url"].rstrip("/")
        event_name = event_config.get("name") or hackathon_url
        max_winners = event_config.get(
            "max_winners", cfg.get("max_winners_per_event", 100)
        )
        max_pages = event_config.get(
            "max_pages", cfg.get("max_gallery_pages", 5)
        )
        gallery_url = hackathon_url.rstrip("/") + "/project-gallery"

        async with httpx.AsyncClient(headers=HTML_HEADERS, timeout=30) as client:
            records = []
            seen_projects: set[str] = set()
            for page in range(1, max_pages + 1):
                page_url = gallery_url if page == 1 else f"{gallery_url}?page={page}"
                try:
                    resp = await client.get(page_url, headers=HTML_HEADERS)
                    resp.raise_for_status()
                except Exception:
                    self.logger.warning(f"Devpost: failed to scrape {page_url}")
                    break

                remaining = max_winners - len(seen_projects)
                if remaining <= 0:
                    break
                if "json" in (resp.headers.get("content-type") or "").lower():
                    page_records = self._records_from_json_gallery(
                        resp.json(),
                        event_name,
                        hackathon_url,
                        event_config,
                        max_winners=remaining,
                        winners_only=cfg.get("winners_only", True),
                    )
                else:
                    page_records = self._parse_html_gallery(
                        resp.text,
                        event_name,
                        hackathon_url,
                        max_winners=remaining,
                        winners_only=cfg.get("winners_only", True),
                    )

                new_records = [
                    record
                    for record in page_records
                    if record.project_url
                    and record.project_url not in seen_projects
                ]
                if not new_records:
                    break
                seen_projects.update(record.project_url for record in new_records)
                records.extend(new_records)

                # Winner projects are displayed first on Devpost galleries.
                # Stop once a page contains no winner records.
                if cfg.get("winners_only", True) and not any(
                    record.project_winner for record in page_records
                ):
                    break
                await asyncio.sleep(0.25)

        records = await self._resolve_devpost_github_usernames(
            records,
            max_lookups=event_config.get(
                "max_profile_lookups", cfg.get("max_profile_lookups_per_event", 200)
            ),
        )

        unique_urls = {r.project_url for r in records if r.project_url}
        if unique_urls:
            description_limit = event_config.get(
                "max_description_pages",
                cfg.get("max_description_pages_per_event", 50),
            )
            descriptions = await self._fetch_descriptions(
                list(unique_urls)[:description_limit]
            )
            for record in records:
                if record.project_url and record.project_url in descriptions:
                    record.project_description = descriptions[record.project_url]

        return records

    def _records_from_json_gallery(
        self,
        data: dict[str, Any],
        event_name: str,
        hackathon_url: str,
        event_config: dict[str, Any],
        max_winners: int,
        winners_only: bool,
    ) -> list[RawRecord]:
        """Normalize a JSON gallery response into records."""
        records: list[RawRecord] = []
        projects_seen = 0
        for project in data.get("software", []):
            if projects_seen >= max_winners:
                break
            project_winner = _is_winner(project)
            if winners_only and not project_winner:
                continue
            projects_seen += 1

            project_prize = _extract_prize(project)
            members = project.get("members", [])
            metadata = {
                "team_members": members,
                "event_url": hackathon_url,
                "event_host": event_config.get("host"),
                "event_type": event_config.get("type"),
            }
            if members:
                for member in members:
                    records.append(
                        RawRecord(
                            github_username=(
                                member if _looks_like_github_username(member) else None
                            ),
                            name=member,
                            project_name=project.get("name"),
                            project_url=project.get("url"),
                            project_description=project.get("tagline"),
                            tech_stack=project.get("tags", []),
                            project_winner=project_winner,
                            project_prize=project_prize,
                            source_platform=self.platform_name,
                            source_url=project.get("url", ""),
                            source_event=event_name,
                            extra=metadata,
                        )
                    )
            else:
                records.append(
                    RawRecord(
                        project_name=project.get("name"),
                        project_url=project.get("url"),
                        project_description=project.get("tagline"),
                        tech_stack=project.get("tags", []),
                        project_winner=project_winner,
                        project_prize=project_prize,
                        source_platform=self.platform_name,
                        source_url=project.get("url", ""),
                        source_event=event_name,
                        extra=metadata,
                    )
                )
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
            headers=HTML_HEADERS, timeout=15
        ) as client:
            tasks = [fetch_one(url, client) for url in urls]
            await asyncio.gather(*tasks)

        return descriptions

    async def _resolve_devpost_github_usernames(
        self, records: list[RawRecord], max_lookups: int = 200, concurrency: int = 10
    ) -> list[RawRecord]:
        """Resolve public GitHub links from Devpost profile pages."""
        profile_urls = {
            record.extra.get("devpost_profile_url")
            for record in records
            if record.extra.get("devpost_profile_url")
        }
        profile_urls = set(list(profile_urls)[:max_lookups])
        if not profile_urls:
            return records

        usernames: dict[str, str] = {}
        semaphore = asyncio.Semaphore(concurrency)

        async def fetch_one(profile_url: str, client: httpx.AsyncClient):
            async with semaphore:
                try:
                    resp = await client.get(profile_url, timeout=15)
                    resp.raise_for_status()
                    soup = BeautifulSoup(resp.text, "lxml")
                    for link in soup.select('a[href*="github.com/"]'):
                        username = _github_username_from_url(link.get("href", ""))
                        if username:
                            usernames[profile_url] = username
                            return
                except Exception as e:
                    self.logger.debug(
                        f"Devpost: failed profile {profile_url}: {e}"
                    )

        async with httpx.AsyncClient(headers=HTML_HEADERS, timeout=15) as client:
            await asyncio.gather(
                *(fetch_one(url, client) for url in profile_urls)
            )

        return [
            replace(
                record,
                github_username=usernames.get(
                    record.extra.get("devpost_profile_url", ""),
                    record.github_username,
                ),
            )
            for record in records
        ]

    def _parse_html_gallery(
        self,
        html: str,
        event_name: str,
        hackathon_url: str,
        max_winners: int = 100,
        winners_only: bool = True,
    ) -> list[RawRecord]:
        """Parse an HTML project gallery page (fallback when JSON isn't available)."""
        records: list[RawRecord] = []
        soup = BeautifulSoup(html, "lxml")
        projects_seen = 0

        for link in soup.find_all("a", class_="link-to-software"):
            if projects_seen >= max_winners:
                break
            project_url = link.get("href", "")
            if project_url and not project_url.startswith("http"):
                project_url = urljoin(DEVPOST_BASE, project_url)

            entry = link.select_one(".software-entry")
            title = entry.select_one(".software-entry-name h5") if entry else None
            tagline = entry.select_one(".software-entry-name .tagline") if entry else None
            project_name = (
                title.get_text(" ", strip=True)
                if title
                else link.get_text(" ", strip=True).split("Winner", 1)[0].strip()
            )
            card_text = entry.get_text(" ", strip=True) if entry else link.get_text(" ", strip=True)
            project_winner = _text_indicates_winner(card_text)
            if winners_only and not project_winner:
                continue

            projects_seen += 1
            member_links = (
                entry.select(".members .user-profile-link") if entry else []
            )
            team_members = [
                {
                    "name": (
                        member.select_one("img[alt]").get("alt", "").strip()
                        if member.select_one("img[alt]")
                        else member.get("data-url", "").rsplit("/", 1)[-1]
                    ),
                    "devpost_url": member.get("data-url", ""),
                }
                for member in member_links
            ]
            team_names = [member["name"] for member in team_members if member["name"]]
            metadata = {
                "event_url": hackathon_url,
                "team_members": team_names,
            }
            if team_members:
                for member in team_members:
                    records.append(
                        RawRecord(
                            name=member["name"],
                            project_name=project_name,
                            project_url=project_url,
                            project_description=(
                                tagline.get_text(" ", strip=True) if tagline else None
                            ),
                            source_platform=self.platform_name,
                            source_url=project_url,
                            source_event=event_name,
                            project_winner=project_winner,
                            project_prize=card_text[:300] if project_winner else None,
                            extra={
                                **metadata,
                                "devpost_profile_url": member["devpost_url"],
                            },
                        )
                    )
            else:
                records.append(
                    RawRecord(
                        project_name=project_name,
                        project_url=project_url,
                        project_description=(
                            tagline.get_text(" ", strip=True) if tagline else None
                        ),
                        source_platform=self.platform_name,
                        source_url=project_url,
                        source_event=event_name,
                        project_winner=project_winner,
                        project_prize=card_text[:300] if project_winner else None,
                        extra=metadata,
                    )
                )

        return records


def _looks_like_github_username(s: str) -> bool:
    """Check if a string looks like a GitHub username (alphanumeric + hyphens, no spaces)."""
    if not s or " " in s or "@" in s:
        return False
    return bool(re.match(r"^[a-zA-Z0-9](?:[a-zA-Z0-9]|-(?=[a-zA-Z0-9])){0,38}$", s))


def _github_username_from_url(url: str) -> str | None:
    """Extract a GitHub username from a public profile or repository URL."""
    if not url:
        return None
    clean_url = unquote(url)
    if "github.com/https://github.com/" in clean_url:
        clean_url = clean_url.split("github.com/https://github.com/", 1)[1]
        clean_url = f"https://github.com/{clean_url}"
    parsed = urlparse(clean_url)
    if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if not parts:
        return None
    username = parts[0]
    return username if _looks_like_github_username(username) else None


def _is_winner(project: dict[str, Any]) -> bool:
    """Normalize the different winner representations returned by Devpost."""
    winner = project.get("winner", False)
    if isinstance(winner, bool):
        return winner
    if isinstance(winner, str):
        return winner.strip().lower() not in {"", "false", "0", "no", "none"}
    if winner:
        return True
    return bool(_extract_prize(project))


def _extract_prize(project: dict[str, Any]) -> str | None:
    """Extract a readable prize or award label from a gallery project."""
    for key in ("prize", "award", "prizes", "awards"):
        value = project.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            for nested_key in ("name", "title", "label"):
                nested = value.get(nested_key)
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
        if isinstance(value, list):
            labels: list[str] = []
            for item in value:
                if isinstance(item, str) and item.strip():
                    labels.append(item.strip())
                elif isinstance(item, dict):
                    label = item.get("name") or item.get("title") or item.get("label")
                    if isinstance(label, str) and label.strip():
                        labels.append(label.strip())
            if labels:
                return ", ".join(labels)
    return None


def _text_indicates_winner(text: str) -> bool:
    """Best-effort winner detection for the HTML fallback."""
    return bool(
        re.search(
            r"\b(winner|winning|grand prize|first place|second place|third place|"
            r"best in show|best overall|honorable mention)\b",
            text,
            re.IGNORECASE,
        )
    )

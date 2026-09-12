"""LinkedIn URL enrichment layer.

Discovers LinkedIn profile URLs by:
1. Checking if the builder's website_url is already a LinkedIn URL
2. Scraping GitHub profile pages for social links (rel="me" with linkedin.com)
3. Fetching personal websites and searching for LinkedIn links

This is the most reliable way to get LinkedIn data without scraping LinkedIn
directly, since many developers link their LinkedIn from their GitHub profile
or personal website.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx

from scrapers.identity.identity_merger import UnifiedBuilder

logger = logging.getLogger(__name__)

LINKEDIN_PATTERN = re.compile(r'linkedin\.com/in/[a-zA-Z0-9_\-]+', re.IGNORECASE)


@dataclass
class LinkedInEnrichment:
    """Result of LinkedIn URL enrichment."""
    linkedin_url: str | None = None
    source: str | None = None  # "website_field", "github_profile", "personal_website"


class LinkedInEnricher:
    """Enrich builder profiles with LinkedIn URLs from public sources."""

    async def enrich(self, builder: UnifiedBuilder) -> LinkedInEnrichment:
        """Discover LinkedIn URL for a builder."""
        # Already has LinkedIn URL
        if builder.linkedin_url:
            return LinkedInEnrichment(linkedin_url=builder.linkedin_url, source="existing")

        # Step 1: Check website_url field — sometimes it IS the LinkedIn URL
        if builder.website_url and "linkedin.com/in/" in builder.website_url.lower():
            url = self._normalize_linkedin_url(builder.website_url)
            if url:
                return LinkedInEnrichment(linkedin_url=url, source="website_field")

        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            # Step 2: Scrape GitHub profile page for social links
            if builder.github_username:
                url = await self._check_github_profile(client, builder.github_username)
                if url:
                    return LinkedInEnrichment(linkedin_url=url, source="github_profile")
                await asyncio.sleep(0.5)

            # Step 3: Check personal website for LinkedIn links
            if builder.website_url and "linkedin.com" not in builder.website_url.lower():
                url = await self._check_personal_website(client, builder.website_url)
                if url:
                    return LinkedInEnrichment(linkedin_url=url, source="personal_website")
                await asyncio.sleep(0.5)

        return LinkedInEnrichment()

    async def _check_github_profile(self, client: httpx.AsyncClient, username: str) -> str | None:
        """Fetch GitHub profile page and extract LinkedIn URL from social links."""
        try:
            resp = await client.get(
                f"https://github.com/{username}",
                headers={"User-Agent": "Mozilla/5.0 (compatible; StudentBuilderDiscovery/1.0)"}
            )
            if resp.status_code == 200:
                match = LINKEDIN_PATTERN.search(resp.text)
                if match:
                    return self._normalize_linkedin_url(match.group(0))
            elif resp.status_code == 404:
                logger.debug(f"LinkedIn enrichment: GitHub profile not found for {username}")
            else:
                logger.debug(f"LinkedIn enrichment: GitHub returned {resp.status_code} for {username}")
        except Exception as e:
            logger.debug(f"LinkedIn enrichment: error fetching GitHub profile for {username}: {e}")
        return None

    async def _check_personal_website(self, client: httpx.AsyncClient, website_url: str) -> str | None:
        """Fetch personal website and search for LinkedIn links."""
        try:
            # Ensure URL has protocol
            if not website_url.startswith("http"):
                website_url = f"https://{website_url}"
            resp = await client.get(
                website_url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; StudentBuilderDiscovery/1.0)"}
            )
            if resp.status_code == 200:
                match = LINKEDIN_PATTERN.search(resp.text)
                if match:
                    return self._normalize_linkedin_url(match.group(0))
        except Exception as e:
            logger.debug(f"LinkedIn enrichment: error fetching website {website_url}: {e}")
        return None

    def _normalize_linkedin_url(self, url: str) -> str | None:
        """Normalize a LinkedIn URL to full https://www.linkedin.com/in/username format."""
        url = url.strip()
        # Extract just the /in/username part
        match = re.search(r'linkedin\.com/in/([a-zA-Z0-9_\-]+)', url, re.IGNORECASE)
        if match:
            return f"https://www.linkedin.com/in/{match.group(1)}"
        return None

"""Standalone LinkedIn enrichment script.

Queries the Supabase database for builders without a LinkedIn URL but with
a GitHub username or personal website, then checks those public sources for
LinkedIn profile links. Updates the database directly as it finds matches.

Runs independently of the full scraper pipeline — no collectors needed.

Usage:
    python -m scrapers.enrich_linkedin
    python -m scrapers.enrich_linkedin --limit 500
    python -m scrapers.enrich_linkedin --concurrency 50 --min-score 30
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import time
from dataclasses import dataclass
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("linkedin-enrich")

import re

LINKEDIN_PATTERN = re.compile(r"linkedin\.com/in/[a-zA-Z0-9_\-]+", re.IGNORECASE)


@dataclass
class BuilderInfo:
    """Minimal builder data needed for LinkedIn enrichment."""
    id: str
    name: str | None
    github_username: str | None
    website_url: str | None
    linkedin_url: str | None


async def check_github_profile(
    client: httpx.AsyncClient, username: str
) -> str | None:
    """Fetch GitHub profile page and extract LinkedIn URL from social links."""
    try:
        resp = await client.get(
            f"https://github.com/{username}",
            headers={"User-Agent": "Mozilla/5.0 (compatible; StudentBuilderDiscovery/1.0)"},
        )
        if resp.status_code == 200:
            match = LINKEDIN_PATTERN.search(resp.text)
            if match:
                return normalize_linkedin_url(match.group(0))
    except Exception:
        pass
    return None


async def check_personal_website(
    client: httpx.AsyncClient, website_url: str
) -> str | None:
    """Fetch personal website and search for LinkedIn links."""
    try:
        if not website_url.startswith("http"):
            website_url = f"https://{website_url}"
        resp = await client.get(
            website_url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; StudentBuilderDiscovery/1.0)"},
        )
        if resp.status_code == 200:
            match = LINKEDIN_PATTERN.search(resp.text)
            if match:
                return normalize_linkedin_url(match.group(0))
    except Exception:
        pass
    return None


def normalize_linkedin_url(url: str) -> str | None:
    """Normalize to https://www.linkedin.com/in/username format."""
    match = re.search(r"linkedin\.com/in/([a-zA-Z0-9_\-]+)", url, re.IGNORECASE)
    if match:
        return f"https://www.linkedin.com/in/{match.group(1)}"
    return None


async def enrich_builder(
    client: httpx.AsyncClient,
    builder: BuilderInfo,
    semaphore: asyncio.Semaphore,
) -> tuple[str, str | None, str | None]:
    """Check a single builder for LinkedIn URL. Returns (id, linkedin_url, source)."""
    async with semaphore:
        # Step 1: Check if website_url is already a LinkedIn URL
        if builder.website_url and "linkedin.com/in/" in builder.website_url.lower():
            url = normalize_linkedin_url(builder.website_url)
            if url:
                return builder.id, url, "website_field"

        # Step 2: Check GitHub profile page
        if builder.github_username:
            url = await check_github_profile(client, builder.github_username)
            if url:
                return builder.id, url, "github_profile"

        # Step 3: Check personal website
        if builder.website_url and "linkedin.com" not in builder.website_url.lower():
            url = await check_personal_website(client, builder.website_url)
            if url:
                return builder.id, url, "personal_website"

    return builder.id, None, None


def fetch_builders_batch(
    supabase_client: Any,
    offset: int,
    batch_size: int,
    min_score: float,
) -> list[BuilderInfo]:
    """Fetch a batch of builders without LinkedIn URLs from Supabase."""
    query = (
        supabase_client.table("builders")
        .select("id,name,github_username,website_url,linkedin_url,builder_score")
        .or_("linkedin_url.is.null")
        .order("builder_score", desc=True)
        .range(offset, offset + batch_size - 1)
    )
    if min_score > 0:
        query = query.gte("builder_score", min_score)

    result = query.execute()
    return [
        BuilderInfo(
            id=row["id"],
            name=row.get("name"),
            github_username=row.get("github_username"),
            website_url=row.get("website_url"),
            linkedin_url=row.get("linkedin_url"),
        )
        for row in (result.data or [])
    ]


def update_linkedin_url(supabase_client: Any, builder_id: str, linkedin_url: str) -> bool:
    """Update a builder's LinkedIn URL in the database."""
    try:
        supabase_client.table("builders").update(
            {"linkedin_url": linkedin_url, "updated_at": "now()"}
        ).eq("id", builder_id).execute()
        return True
    except Exception as e:
        logger.error(f"Failed to update LinkedIn URL for {builder_id}: {e}")
        return False


async def run_enrichment(
    concurrency: int,
    limit: int,
    min_score: float,
    batch_size: int,
):
    """Main enrichment loop."""
    from supabase import create_client

    url = os.environ.get("SUPABASE_URL", "")
    key = os.environ.get("SUPABASE_KEY", "")
    if not url or not key:
        logger.error("SUPABASE_URL and SUPABASE_KEY must be set in .env")
        return

    supabase_client = create_client(url, key)
    semaphore = asyncio.Semaphore(concurrency)

    total_checked = 0
    total_found = 0
    start_time = time.time()

    logger.info(f"Starting LinkedIn enrichment (concurrency={concurrency}, limit={limit}, min_score={min_score})")

    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        offset = 0

        while total_checked < limit:
            # Fetch next batch of builders
            builders = fetch_builders_batch(
                supabase_client, offset, batch_size, min_score
            )
            if not builders:
                logger.info("No more builders to check")
                break

            logger.info(
                f"Processing batch {offset // batch_size + 1} "
                f"({len(builders)} builders, offset {offset})"
            )

            # Enrich all builders in the batch concurrently
            tasks = [enrich_builder(client, b, semaphore) for b in builders]
            results = await asyncio.gather(*tasks)

            # Update database with found LinkedIn URLs
            batch_found = 0
            for builder_id, linkedin_url, source in results:
                if linkedin_url:
                    if update_linkedin_url(supabase_client, builder_id, linkedin_url):
                        batch_found += 1
                        builder_name = next(
                            (b.name or b.github_username for b in builders if b.id == builder_id),
                            "Unknown"
                        )
                        logger.info(
                            f"  Found: {builder_name} → {linkedin_url} (via {source})"
                        )

            total_checked += len(builders)
            total_found += batch_found
            offset += batch_size

            elapsed = time.time() - start_time
            rate = total_checked / max(elapsed, 1)
            logger.info(
                f"Progress: {total_checked} checked, {total_found} found "
                f"({total_found / max(total_checked, 1) * 100:.1f}% hit rate) "
                f"at {rate:.0f} builders/sec"
            )

            if total_checked >= limit:
                break

    elapsed = time.time() - start_time
    logger.info(
        f"\nDone! Checked {total_checked} builders in {elapsed / 60:.1f} minutes. "
        f"Found {total_found} LinkedIn URLs ({total_found / max(total_checked, 1) * 100:.1f}% hit rate)."
    )


def main():
    parser = argparse.ArgumentParser(description="Standalone LinkedIn enrichment")
    parser.add_argument(
        "--concurrency", type=int, default=30,
        help="Number of concurrent HTTP requests (default: 30)",
    )
    parser.add_argument(
        "--limit", type=int, default=10000,
        help="Max builders to check (default: 10000)",
    )
    parser.add_argument(
        "--min-score", type=float, default=0,
        help="Only check builders with score >= this (default: 0 = all)",
    )
    parser.add_argument(
        "--batch-size", type=int, default=500,
        help="Builders per database query batch (default: 500)",
    )
    args = parser.parse_args()

    asyncio.run(run_enrichment(
        concurrency=args.concurrency,
        limit=args.limit,
        min_score=args.min_score,
        batch_size=args.batch_size,
    ))


if __name__ == "__main__":
    main()

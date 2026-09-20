"""Backfill company-formation signals from evidence already in the database.

Nightly ingestion only extracts signals for builders a collector touched that
night, and re-verification refreshes GitHub profiles on a 30-day rotation, so
historical profiles stay blank until their turn comes around. This walks the
stored builder population and derives the same signals from rows already
persisted.

No external API is called. Every signal keeps the public source URL that the
original collector recorded, and fingerprints match the live extractor, so
re-running is idempotent and a later live run will not duplicate a row.

Usage:
    python -m scrapers.backfill_formation --dry-run
    python -m scrapers.backfill_formation --limit 5000
"""

from __future__ import annotations

import argparse
import logging
from collections import Counter
from typing import Any

from dotenv import load_dotenv

from scrapers.academic import is_academic_organization
from scrapers.scoring.company_formation import (
    finalize_signals,
    github_profile_signals,
    grant_award_signal,
    organization_affiliation_signals,
    patent_signal,
    project_signals,
    shipping_activity_signal,
)
from scrapers.storage.supabase_client import SupabaseStorage

load_dotenv()

logger = logging.getLogger(__name__)


def _self_authored_github_profile(builder: dict[str, Any]) -> bool:
    """Whether the stored bio is the builder's own GitHub profile text.

    Bios from other sources are third-party summaries: prospect notes read
    like "Startup Shell fellow" or "Startup Fair LA director", and the
    grant/patent collectors synthesize bios such as "Inventor at X". Running
    founder-language detection over those would manufacture evidence the
    person never wrote, so bio parsing is limited to GitHub profiles.
    """
    return bool(builder.get("github_username")) and "github" in (
        builder.get("source_platforms") or []
    )


def signals_for_builder(
    builder: dict[str, Any],
    projects: list[dict[str, Any]],
    grant_index: dict[tuple[str, str], dict[str, Any]],
    patent_index: dict[tuple[str, str], dict[str, Any]],
) -> list[dict[str, Any]]:
    """Derive formation signals for one builder from stored evidence."""
    signals: list[dict[str, Any]] = []
    organization = builder.get("current_organization")
    org_type = builder.get("current_organization_type")
    org_source = (builder.get("current_organization_source") or "").lower()
    observed_at = builder.get("current_organization_seen_at")

    if _self_authored_github_profile(builder):
        signals.extend(
            github_profile_signals(
                username=builder.get("github_username"),
                bio=builder.get("bio"),
                # Only the GitHub lane's organization came from the profile's
                # own company field; an OpenAlex institution did not.
                company=organization if org_source == "github" else None,
                website_url=builder.get("website_url"),
                observed_at=observed_at,
            )
        )

    org_source_url = None
    if org_source == "github" and builder.get("github_username"):
        org_source_url = f"https://github.com/{builder['github_username']}"
    elif org_source == "openalex" and builder.get("openalex_author_id"):
        org_source_url = f"https://openalex.org/{builder['openalex_author_id']}"

    # Every stored signal has to cite a public page a reader can open, so an
    # affiliation with no resolvable source is skipped rather than recorded
    # as an unverifiable claim.
    if org_source_url:
        signals.extend(
            organization_affiliation_signals(
                organization=organization,
                organization_type=org_type,
                source="OpenAlex" if org_source == "openalex" else "GitHub",
                source_url=org_source_url,
                observed_at=observed_at,
            )
        )

    signals.extend(
        shipping_activity_signal(
            username=builder.get("github_username"),
            total_repos=int(builder.get("github_total_repos") or 0),
            total_commits=int(builder.get("github_total_commits") or 0),
        )
    )

    for project in projects:
        event_name = project.get("hackathon_name")
        url = project.get("url")
        signals.extend(
            project_signals(
                project_name=project.get("name"),
                source_url=url,
                event_name=event_name,
                is_winner=bool(project.get("is_winner")),
                # A project submitted to a public event with a live link is a
                # shipped artifact. A bare repository is covered by shipping
                # activity instead.
                is_public_submission=bool(event_name and url),
            )
        )

    grant_count = int(builder.get("grant_count") or 0)
    if grant_count:
        grant = grant_index.get(
            (
                (builder.get("name") or "").strip().lower(),
                (builder.get("university") or "").strip(),
            )
        )
        # Without a matching grant row there is no public URL to cite, so the
        # signal is left to the nightly grant collectors rather than stored
        # with an empty source.
        if grant and grant.get("url"):
            signals.extend(
                grant_award_signal(
                    grant_count=grant_count,
                    source_url=grant["url"],
                )
            )

    patent_count = int(builder.get("patent_count") or 0)
    if patent_count:
        patent = patent_index.get(
            (
                (builder.get("name") or "").strip().lower(),
                (builder.get("university") or "").strip().lower(),
            )
        )
        # Without a matching patent row there is no public patent page to
        # cite, so the signal is left to the USPTO ODP collector rather than
        # stored with a generic or empty source.
        if patent and patent.get("url"):
            signals.extend(
                patent_signal(
                    patent_count=patent_count,
                    source_url=patent["url"],
                )
            )

    return finalize_signals(signals)


def purge_academic_affiliations(
    storage: SupabaseStorage, dry_run: bool = False
) -> dict[str, Any]:
    """Delete stored company-affiliation signals that name a school.

    Earlier extractors only recognized academic names containing words like
    "university", so short forms ("MIT", "UCSD") were stored as company
    evidence. Those rows are unrecoverable noise: the catalog matcher now
    suppresses them at extraction time, and this removes the ones already
    persisted.
    """
    scanned = 0
    matched = 0
    stale_ids: list[str] = []
    for page in storage.iter_company_affiliation_signals():
        for row in page:
            scanned += 1
            if row.get("id") and is_academic_organization(row.get("company_name")):
                matched += 1
                stale_ids.append(row["id"])
        if stale_ids and not dry_run:
            storage.delete_formation_signals(stale_ids)
            stale_ids = []
        logger.info(
            "Scanned %s company-affiliation signals, %s academic %s",
            scanned,
            matched,
            "matched (dry run)" if dry_run else "purged",
        )
    if stale_ids and not dry_run:
        storage.delete_formation_signals(stale_ids)
    return {
        "signals_scanned": scanned,
        "academic_signals_matched": matched,
        "dry_run": dry_run,
    }


def run(
    limit: int | None = None,
    page_size: int = 1000,
    dry_run: bool = False,
    purge_academic: bool = False,
) -> dict[str, Any]:
    """Walk stored builders and persist derived formation signals."""
    storage = SupabaseStorage()
    if not storage.is_connected:
        logger.error("Supabase is not configured; set SUPABASE_URL and SUPABASE_KEY")
        return {"status": "skipped", "reason": "supabase not configured"}

    purge_summary = None
    if purge_academic:
        logger.info("Purging academic organizations from company-affiliation signals")
        purge_summary = purge_academic_affiliations(storage, dry_run)

    logger.info("Indexing grants by principal investigator")
    grant_index = storage.get_grant_pi_index()
    logger.info("Indexed %s PI/organization grant keys", len(grant_index))
    logger.info("Indexing patents by inventor/assignee")
    patent_index = storage.get_patent_inventor_index()
    logger.info("Indexed %s inventor/assignee patent keys", len(patent_index))

    scanned = 0
    builders_with_signals = 0
    written = 0
    by_type: Counter[str] = Counter()

    for page in storage.iter_builders_for_formation(page_size, limit):
        batch_signals: list[dict[str, Any]] = []
        builder_ids = [row["id"] for row in page if row.get("id")]
        projects_by_builder = storage.get_projects_for_builders(builder_ids)

        for builder in page:
            scanned += 1
            signals = signals_for_builder(
                builder,
                projects_by_builder.get(builder["id"], []),
                grant_index,
                patent_index,
            )
            if not signals:
                continue
            builders_with_signals += 1
            for signal in signals:
                by_type[signal["signal_type"]] += 1
                batch_signals.append({"builder_id": builder["id"], **signal})

        if batch_signals and not dry_run:
            written += storage.upsert_company_formation_signals(batch_signals)
        logger.info(
            "Scanned %s builders, %s with evidence, %s signals %s",
            scanned,
            builders_with_signals,
            sum(by_type.values()),
            "derived (dry run)" if dry_run else "written",
        )

    summary = {
        "status": "dry_run" if dry_run else "success",
        "builders_scanned": scanned,
        "builders_with_signals": builders_with_signals,
        "signals_derived": sum(by_type.values()),
        "signals_written": written,
        "by_type": dict(by_type.most_common()),
        "academic_purge": purge_summary,
    }
    logger.info("Backfill complete: %s", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Backfill company-formation signals from stored evidence"
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Maximum builders to scan"
    )
    parser.add_argument(
        "--page-size", type=int, default=1000, help="Builders read per page"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be written without writing",
    )
    parser.add_argument(
        "--purge-academic",
        action="store_true",
        help="Delete stored company-affiliation signals that name a school",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    # One request line per page and per project batch buries the progress
    # summary across a full-population walk.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    run(
        limit=args.limit,
        page_size=args.page_size,
        dry_run=args.dry_run,
        purge_academic=args.purge_academic,
    )


if __name__ == "__main__":
    main()

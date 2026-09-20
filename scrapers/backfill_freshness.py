"""Re-derive graduation flags from evidence already in the database.

The reverify collector refreshes GitHub profiles on a slow rotation, so most
builders carry position flags computed by older, weaker rules — notably a
keyword matcher that did not recognize short school names ("MIT", "UCSD") as
academic, and no graduation-year awareness. This walks the stored population
and reapplies the current classifier to the bio and organization text already
persisted, without calling any external API.

Only the classification fields are updated. ``needs_reverification`` is left
untouched so the live GitHub re-check still confirms the profile on its
normal rotation, and flags derived here remain evidence, not verdicts.

Usage:
    python -m scrapers.backfill_freshness --dry-run
    python -m scrapers.backfill_freshness
"""

from __future__ import annotations

import argparse
import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from dotenv import load_dotenv

from scrapers.freshness import classify_position
from scrapers.storage.supabase_client import SupabaseStorage

load_dotenv()

logger = logging.getLogger(__name__)


def update_for_builder(
    builder: dict[str, Any], checked_at: datetime
) -> dict[str, Any] | None:
    """Recompute position fields for one builder, or None when unchanged.

    Only builders whose stored organization came from their own GitHub
    profile (or who have a GitHub-sourced bio) are reclassified; an
    OpenAlex-derived institution reflects dated publication affiliations,
    which the GitHub bio rules do not apply to.
    """
    source = (builder.get("current_organization_source") or "").lower()
    bio = builder.get("bio")
    if source and source != "github":
        return None
    if not bio and not builder.get("current_organization"):
        return None

    classification = classify_position(
        bio=bio,
        company=builder.get("current_organization"),
        checked_at=checked_at,
    )
    if (
        classification["graduation_flag"] == builder.get("graduation_flag")
        and classification["organization_type"]
        == builder.get("current_organization_type")
    ):
        return None

    return {
        "id": builder["id"],
        "graduation_flag": classification["graduation_flag"],
        "graduation_evidence": classification["graduation_evidence"],
        "current_organization_type": classification["organization_type"],
    }


def run(
    limit: int | None = None,
    page_size: int = 1000,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Walk stored builders and persist re-derived position flags."""
    storage = SupabaseStorage()
    if not storage.is_connected:
        logger.error("Supabase is not configured; set SUPABASE_URL and SUPABASE_KEY")
        return {"status": "skipped", "reason": "supabase not configured"}

    checked_at = datetime.now(timezone.utc)
    scanned = 0
    changed = 0
    transitions: Counter[str] = Counter()

    for page in storage.iter_builders_for_freshness(page_size, limit):
        updates: list[dict[str, Any]] = []
        for builder in page:
            scanned += 1
            update = update_for_builder(builder, checked_at)
            if not update:
                continue
            changed += 1
            transitions[
                f"{builder.get('graduation_flag') or 'unset'} -> "
                f"{update['graduation_flag']}"
            ] += 1
            updates.append(update)

        if updates and not dry_run:
            storage.upsert_builder_freshness(updates)
        logger.info(
            "Scanned %s builders, %s reclassified %s",
            scanned,
            changed,
            "(dry run)" if dry_run else "",
        )

    summary = {
        "status": "dry_run" if dry_run else "success",
        "builders_scanned": scanned,
        "builders_reclassified": changed,
        "transitions": dict(transitions.most_common()),
    }
    logger.info("Freshness backfill complete: %s", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Re-derive graduation flags from stored profile evidence"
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
        help="Report what would change without writing",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    run(limit=args.limit, page_size=args.page_size, dry_run=args.dry_run)


if __name__ == "__main__":
    main()

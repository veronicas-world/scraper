"""Import olympiad medalists from the seed list into the builders table.

Reads outputs/olympiad_seeds.json (produced by scrapers/olympiad_seed.py),
takes the tiers requested, and for every seed:

  1. Matches the seed name against stored builders — exact normalized name
     first, then an alpha-only pass that ignores handle suffixes ("Zian
     Shi" matches "zian1117 Shi"). A single hit links the medal evidence to
     the existing builder; multiple hits are ambiguous and create a new row.
  2. Creates a minimal builder row for unmatched seeds (name, olympiad
     source platform, medal highlights) so later GitHub/identity enrichment
     can merge into it.
  3. Writes one olympiad_medal company-formation signal per competition
     (best award, all years in the evidence text, official results page as
     the source). The signal keeps the builder alive under signal-gated
     purge rules and contributes to the formation score at the same weight
     as a hackathon win.

Re-running is idempotent: builder matching and signal fingerprints
stabilize the second pass.

Usage:
    python -m scrapers.olympiad_import --dry-run
    python -m scrapers.olympiad_import --tiers A,B
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from scrapers.scoring.company_formation import _signal
from scrapers.storage.supabase_client import SupabaseStorage

load_dotenv()

logger = logging.getLogger(__name__)

SEEDS_FILE = Path("outputs/olympiad_seeds.json")
DEFAULT_TIERS = ("A", "B")

# Official results pages per competition and year, mirroring the collector.
USAMO_RESULTS_URL = (
    "https://artofproblemsolving.com/wiki/index.php/USAMO_historical_results"
)


def results_url(competition: str, year: int) -> str:
    if competition == "IMO":
        return f"https://www.imo-official.org/results/individual/year/{year}/"
    if competition == "IOI":
        return f"https://stats.ioinformatics.org/results/{year}"
    if competition == "IPhO":
        return f"https://ipho-unofficial.org/timeline/{year}/individual"
    if competition == "USACO":
        return f"https://usaco.org/index.php?page=finalists{year % 100:02d}"
    if competition == "ICPC":
        return f"https://cphof.org/standings/icpc/{year}"
    if competition == "USAMO":
        return USAMO_RESULTS_URL
    if competition == "USAPhO":
        # Pre-2022 AAPT pages only survive as Wayback captures.
        if year < 2022:
            return (
                "https://web.archive.org/web/https://www.aapt.org/"
                f"physicsteam/{year}/team.cfm"
            )
        return f"https://www.aapt.org/physicsteam/{year}/team.cfm"
    return ""


# Medal quality maps to signal confidence; every citation is an official
# results page, so even bronze sits high.
AWARD_CONFIDENCE = {
    "perfect": 1.0,
    "winner": 1.0,
    "gold": 1.0,
    "silver": 0.95,
    "bronze": 0.9,
    "hm": 0.85,
    "finalist": 0.85,
    "team": 0.85,
    "camp": 0.85,
    "participant": 0.7,
}

AWARD_RANK = {
    "perfect": 7, "winner": 6, "gold": 5, "silver": 4, "bronze": 3,
    "hm": 2, "finalist": 1, "team": 1, "camp": 1, "participant": 0, "": 0,
}


def norm_name(value: str | None, *, alpha_only: bool = False) -> str:
    """Normalize a person name for matching."""
    if not value:
        return ""
    text = value.strip().lower()
    if alpha_only:
        text = re.sub(r"[^a-z]+", " ", text)
    else:
        text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def medal_highlights(seed: dict[str, Any], limit: int = 3) -> list[str]:
    """Top medal labels for builder highlights, strongest first."""
    labels: list[tuple[int, int, str]] = []
    for result in seed.get("results", []):
        award = result.get("award") or "participant"
        rank = AWARD_RANK.get(award, 0)
        label = f"{result['competition']} {award} ({result['year']})"
        labels.append((rank, result.get("year", 0), label))
    labels.sort(reverse=True)
    return [label for _, _, label in labels[:limit]]


def competition_signals(seed: dict[str, Any]) -> list[dict[str, Any]]:
    """One olympiad_medal signal per competition, best award, all years."""
    best: dict[str, dict[str, Any]] = {}
    for result in seed.get("results", []):
        competition = result.get("competition") or ""
        award = result.get("award") or "participant"
        current = best.get(competition)
        if (
            current is None
            or AWARD_RANK.get(award, 0) > AWARD_RANK.get(current["award"], 0)
            or (
                AWARD_RANK.get(award, 0) == AWARD_RANK.get(current["award"], 0)
                and result.get("year", 0) > current["year"]
            )
        ):
            best[competition] = {
                "award": award,
                "year": result.get("year", 0),
                "years": [],
            }
    for competition, entry in best.items():
        years = sorted(
            {
                r.get("year")
                for r in seed.get("results", [])
                if r.get("competition") == competition and r.get("year")
            }
        )
        entry["years"] = years

    signals = []
    for competition, entry in best.items():
        years_text = ", ".join(str(y) for y in entry["years"])
        evidence = f"{competition} {entry['award']} ({years_text})"
        signals.append(
            _signal(
                signal_type="olympiad_medal",
                evidence=evidence,
                source_url=results_url(competition, entry["year"]) or None,
                confidence=AWARD_CONFIDENCE.get(entry["award"], 0.85),
                metadata={"tier": seed.get("tier")},
            )
        )
    return signals


def run(
    tiers: tuple[str, ...] = DEFAULT_TIERS,
    dry_run: bool = False,
) -> dict[str, Any]:
    storage = SupabaseStorage()
    if not storage.is_connected:
        logger.error("Supabase is not configured; set SUPABASE_URL and SUPABASE_KEY")
        return {"status": "skipped", "reason": "supabase not configured"}

    seeds = json.loads(SEEDS_FILE.read_text())
    selected = [s for s in seeds if s.get("tier") in tiers]
    logger.info(
        "Importing %s of %s seeds (tiers: %s)", len(selected), len(seeds), tiers
    )

    # Match index over stored builders: exact-normalized and alpha-only keys.
    exact_index: dict[str, list[str]] = {}
    alpha_index: dict[str, list[str]] = {}
    builder_fields: dict[str, dict[str, Any]] = {}
    for page in storage.iter_builder_name_index():
        for row in page:
            builder_id = row.get("id")
            if not builder_id:
                continue
            builder_fields[builder_id] = row
            for key, index in (
                (norm_name(row.get("name")), exact_index),
                (norm_name(row.get("name"), alpha_only=True), alpha_index),
            ):
                if key:
                    index.setdefault(key, []).append(builder_id)

    stats: Counter[str] = Counter()
    collisions: list[str] = []
    linked: list[str] = []
    created: list[str] = []
    builder_signals: dict[str, list[dict[str, Any]]] = {}

    for seed in selected:
        name = (seed.get("name") or "").strip()
        if not name:
            stats["skipped_no_name"] += 1
            continue
        signals = competition_signals(seed)
        if not signals:
            stats["skipped_no_results"] += 1
            continue

        matches = exact_index.get(norm_name(name)) or []
        match_level = "exact"
        if not matches:
            # The alpha-only pass catches handle-suffixed builder names
            # ("Zian Shi" -> "zian1117 Shi"); run it whenever the exact
            # lookup found nothing, even when both keys are equal — the
            # exact index keeps digits, so equal keys do not imply the
            # lookup already covered this builder.
            alpha_key = norm_name(name, alpha_only=True)
            if alpha_key:
                matches = alpha_index.get(alpha_key) or []
                match_level = "alpha"

        builder_id: str | None = None
        if len(matches) == 1:
            builder_id = matches[0]
            stats[f"linked_{match_level}"] += 1
            linked.append(name)
            existing = builder_fields.get(builder_id, {})
            highlights = list(existing.get("highlights") or [])
            for label in medal_highlights(seed):
                if label not in highlights:
                    highlights.append(label)
            platforms = list(existing.get("source_platforms") or [])
            if "olympiad" not in platforms:
                platforms.append("olympiad")
            payload = {
                "highlights": highlights,
                "source_platforms": platforms,
            }
            if not dry_run:
                storage.update_builder_partial(builder_id, payload)
        else:
            if len(matches) > 1:
                # A previous import may already own one of these rows;
                # relink to it instead of stacking duplicate builders.
                ours = [
                    bid
                    for bid in matches
                    if "olympiad"
                    in (builder_fields.get(bid, {}).get("source_platforms") or [])
                ]
                if len(ours) == 1:
                    builder_id = ours[0]
                    stats["linked_olympiad_row"] += 1
                    linked.append(name)
                    existing = builder_fields.get(builder_id, {})
                    highlights = list(existing.get("highlights") or [])
                    for label in medal_highlights(seed):
                        if label not in highlights:
                            highlights.append(label)
                    if not dry_run:
                        storage.update_builder_partial(
                            builder_id, {"highlights": highlights}
                        )
                else:
                    stats["ambiguous_name_created_new"] += 1
                    collisions.append(name)
            else:
                stats["created_new"] += 1
            if builder_id is None:
                created.append(name)
                highlights = medal_highlights(seed)
                notes = (
                    "Imported from olympiad seed list (tier %s): %s"
                    % (seed.get("tier"), "; ".join(highlights))
                )
                if not dry_run:
                    builder_id = storage.upsert_builder(
                        {
                            "name": name,
                            "source_platforms": ["olympiad"],
                            "highlights": highlights,
                            "notes": notes,
                        }
                    )
        stats["signals"] += len(signals)
        if builder_id:
            builder_signals.setdefault(builder_id, []).extend(signals)

    signals_written = 0
    if builder_signals and not dry_run:
        rows = [
            {"builder_id": builder_id, **signal}
            for builder_id, signals in builder_signals.items()
            for signal in signals
        ]
        signals_written = storage.upsert_company_formation_signals(rows)

    summary = {
        "status": "dry_run" if dry_run else "success",
        "seeds_selected": len(selected),
        "linked_to_existing": stats["linked_exact"] + stats["linked_alpha"],
        "created_new": stats["created_new"] + stats["ambiguous_name_created_new"],
        "ambiguous_names": len(collisions),
        "signals": stats["signals"],
        "signals_written": signals_written if not dry_run else 0,
        "ambiguous_name_samples": collisions[:10],
    }
    logger.info("Olympiad import %s: %s", "summary", summary)
    if collisions:
        logger.warning("Ambiguous name matches (created new rows): %s", collisions[:10])
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import olympiad medalist seeds into the builders table"
    )
    parser.add_argument(
        "--tiers",
        default=",".join(DEFAULT_TIERS),
        help="Comma-separated seed tiers to import (default A,B)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be linked or created without writing",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    tiers = tuple(t.strip().upper() for t in args.tiers.split(",") if t.strip())
    run(tiers=tiers, dry_run=args.dry_run)


if __name__ == "__main__":
    main()

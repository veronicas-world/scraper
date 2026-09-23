"""Main orchestrator for the student builder discovery platform.

Runs all collectors, merges identities, enriches with GitHub data,
scores builders, applies tags, and stores results in Supabase.

Usage:
    python -m scrapers.main                    # Run all collectors
    python -m scrapers.main --sources devpost  # Run specific collectors only
    python -m scrapers.main --dry-run          # Scrape but don't store
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# Load .env file before any other imports that need env vars
load_dotenv()
from typing import Any

import yaml

from scrapers.collectors.base import RawRecord
from scrapers.collectors.devpost import DevpostCollector
from scrapers.collectors.github_users import GitHubUserCollector
from scrapers.collectors.arxiv import ArxivCollector
from scrapers.collectors.semantic_scholar import SemanticScholarCollector
from scrapers.collectors.lab_rosters import LabRosterCollector
from scrapers.collectors.openalex import OpenAlexCollector
from scrapers.collectors.preprints import PreprintCollector
from scrapers.collectors.nih_reporter import NIHReporterCollector
from scrapers.collectors.nsf_awards import NSFAwardCollector
from scrapers.collectors.uspto_odp import UsptoOdpCollector
from scrapers.collectors.sbir import SbirCollector
from scrapers.collectors.reverify import ReverifyCollector
from scrapers.enrichment.github_enricher import GitHubEnricher, GitHubEnrichment
from scrapers.enrichment.linkedin_enricher import LinkedInEnricher, LinkedInEnrichment
from scrapers.identity.identity_merger import IdentityMerger, UnifiedBuilder
from scrapers.identity.student_detector import StudentDetector, StudentVerification
from scrapers.scoring.company_formation import extract_company_formation_signals
from scrapers.scoring.builder_scorer import BuilderScorer, BuilderScore
from scrapers.scoring.tagger import Tagger
from scrapers.storage.supabase_client import SupabaseStorage

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("student-builder-discovery")

CONFIG_DIR = Path(__file__).parent / "config"


def load_config() -> dict[str, Any]:
    """Load all YAML config files."""
    config: dict[str, Any] = {}
    for yaml_file in ["sources.yaml", "scoring.yaml", "universities.yaml", "labs.yaml"]:
        path = CONFIG_DIR / yaml_file
        if path.exists():
            with open(path) as f:
                loaded = yaml.safe_load(f)
                config.update(loaded)
    return config


def build_event_catalog(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Build one auditable event catalog from configured sources."""
    events: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    def slugify(value: str) -> str:
        value = value.lower().replace("'", "")
        value = re.sub(r"\b(\d+)\.0\b", r"\1", value)
        slug = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
        return slug

    def add_event(event: dict[str, Any]) -> None:
        name = event.get("name")
        if not name:
            return
        slug = event.get("slug") or slugify(name)
        if slug in seen_slugs:
            return
        seen_slugs.add(slug)
        events.append({
            "slug": slug,
            "name": name,
            "kind": event.get("kind", "hackathon"),
            "organizer": event.get("organizer") or event.get("host"),
            "institution": event.get("institution"),
            "description": event.get("description"),
            "event_date": event.get("event_date"),
            "location": event.get("location"),
            "website_url": event.get("website_url") or event.get("url"),
            "results_url": event.get("results_url")
            or (
                f"{event.get('url').rstrip('/')}/project-gallery"
                if event.get("url")
                and event.get("kind", "hackathon") == "hackathon"
                else event.get("website_url")
            ),
            "source_platform": event.get("source_platform", "manual"),
            "is_active": event.get("is_active", True),
        })

    for event in config.get("events", {}).get("catalog", []):
        add_event(event)
    for event in config.get("devpost", {}).get("specific_hackathons", []):
        if isinstance(event, str):
            event = {"name": event, "url": event}
        add_event({"source_platform": "devpost", **event})

    return events


def run_status_for(found: int, written: int) -> str:
    """Classify a run from its found/written counts."""
    if written >= found:
        return "success"
    return "partial" if written > 0 else "failed"


async def run_collectors(
    config: dict[str, Any], sources: list[str] | None = None
) -> tuple[
    list[RawRecord],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    """Run the specified collectors.

    Returns raw records, collected papers, collected grants, collected
    patents, and per-source run stats that main() persists into the
    source_runs table for health visibility.
    """
    all_records: list[RawRecord] = []
    all_papers: list[dict[str, Any]] = []
    all_grants: list[dict[str, Any]] = []
    all_patents: list[dict[str, Any]] = []
    run_stats: list[dict[str, Any]] = []

    collectors_map = {
        "devpost": DevpostCollector,
        "github": GitHubUserCollector,
        "arxiv": ArxivCollector,
        "semantic_scholar": SemanticScholarCollector,
        "lab_rosters": LabRosterCollector,
        "openalex": OpenAlexCollector,
        "preprints": PreprintCollector,
        "nih_reporter": NIHReporterCollector,
        "nsf_awards": NSFAwardCollector,
        "uspto_odp": UsptoOdpCollector,
        "sbir": SbirCollector,
        "reverify": ReverifyCollector,
    }

    active_sources = sources or list(collectors_map.keys())

    for source_name in active_sources:
        collector_class = collectors_map.get(source_name)
        if not collector_class:
            logger.warning(f"Unknown source: {source_name}")
            continue

        logger.info(f"--- Running {source_name} collector ---")
        started_at = datetime.now().isoformat()
        try:
            collector = collector_class(config)
            records = await collector.collect()
            all_records.extend(records)
            papers_found = 0
            grants_found = 0
            patents_found = 0
            # Collect papers/grants/patents from collectors that gather them
            if hasattr(collector, "collected_papers") and collector.collected_papers:
                papers_found = len(collector.collected_papers)
                all_papers.extend(collector.collected_papers)
                logger.info(f"{source_name}: {papers_found} papers collected")
            if hasattr(collector, "collected_grants") and collector.collected_grants:
                grants_found = len(collector.collected_grants)
                all_grants.extend(collector.collected_grants)
                logger.info(f"{source_name}: {grants_found} grants collected")
            if hasattr(collector, "collected_patents") and collector.collected_patents:
                patents_found = len(collector.collected_patents)
                all_patents.extend(collector.collected_patents)
                logger.info(f"{source_name}: {patents_found} patents collected")
            logger.info(f"{source_name}: {len(records)} records collected")
            skipped_reason = getattr(collector, "skipped_reason", None)
            collector_stats = getattr(collector, "run_stats", None)
            if collector_stats:
                records_found = int(collector_stats.get("records_found", 0))
                records_written = int(collector_stats.get("records_written", 0))
                records_failed = int(collector_stats.get("records_failed", 0))
                run_stats.append({
                    "source": source_name,
                    "status": (
                        "skipped"
                        if skipped_reason
                        else run_status_for(records_found, records_written)
                    ),
                    "records_found": records_found,
                    "records_written": records_written,
                    "records_failed": records_failed,
                    "error_message": skipped_reason,
                    "started_at": started_at,
                    "metadata": collector_stats.get("metadata", {}),
                })
            else:
                run_stats.append({
                    "source": source_name,
                    "status": "skipped" if skipped_reason else "success",
                    # Total across every record type, so papers/grants-only
                    # sources (preprints, sbir) don't misleadingly report zero.
                    "records_found": (
                        len(records) + papers_found + grants_found + patents_found
                    ),
                    "error_message": skipped_reason,
                    "started_at": started_at,
                    "metadata": {
                        "papers_found": papers_found,
                        "grants_found": grants_found,
                        "patents_found": patents_found,
                    },
                })
        except Exception as e:
            logger.error(f"{source_name} collector failed: {e}", exc_info=True)
            run_stats.append({
                "source": source_name,
                "status": "failed",
                "records_found": 0,
                "error_message": f"{type(e).__name__}: {e}"[:500],
                "started_at": started_at,
            })

    return all_records, all_papers, all_grants, all_patents, run_stats


async def process_records(
    records: list[RawRecord], config: dict[str, Any]
) -> list[tuple[UnifiedBuilder, BuilderScore, StudentVerification, list[str], list[str], GitHubEnrichment]]:
    """Process raw records through the full pipeline:
    identity merge -> student detection -> GitHub enrichment -> scoring -> tagging.
    """
    logger.info(f"Processing {len(records)} raw records...")

    # Step 1: Merge identities across sources
    merger = IdentityMerger()
    builders = merger.merge(records)
    logger.info(f"Merged into {len(builders)} unique builders")

    # Step 2: Student identity detection
    detector = StudentDetector()

    # Step 3: GitHub enrichment
    enricher = GitHubEnricher()

    # Step 3b: LinkedIn enrichment (discovers LinkedIn URLs from GitHub profiles)
    li_enricher = LinkedInEnricher()
    li_limit = config.get("linkedin", {}).get("max_enrich_per_run", 500)
    li_semaphore = asyncio.Semaphore(10)  # Max 10 concurrent requests

    # Step 4: Scoring
    scorer = BuilderScorer()

    # Step 5: Tagging
    tag_config = config.get("tags", {})
    tagger = Tagger(tag_config)

    results: list[
        tuple[
            UnifiedBuilder,
            BuilderScore,
            StudentVerification,
            list[str],
            list[str],
            GitHubEnrichment,
        ]
    ] = []

    for builder in builders:
        # Detect student status
        # Use the best raw record for detection (prefer the one with most bio info)
        best_record = max(builder.raw_records, key=lambda r: len(r.bio or ""))
        student_verif = detector.detect(best_record)

        # Update builder with student info
        builder.university = student_verif.university
        builder.student_confidence = student_verif.confidence
        builder.student_signals = student_verif.signals
        if student_verif.degree_level and not builder.degree_level:
            builder.degree_level = student_verif.degree_level

        # Enrich with GitHub data
        enrichment = enricher.enrich(builder)

        # Enrich with LinkedIn URL (from GitHub profile or personal website)
        if not builder.linkedin_url and builder.github_username and li_limit > 0:
            async with li_semaphore:
                li_result = await li_enricher.enrich(builder)
                if li_result.linkedin_url:
                    builder.linkedin_url = li_result.linkedin_url
                    li_limit -= 1
                    logger.info(
                        f"LinkedIn found for {builder.name or builder.github_username}: "
                        f"{li_result.linkedin_url} (via {li_result.source})"
                    )

        # Score the builder
        score = scorer.score(builder, enrichment, student_verif)

        # Apply tags
        tags = tagger.tag(builder, score, enrichment, student_verif)
        highlights = tagger.highlights(builder, enrichment, student_verif)

        results.append((builder, score, student_verif, tags, highlights, enrichment))

    # Sort by score (highest first)
    results.sort(key=lambda x: x[1].total_score, reverse=True)

    logger.info(
        f"Processing complete. Top builder score: {results[0][1].total_score:.1f}"
        if results
        else "No builders to score"
    )

    return results


def store_results(
    results: list[
        tuple[
            UnifiedBuilder,
            BuilderScore,
            StudentVerification,
            list[str],
            list[str],
            GitHubEnrichment,
        ]
    ],
    storage: SupabaseStorage,
    event_ids: dict[str, str] | None = None,
    lab_catalog: list[dict[str, Any]] | None = None,
) -> int:
    """Store processed results in Supabase. Returns count of stored builders."""
    if not storage.is_connected:
        logger.warning("Supabase not connected — results will not be stored")
        return 0

    stored = 0
    lab_member_candidates: dict[tuple[str, str], dict[str, Any]] = {}
    lab_catalog = lab_catalog or []

    def lab_slug(name: str) -> str:
        return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")

    lab_slugs = {
        lab_slug(lab["name"])
        for lab in lab_catalog
        if lab.get("name")
    }
    lab_slugs.update({
        (record.extra or {}).get("lab_slug")
        for builder, *_ in results
        for record in builder.raw_records
        if (record.extra or {}).get("lab_slug")
    })
    lab_ids = storage.get_lab_ids(sorted(lab_slugs))

    def matching_lab_slugs(record: RawRecord) -> set[str]:
        extra = record.extra or {}
        matches = set()
        if extra.get("lab_slug"):
            matches.add(extra["lab_slug"])
        affiliations = [
            value.lower()
            for value in (extra.get("s2_affiliations") or extra.get("affiliations") or [])
        ]
        for lab in lab_catalog:
            aliases = [
                value.lower()
                for value in (
                    lab.get("openalex_affiliations")
                    or lab.get("s2_affiliations")
                    or []
                )
            ]
            if any(alias in affiliation for alias in aliases for affiliation in affiliations):
                matches.add(lab_slug(lab["name"]))
        return matches

    for builder, score, student_verif, tags, highlights, enrichment in results:
        builder_data = {
            "name": builder.name,
            "github_username": builder.github_username,
            "email": builder.email,
            "twitter_handle": builder.twitter_handle,
            "linkedin_url": builder.linkedin_url,
            "bio": builder.bio,
            "location": builder.location,
            "university": builder.university,
            "degree_level": builder.degree_level,
            "research_topics": builder.research_topics,
            "paper_count": builder.paper_count,
            "total_citations": builder.total_citations,
            "research_h_index": builder.research_h_index,
            "latest_paper_year": builder.latest_paper_year,
            "recent_paper_count": builder.recent_paper_count,
            "research_impact_score": builder.research_impact_score,
            "grant_count": builder.grant_count,
            "patent_count": builder.patent_count,
            "funding_total": builder.funding_total,
            "student_status": "verified" if student_verif.is_student else "unverified",
            "student_confidence": student_verif.confidence,
            "student_signals": student_verif.signals,
            "highlights": highlights,
            "builder_score": round(score.total_score, 1),
            "component_scores": score.component_scores,
            "component_details": score.component_details,
            "tags": tags,
            "github_followers": builder.github_followers,
            "github_following": builder.github_following,
            "github_total_repos": builder.github_total_repos,
            "github_total_commits": builder.github_total_commits,
            "github_total_prs": builder.github_total_prs,
            "source_platforms": builder.source_platforms,
            "website_url": builder.website_url,
        }

        # Build project data
        projects_data = []
        for p in builder.projects:
            projects_data.append({
                "name": p.get("name"),
                "description": p.get("description"),
                "url": p.get("url"),
                "repo_url": p.get("repo_url"),
                "tech_stack": p.get("tech_stack", []),
                "is_winner": p.get("is_winner", False),
                "prize": p.get("prize"),
                "hackathon_name": p.get("source_event"),
            })

        # Source rows are no longer written: the append-only `sources` table
        # grew unboundedly every run and nothing reads it. The platform list
        # on the builder row itself is the provenance that matters.
        sources_data = []

        builder_id = storage.store_builder_full(builder_data, projects_data, sources_data)
        if builder_id:
            formation_signals = extract_company_formation_signals(
                builder, enrichment
            )
            for signal in formation_signals:
                signal["builder_id"] = builder_id
            storage.upsert_company_formation_signals(formation_signals)

            for record in builder.raw_records:
                extra = record.extra or {}
                openalex_author_id = extra.get("openalex_author_id")
                s2_author_id = extra.get("s2_author_id")
                author_id = openalex_author_id or s2_author_id
                if not author_id:
                    continue
                for matched_slug in matching_lab_slugs(record):
                    lab_id = lab_ids.get(matched_slug)
                    if not lab_id:
                        continue
                    lab_member_candidates[(lab_id, author_id)] = {
                        "lab_id": lab_id,
                        "builder_id": builder_id,
                        "name": record.name or builder.name or "Unknown researcher",
                        "role": (
                            "PhD student"
                            if extra.get("degree_level") == "phd"
                            or "phd student" in (record.bio or "").lower()
                            else "Researcher"
                        ),
                        "is_current": True,
                        "openalex_author_id": openalex_author_id,
                        "s2_author_id": s2_author_id,
                        "source": (
                            "openalex" if openalex_author_id else "semantic_scholar"
                        ),
                    }

            if event_ids:
                for p in builder.projects:
                    source_event = p.get("source_event")
                    event_id = event_ids.get(source_event)
                    if not event_id or not p.get("name"):
                        continue
                    result_id = storage.upsert_event_result({
                        "event_id": event_id,
                        "project_name": p.get("name"),
                        "project_url": p.get("url"),
                        "project_description": p.get("description"),
                        "placement": p.get("placement"),
                        "prize": p.get("prize"),
                        "is_winner": p.get("is_winner", False),
                        "source_url": p.get("url"),
                    })
                    if result_id:
                        storage.link_event_result_builder(
                            result_id, builder_id, builder.name
                        )
            # Momentum history is only kept for builders the directory
            # actually tracks — GitHub-backed or with company evidence.
            # Snapshots for every stored profile on every run were the
            # single biggest driver of unbounded table growth.
            if builder.github_username or formation_signals:
                storage.insert_snapshot({
                    "builder_id": builder_id,
                    "builder_score": round(score.total_score, 1),
                    "component_scores": score.component_scores,
                    "component_details": score.component_details,
                    "tags": tags,
                    "student_confidence": student_verif.confidence,
                    "student_signals": student_verif.signals,
                    "github_followers": builder.github_followers,
                    "github_total_repos": builder.github_total_repos,
                    "github_total_commits": builder.github_total_commits,
                    "github_total_prs": builder.github_total_prs,
                    "commits_last_90d": enrichment.commits_last_90d,
                    "total_stars": enrichment.total_stars,
                    "total_forks": enrichment.total_forks,
                    "source_platforms": builder.source_platforms,
                })
            stored += 1

    members_found = len(lab_member_candidates)
    members_written = 0
    if lab_member_candidates:
        # A merged builder can carry several S2 author IDs, but the table
        # enforces one row per (lab_id, builder_id) — collapse to that.
        seen_member_keys: set[tuple[str, str]] = set()
        member_rows = []
        for row in lab_member_candidates.values():
            key = (row["lab_id"], row.get("builder_id") or row["s2_author_id"])
            if key in seen_member_keys:
                continue
            seen_member_keys.add(key)
            member_rows.append(row)
        members_written = storage.upsert_lab_members(member_rows)
    storage.record_source_run(
        "lab_members",
        run_status_for(members_found, members_written),
        records_found=members_found,
        records_written=members_written,
        records_failed=members_found - members_written,
    )
    storage.record_source_run(
        "builders",
        run_status_for(len(results), stored),
        records_found=len(results),
        records_written=stored,
        records_failed=len(results) - stored,
    )
    logger.info(f"Stored {stored}/{len(results)} builders in Supabase")
    return stored


def export_results(
    results: list[
        tuple[
            UnifiedBuilder,
            BuilderScore,
            StudentVerification,
            list[str],
            list[str],
            GitHubEnrichment,
        ]
    ],
    output_path: Path,
) -> None:
    """Export results to a JSON file (fallback when Supabase isn't configured)."""
    output: list[dict[str, Any]] = []
    for builder, score, student_verif, tags, highlights, enrichment in results:
        output.append({
            "name": builder.name,
            "github_username": builder.github_username,
            "email": builder.email,
            "university": builder.university,
            "student_confidence": student_verif.confidence,
            "builder_score": round(score.total_score, 1),
            "tags": tags,
            "highlights": highlights,
            "component_scores": score.component_scores,
            "component_details": score.component_details,
            "projects": builder.projects,
            "source_platforms": builder.source_platforms,
            "github_followers": builder.github_followers,
            "github_total_repos": builder.github_total_repos,
            "github_total_commits": builder.github_total_commits,
            "commits_last_90d": enrichment.commits_last_90d,
        })

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w") as f:
        json.dump(output, f, indent=2, default=str)
    logger.info(f"Exported {len(output)} builders to {output_path}")


async def main():
    parser = argparse.ArgumentParser(
        description="Student Builder Discovery Platform"
    )
    parser.add_argument(
        "--sources",
        nargs="+",
        help="Specific sources to run (e.g. devpost github)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scrape and process but don't store in Supabase",
    )
    parser.add_argument(
        "--export",
        type=str,
        default=None,
        help="Export results to a JSON file path",
    )
    args = parser.parse_args()

    logger.info("=== Student Builder Discovery Platform ===")
    logger.info(f"Started at: {datetime.now().isoformat()}")

    # Load configuration
    config = load_config()
    logger.info(f"Loaded config from {CONFIG_DIR}")

    # Run collectors
    records, collected_papers, collected_grants, collected_patents, run_stats = (
        await run_collectors(config, args.sources)
    )
    logger.info(f"Total raw records collected: {len(records)}")
    if collected_papers:
        logger.info(f"Total papers collected: {len(collected_papers)}")
    if collected_grants:
        logger.info(f"Total grants collected: {len(collected_grants)}")
    if collected_patents:
        logger.info(f"Total patents collected: {len(collected_patents)}")

    # Persist per-source run health so collector failures are visible on the
    # dashboard instead of surfacing as silently empty sections.
    storage = SupabaseStorage()
    if not args.dry_run and storage.is_connected:
        for stat in run_stats:
            storage.record_source_run(**stat)

    # Store papers/grants/patents if any were collected
    if not args.dry_run and not storage.is_connected:
        if collected_papers or collected_grants or collected_patents:
            logger.warning(
                "Supabase not connected — papers/grants/patents will not be stored"
            )
    if not args.dry_run and storage.is_connected:
        for label, rows, upsert in (
            ("papers", collected_papers, storage.upsert_papers),
            ("grants", collected_grants, storage.upsert_grants),
            ("patents", collected_patents, storage.upsert_patents),
        ):
            if not rows:
                continue
            written = upsert(rows)
            storage.record_source_run(
                label,
                run_status_for(len(rows), written),
                records_found=len(rows),
                records_written=written,
                records_failed=len(rows) - written,
            )

    if not records:
        logger.warning("No records collected. Exiting.")
        return

    # Process through the pipeline
    results = await process_records(records, config)

    if not results:
        logger.warning("No builders after processing. Exiting.")
        return

    # Log top builders
    logger.info("\n=== Top 10 Builders ===")
    for i, (builder, score, verif, tags, _, _) in enumerate(results[:10], 1):
        name = builder.name or builder.github_username or "Unknown"
        uni = verif.university or "Unknown"
        logger.info(
            f"  {i}. {name} ({uni}) — Score: {score.total_score:.1f} — Tags: {tags}"
        )

    # Store or export results
    if not args.dry_run:
        if storage.is_connected:
            event_ids = storage.upsert_events(build_event_catalog(config))
            store_results(results, storage, event_ids, config.get("labs", []))
        else:
            logger.warning("Supabase not connected, falling back to JSON export")
            export_path = Path(args.export or "output/builders.json")
            export_results(results, export_path)
    else:
        logger.info("Dry run — not storing results")
        if args.export:
            export_results(results, Path(args.export))

    logger.info(f"\nCompleted at: {datetime.now().isoformat()}")


if __name__ == "__main__":
    asyncio.run(main())

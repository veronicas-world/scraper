"""Tagger: applies guild_candidate and investment_candidate tags to builders.

Tags are based on score thresholds and required signals defined in scoring.yaml.
"""

from __future__ import annotations

import logging
from typing import Any

from scrapers.enrichment.github_enricher import GitHubEnrichment
from scrapers.identity.identity_merger import UnifiedBuilder
from scrapers.identity.student_detector import StudentVerification
from scrapers.scoring.builder_scorer import BuilderScore

logger = logging.getLogger(__name__)


class Tagger:
    """Apply tags to builders based on score and signals."""

    def __init__(self, tag_config: dict[str, Any]):
        self.config = tag_config

    def tag(
        self,
        builder: UnifiedBuilder,
        score: BuilderScore,
        enrichment: GitHubEnrichment,
        student_verif: StudentVerification,
    ) -> list[str]:
        """Determine which tags apply to a builder."""
        tags: list[str] = []

        guild_cfg = self.config.get("guild_candidate", {})
        if self._check_tag(builder, score, enrichment, student_verif, guild_cfg):
            tags.append("guild_candidate")

        invest_cfg = self.config.get("investment_candidate", {})
        if self._check_tag(builder, score, enrichment, student_verif, invest_cfg):
            tags.append("investment_candidate")

        if len(tags) == 2:
            tags = ["both"]

        return tags

    def highlights(
        self,
        builder: UnifiedBuilder,
        enrichment: GitHubEnrichment,
        student_verif: StudentVerification,
    ) -> list[str]:
        """Return concise, student-specific profile highlights.

        These are intentionally evidence-based labels, rather than inferred
        claims about a builder's employment, funding, or founder status.
        """
        highlights: list[str] = []

        def add(label: str) -> None:
            if label not in highlights:
                highlights.append(label)

        if student_verif.is_student and student_verif.confidence >= 0.5:
            add("Verified Student")
        if builder.university:
            add("Target University")
        if "github" in builder.source_platforms or builder.github_username:
            add("Open Source Builder")
        if enrichment.has_recent_activity:
            add("Active GitHub Profile")
        if "arxiv" in builder.source_platforms or "semantic_scholar" in builder.source_platforms:
            add("Published Researcher")
        if any(p.get("is_winner") for p in builder.projects):
            add("Hackathon Winner")
        elif any(p.get("source_event") for p in builder.projects):
            add("Hackathon Participant")
        if any(
            len((record.extra or {}).get("team_members", [])) > 1
            for record in builder.raw_records
        ):
            add("Team Builder")
        if len(builder.source_platforms) >= 2:
            add("Multi-Source Signal")
        if "manual_prospect" in builder.source_platforms:
            add("Manually Researched")

        return highlights

    def _check_tag(
        self,
        builder: UnifiedBuilder,
        score: BuilderScore,
        enrichment: GitHubEnrichment,
        student_verif: StudentVerification,
        cfg: dict[str, Any],
    ) -> bool:
        """Check if a builder meets the criteria for a specific tag."""
        min_score = cfg.get("min_score", 50)
        required_signals = cfg.get("required_signals", [])
        min_signals_met = 2  # Must meet at least 2 of the required signals

        # Score check
        if score.total_score < min_score:
            return False

        # Signal checks
        signals_met = 0
        for signal in required_signals:
            if signal == "github_active":
                if enrichment.commits_last_90d >= 10 or builder.github_total_commits >= 20:
                    signals_met += 1
            elif signal == "relevant_stack":
                if enrichment.languages or enrichment.topics:
                    signals_met += 1
            elif signal == "verified_student":
                if student_verif.confidence > 0.5:
                    signals_met += 1
            elif signal == "has_project":
                if builder.projects:
                    signals_met += 1
            elif signal == "hackathon_winner":
                if any(p.get("is_winner") for p in builder.projects):
                    signals_met += 1
            elif signal == "has_team":
                for record in builder.raw_records:
                    team = (record.extra or {}).get("team_members", [])
                    if len(team) > 1:
                        signals_met += 1
                        break
            elif signal == "published_researcher":
                if "arxiv" in builder.source_platforms or "semantic_scholar" in builder.source_platforms:
                    signals_met += 1
            elif signal == "multi_source":
                if len(builder.source_platforms) >= 2:
                    signals_met += 1
            elif signal == "open_source_builder":
                if builder.github_username or "github" in builder.source_platforms:
                    signals_met += 1

        return signals_met >= min_signals_met

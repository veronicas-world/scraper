"""Builder scoring engine.

Calculates a unified builder score (0-100) from weighted components.
Components are configurable via scoring.yaml.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from scrapers.enrichment.github_enricher import GitHubEnrichment
from scrapers.enrichment.project_scorer import ProjectScorer, ProjectScore
from scrapers.identity.identity_merger import UnifiedBuilder
from scrapers.identity.student_detector import StudentVerification

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).parent.parent / "config"


@dataclass
class BuilderScore:
    """Full score breakdown for a builder."""

    total_score: float  # 0-100
    component_scores: dict[str, float] = field(default_factory=dict)
    component_details: dict[str, Any] = field(default_factory=dict)
    project_scores: list[ProjectScore] = field(default_factory=list)


class BuilderScorer:
    """Calculate unified builder scores from enriched profiles."""

    def __init__(self):
        self.config = self._load_scoring_config()
        self.weights = self.config.get("weights", {})
        self.project_scorer = ProjectScorer()

    def _load_scoring_config(self) -> dict[str, Any]:
        path = CONFIG_DIR / "scoring.yaml"
        with open(path) as f:
            return yaml.safe_load(f)

    def score(
        self,
        builder: UnifiedBuilder,
        enrichment: GitHubEnrichment,
        student_verif: StudentVerification,
    ) -> BuilderScore:
        """Calculate the full builder score."""
        components: dict[str, float] = {}
        details: dict[str, Any] = {}

        # 1. GitHub activity score (0-100, weighted at 20%)
        gh_cfg = self.config.get("github_activity", {})
        gh_score = self._score_github_activity(builder, enrichment, gh_cfg)
        components["github_activity"] = gh_score
        details["github_activity"] = {
            "commits_90d": enrichment.commits_last_90d,
            "total_repos": builder.github_total_repos,
            "followers": builder.github_followers,
            "has_recent_activity": enrichment.has_recent_activity,
        }

        # 2. Project quality score (0-100, weighted at 20%)
        proj_scores = self.project_scorer.score_projects(builder.projects)
        proj_quality = self._score_project_quality(proj_scores)
        components["project_quality"] = proj_quality
        details["project_quality"] = {
            "num_projects": len(builder.projects),
            "avg_project_score": sum(p.score for p in proj_scores) / max(len(proj_scores), 1),
        }

        # 3. Hackathon performance score (0-100, weighted at 20%)
        hack_cfg = self.config.get("hackathon_performance", {})
        hack_score = self._score_hackathon_performance(builder, hack_cfg)
        components["hackathon_performance"] = hack_score
        details["hackathon_performance"] = {
            "total_hackathons": len({p.get("source_event") for p in builder.projects if p.get("source_event")}),
            "wins": sum(1 for p in builder.projects if p.get("is_winner")),
        }

        # 4. Tech stack relevance score (0-100, weighted at 15%)
        stack_cfg = self.config.get("tech_stack_relevance", {})
        all_tech = set(enrichment.languages + enrichment.topics)
        # Also pull tech_stack from project records
        for p in builder.projects:
            all_tech.update(t.lower() for t in p.get("tech_stack", []))
        stack_score = self._score_tech_stack(all_tech, stack_cfg)
        components["tech_stack_relevance"] = stack_score
        details["tech_stack_relevance"] = {
            "matched_stacks": list(all_tech),
        }

        # 5. Student verification score (0-100, weighted at 10%)
        student_score = student_verif.confidence * 100
        components["student_verification"] = student_score
        details["student_verification"] = {
            "confidence": student_verif.confidence,
            "signals": student_verif.signals,
            "university": student_verif.university,
        }

        # 6. Online presence score (0-100, weighted at 10%)
        presence_cfg = self.config.get("online_presence", {})
        presence_score = self._score_online_presence(builder, presence_cfg)
        components["online_presence"] = presence_score
        details["online_presence"] = {
            "twitter": bool(builder.twitter_handle),
            "website": bool(builder.website_url),
        }

        # 7. Network signals score (0-100, weighted at 5%)
        network_cfg = self.config.get("network_signals", {})
        network_score = self._score_network_signals(builder, network_cfg)
        components["network_signals"] = network_score
        details["network_signals"] = {
            "source_platforms": builder.source_platforms,
        }

        # 8. Research impact score (0-100, weighted at 10%)
        research_score = builder.research_impact_score
        components["research_impact"] = research_score
        details["research_impact"] = {
            "topics": builder.research_topics,
            "paper_count": builder.paper_count,
            "recent_paper_count": builder.recent_paper_count,
            "total_citations": builder.total_citations,
            "h_index": builder.research_h_index,
            "latest_paper_year": builder.latest_paper_year,
        }

        # Calculate weighted total
        total = 0.0
        for component, score in components.items():
            weight = self.weights.get(component, 0) / 100.0
            total += score * weight

        total = min(total, 100.0)

        return BuilderScore(
            total_score=total,
            component_scores=components,
            component_details=details,
            project_scores=proj_scores,
        )

    def _score_github_activity(
        self, builder: UnifiedBuilder, enrichment: GitHubEnrichment, cfg: dict
    ) -> float:
        """Score GitHub activity (0-100)."""
        score = 0.0

        # Commits in last 90 days
        min_commits = cfg.get("min_commits_90d", 10)
        commits = enrichment.commits_last_90d
        score += min(commits / min_commits, 1.0) * 40  # Up to 40 points

        # Repo count
        repo_threshold = cfg.get("repos_threshold", 10)
        repos = builder.github_total_repos
        score += min(repos / repo_threshold, 1.0) * 25  # Up to 25 points

        # Followers
        followers_cap = cfg.get("followers_cap", 50)
        followers_weight = cfg.get("followers_weight", 0.5)
        score += min(builder.github_followers * followers_weight, followers_cap)  # Up to ~50 points

        # Recency bonus
        if enrichment.has_recent_activity:
            score += cfg.get("recency_bonus", 5)

        return min(score, 100.0)

    def _score_project_quality(self, proj_scores: list[ProjectScore]) -> float:
        """Score project quality (0-100)."""
        if not proj_scores:
            return 0.0

        avg_score = sum(p.score for p in proj_scores) / len(proj_scores)
        # Convert 0-10 score to 0-100
        return avg_score * 10

    def _score_hackathon_performance(
        self, builder: UnifiedBuilder, cfg: dict
    ) -> float:
        """Score hackathon performance (0-100)."""
        score = 0.0
        max_hackathons = cfg.get("max_hackathons_scored", 10)

        unique_hackathons = {
            p.get("source_event") for p in builder.projects if p.get("source_event")
        }
        participation_points = cfg.get("participation_points", 2)
        score += min(len(unique_hackathons) * participation_points, max_hackathons * participation_points)

        wins = [p for p in builder.projects if p.get("is_winner")]
        win_points = cfg.get("win_points", 8)
        score += len(wins) * win_points

        # Grand prize bonus (check prize field for "grand" or "best")
        grand_bonus = cfg.get("grand_prize_bonus", 5)
        for p in wins:
            prize = (p.get("prize") or "").lower()
            if "grand" in prize or "best" in prize or "first" in prize:
                score += grand_bonus
                break  # Only count once

        return min(score, 100.0)

    def _score_tech_stack(self, tech: set[str], cfg: dict) -> float:
        """Score tech stack relevance (0-100)."""
        guild_stacks = set(s.lower() for s in cfg.get("guild_stacks", []))
        investment_stacks = set(s.lower() for s in cfg.get("investment_stacks", []))
        all_target = guild_stacks | investment_stacks

        matched = tech & all_target
        points_per = cfg.get("points_per_matching_stack", 2)
        max_points = cfg.get("max_stack_points", 15)

        score = min(len(matched) * points_per * (100 / max_points), 100.0)
        return score

    def _score_online_presence(
        self, builder: UnifiedBuilder, cfg: dict
    ) -> float:
        """Score online presence (0-100)."""
        score = 0.0

        # Twitter
        if builder.twitter_handle:
            score += 15

        # Website
        if builder.website_url:
            score += 10

        # Multiple source platforms (found on more than one platform)
        if len(builder.source_platforms) >= 2:
            score += 20
        if len(builder.source_platforms) >= 3:
            score += 10

        # LinkedIn
        if builder.linkedin_url:
            score += 10

        # Projects with public repos
        repos = [p for p in builder.projects if p.get("repo_url")]
        score += min(len(repos) * 5, 15)

        # arXiv publications (strong signal for grad students)
        if "arxiv" in builder.source_platforms:
            score += 15

        # Manual curation (user personally prospected this builder)
        if "manual_prospect" in builder.source_platforms:
            score += 10

        return min(score, 100.0)

    def _score_network_signals(
        self, builder: UnifiedBuilder, cfg: dict
    ) -> float:
        """Score network signals (0-100)."""
        score = 0.0

        # Multiple source platforms = broader network
        max_org_points = cfg.get("max_org_points", 3)
        org_points = cfg.get("org_member_points", 1)
        score += min(len(builder.source_platforms) * org_points * 10, max_org_points * 10)

        # Projects with team members (from Devpost)
        team_projects = 0
        for record in builder.raw_records:
            team = (record.extra or {}).get("team_members", [])
            if len(team) > 1:
                team_projects += 1
        score += min(team_projects * 10, 40)

        return min(score, 100.0)

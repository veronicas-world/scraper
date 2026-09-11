"""GitHub profile enrichment layer.

Deep-dives into a builder's GitHub profile to extract quality signals:
- Repository analysis (stars, forks, README quality, originality)
- Contribution frequency and consistency
- Language/topic aggregation
- Project classification
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from scrapers.identity.identity_merger import UnifiedBuilder

logger = logging.getLogger(__name__)


@dataclass
class GitHubEnrichment:
    """Enriched GitHub data for a builder."""

    total_stars: int = 0
    total_forks: int = 0
    repos_with_readme: int = 0
    repos_with_long_readme: int = 0
    original_repos: int = 0  # Non-fork repos
    languages: list[str] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    commits_last_90d: int = 0  # Estimated from contribution data
    has_recent_activity: bool = False
    avg_repo_quality: float = 0.0  # 0-10 score
    readme_quality_score: float = 0.0  # 0-10 score


class GitHubEnricher:
    """Enrich unified builder profiles with GitHub quality signals."""

    def enrich(self, builder: UnifiedBuilder) -> GitHubEnrichment:
        """Analyze a builder's GitHub repos and return enrichment data."""
        enrichment = GitHubEnrichment()

        repos = builder.github_top_repos
        if not repos:
            return enrichment

        total_stars = 0
        total_forks = 0
        readme_scores: list[float] = []
        repo_quality_scores: list[float] = []
        all_languages: set[str] = set()
        all_topics: set[str] = set()

        for repo in repos:
            stars = repo.get("stars", 0)
            forks = repo.get("forks", 0)
            total_stars += stars
            total_forks += forks

            # README quality
            readme = repo.get("readme") or repo.get("description") or ""
            if readme:
                enrichment.repos_with_readme += 1
                readme_score = min(len(readme) / 500.0, 1.0) * 5  # Up to 5 points for length
                if len(readme) > 500:
                    enrichment.repos_with_long_readme += 1
                    readme_score += 2  # Bonus for long README
                # Check for structure (headers, code blocks, lists)
                if "##" in readme or "#" in readme:
                    readme_score += 1
                if "```" in readme:
                    readme_score += 1
                if "- " in readme or "* " in readme:
                    readme_score += 1
                readme_scores.append(min(readme_score, 10.0))

            # Repo quality score (based on stars + forks)
            quality = min(stars * 0.1, 5) + min(forks * 0.2, 3) + (1 if repo.get("description") else 0)
            repo_quality_scores.append(min(quality, 10.0))

            # Languages and topics
            lang = repo.get("language")
            if lang:
                all_languages.add(lang.lower())
            for topic in repo.get("topics", []):
                all_topics.add(topic.lower())

            # Original repos (has description or README = likely original, not a fork)
            if repo.get("description") or readme:
                enrichment.original_repos += 1

        enrichment.total_stars = total_stars
        enrichment.total_forks = total_forks
        enrichment.languages = list(all_languages)
        enrichment.topics = list(all_topics)

        # Estimate commits in last 90 days from total commits
        # This is an approximation since GitHub GraphQL gives yearly totals
        total_commits = builder.github_total_commits
        enrichment.commits_last_90d = max(0, int(total_commits * 90 / 365))
        enrichment.has_recent_activity = total_commits > 0

        # Average scores
        if readme_scores:
            enrichment.readme_quality_score = sum(readme_scores) / len(readme_scores)
        if repo_quality_scores:
            enrichment.avg_repo_quality = sum(repo_quality_scores) / len(repo_quality_scores)

        return enrichment

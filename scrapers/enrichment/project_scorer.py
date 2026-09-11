"""Project quality scorer.

Scores individual projects based on stars, forks, README quality,
and originality. Used as input to the builder scoring engine.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ProjectScore:
    """Quality score for a single project."""

    project_name: str
    project_url: str
    score: float  # 0-10
    stars: int = 0
    forks: int = 0
    has_readme: bool = False
    has_description: bool = False
    is_original: bool = False


class ProjectScorer:
    """Score individual projects for quality signals."""

    def score_project(self, project: dict[str, Any]) -> ProjectScore:
        """Score a single project from its dict representation."""
        name = project.get("name", "Unknown")
        url = project.get("url", "")

        stars = project.get("stars", 0)
        forks = project.get("forks", 0)
        description = project.get("description")
        readme = project.get("readme")

        score = 0.0

        # Star-based scoring
        if stars >= 100:
            score += 5.0
        elif stars >= 50:
            score += 3.5
        elif stars >= 20:
            score += 2.5
        elif stars >= 10:
            score += 1.5
        elif stars >= 1:
            score += 0.5

        # Fork-based scoring
        score += min(forks * 0.2, 2.0)

        # README presence
        has_readme = bool(readme)
        if has_readme:
            score += 1.0
            if len(readme) > 500:
                score += 0.5

        # Description presence
        has_desc = bool(description)
        if has_desc:
            score += 0.5

        # Originality (not a fork — we approximate by checking for description/readme)
        is_original = has_desc or has_readme
        if is_original:
            score += 1.0

        # Cap at 10
        score = min(score, 10.0)

        return ProjectScore(
            project_name=name,
            project_url=url,
            score=score,
            stars=stars,
            forks=forks,
            has_readme=has_readme,
            has_description=has_desc,
            is_original=is_original,
        )

    def score_projects(self, projects: list[dict[str, Any]]) -> list[ProjectScore]:
        """Score a list of projects."""
        return [self.score_project(p) for p in projects]

"""Cross-platform identity merger.

Merges records from different sources that refer to the same person.
Primary matching key: GitHub username (most reliable cross-platform link).
Secondary keys: email, name + university, Twitter handle.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from scrapers.collectors.base import RawRecord
from scrapers.research_topics import canonicalize_topics, compute_research_impact
from scrapers.url_utils import normalize_url

logger = logging.getLogger(__name__)


@dataclass
class UnifiedBuilder:
    """A builder record merged from multiple sources."""

    # Identity
    name: str | None = None
    github_username: str | None = None
    email: str | None = None
    twitter_handle: str | None = None
    linkedin_url: str | None = None
    website_url: str | None = None

    # Profile
    bio: str | None = None
    location: str | None = None
    university: str | None = None
    degree_level: str | None = None
    research_topics: list[str] = field(default_factory=list)
    paper_count: int = 0
    total_citations: int = 0
    research_h_index: int = 0
    latest_paper_year: int | None = None
    recent_paper_count: int = 0
    research_impact_score: float = 0.0
    student_confidence: float = 0.0
    student_signals: list[str] = field(default_factory=list)

    # Commercialization signals (NIH/NSF grants, patents)
    grant_count: int = 0
    patent_count: int = 0
    funding_total: float = 0.0

    # GitHub stats
    github_followers: int = 0
    github_following: int = 0
    github_total_repos: int = 0
    github_total_commits: int = 0
    github_total_prs: int = 0
    github_top_repos: list[dict] = field(default_factory=list)

    # Projects
    projects: list[dict] = field(default_factory=list)

    # Sources
    source_platforms: list[str] = field(default_factory=list)
    source_urls: list[str] = field(default_factory=list)

    # Raw records for reference
    raw_records: list[RawRecord] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "github_username": self.github_username,
            "email": self.email,
            "twitter_handle": self.twitter_handle,
            "linkedin_url": self.linkedin_url,
            "website_url": self.website_url,
            "bio": self.bio,
            "location": self.location,
            "university": self.university,
            "degree_level": self.degree_level,
            "research_topics": self.research_topics,
            "paper_count": self.paper_count,
            "total_citations": self.total_citations,
            "research_h_index": self.research_h_index,
            "latest_paper_year": self.latest_paper_year,
            "recent_paper_count": self.recent_paper_count,
            "research_impact_score": self.research_impact_score,
            "grant_count": self.grant_count,
            "patent_count": self.patent_count,
            "funding_total": self.funding_total,
            "student_confidence": self.student_confidence,
            "student_signals": self.student_signals,
            "github_followers": self.github_followers,
            "github_following": self.github_following,
            "github_total_repos": self.github_total_repos,
            "github_total_commits": self.github_total_commits,
            "github_total_prs": self.github_total_prs,
            "github_top_repos": self.github_top_repos,
            "projects": self.projects,
            "source_platforms": self.source_platforms,
            "source_urls": self.source_urls,
        }


class IdentityMerger:
    """Merge raw records from multiple sources into unified builder profiles."""

    def merge(self, records: list[RawRecord]) -> list[UnifiedBuilder]:
        """Merge raw records into unified builder profiles."""
        # Group records by identity key
        groups: dict[str, list[RawRecord]] = defaultdict(list)

        for record in records:
            key = self._get_identity_key(record)
            groups[key].append(record)

        # Merge each group into a UnifiedBuilder
        builders: list[UnifiedBuilder] = []
        for key, group_records in groups.items():
            builder = self._merge_group(group_records)
            builders.append(builder)

        logger.info(
            f"IdentityMerger: {len(records)} records -> {len(builders)} unique builders"
        )
        return builders

    def _get_identity_key(self, record: RawRecord) -> str:
        """Generate a stable identity key for grouping.

        Priority: github_username > email > twitter > name+university > fallback
        """
        if record.github_username:
            return f"gh:{record.github_username.lower()}"

        if record.email:
            return f"email:{record.email.lower()}"

        if record.twitter_handle:
            return f"tw:{record.twitter_handle.lower()}"

        if record.name and record.university:
            return f"name:{record.name.lower()}:{record.university.lower()}"

        # Fallback: use project + source URL as a unique key
        # This means we can't merge this record with others, but we don't lose data
        return f"raw:{record.source_platform}:{record.source_url}:{record.name or 'unknown'}"

    def _merge_group(self, records: list[RawRecord]) -> UnifiedBuilder:
        """Merge a group of records that refer to the same person."""
        builder = UnifiedBuilder()
        fallback_paper_ids: set[str] = set()
        fallback_recent_paper_ids: set[str] = set()

        # Collect all values for each field and pick the best
        for record in records:
            # Identity: prefer non-null values, prefer GitHub-sourced data
            if not builder.name:
                builder.name = record.name
            elif record.name and len(record.name) > len(builder.name or ""):
                builder.name = record.name

            if not builder.github_username and record.github_username:
                builder.github_username = record.github_username

            if not builder.email and record.email:
                builder.email = record.email

            if not builder.twitter_handle and record.twitter_handle:
                builder.twitter_handle = record.twitter_handle

            if not builder.linkedin_url and record.linkedin_url:
                builder.linkedin_url = record.linkedin_url

            # Profile: prefer longer/more detailed values
            if not builder.bio:
                builder.bio = record.bio
            elif record.bio and len(record.bio) > len(builder.bio or ""):
                builder.bio = record.bio

            if not builder.location:
                builder.location = record.location

            if not builder.university and record.university:
                builder.university = record.university

            extra = record.extra or {}
            if not builder.degree_level and extra.get("degree_level"):
                builder.degree_level = extra["degree_level"]
            builder.research_topics.extend(extra.get("research_topics", []))
            builder.research_topics.extend(record.tech_stack)

            # Semantic Scholar uses s2_-prefixed keys; OpenAlex and other
            # collectors use the generic variants.
            s2_paper_count = int(
                extra.get("s2_paper_count") or extra.get("paper_count") or 0
            )
            builder.paper_count = max(builder.paper_count, s2_paper_count)
            builder.total_citations = max(
                builder.total_citations,
                int(extra.get("s2_citation_count") or extra.get("citation_count") or 0),
            )
            builder.research_h_index = max(
                builder.research_h_index,
                int(extra.get("s2_h_index") or extra.get("h_index") or 0),
            )
            paper_year = extra.get("latest_paper_year")
            if isinstance(paper_year, int):
                builder.latest_paper_year = max(
                    builder.latest_paper_year or paper_year, paper_year
                )
            recent_count = int(extra.get("recent_paper_count", 0) or 0)
            builder.recent_paper_count = max(builder.recent_paper_count, recent_count)

            # Commercialization signals are summed: collectors dedupe per
            # grant/patent, and cross-source sums count distinct awards.
            builder.grant_count += int(extra.get("grant_count", 0) or 0)
            builder.patent_count += int(extra.get("patent_count", 0) or 0)
            builder.funding_total += float(extra.get("funding_total", 0) or 0)
            paper_id = extra.get("paper_id") or record.source_url
            if s2_paper_count == 0 and record.source_platform in {
                "arxiv",
                "semantic_scholar",
                "openalex",
            }:
                fallback_paper_ids.add(paper_id)
                if recent_count:
                    fallback_recent_paper_ids.add(paper_id)

            # GitHub stats (from github collector records)
            if record.source_platform == "github":
                builder.github_followers = max(
                    builder.github_followers, extra.get("followers", 0)
                )
                builder.github_following = max(
                    builder.github_following, extra.get("following", 0)
                )
                builder.github_total_repos = max(
                    builder.github_total_repos, extra.get("total_repos", 0)
                )
                builder.github_total_commits = max(
                    builder.github_total_commits, extra.get("total_commits", 0)
                )
                builder.github_total_prs = max(
                    builder.github_total_prs, extra.get("total_prs", 0)
                )
                if extra.get("top_repos"):
                    # Merge repos, dedup by URL
                    existing_urls = {r["url"] for r in builder.github_top_repos if "url" in r}
                    for repo in extra["top_repos"]:
                        if repo.get("url") and repo["url"] not in existing_urls:
                            builder.github_top_repos.append(repo)
                            existing_urls.add(repo["url"])
                if extra.get("website_url") and not builder.website_url:
                    # GitHub stores bare domains; persist an absolute URL so
                    # dashboard links never resolve relative to the app.
                    builder.website_url = normalize_url(extra["website_url"])

            # Projects: collect from any source that has project info
            if record.project_name and record.project_url:
                project = {
                    "name": record.project_name,
                    "url": record.project_url,
                    "description": record.project_description,
                    "repo_url": record.repo_url,
                    "tech_stack": record.tech_stack,
                    "is_winner": record.project_winner,
                    "prize": record.project_prize,
                    "source_platform": record.source_platform,
                    "source_event": record.source_event,
                }
                # Dedup by URL
                existing_proj_urls = {p["url"] for p in builder.projects if p.get("url")}
                if project["url"] not in existing_proj_urls:
                    builder.projects.append(project)

            # Sources
            if record.source_platform not in builder.source_platforms:
                builder.source_platforms.append(record.source_platform)
            if record.source_url and record.source_url not in builder.source_urls:
                builder.source_urls.append(record.source_url)

            # Keep raw records for reference
            builder.raw_records.append(record)

        # Sort top repos by stars (descending)
        builder.github_top_repos.sort(key=lambda r: r.get("stars", 0), reverse=True)
        if builder.paper_count == 0:
            builder.paper_count = len(fallback_paper_ids)
        if builder.recent_paper_count == 0:
            builder.recent_paper_count = len(fallback_recent_paper_ids)
        builder.research_topics = canonicalize_topics(builder.research_topics)
        builder.research_impact_score = compute_research_impact(
            builder.paper_count,
            builder.total_citations,
            builder.research_h_index,
            builder.recent_paper_count,
        )

        return builder

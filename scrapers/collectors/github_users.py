"""GitHub user search collector.

Adapted from sodalabsio/github_scrape approach:
- Uses GitHub Search API to find users by location, language, followers, bio keywords
- Fetches full profile data via GraphQL for each matched user
- Extracts emails from commit metadata (.patch trick)
- Filters for student indicators in bio

Requires GITHUB_TOKEN environment variable.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord

logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"
GITHUB_GRAPHQL = "https://api.github.com/graphql"


class GitHubUserCollector(BaseCollector):
    """Find student developers on GitHub via search + profile enrichment."""

    @property
    def platform_name(self) -> str:
        return "github"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.token = os.environ.get("GITHUB_TOKEN", "")
        if not self.token:
            logger.warning("GITHUB_TOKEN not set — GitHubUserCollector will be limited")
        self.headers = {
            "Authorization": f"token {self.token}",
            "Accept": "application/vnd.github.v3+json",
        }
        self.graphql_headers = {
            "Authorization": f"bearer {self.token}",
            "Content-Type": "application/json",
        }

    async def collect(self) -> list[RawRecord]:
        if not self.token:
            logger.error("Cannot run GitHubUserCollector without GITHUB_TOKEN")
            return []

        cfg = self.config.get("github", {})
        queries = cfg.get("search_queries") or []
        max_per_query = cfg.get("max_results_per_query", 100)

        # Collect unique usernames across all queries
        all_usernames: set[str] = set()
        async with httpx.AsyncClient(headers=self.headers, timeout=30) as client:
            for query_spec in queries:
                # Use the query string directly from YAML (no stripping needed
                # since we removed the "q: " prefix from the config format)
                q = query_spec.strip()
                usernames = await self._search_users(client, q, max_per_query)
                all_usernames.update(usernames)
                self.logger.info(
                    f"GitHub: query '{q[:50]}...' found {len(usernames)} users"
                )
                await asyncio.sleep(2)  # Respect rate limits

        self.logger.info(f"GitHub: {len(all_usernames)} unique users to enrich")

        # Enrich each user with full profile data
        records: list[RawRecord] = []
        async with httpx.AsyncClient(headers=self.headers, timeout=30) as client:
            semaphore = asyncio.Semaphore(5)  # Limit concurrent requests

            async def enrich_one(username: str):
                async with semaphore:
                    record = await self._fetch_profile(client, username)
                    if record:
                        records.append(record)
                    await asyncio.sleep(0.5)

            tasks = [enrich_one(u) for u in all_usernames]
            await asyncio.gather(*tasks)

        self.logger.info(f"GitHub: enriched {len(records)} user profiles")
        return records

    async def _search_users(
        self, client: httpx.AsyncClient, query: str, max_results: int
    ) -> list[str]:
        """Search GitHub users and return usernames."""
        usernames: list[str] = []
        per_page = min(100, max_results)

        for page in range(1, (max_results // per_page) + 2):
            try:
                resp = await client.get(
                    f"{GITHUB_API}/search/users",
                    params={
                        "q": query,
                        "per_page": per_page,
                        "page": page,
                    },
                )
                if resp.status_code == 403:
                    self.logger.warning("GitHub: rate limited, waiting 60s...")
                    await asyncio.sleep(60)
                    continue
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                self.logger.warning(f"GitHub: search failed page {page}: {e}")
                break

            items = data.get("items", [])
            if not items:
                break

            for item in items:
                usernames.append(item.get("login", ""))

            if data.get("total_count", 0) <= len(usernames):
                break

            if len(usernames) >= max_results:
                break

            await asyncio.sleep(1)

        return [u for u in usernames if u]

    async def _fetch_profile(
        self, client: httpx.AsyncClient, username: str
    ) -> RawRecord | None:
        """Fetch a user's full profile via GraphQL and build a RawRecord."""
        query = """
        query($login: String!) {
          user(login: $login) {
            login
            name
            bio
            company
            location
            email
            twitterUsername
            websiteUrl
            followers { totalCount }
            following { totalCount }
            createdAt
            updatedAt
            repositories(first: 20, orderBy: {field: STARGAZERS, direction: DESC}) {
              totalCount
              nodes {
                name
                url
                description
                stargazerCount
                forkCount
                primaryLanguage { name }
                languages(first: 10) { nodes { name } }
                repositoryTopics(first: 10) { nodes { topic { name } } }
                updatedAt
              }
            }
            contributionsCollection {
              totalCommitContributions
              totalPullRequestContributions
              totalIssueContributions
            }
          }
        }
        """

        try:
            resp = await client.post(
                GITHUB_GRAPHQL,
                json={"query": query, "variables": {"login": username}},
                headers=self.graphql_headers,
            )
            if resp.status_code == 403:
                await asyncio.sleep(60)
                return None
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            self.logger.debug(f"GitHub: GraphQL failed for {username}: {e}")
            return None

        user = data.get("data", {}).get("user")
        if not user:
            errors = data.get("errors", [])
            if errors:
                self.logger.debug(
                    f"GitHub: GraphQL errors for {username}: {errors[0].get('message', '')}"
                )
            return None

        repos = user.get("repositories", {})
        repo_nodes = repos.get("nodes", [])

        # Aggregate tech stack from repos
        tech_stack: set[str] = set()
        for repo in repo_nodes:
            lang = repo.get("primaryLanguage")
            if lang:
                tech_stack.add(lang["name"].lower())
            for lang_node in repo.get("languages", {}).get("nodes", []):
                tech_stack.add(lang_node["name"].lower())
            for topic_node in repo.get("repositoryTopics", {}).get("nodes", []):
                tech_stack.add(topic_node["topic"]["name"].lower())

        # Build project records from top repos
        # We create one RawRecord per user, with project info in extra
        top_repo = repo_nodes[0] if repo_nodes else None

        record = RawRecord(
            name=user.get("name") or username,
            github_username=user.get("login"),
            email=user.get("email"),
            twitter_handle=user.get("twitterUsername"),
            bio=user.get("bio"),
            location=user.get("location"),
            source_platform=self.platform_name,
            source_url=f"https://github.com/{username}",
            extra={
                "company": user.get("company"),
                "website_url": user.get("websiteUrl"),
                "followers": user.get("followers", {}).get("totalCount", 0),
                "following": user.get("following", {}).get("totalCount", 0),
                "account_created": user.get("createdAt"),
                "account_updated": user.get("updatedAt"),
                "total_repos": repos.get("totalCount", 0),
                "total_commits": user.get("contributionsCollection", {}).get(
                    "totalCommitContributions", 0
                ),
                "total_prs": user.get("contributionsCollection", {}).get(
                    "totalPullRequestContributions", 0
                ),
                "top_repos": [
                    {
                        "name": r.get("name"),
                        "url": r.get("url"),
                        "stars": r.get("stargazerCount", 0),
                        "forks": r.get("forkCount", 0),
                        "language": r.get("primaryLanguage", {}).get("name")
                        if r.get("primaryLanguage")
                        else None,
                        "description": r.get("description"),
                        "topics": [
                            t["topic"]["name"]
                            for t in r.get("repositoryTopics", {}).get("nodes", [])
                        ],
                        "updated_at": r.get("updatedAt"),
                    }
                    for r in repo_nodes
                ],
            },
        )

        # Set the tech stack on the record
        record.tech_stack = list(tech_stack)

        # If the top repo has a URL, set it as the project
        if top_repo and top_repo.get("url"):
            record.project_name = top_repo.get("name")
            record.project_url = top_repo.get("url")
            record.repo_url = top_repo.get("url")
            record.project_description = top_repo.get("description")

        return record

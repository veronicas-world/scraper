"""Resolve GitHub accounts for imported olympiad medalists.

The olympiad importer creates name-only builder rows. This walks those rows,
searches GitHub for each person, and attaches an account only when the
profile name clearly matches the medalist's name:

  - exact normalized name match, or
  - equal surnames and every other seed token has a prefix partner
    ("Ben Cullen" -> "Benjamin Cullen");

and never when two candidates are equally plausible or the login is already
claimed by another builder. Every decision is appended to a review CSV.

Matched builders get their profile facts (bio, company, followers, commit
total, repo languages) so the sector classifier and the formation backfill
can derive real signals from them.

The search API is rate limited, so the run processes tiers in medal-strength
order, self-throttles against the rateLimit budget, and checkpoints every
person to tmp/github_match_cache.json — killing and re-running resumes where
it left off.

Usage:
    python -m scrapers.olympiad_github_match
    python3 -m scrapers.olympiad_github_match --tiers A --limit 100
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from scrapers.research_topics import canonicalize_topics
from scrapers.storage.supabase_client import SupabaseStorage

load_dotenv()

logger = logging.getLogger(__name__)

CACHE_FILE = Path("tmp/github_match_cache.json")
REVIEW_FILE = Path("tmp/github_match_review.csv")

GITHUB_GRAPHQL = "https://api.github.com/graphql"
GITHUB_API = "https://api.github.com"

# Points per hour GitHub allows; keep a safety margin below 5000.
RATE_FLOOR = 300
RATE_PAUSE_SECONDS = 90
# Base pacing between person searches (~514 people/hour stays under budget).
SEARCH_DELAY_SECONDS = 7.0
REPO_DELAY_SECONDS = 0.55

# GitHub logins already owned by other builder rows; never attach these.
claimed: set[str] = set()

AWARD_RANK = {
    "perfect": 7, "winner": 6, "gold": 5, "silver": 4, "bronze": 3,
    "hm": 2, "finalist": 1, "team": 1, "camp": 1, "participant": 0, "": 0,
}


def norm_name(value: str | None) -> str:
    if not value:
        return ""
    text = value.strip().lower()
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def token_prefix_match(seed: str, profile: str) -> bool:
    """Every seed token must have a profile token that extends it."""
    seed_tokens = seed.split()
    profile_tokens = set(profile.split())
    if not seed_tokens or not profile_tokens:
        return False
    for token in seed_tokens:
        partners = [
            candidate
            for candidate in profile_tokens
            if (token.startswith(candidate) or candidate.startswith(token))
            and min(len(token), len(candidate)) >= 3
        ]
        if not partners:
            return False
    return True


def name_similarity(seed: str, profile: str) -> float:
    if not seed or not profile:
        return 0.0
    if seed == profile:
        return 1.0
    seed_tokens = seed.split()
    profile_tokens = profile.split()
    surnames_equal = bool(seed_tokens and profile_tokens) and (
        seed_tokens[-1] == profile_tokens[-1]
    )
    if not surnames_equal:
        return 0.0
    if token_prefix_match(seed, profile):
        return max(0.91, SequenceMatcher(None, seed, profile).ratio())
    ratio = SequenceMatcher(None, seed, profile).ratio()
    return ratio if ratio >= 0.92 else 0.0


class GitHubMatcher:
    def __init__(self) -> None:
        self.token = os.environ.get("GITHUB_TOKEN", "")
        if not self.token:
            raise SystemExit("GITHUB_TOKEN not set")
        self.client = httpx.Client(
            headers={
                "Authorization": f"bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "olympiad-github-match",
            },
            timeout=30,
        )
        self.rest = httpx.Client(
            headers={
                "Authorization": f"token {self.token}",
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "olympiad-github-match",
            },
            timeout=30,
        )
        self.rate_remaining: int | None = None
        self.claimed_logins: set[str] = set()

    def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict:
        for attempt in range(4):
            try:
                response = self.client.post(
                    GITHUB_GRAPHQL, json={"query": query, "variables": variables or {}}
                )
                if response.status_code == 403:
                    logger.warning("403 from GitHub; pausing %ss", RATE_PAUSE_SECONDS)
                    time.sleep(RATE_PAUSE_SECONDS)
                    continue
                response.raise_for_status()
                payload = response.json()
                if "errors" in payload:
                    logger.warning("GraphQL errors: %s", payload["errors"][:1])
                    return payload
                limit = payload.get("data", {}).get("rateLimit") or {}
                if limit.get("remaining") is not None:
                    self.rate_remaining = int(limit["remaining"])
                    if self.rate_remaining < RATE_FLOOR:
                        logger.info(
                            "Rate budget low (%s); pausing %ss",
                            self.rate_remaining,
                            RATE_PAUSE_SECONDS,
                        )
                        time.sleep(RATE_PAUSE_SECONDS)
                return payload
            except httpx.HTTPError as error:
                logger.warning("GraphQL transport error (%s), retrying", error)
                time.sleep(5 * (attempt + 1))
        logger.error("GraphQL request failed after retries")
        return {"data": None}

    def search_user(self, name: str) -> list[dict[str, Any]]:
        """GitHub user search restricted to profile-name matches."""
        query = """
        query($q: String!) {
          search(query: $q, type: USER, first: 8) {
            edges { node { ... on User {
              login
              name
              bio
              company
              location
              followers { totalCount }
            } } }
          }
          rateLimit { remaining }
        }
        """
        payload = self.graphql(query, {"q": f'"{name}" in:name'})
        edges = ((payload.get("data") or {}).get("search") or {}).get("edges") or []
        candidates = []
        for edge in edges:
            node = edge.get("node") or {}
            if node.get("login"):
                candidates.append(node)
        return candidates

    def fetch_profiles(self, logins: list[str]) -> dict[str, dict[str, Any]]:
        """Batched user lookup: bio, company, followers, commit totals."""
        profiles: dict[str, dict[str, Any]] = {}
        for i in range(0, len(logins), 25):
            batch = logins[i : i + 25]
            aliases = " ".join(
                f'u{j}: user(login: "{login}") {{ login name bio company '
                f"location followers {{ totalCount }} "
                f"contributionsCollection {{ totalCommitContributions }} }}"
                for j, login in enumerate(batch)
            )
            payload = self.graphql(
                "query {" + aliases + " rateLimit { remaining }}"
            )
            data = payload.get("data") or {}
            for j, login in enumerate(batch):
                node = data.get(f"u{j}")
                if node and node.get("login"):
                    profiles[node["login"]] = node
        return profiles

    def fetch_repo_languages(self, login: str) -> tuple[int, list[str]]:
        """Non-fork repo count plus repo languages from the REST API."""
        languages: set[str] = set()
        non_fork = 0
        try:
            response = self.rest.get(
                f"{GITHUB_API}/users/{login}/repos",
                params={"sort": "pushed", "per_page": 30},
            )
            if response.status_code != 200:
                return 0, []
            for repo in response.json():
                if repo.get("fork"):
                    continue
                non_fork += 1
                language = repo.get("language")
                if language:
                    languages.add(language.lower())
                for topic in repo.get("topics") or []:
                    languages.add(topic.lower())
            time.sleep(REPO_DELAY_SECONDS)
        except httpx.HTTPError as error:
            logger.warning("repo fetch failed for %s: %s", login, error)
        return non_fork, sorted(languages)


def load_pending(storage: SupabaseStorage) -> list[dict[str, Any]]:
    """Olympiad builders without a GitHub account, strongest medals first."""
    pending: list[dict[str, Any]] = []
    for page in storage.iter_builder_name_index():
        ids = [row["id"] for row in page]
        details: dict[str, list[dict[str, Any]]] = {}
        # One signals pass for medals; projects pass keeps sector hints fresh.
        for i in range(0, len(ids), 200):
            batch = ids[i : i + 200]
            rows = (
                storage._client.table("company_formation_signals")
                .select("builder_id,signal_type,evidence,metadata")
                .eq("signal_type", "olympiad_medal")
                .in_("builder_id", batch)
                .execute()
            ).data or []
            for row in rows:
                details.setdefault(row["builder_id"], []).append(row)
        for row in page:
            platforms = row.get("source_platforms") or []
            if "olympiad" not in platforms or row.get("github_username"):
                continue
            medals = details.get(row["id"], [])
            if not medals:
                continue
            # best award rank across medals
            best = 0
            competitions: set[str] = set()
            for medal in medals:
                award = (medal.get("evidence") or "").split("(")[0].strip()
                for word in award.split():
                    ranked = AWARD_RANK.get(word.lower(), -1)
                    if ranked >= 0 and ranked > best:
                        best = ranked
                competitions.add((medal.get("evidence") or "").split()[0])
            pending.append(
                {
                    "id": row["id"],
                    "name": row.get("name"),
                    "tier": (medals[0].get("metadata") or {}).get("tier") or "A",
                    "medal_rank": best,
                    "competitions": len(competitions),
                }
            )
    pending.sort(key=lambda r: (r["tier"], -r["medal_rank"], -r["competitions"]))
    return pending


def run(tiers: tuple[str, ...] = ("A", "B"), limit: int | None = None) -> dict:
    storage = SupabaseStorage()
    if not storage.is_connected:
        logger.error("Supabase is not configured")
        return {"status": "skipped"}

    pending = [
        row for row in load_pending(storage) if row["tier"] in tiers
    ]
    if limit is not None:
        pending = pending[:limit]
    logger.info("Resolving GitHub for %s medalists", len(pending))

    cache: dict[str, dict[str, Any]] = {}
    if CACHE_FILE.exists():
        cache = json.loads(CACHE_FILE.read_text())

    # Never attach a login that another builder already owns.
    for page in storage.iter_builder_name_index():
        for row in page:
            login = (row.get("github_username") or "").strip().lower()
            if login:
                claimed.add(login)
    matcher = GitHubMatcher()
    # Attachments claimed earlier in this run also count.
    claimed_local: set[str] = set()

    review_exists = REVIEW_FILE.exists()
    review = REVIEW_FILE.open("a", newline="")
    review_writer = csv.writer(review)
    if not review_exists:
        review_writer.writerow(
            ["tier", "name", "decision", "login", "profile_name", "similarity", "followers"]
        )

    matched = 0
    ambiguous = 0
    unresolved = 0
    written = 0
    updates: list[tuple[str, dict[str, Any]]] = []

    def flush_updates(force: bool = False) -> None:
        nonlocal written, updates
        if updates and (force or len(updates) >= 25):
            for builder_id, fields in updates:
                storage.update_builder_partial(builder_id, fields)
            written += len(updates)
            updates = []

    try:
        for row in pending:
            name = (row.get("name") or "").strip()
            key = norm_name(name)
            if not key or not name:
                continue
            if key in cache:
                continue

            candidates = matcher.search_user(name)
            decision = "no_results"
            chosen = None
            scored: list[tuple[float, int, dict]] = []
            for candidate in candidates:
                login = (candidate.get("login") or "").lower()
                profile_name = norm_name(candidate.get("name"))
                if not profile_name:
                    continue
                if login in claimed or login in claimed_local:
                    continue
                similarity = name_similarity(key, profile_name)
                if similarity > 0:
                    followers = (
                        (candidate.get("followers") or {}).get("totalCount") or 0
                    )
                    scored.append((similarity, followers, candidate))
            scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
            if not scored:
                decision = "no_match"
                unresolved += 1
            elif len(scored) > 1 and (
                scored[0][0] - scored[1][0] < 0.005
                and abs(scored[0][1] - scored[1][1]) < 10
            ):
                decision = "ambiguous"
                ambiguous += 1
            else:
                similarity, _, chosen = scored[0]
                decision = "matched"
                matched += 1

            review_writer.writerow(
                [
                    row["tier"],
                    name,
                    decision,
                    chosen.get("login") if chosen else "",
                    chosen.get("name") if chosen else "",
                    round(scored[0][0], 3) if scored else "",
                    scored[0][1] if scored else "",
                ]
            )
            cache[key] = {
                "decision": decision,
                "login": chosen.get("login") if chosen else None,
            }

            if chosen:
                login = chosen["login"]
                profiles = matcher.fetch_profiles([login])
                profile = profiles.get(login) or {}
                non_fork, languages = matcher.fetch_repo_languages(login)
                commits = (
                    (profile.get("contributionsCollection") or {}).get(
                        "totalCommitContributions"
                    )
                    or 0
                )
                followers = (profile.get("followers") or {}).get("totalCount") or 0
                company = (profile.get("company") or "").strip() or None
                fields: dict[str, Any] = {
                    "github_username": login,
                    "bio": (profile.get("bio") or "").strip() or None,
                    "github_followers": followers,
                    "github_total_repos": non_fork,
                    "github_total_commits": commits,
                    "research_topics": canonicalize_topics(languages),
                }
                if company:
                    fields["current_organization"] = company
                    fields["current_organization_type"] = "company"
                    fields["current_organization_source"] = "github"
                    fields["current_organization_seen_at"] = None
                # source_platforms must merge with whatever the row has.
                platforms_page = (
                    storage._client.table("builders")
                    .select("source_platforms")
                    .eq("id", row["id"])
                    .single()
                    .execute()
                ).data or {}
                platforms = list(platforms_page.get("source_platforms") or [])
                if "github" not in platforms:
                    platforms.append("github")
                fields["source_platforms"] = platforms
                updates.append((row["id"], fields))
                claimed_local.add(login.lower())
                flush_updates()

            CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=0))
            time.sleep(SEARCH_DELAY_SECONDS)
    finally:
        flush_updates(force=True)
        review.close()

    summary = {
        "status": "success",
        "considered": len(pending),
        "matched": matched,
        "ambiguous": ambiguous,
        "unresolved": unresolved,
        "builders_updated": written,
        "cache_size": len(cache),
    }
    logger.info("GitHub match summary: %s", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Resolve GitHub accounts for imported olympiad medalists"
    )
    parser.add_argument("--tiers", default="A,B", help="Tiers to process (default A,B)")
    parser.add_argument("--limit", type=int, default=None, help="Max people this run")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    tiers = tuple(t.strip().upper() for t in args.tiers.split(",") if t.strip())
    run(tiers=tiers, limit=args.limit)


if __name__ == "__main__":
    main()

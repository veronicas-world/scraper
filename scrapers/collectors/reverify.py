"""Refresh current-position evidence for high-priority builder profiles.

This collector does not discover new people. It re-checks public profile
evidence already in the database:

* GitHub GraphQL refreshes the public company, bio, and location fields for
  the high-score/Guild shortlist, then rotates through the wider known
  GitHub population.
* OpenAlex author refreshes dated affiliations for builders linked from the
  lab roster graph.

The collector writes auditable freshness fields and daily affiliation
snapshots, but deliberately does not overwrite student_status, university, or
builder scores. Those remain source-ingestion decisions that require stronger
identity evidence.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.scoring.company_formation import (
    github_profile_signals,
    organization_affiliation_signals,
)
from scrapers.storage.supabase_client import SupabaseStorage

logger = logging.getLogger(__name__)

GITHUB_GRAPHQL = "https://api.github.com/graphql"
OPENALEX_API = "https://api.openalex.org"

STUDENT_MARKERS = re.compile(
    r"\b(student|undergrad(?:uate)?|ph\.?d|doctoral|doctorate|"
    r"master'?s?|graduate|postdoc|candidate|class of|studying)\b",
    re.IGNORECASE,
)
ACADEMIC_MARKERS = re.compile(
    r"\b(university|college|institute|school|laboratory|lab|research)\b",
    re.IGNORECASE,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _is_due(value: Any, stale_days: int) -> bool:
    checked_at = _parse_timestamp(value)
    return (
        checked_at is None
        or (_utc_now() - checked_at).total_seconds() >= stale_days * 86400
    )


def _institution_name(institution: dict[str, Any] | None) -> str | None:
    if not isinstance(institution, dict):
        return None
    name = institution.get("display_name")
    return str(name).strip() if name else None


def _institution_type(institution: dict[str, Any] | None) -> str | None:
    if not isinstance(institution, dict):
        return None
    value = institution.get("type")
    return str(value).strip() if value else None


class ReverifyCollector(BaseCollector):
    """Poll public profile evidence for the highest-value existing builders."""

    @property
    def platform_name(self) -> str:
        return "reverify"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.storage = SupabaseStorage()
        self.token = os.environ.get("GITHUB_TOKEN", "")
        self.email = (
            config.get("reverify", {}).get("openalex_email")
            or config.get("openalex", {}).get("email")
            or os.environ.get("OPENALEX_EMAIL", "")
        )
        self.skipped_reason: str | None = None
        self.run_stats: dict[str, Any] = {}

    async def collect(self) -> list[RawRecord]:
        if not self.storage.is_connected:
            self.skipped_reason = "Supabase is not configured"
            return []

        cfg = self.config.get("reverify", {})
        github_limit = int(cfg.get("max_github_profiles", 500))
        github_min_score = float(cfg.get("github_min_score", 40))
        github_stale_days = int(cfg.get("github_stale_days", 30))
        github_include_all = bool(cfg.get("github_include_all", True))
        openalex_limit = int(cfg.get("max_openalex_builders", 3000))
        openalex_stale_days = int(cfg.get("openalex_stale_days", 90))
        refreshed = self.storage.refresh_freshness(
            min(github_stale_days, openalex_stale_days)
        )
        if refreshed:
            logger.info("Reverify: marked %s aged profiles for review", refreshed)

        github_candidates = [
            row
            for row in self.storage.get_reverification_github_candidates(
                github_limit, github_min_score, github_include_all
            )
            if _is_due(row.get("last_github_checked_at"), github_stale_days)
        ]
        openalex_candidates = [
            row
            for row in self.storage.get_reverification_openalex_candidates(
                openalex_limit
            )
            if _is_due(row.get("last_openalex_checked_at"), openalex_stale_days)
        ]

        github_updates: list[dict[str, Any]] = []
        github_failures = 0
        if self.token and github_candidates:
            async with httpx.AsyncClient(timeout=45) as client:
                github_updates, github_failures = await self._poll_github(
                    client, github_candidates
                )
        elif github_candidates:
            logger.warning(
                "Reverify: GITHUB_TOKEN is missing; skipping GitHub lane"
            )
            github_failures = len(github_candidates)

        openalex_updates: list[dict[str, Any]] = []
        snapshots: list[dict[str, Any]] = []
        openalex_failures = 0
        openalex_no_evidence = 0
        if openalex_candidates:
            async with httpx.AsyncClient(timeout=45) as client:
                (
                    openalex_updates,
                    snapshots,
                    openalex_failures,
                    openalex_no_evidence,
                ) = await self._poll_openalex(client, openalex_candidates)

        update_rows = self._merge_updates(github_updates + openalex_updates)
        formation_signals: list[dict[str, Any]] = []
        for update in update_rows:
            for signal in update.pop("_formation_signals", []):
                formation_signals.append(
                    {"builder_id": update["id"], **signal}
                )
        builders_written = self.storage.upsert_builder_freshness(update_rows)
        formation_signals_written = (
            self.storage.upsert_company_formation_signals(formation_signals)
        )
        snapshots_written = self.storage.upsert_affiliation_snapshots(snapshots)

        found = len(github_candidates) + len(openalex_candidates)
        write_failures = max(0, len(update_rows) - builders_written)
        failed = github_failures + openalex_failures + write_failures
        successful = builders_written
        self.run_stats = {
            "records_found": found,
            "records_written": successful,
            "records_failed": failed,
            "metadata": {
                "github_candidates": len(github_candidates),
                "github_updated": len(github_updates),
                "github_failures": github_failures,
                "openalex_candidates": len(openalex_candidates),
                "openalex_updated": len(openalex_updates),
                "openalex_failures": openalex_failures,
                "openalex_no_evidence": openalex_no_evidence,
                "builders_written": builders_written,
                "builder_write_failures": write_failures,
                "formation_signals_found": len(formation_signals),
                "formation_signals_written": formation_signals_written,
                "snapshots_written": snapshots_written,
            },
        }
        logger.info(
            "Reverify: %s candidates, %s builder updates, %s failures, "
            "%s no-evidence responses",
            found,
            successful,
            failed,
            openalex_no_evidence,
        )
        return []

    async def _poll_github(
        self,
        client: httpx.AsyncClient,
        candidates: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], int]:
        query = """
        query($login: String!) {
          user(login: $login) {
            login
            bio
            company
            location
            email
            websiteUrl
            updatedAt
          }
        }
        """
        headers = {
            "Authorization": f"bearer {self.token}",
            "Content-Type": "application/json",
        }
        semaphore = asyncio.Semaphore(8)
        updates: list[dict[str, Any]] = []
        failures = 0

        async def fetch_one(candidate: dict[str, Any]) -> None:
            nonlocal failures
            async with semaphore:
                try:
                    response = await client.post(
                        GITHUB_GRAPHQL,
                        json={
                            "query": query,
                            "variables": {"login": candidate["github_username"]},
                        },
                        headers=headers,
                    )
                    response.raise_for_status()
                    payload = response.json()
                    user = (payload.get("data") or {}).get("user")
                    if not user or payload.get("errors"):
                        failures += 1
                        return
                    updates.append(
                        self._github_update(candidate, user, _utc_now())
                    )
                except Exception as exc:
                    failures += 1
                    logger.debug(
                        "Reverify: GitHub profile %s failed: %s",
                        candidate.get("github_username"),
                        exc,
                    )

        await asyncio.gather(*(fetch_one(row) for row in candidates))
        return updates, failures

    def _github_update(
        self,
        candidate: dict[str, Any],
        user: dict[str, Any],
        checked_at: datetime,
    ) -> dict[str, Any]:
        bio = (user.get("bio") or "").strip()
        company = (user.get("company") or "").strip() or None
        location = (user.get("location") or "").strip() or None
        evidence_parts: list[str] = []

        if STUDENT_MARKERS.search(bio):
            graduation_flag = "current_student"
            evidence_parts.append("GitHub bio contains a student marker")
        elif company and ACADEMIC_MARKERS.search(company):
            graduation_flag = "current_student"
            evidence_parts.append(f"GitHub organization: {company}")
        elif company:
            graduation_flag = "possibly_graduated"
            evidence_parts.append(f"GitHub company: {company}")
        else:
            graduation_flag = "unknown"
            evidence_parts.append("GitHub profile has no current company")

        update: dict[str, Any] = {
            "id": candidate["id"],
            "last_github_checked_at": checked_at.isoformat(),
            "last_reverified_at": checked_at.isoformat(),
            "needs_reverification": False,
            "current_organization": company,
            "current_organization_type": "academic" if company and ACADEMIC_MARKERS.search(company) else "company" if company else None,
            "current_organization_source": "github",
            "current_organization_seen_at": checked_at.isoformat(),
            "graduation_flag": graduation_flag,
            "graduation_evidence": "; ".join(evidence_parts),
        }
        if STUDENT_MARKERS.search(bio):
            update["last_student_evidence_at"] = checked_at.isoformat()
        update["_formation_signals"] = github_profile_signals(
            username=candidate.get("github_username"),
            bio=bio,
            company=company,
            website_url=user.get("websiteUrl"),
            observed_at=checked_at.isoformat(),
        )
        return update

    async def _poll_openalex(
        self,
        client: httpx.AsyncClient,
        candidates: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, int]:
        author_to_builders: dict[str, list[dict[str, Any]]] = {}
        for candidate in candidates:
            for author_id in candidate.get("openalex_author_ids", []):
                author_to_builders.setdefault(author_id, []).append(candidate)

        author_ids = list(author_to_builders)
        details: dict[str, dict[str, Any]] = {}
        failures = 0
        no_evidence = 0
        for i in range(0, len(author_ids), 50):
            batch = author_ids[i:i + 50]
            params = {
                "filter": f"id:{'|'.join(batch)}",
                "per-page": len(batch),
                "select": (
                    "id,display_name,last_known_institutions,affiliations,"
                    "updated_date,works_count,cited_by_count"
                ),
            }
            if self.email:
                params["mailto"] = self.email
            payload = await self._openalex_get_with_retries(client, params)
            if payload is None:
                failures += len(batch)
            else:
                for author in payload.get("results") or []:
                    short_id = (author.get("id") or "").rsplit("/", 1)[-1]
                    if short_id:
                        details[short_id] = author
            await asyncio.sleep(0.15)

        updates: list[dict[str, Any]] = []
        snapshots: list[dict[str, Any]] = []
        checked_at = _utc_now()
        for candidate in candidates:
            author_details = [
                (author_id, details[author_id])
                for author_id in candidate.get("openalex_author_ids", [])
                if author_id in details
            ]
            if not author_details:
                no_evidence += 1
                updates.append(self._openalex_checked_update(candidate, checked_at))
                snapshots.append(
                    self._openalex_no_evidence_snapshot(
                        candidate["openalex_author_ids"][0],
                        candidate["id"],
                        checked_at,
                    )
                )
                continue
            author_id, detail = self._choose_author_detail(author_details)
            institution, latest_year = self._current_institution(detail)
            if not institution:
                no_evidence += 1
                updates.append(self._openalex_checked_update(candidate, checked_at))
                snapshots.append(
                    self._openalex_no_evidence_snapshot(
                        author_id,
                        candidate["id"],
                        checked_at,
                        detail,
                    )
                )
                continue

            name = _institution_name(institution) or "Unknown institution"
            org_type = _institution_type(institution)
            degree = (candidate.get("degree_level") or "").lower()
            if latest_year is not None and latest_year < _utc_now().year - 2:
                graduation_flag = "possibly_graduated"
            elif degree in {"undergraduate", "masters", "phd", "postdoc"}:
                graduation_flag = "current_student"
            else:
                graduation_flag = "unknown"
            evidence = (
                f"OpenAlex affiliation last observed in {latest_year} at {name}"
                if latest_year
                else f"OpenAlex current institution: {name}"
            )

            updates.append({
                "id": candidate["id"],
                "openalex_author_id": author_id,
                "last_openalex_checked_at": checked_at.isoformat(),
                "last_reverified_at": checked_at.isoformat(),
                "needs_reverification": False,
                "current_organization": name,
                "current_organization_type": org_type,
                "current_organization_source": "openalex",
                "current_organization_seen_at": checked_at.isoformat(),
                "graduation_flag": graduation_flag,
                "graduation_evidence": evidence,
                "_formation_signals": organization_affiliation_signals(
                    organization=name,
                    organization_type=org_type,
                    source="OpenAlex",
                    source_url=f"https://openalex.org/{author_id}",
                    observed_at=checked_at.isoformat(),
                ),
                **(
                    {"last_student_evidence_at": checked_at.isoformat()}
                    if graduation_flag == "current_student"
                    else {}
                ),
            })
            snapshots.append({
                "builder_id": candidate["id"],
                "source": "openalex",
                "external_id": author_id,
                "observed_on": checked_at.date().isoformat(),
                "organization_name": name,
                "organization_type": org_type,
                "country_code": institution.get("country_code"),
                "years": self._years(detail),
                "evidence": {
                    "author_id": author_id,
                    "author_name": detail.get("display_name"),
                    "updated_date": detail.get("updated_date"),
                    "last_known_institutions": detail.get(
                        "last_known_institutions", []
                    ),
                    "affiliations": detail.get("affiliations", []),
                },
            })
        return updates, snapshots, failures, no_evidence

    def _openalex_checked_update(
        self, candidate: dict[str, Any], checked_at: datetime
    ) -> dict[str, Any]:
        """Record a successful empty author response without inventing a role."""
        return {
            "id": candidate["id"],
            "last_openalex_checked_at": checked_at.isoformat(),
            "last_reverified_at": checked_at.isoformat(),
            "needs_reverification": False,
        }

    def _openalex_no_evidence_snapshot(
        self,
        author_id: str,
        builder_id: str,
        checked_at: datetime,
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "builder_id": builder_id,
            "source": "openalex",
            "external_id": author_id,
            "observed_on": checked_at.date().isoformat(),
            "evidence": {
                "status": "no_affiliation_data",
                "author_id": author_id,
                "author_name": (detail or {}).get("display_name"),
                "updated_date": (detail or {}).get("updated_date"),
            },
        }

    async def _openalex_get_with_retries(
        self,
        client: httpx.AsyncClient,
        params: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Retry transient OpenAlex responses without retrying empty authors."""
        for attempt in range(4):
            try:
                response = await client.get(
                    f"{OPENALEX_API}/authors", params=params
                )
                if response.status_code == 200:
                    return response.json()
                if response.status_code not in {429, 500, 502, 503, 504}:
                    logger.warning(
                        "Reverify: OpenAlex returned %s: %s",
                        response.status_code,
                        response.text[:160],
                    )
                    return None
                wait = min(2 ** attempt, 12)
                logger.warning(
                    "Reverify: OpenAlex returned %s, retrying in %ss",
                    response.status_code,
                    wait,
                )
                await asyncio.sleep(wait)
            except httpx.HTTPError as exc:
                if attempt == 3:
                    logger.warning("Reverify: OpenAlex request failed: %s", exc)
                    return None
                await asyncio.sleep(min(2 ** attempt, 12))
        return None

    def _choose_author_detail(
        self, details: list[tuple[str, dict[str, Any]]]
    ) -> tuple[str, dict[str, Any]]:
        return max(
            details,
            key=lambda item: max(self._years(item[1]) or [0]),
        )

    def _years(self, detail: dict[str, Any]) -> list[int]:
        years: set[int] = set()
        for affiliation in detail.get("affiliations") or []:
            for year in affiliation.get("years") or []:
                if isinstance(year, int):
                    years.add(year)
        return sorted(years)

    def _current_institution(
        self, detail: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, int | None]:
        candidates: list[tuple[int, dict[str, Any]]] = []
        for affiliation in detail.get("affiliations") or []:
            institution = affiliation.get("institution")
            years = [year for year in affiliation.get("years") or [] if isinstance(year, int)]
            if institution and years:
                candidates.append((max(years), institution))
        if candidates:
            return max(candidates, key=lambda item: item[0])[1], max(
                candidates, key=lambda item: item[0]
            )[0]
        institutions = detail.get("last_known_institutions") or []
        return (institutions[0], None) if institutions else (None, None)

    def _merge_updates(
        self, updates: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Merge two lanes without losing positive evidence from either."""
        merged: dict[str, dict[str, Any]] = {}
        for update in updates:
            builder_id = update["id"]
            current = merged.setdefault(builder_id, {})
            # Both lanes can observe company evidence, so accumulate the
            # signals instead of letting the later lane overwrite them.
            signals = current.get("_formation_signals", []) + update.get(
                "_formation_signals", []
            )
            current.update(update)
            if signals:
                current["_formation_signals"] = signals
            if update.get("last_student_evidence_at"):
                current["last_student_evidence_at"] = update[
                    "last_student_evidence_at"
                ]
        return list(merged.values())

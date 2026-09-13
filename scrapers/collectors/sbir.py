"""SBIR/STTR collector via NIH RePORTER activity codes.

SBIR/STTR awards go to small businesses, not universities — they mark
research that has already become a company. NIH RePORTER exposes them
through activity codes (R41/R42 STTR, R43/R44 SBIR, U43/U44 SBIR
cooperative agreements), so this collector reuses that free API instead
of the key-gated SBIR.gov endpoint.

Scope note: awards are stored in the grants table (source "sbir") with
the company as the organization. No builder records are emitted — SBIR
PIs have no dedupe-safe identity key (no GitHub, email, or university),
so daily runs would create duplicate profiles. Founder identity linking
is a later matching job.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

API_BASE = "https://api.reporter.nih.gov/v2"

PHASE_BY_ACTIVITY = {
    "R43": "SBIR Phase I",
    "U43": "SBIR Phase I",
    "R44": "SBIR Phase II",
    "U44": "SBIR Phase II",
    "R41": "STTR Phase I",
    "R42": "STTR Phase II",
}

INCLUDE_FIELDS = [
    "ApplId",
    "ProjectTitle",
    "ActivityCode",
    "ContactPiName",
    "PrincipalInvestigators",
    "Organization",
    "AwardAmount",
    "FiscalYear",
    "ProjectStartDate",
    "ProjectEndDate",
    "Terms",
]


class SbirCollector(BaseCollector):
    """Collect SBIR/STTR awards (research that already became a company)."""

    @property
    def platform_name(self) -> str:
        return "sbir"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.collected_grants: list[dict] = []
        self._grant_ids: set[str] = set()

    async def collect(self) -> list[RawRecord]:
        cfg = self.config.get("sbir", {})
        activity_codes = cfg.get(
            "activity_codes", ["R41", "R42", "R43", "R44", "U43", "U44"]
        )
        fiscal_years = cfg.get("fiscal_years", [2025, 2026])
        max_pages = cfg.get("max_pages", 4)
        page_size = cfg.get("page_size", 500)

        async with httpx.AsyncClient(timeout=90) as client:
            for page in range(max_pages):
                data = await self._search(
                    client, activity_codes, fiscal_years, page * page_size, page_size
                )
                if not data:
                    break
                results = data.get("results") or []
                for project in results:
                    self._process_project(project)
                total = (data.get("meta") or {}).get("total", 0)
                logger.info(
                    f"SBIR: page {page + 1}, {len(self._grant_ids)} awards "
                    f"of {total} total"
                )
                if not results or (page + 1) * page_size >= total:
                    break
                await asyncio.sleep(0.5)

        logger.info(f"SBIR: {len(self._grant_ids)} awards collected")
        # Deliberately no identity records (see module docstring).
        return []

    async def _search(
        self,
        client: httpx.AsyncClient,
        activity_codes: list[str],
        fiscal_years: list[int],
        offset: int,
        limit: int,
    ) -> dict | None:
        body = {
            "criteria": {
                "activity_codes": activity_codes,
                "fiscal_years": fiscal_years,
            },
            "include_fields": INCLUDE_FIELDS,
            "offset": offset,
            "limit": limit,
            "sort_field": "fiscal_year",
            "sort_order": "desc",
        }
        max_retries = 4
        for attempt in range(max_retries):
            try:
                resp = await client.post(f"{API_BASE}/projects/search", json=body)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(min(5 * (2 ** attempt), 60))
                    continue
                logger.warning(
                    f"SBIR: search returned {resp.status_code}: {resp.text[:200]}"
                )
                return None
            except Exception as e:
                logger.warning(f"SBIR: request failed: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(5)
        logger.error("SBIR: exhausted retries")
        return None

    def _process_project(self, project: dict) -> None:
        appl_id = str(project.get("appl_id") or "")
        title = project.get("project_title") or ""
        if not appl_id or not title or appl_id in self._grant_ids:
            return

        org = project.get("organization") or {}
        company = (org.get("org_name") or "").strip()
        if (org.get("org_country") or "").upper() not in ("UNITED STATES", "CANADA", ""):
            return
        if not company:
            return
        company = re.sub(r"\s+", " ", company).title()

        activity = (project.get("activity_code") or "").upper()
        phase = PHASE_BY_ACTIVITY.get(activity, activity or "SBIR/STTR")

        pis = []
        for pi in project.get("principal_investigators") or []:
            full = re.sub(r"\s+", " ", (pi.get("full_name") or "")).strip()
            if full:
                pis.append({
                    "name": full,
                    "title": pi.get("title"),
                    "is_contact": bool(pi.get("is_contact_pi")),
                })
        if not pis:
            contact = project.get("contact_pi_name") or ""
            if "," in contact:
                last, first = contact.split(",", 1)
                full = re.sub(r"\s+", " ", f"{first} {last}").strip().title()
                if full:
                    pis.append({"name": full, "is_contact": True})

        terms_raw = project.get("terms") or ""
        topics = canonicalize_topics(
            re.split(r"><|<>", terms_raw.strip("<>")) + [phase],
            known_only=True,
        )

        self._grant_ids.add(appl_id)
        self.collected_grants.append({
            "source": "sbir",
            "external_id": appl_id,
            "title": title,
            "organization": company,
            "pi_names": pis,
            "award_amount": project.get("award_amount") or 0,
            "fiscal_year": project.get("fiscal_year"),
            "start_date": (project.get("project_start_date") or "")[:10] or None,
            "end_date": (project.get("project_end_date") or "")[:10] or None,
            "topics": topics,
            "url": f"https://reporter.nih.gov/project-details/{appl_id}",
        })

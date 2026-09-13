"""NIH RePORTER collector for federally funded researchers.

Uses the public NIH RePORTER API v2 (free, no auth). Grants are a strong
translation signal: a PI with active NIH funding at a university is often
one step from a spinout.

API docs: https://api.reporter.nih.gov/

Strategy:
1. Search projects by curated research terms (biotech-heavy), recent
   fiscal years only.
2. Keep projects at US/Canada organizations, canonicalizing org names
   against the shared university map.
3. Aggregate per-PI: grant count, total funding, topics, and PI title
   (e.g. RESEARCH FELLOW) as a role signal.
4. Store the grants themselves for provenance.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.collectors.semantic_scholar import UNIVERSITY_MAP
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

API_BASE = "https://api.reporter.nih.gov/v2"

DEFAULT_TERMS = [
    "machine learning",
    "protein design",
    "single-cell",
    "spatial transcriptomics",
    "CRISPR gene editing",
    "RNA therapeutics",
    "synthetic biology",
    "computational biology",
    "laboratory automation",
    "brain computer interface",
]

INCLUDE_FIELDS = [
    "ApplId",
    "ProjectTitle",
    "ContactPiName",
    "PrincipalInvestigators",
    "Organization",
    "AwardAmount",
    "FiscalYear",
    "ProjectStartDate",
    "ProjectEndDate",
    "Terms",
]

# US states + Canadian provinces, for org_country sanity checks
ALLOWED_COUNTRIES = {"UNITED STATES", "CANADA"}


class NIHReporterCollector(BaseCollector):
    """Collect funded researchers and grants from NIH RePORTER."""

    @property
    def platform_name(self) -> str:
        return "nih_reporter"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.collected_grants: list[dict] = []
        self._grant_ids: set[str] = set()
        # (normalized PI name, canonical org) -> aggregated signals
        self._pi_signals: dict[tuple[str, str], dict[str, Any]] = {}

    async def collect(self) -> list[RawRecord]:
        cfg = self.config.get("nih_reporter", {})
        terms = cfg.get("terms", DEFAULT_TERMS)
        fiscal_years = cfg.get("fiscal_years", [2025, 2026])
        max_pages = cfg.get("max_pages_per_term", 2)
        page_size = cfg.get("page_size", 500)

        async with httpx.AsyncClient(timeout=90) as client:
            for term in terms:
                for page in range(max_pages):
                    data = await self._search(
                        client, term, fiscal_years, page * page_size, page_size
                    )
                    if not data:
                        break
                    results = data.get("results") or []
                    for project in results:
                        self._process_project(project, term)
                    total = (data.get("meta") or {}).get("total", 0)
                    if not results or (page + 1) * page_size >= total:
                        break
                    await asyncio.sleep(0.5)
                logger.info(
                    f"NIH: term '{term}' processed, "
                    f"{len(self._grant_ids)} grants, "
                    f"{len(self._pi_signals)} PIs so far"
                )
                await asyncio.sleep(0.5)

        logger.info(
            f"NIH: {len(self._grant_ids)} grants at US/Canada orgs, "
            f"{len(self._pi_signals)} unique PIs"
        )
        return self._build_records()

    async def _search(
        self,
        client: httpx.AsyncClient,
        term: str,
        fiscal_years: list[int],
        offset: int,
        limit: int,
    ) -> dict | None:
        body = {
            "criteria": {
                "advanced_text_search": {
                    "operator": "or",
                    "search_field": "all",
                    "search_text": term,
                },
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
                    f"NIH: search '{term}' returned {resp.status_code}: "
                    f"{resp.text[:200]}"
                )
                return None
            except Exception as e:
                logger.warning(f"NIH: request failed for '{term}': {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(5)
        logger.error(f"NIH: exhausted retries for '{term}'")
        return None

    def _match_org(self, org: dict) -> str | None:
        """Canonicalize an NIH organization to a US/Canada university name."""
        if not isinstance(org, dict):
            return None
        if (org.get("org_country") or "").upper() not in ALLOWED_COUNTRIES:
            return None
        org_name = (org.get("org_name") or "").strip()
        if not org_name:
            return None
        lowered = org_name.lower()
        for keyword, canonical in UNIVERSITY_MAP:
            if keyword in lowered:
                return canonical
        # Keep unmatched US/Canada organizations with a cleaned-up name
        # rather than dropping the grant signal entirely.
        return re.sub(r"\s+", " ", org_name).title()

    def _process_project(self, project: dict, term: str) -> None:
        org = project.get("organization") or {}
        canonical_org = self._match_org(org)
        if not canonical_org:
            return

        appl_id = str(project.get("appl_id") or "")
        title = project.get("project_title") or ""
        if not appl_id or not title:
            return

        amount = project.get("award_amount") or 0
        terms_raw = project.get("terms") or ""
        # NIH thesaurus terms are extremely noisy — keep only curated topics
        topics = canonicalize_topics(
            re.split(r"><|<>", terms_raw.strip("<>")) + [term],
            known_only=True,
        )

        pis = []
        for pi in project.get("principal_investigators") or []:
            full = re.sub(r"\s+", " ", (pi.get("full_name") or "")).strip()
            if full:
                pis.append({
                    "name": full,
                    "title": pi.get("title"),
                    "is_contact": bool(pi.get("is_contact_pi")),
                })

        if appl_id not in self._grant_ids:
            self._grant_ids.add(appl_id)
            self.collected_grants.append({
                "source": "nih_reporter",
                "external_id": appl_id,
                "title": title,
                "organization": canonical_org,
                "pi_names": pis,
                "award_amount": amount,
                "fiscal_year": project.get("fiscal_year"),
                "start_date": (project.get("project_start_date") or "")[:10] or None,
                "end_date": (project.get("project_end_date") or "")[:10] or None,
                "topics": topics,
                "url": f"https://reporter.nih.gov/project-details/{appl_id}",
            })

        for pi in pis:
            key = (pi["name"].lower(), canonical_org.lower())
            signal = self._pi_signals.setdefault(key, {
                "name": pi["name"],
                "university": canonical_org,
                "titles": set(),
                "grant_ids": set(),
                "funding": 0.0,
                "topics": [],
                "grants": [],
            })
            if pi.get("title"):
                signal["titles"].add(pi["title"])
            if appl_id not in signal["grant_ids"]:
                signal["grant_ids"].add(appl_id)
                signal["funding"] += amount
                signal["grants"].append(title)
            signal["topics"].extend(topics)

    def _build_records(self) -> list[RawRecord]:
        records: list[RawRecord] = []
        for signal in self._pi_signals.values():
            grant_count = len(signal["grant_ids"])
            funding = signal["funding"]
            titles = {t.lower() for t in signal["titles"]}
            role = (
                "PhD student"
                if titles & {"graduate student", "predoctoral fellow"}
                else "Research fellow"
                if titles & {"research fellow", "postdoctoral fellow"}
                else "Principal Investigator"
            )

            bio_parts = [f"{role} at {signal['university']}"]
            bio_parts.append(
                f"{grant_count} active NIH grant{'s' if grant_count != 1 else ''}"
            )
            if funding:
                bio_parts.append(f"${funding:,.0f} funding")

            record = RawRecord(
                name=signal["name"],
                university=signal["university"],
                bio=" | ".join(bio_parts),
                source_platform=self.platform_name,
                source_url=(
                    "https://reporter.nih.gov/search/?piName="
                    + re.sub(r"\s+", "%20", signal["name"])
                ),
                extra={
                    "research_topics": canonicalize_topics(signal["topics"]),
                    "grant_count": grant_count,
                    "funding_total": funding,
                    "grant_titles": signal["grants"][:5],
                    "nih_pi_titles": sorted(signal["titles"]),
                },
            )
            record.project_name = f"NIH grants ({grant_count} active)"
            record.project_description = " | ".join(bio_parts[1:])
            record.project_url = (
                f"https://reporter.nih.gov/project-details/"
                f"{sorted(signal['grant_ids'])[0]}"
            )
            records.append(record)
        return records

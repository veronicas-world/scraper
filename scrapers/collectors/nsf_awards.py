"""NSF award collector for commercialization programs (I-Corps, PFI).

Uses the public NSF Award Search API (free, no auth). I-Corps teams and
Partnerships for Innovation (PFI) awards are explicit university
commercialization signals: these researchers are already exploring
whether their work can become a company.

API docs: https://www.research.gov/awardapi-service/v1/awards.json

The API has no keyword search on titles, so the collector queries recent
awards per target university (awardeeName is a contains-match) and filters
client-side for translation programs.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

API_BASE = "https://www.research.gov/awardapi-service/v1"

# Title / funded-program fragments that mark explicit translation programs
DEFAULT_PROGRAM_KEYWORDS = ["i-corps", "partnerships for innovation"]


class NSFAwardCollector(BaseCollector):
    """Collect I-Corps / PFI award PIs from the NSF award API."""

    @property
    def platform_name(self) -> str:
        return "nsf_awards"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.collected_grants: list[dict] = []
        self._grant_ids: set[str] = set()
        self._pi_signals: dict[tuple[str, str], dict[str, Any]] = {}

    async def collect(self) -> list[RawRecord]:
        cfg = self.config.get("nsf_awards", {})
        # [{query: "Stanford", name: "Stanford University"}, ...]
        universities = cfg.get("university_queries", [])
        if not universities:
            logger.warning("NSF: no university_queries configured, skipping")
            return []
        keywords = [
            k.lower() for k in cfg.get("program_keywords", DEFAULT_PROGRAM_KEYWORDS)
        ]
        days_back = cfg.get("days_back", 365)
        max_pages = cfg.get("max_pages_per_university", 4)
        rpp = 50

        date_end = datetime.now()
        date_start = date_end - timedelta(days=days_back)
        date_params = (
            f"dateStart={date_start.strftime('%m/%d/%Y')}"
            f"&dateEnd={date_end.strftime('%m/%d/%Y')}"
        )

        async with httpx.AsyncClient(timeout=60) as client:
            for uni in universities:
                query = uni.get("query")
                canonical = uni.get("name")
                if not query or not canonical:
                    continue
                matched = 0
                for page in range(max_pages):
                    offset = 1 + page * rpp
                    url = (
                        f"{API_BASE}/awards.json?awardeeName={query}"
                        f"&{date_params}&offset={offset}&rpp={rpp}"
                    )
                    data = await self._api_get(client, url)
                    if not data:
                        break
                    response = data.get("response") or {}
                    awards = response.get("award") or []
                    for award in awards:
                        if self._is_translation_award(award, keywords):
                            # Guard against contains-match false positives
                            awardee = (award.get("awardeeName") or "").lower()
                            if query.lower() not in awardee:
                                continue
                            self._process_award(award, canonical)
                            matched += 1
                    total = (response.get("metadata") or {}).get("totalCount", 0)
                    if not awards or offset + rpp > int(total):
                        break
                    await asyncio.sleep(0.4)
                if matched:
                    logger.info(f"NSF: {canonical}: {matched} translation awards")
                await asyncio.sleep(0.4)

        logger.info(
            f"NSF: {len(self._grant_ids)} translation awards, "
            f"{len(self._pi_signals)} PIs"
        )
        return self._build_records()

    async def _api_get(self, client: httpx.AsyncClient, url: str) -> dict | None:
        max_retries = 3
        for attempt in range(max_retries):
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(min(5 * (2 ** attempt), 30))
                    continue
                logger.warning(f"NSF: {url[:100]} returned {resp.status_code}")
                return None
            except Exception as e:
                logger.warning(f"NSF: request failed: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(5)
        return None

    def _is_translation_award(self, award: dict, keywords: list[str]) -> bool:
        haystack = " ".join([
            award.get("title") or "",
            award.get("fundProgramName") or "",
        ]).lower()
        return any(k in haystack for k in keywords)

    def _process_award(self, award: dict, canonical: str) -> None:
        award_id = str(award.get("id") or "")
        title = award.get("title") or ""
        if not award_id or not title:
            return

        try:
            amount = float(award.get("estimatedTotalAmt") or 0)
        except (TypeError, ValueError):
            amount = 0.0

        start_date = self._parse_date(award.get("startDate"))
        exp_date = self._parse_date(award.get("expDate"))
        topics = canonicalize_topics(
            [title, award.get("fundProgramName") or ""], known_only=True
        )

        pi_first = (award.get("piFirstName") or "").strip()
        pi_last = (award.get("piLastName") or "").strip()
        pi_name = f"{pi_first} {pi_last}".strip()
        pi_email = (award.get("piEmail") or "").strip() or None

        if award_id not in self._grant_ids:
            self._grant_ids.add(award_id)
            self.collected_grants.append({
                "source": "nsf",
                "external_id": award_id,
                "title": title,
                "organization": canonical,
                "pi_names": [{"name": pi_name, "is_contact": True}] if pi_name else [],
                "award_amount": amount,
                "fiscal_year": start_date.year if start_date else None,
                "start_date": start_date.isoformat() if start_date else None,
                "end_date": exp_date.isoformat() if exp_date else None,
                "topics": topics,
                "url": (
                    "https://www.nsf.gov/awardsearch/show-award"
                    f"?AWD_ID={award_id}"
                ),
            })

        if not pi_name:
            return
        key = (pi_name.lower(), canonical.lower())
        signal = self._pi_signals.setdefault(key, {
            "name": pi_name,
            "email": pi_email,
            "university": canonical,
            "grant_ids": set(),
            "funding": 0.0,
            "topics": [],
            "programs": set(),
        })
        if award_id not in signal["grant_ids"]:
            signal["grant_ids"].add(award_id)
            signal["funding"] += amount
        signal["topics"].extend(topics)
        program = (award.get("fundProgramName") or "").strip()
        if program:
            signal["programs"].add(program)

    def _parse_date(self, value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return datetime.strptime(value.strip(), "%m/%d/%Y")
        except ValueError:
            return None

    def _build_records(self) -> list[RawRecord]:
        records: list[RawRecord] = []
        for signal in self._pi_signals.values():
            grant_count = len(signal["grant_ids"])
            funding = signal["funding"]
            programs = ", ".join(sorted(signal["programs"])) or "NSF"

            bio_parts = [f"Researcher at {signal['university']}"]
            bio_parts.append(
                f"{grant_count} NSF commercialization award"
                f"{'s' if grant_count != 1 else ''} ({programs})"
            )
            if funding:
                bio_parts.append(f"${funding:,.0f} funding")

            record = RawRecord(
                name=signal["name"],
                email=signal["email"],
                university=signal["university"],
                bio=" | ".join(bio_parts),
                source_platform=self.platform_name,
                source_url="https://www.research.gov/awardapi-service/v1/awards.json",
                extra={
                    "research_topics": canonicalize_topics(signal["topics"]),
                    "grant_count": grant_count,
                    "funding_total": funding,
                    "nsf_programs": sorted(signal["programs"]),
                },
            )
            record.project_name = f"NSF {programs} award ({grant_count})"
            record.project_description = " | ".join(bio_parts[1:])
            record.project_url = (
                "https://www.nsf.gov/awardsearch/show-award"
                f"?AWD_ID={sorted(signal['grant_ids'])[0]}"
            )
            records.append(record)
        return records

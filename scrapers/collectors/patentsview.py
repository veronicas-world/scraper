"""PatentsView collector for university-assigned patents.

Uses the USPTO PatentsView search API. A free API key is required; set it
via the `patentsview.api_key` config key or the PATENTSVIEW_API_KEY env
var (register at https://patentsview.org/apis/purpose). Without a key the
collector skips cleanly and reports a "skipped" run so the health panel
shows the reason instead of an empty section.

A patent assigned to a university is a strong spinout signal: the
institution paid to protect the invention, and the inventors are often
the students who built it.

Strategy: query recent patents per target university (phrase match on the
assignee organization), keep the patent metadata, and emit one inventor
record per inventor.
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta
from typing import Any

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

API_BASE = "https://search.patentsview.org/api/v1/patent/"

FIELDS = [
    "patent_id",
    "patent_title",
    "patent_date",
    "assignees.assignee_organization",
    "inventors.inventor_name_first",
    "inventors.inventor_name_last",
]


class PatentsViewCollector(BaseCollector):
    """Collect university-assigned patents and their inventors."""

    @property
    def platform_name(self) -> str:
        return "patentsview"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        cfg = self.config.get("patentsview", {})
        self.api_key = cfg.get("api_key") or os.environ.get("PATENTSVIEW_API_KEY", "")
        self.skipped_reason: str | None = None
        self.collected_patents: list[dict] = []
        self._patent_ids: set[str] = set()
        self._inventor_signals: dict[tuple[str, str], dict[str, Any]] = {}

    async def collect(self) -> list[RawRecord]:
        cfg = self.config.get("patentsview", {})
        if not self.api_key:
            self.skipped_reason = "PATENTSVIEW_API_KEY not set"
            logger.warning(f"PatentsView: {self.skipped_reason}, skipping")
            return []

        universities = cfg.get("university_queries", [])
        if not universities:
            self.skipped_reason = "no university_queries configured"
            logger.warning(f"PatentsView: {self.skipped_reason}, skipping")
            return []

        days_back = cfg.get("days_back", 730)
        max_patents = cfg.get("max_patents_per_university", 100)
        from_date = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

        async with httpx.AsyncClient(timeout=60) as client:
            for uni in universities:
                query = uni.get("query")
                canonical = uni.get("name")
                if not query or not canonical:
                    continue
                body = {
                    "q": {
                        "_and": [
                            {"_gte": {"patent_date": from_date}},
                            {
                                "_text_phrase": {
                                    "assignees.assignee_organization": query
                                }
                            },
                        ]
                    },
                    "f": FIELDS,
                    "o": {"size": min(max_patents, 100)},
                    "s": [{"patent_date": "desc"}],
                }
                data = await self._api_post(client, body)
                if not data:
                    continue
                patents = data.get("patents") or []
                kept = 0
                for patent in patents:
                    kept += self._process_patent(patent, query, canonical)
                if kept:
                    logger.info(f"PatentsView: {canonical}: {kept} patents")
                await asyncio.sleep(0.5)

        logger.info(
            f"PatentsView: {len(self._patent_ids)} patents, "
            f"{len(self._inventor_signals)} inventors"
        )
        return self._build_records()

    async def _api_post(self, client: httpx.AsyncClient, body: dict) -> dict | None:
        max_retries = 3
        for attempt in range(max_retries):
            try:
                resp = await client.post(
                    API_BASE,
                    json=body,
                    headers={"X-Api-Key": self.api_key},
                )
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code == 403:
                    self.skipped_reason = "PatentsView API key rejected (403)"
                    logger.error(f"PatentsView: {self.skipped_reason}")
                    return None
                if resp.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(min(5 * (2 ** attempt), 60))
                    continue
                logger.warning(
                    f"PatentsView: returned {resp.status_code}: {resp.text[:200]}"
                )
                return None
            except Exception as e:
                logger.warning(f"PatentsView: request failed: {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(5)
        return None

    def _process_patent(self, patent: dict, query: str, canonical: str) -> int:
        patent_id = str(patent.get("patent_id") or "")
        title = patent.get("patent_title") or ""
        if not patent_id or not title or patent_id in self._patent_ids:
            return 0

        assignees = [
            a.get("assignee_organization")
            for a in (patent.get("assignees") or [])
            if a.get("assignee_organization")
        ]
        # Guard against phrase-match false positives
        if not any(query.lower() in a.lower() for a in assignees):
            return 0

        self._patent_ids.add(patent_id)
        inventors = [
            {
                "name": (
                    f"{i.get('inventor_name_first', '')} "
                    f"{i.get('inventor_name_last', '')}"
                ).strip()
            }
            for i in (patent.get("inventors") or [])
        ]
        inventors = [i for i in inventors if i["name"]]

        self.collected_patents.append({
            "patent_number": patent_id,
            "title": title,
            "assignee": canonical,
            "inventors": inventors,
            "patent_date": patent.get("patent_date") or None,
            "url": f"https://patentsview.org/patent/{patent_id}",
        })

        topics = canonicalize_topics([title], known_only=True)
        for inventor in inventors:
            key = (inventor["name"].lower(), canonical.lower())
            signal = self._inventor_signals.setdefault(key, {
                "name": inventor["name"],
                "university": canonical,
                "patent_ids": set(),
                "topics": [],
                "titles": [],
            })
            signal["patent_ids"].add(patent_id)
            signal["topics"].extend(topics)
            signal["titles"].append(title)
        return 1

    def _build_records(self) -> list[RawRecord]:
        records: list[RawRecord] = []
        for signal in self._inventor_signals.values():
            patent_count = len(signal["patent_ids"])
            bio = (
                f"Inventor at {signal['university']} | "
                f"{patent_count} university-assigned patent"
                f"{'s' if patent_count != 1 else ''}"
            )
            record = RawRecord(
                name=signal["name"],
                university=signal["university"],
                bio=bio,
                source_platform=self.platform_name,
                source_url="https://patentsview.org",
                extra={
                    "research_topics": canonicalize_topics(signal["topics"]),
                    "patent_count": patent_count,
                    "patent_titles": signal["titles"][:5],
                },
            )
            record.project_name = f"Patents ({patent_count} assigned)"
            record.project_description = signal["titles"][0] if signal["titles"] else None
            record.project_url = (
                f"https://patentsview.org/patent/{sorted(signal['patent_ids'])[0]}"
            )
            records.append(record)
        return records

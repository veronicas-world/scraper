"""USPTO Open Data Portal (ODP) bulk-data collector for university patents.

Replaces the retired PatentsView search API (search.patentsview.org), which is
migrating to ODP and is temporarily unavailable; previously-issued PatentsView
API keys are not accepted on ODP. Patent data now ships as ODP bulk datasets
served by the Bulk DataSets API:

    GET /api/v1/datasets/products/{productIdentifier}   product file listing
    GET /api/v1/datasets/products/files/{productIdentifier}/{fileName}
                                                        zipped table download

Both endpoints require an ODP API key passed as the ``X-API-KEY`` header.
The key comes from a USPTO.gov account linked to ID.me (steps on the ODP
"Getting Started" page) and is revealed at
https://data.uspto.gov/apikey/key-reveal. Set it as ``ODP_API_KEY`` in .env or
GitHub Actions secrets. Without a key this collector skips cleanly and
reports the reason on the health panel.

Products used:

    pvgpatdis   granted patents   g_patent, g_assignee_disambiguated, ...
    pvpgpubdis  pre-grant pubs    pg_published_application, ...

Each product file is a zip of TSVs. The collector downloads each needed
table once per release (cached by name + size, Range-resumable), streams the
rows, and keeps only patents whose assignee matches a target university. A
patent assigned to a university is a strong spinout signal: the institution
paid to protect the invention, and the inventors are often the students who
built it.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import httpx

from scrapers.collectors.base import BaseCollector, RawRecord
from scrapers.research_topics import canonicalize_topics

logger = logging.getLogger(__name__)

API_BASE = "https://api.uspto.gov"
PRODUCT_ENDPOINT = f"{API_BASE}/api/v1/datasets/products/{{product_identifier}}"
FILE_ENDPOINT = (
    f"{API_BASE}/api/v1/datasets/products/files/"
    "{{product_identifier}}/{{file_name}}"
)
API_KEY_HEADER = "X-API-KEY"
KEY_REGISTRATION_URL = "https://data.uspto.gov/apikey/key-reveal"

# Which table each product kind should use. The second entry is a synonym that
# appears in some data releases.
TABLE_ALIASES = {
    "patent": ("g_patent", "pg_published_application", "pg_application"),
    "assignee": ("assignee",),
    "inventor": ("inventor",),
}


def _pick_zip_member(zf: zipfile.ZipFile, keywords: tuple[str, ...]) -> str | None:
    """Choose the table member out of a product zip.

    Preferred files carry the table keyword (e.g. ``g_patent.tsv``); a zip
    that ships a single data file falls back to that file.
    """
    members = [
        name for name in zf.namelist() if not name.startswith("__MACOSX")
    ]
    if not members:
        return None
    lowered = [name.lower() for name in members]
    for keyword in keywords:
        for name, lower in zip(members, lowered):
            if keyword.lower() in lower:
                return name
    return members[0]


class UsptoOdpCollector(BaseCollector):
    """Collect university-assigned patents from ODP bulk datasets."""

    @property
    def platform_name(self) -> str:
        return "uspto_odp"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        cfg = self.config.get("uspto_odp", {})
        self.api_key = (
            cfg.get("api_key")
            or os.environ.get("ODP_API_KEY", "")
            or os.environ.get("USPTO_ODP_API_KEY", "")
        )
        self.skipped_reason: str | None = None
        self.run_stats: dict[str, Any] = {}
        self.collected_patents: list[dict[str, Any]] = []
        self._records: list[RawRecord] = []
        self._patent_numbers: set[str] = set()
        self._inventor_signals: dict[tuple[str, str], dict[str, Any]] = {}
        # Run accounting for source-run health metadata.
        self._counts: dict[str, int] = {
            "files_downloaded": 0,
            "files_reused": 0,
            "rows_assignee": 0,
            "rows_patent": 0,
            "rows_inventor": 0,
            "patents_matched": 0,
            "parse_failures": 0,
        }
        self._cache_dir = Path(cfg.get("cache_dir", "tmp/odp"))
        products = cfg.get("products", [])
        self.products = [
            {
                "product": p["product"] if isinstance(p, dict) else str(p),
                "kind": p.get("kind", "grant") if isinstance(p, dict) else "grant",
            }
            for p in products
        ]
        self.products = self.products or [
            {"product": "pvgpatdis", "kind": "grant"},
            {"product": "pvpgpubdis", "kind": "pregrant"},
        ]
        years_back = int(cfg.get("years_back", 10) or 10)
        self.year_cutoff = datetime.now().year - years_back

        universities: list[dict[str, str]] = list(cfg.get("university_queries", []))
        universities.extend(cfg.get("canadian_university_queries", []))
        self.universities = [
            {"query": u["query"].lower(), "name": u["name"]}
            for u in universities
            if u.get("query") and u.get("name")
        ]

    async def collect(self) -> list[RawRecord]:
        if not self.api_key:
            self.skipped_reason = (
                "ODP_API_KEY not set; obtain it at "
                f"{KEY_REGISTRATION_URL} (USPTO.gov + ID.me required)"
            )
            logger.warning(f"USPTO ODP: {self.skipped_reason}, skipping")
            return []
        if not self.universities:
            self.skipped_reason = "no university_queries configured"
            logger.warning(f"USPTO ODP: {self.skipped_reason}, skipping")
            return []

        self._cache_dir.mkdir(parents=True, exist_ok=True)

        # Phase 1: assignee tables -> target patent ids per product.
        assignee_targets: dict[str, dict[str, str]] = {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(900, connect=60)) as client:
            for product in self.products:
                identifier = product["product"]
                kind = product["kind"]
                meta = await self._fetch_product_meta(client, identifier)
                if meta is None:
                    self._counts["parse_failures"] += 1
                    continue
                files = {
                    (f.get("fileName") or ""): f
                    for f in (
                        (meta.get("productFileBag") or {}).get("fileDataBag") or []
                    )
                }
                assignee_path = await self._download_table(
                    client, identifier, files, TABLE_ALIASES["assignee"]
                )
                if not assignee_path:
                    logger.warning(
                        "USPTO ODP: %s has no assignee table", identifier
                    )
                    continue
                targets = self._scan_assignees(assignee_path, kind)
                if not targets:
                    logger.warning(
                        "USPTO ODP: %s produced no university-assigned patents",
                        identifier,
                    )
                    continue
                assignee_targets[kind] = targets

                patent_path = await self._download_table(
                    client, identifier, files, TABLE_ALIASES["patent"]
                )
                inventor_path = await self._download_table(
                    client, identifier, files, TABLE_ALIASES["inventor"]
                )
                patents = self._scan_patents(patent_path, targets, kind)
                if not patents:
                    logger.warning(
                        "USPTO ODP: %s patent table matched no target rows",
                        identifier,
                    )
                    continue
                self._counts["patents_matched"] += len(patents)
                inventors = {}
                if inventor_path:
                    inventors = self._scan_inventors(
                        inventor_path, set(patents.keys()), kind
                    )
                self._assemble(patents, inventors)

        self._records = self._build_records()
        self.run_stats = {
            "records_found": len(self._records),
            "records_written": len(self._records),
            "records_failed": 0,
            "metadata": {
                "patents_collected": len(self.collected_patents),
                "products": [p["product"] for p in self.products],
                **{str(k): v for k, v in self._counts.items()},
            },
        }
        logger.info(
            "USPTO ODP: %s patents, %s inventors, metadata=%s",
            len(self._patent_numbers),
            len(self._inventor_signals),
            self._counts,
        )
        return self._records

    # ------------------------- downloads -------------------------

    async def _fetch_product_meta(
        self, client: httpx.AsyncClient, identifier: str
    ) -> dict | None:
        """Return the bulk product descriptor for one dataset."""
        for attempt in range(3):
            try:
                resp = await client.get(
                    PRODUCT_ENDPOINT.format(product_identifier=identifier),
                    headers={API_KEY_HEADER: self.api_key},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    bag = data.get("bulkDataProductBag") or []
                    return bag[0] if bag else None
                if resp.status_code in (401, 403):
                    self.skipped_reason = (
                        f"ODP API key rejected ({resp.status_code}) for "
                        f"{identifier}; re-check the key at {KEY_REGISTRATION_URL}"
                    )
                    logger.error(f"USPTO ODP: {self.skipped_reason}")
                    return None
                if resp.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(min(5 * (2 ** attempt), 60))
                    continue
                logger.warning(
                    "USPTO ODP: product %s returned %s: %s",
                    identifier,
                    resp.status_code,
                    resp.text[:200],
                )
                return None
            except Exception as e:
                logger.warning(f"USPTO ODP: product fetch failed: {e}")
                if attempt < 2:
                    await asyncio.sleep(5)
        return None

    async def _download_table(
        self,
        client: httpx.AsyncClient,
        identifier: str,
        files: dict[str, dict[str, Any]],
        keywords: tuple[str, ...],
    ) -> Path | None:
        """Download (or reuse) the zip for a table; return its local path."""
        matches = [
            entry for name, entry in files.items()
            if any(keyword.lower() in name.lower() for keyword in keywords)
        ]
        if not matches:
            logger.warning(
                "USPTO ODP: %s has no file matching %s", identifier, keywords
            )
            return None
        kept = None
        for entry in matches:
            path = self._cache_dir / entry.get("fileName", "unknown.zip")
            ok = await self._download_file(client, identifier, entry, path)
            kept = path if ok and kept is None else kept
        return kept

    async def _download_file(
        self,
        client: httpx.AsyncClient,
        identifier: str,
        entry: dict[str, Any],
        dest: Path,
    ) -> bool:
        """Resumable, size-checked download of one bulk file."""
        file_name = entry.get("fileName") or dest.name
        expected = int(entry.get("fileSize") or 0)
        if dest.exists():
            if expected and dest.stat().st_size >= expected:
                self._counts["files_reused"] += 1
                logger.info("USPTO ODP: reusing cached %s", file_name)
                return True
            # Partial or updated file; resume below.

        url = entry.get("fileDownloadURI") or FILE_ENDPOINT.format(
            product_identifier=identifier, file_name=file_name
        )
        resume_at = dest.stat().st_size if dest.exists() else 0
        headers = {API_KEY_HEADER: self.api_key}
        if resume_at:
            headers["Range"] = f"bytes={resume_at}-"
        for attempt in range(3):
            try:
                async with client.stream("GET", url, headers=headers) as resp:
                    if resp.status_code == 416 and resume_at:
                        # File is already complete despite the size mismatch.
                        logger.warning(
                            "USPTO ODP: %s already complete (%s bytes)",
                            file_name,
                            resume_at,
                        )
                        return True
                    if resp.status_code == 206 and resume_at:
                        mode = "ab"
                    elif resp.status_code == 200:
                        resume_at = 0
                        mode = "wb"
                    elif resp.status_code in (401, 403):
                        self.skipped_reason = (
                            f"ODP API key rejected ({resp.status_code}) "
                            f"downloading {file_name}"
                        )
                        logger.error(f"USPTO ODP: {self.skipped_reason}")
                        return False
                    elif resp.status_code in (429, 500, 502, 503, 504):
                        await asyncio.sleep(min(10 * (2 ** attempt), 60))
                        continue
                    else:
                        logger.warning(
                            "USPTO ODP: download %s returned %s",
                            file_name,
                            resp.status_code,
                        )
                        return False
                    with open(dest, mode) as out:
                        async for chunk in resp.aiter_bytes():
                            out.write(chunk)
                self._counts["files_downloaded"] += 1
                logger.info(
                    "USPTO ODP: downloaded %s (%s bytes)",
                    file_name,
                    dest.stat().st_size,
                )
                return True
            except Exception as e:
                logger.warning(f"USPTO ODP: download {file_name} failed: {e}")
                if attempt < 2:
                    await asyncio.sleep(5)
        return False

    # ------------------------- parsing -------------------------

    def _iter_tsv_rows(self, path: Path, kind: str) -> Iterable[tuple[list[str], list[str]]]:
        """Stream (row, header) pairs from the table zip."""
        keywords = TABLE_ALIASES["patent"]
        try:
            with zipfile.ZipFile(path) as zf:
                member = _pick_zip_member(zf, keywords)
                if member is None:
                    self._counts["parse_failures"] += 1
                    logger.warning("USPTO ODP: empty zip %s", path.name)
                    return
                with zf.open(member, "r") as fh:
                    text = io.TextIOWrapper(
                        fh, encoding="utf-8", errors="replace"
                    )
                    reader = csv.reader(text, delimiter="\t")
                    header = next(reader, None)
                    if not header:
                        return
                    for row in reader:
                        yield row, header
        except (zipfile.BadZipFile, OSError) as e:
            self._counts["parse_failures"] += 1
            logger.error(f"USPTO ODP: failed to read {path.name}: {e}")

    @staticmethod
    def _col(row: list[str], header: list[str], aliases: tuple[str, ...]) -> str:
        """First non-empty cell among candidate column names."""
        for alias in aliases:
            if alias in header:
                idx = header.index(alias)
                if idx < len(row) and row[idx]:
                    return row[idx].strip()
        return ""

    def _scan_assignees(self, path: Path, kind: str) -> dict[str, str]:
        """patent id -> canonical university for university-assigned patents."""
        targets: dict[str, str] = {}
        for row, header in self._iter_tsv_rows(path, kind):
            self._counts["rows_assignee"] += 1
            organization = self._col(
                row, header, ("assignee_organization", "assignee_name_first")
            )
            if not organization:
                continue
            org_lower = organization.lower()
            patent_id = self._col(
                row, header, ("patent_id", "publication_number", "application_number")
            )
            if not patent_id:
                continue
            canonical = None
            for uni in self.universities:
                if uni["query"] in org_lower:
                    canonical = uni["name"]
                    break
            if canonical is not None:
                targets.setdefault(patent_id, canonical)
        return targets

    def _scan_patents(
        self,
        path: Path | None,
        targets: dict[str, str],
        kind: str,
    ) -> dict[str, dict[str, Any]]:
        """Keep patent rows whose id belongs to a target university."""
        if path is None:
            return {}
        patents: dict[str, dict[str, Any]] = {}
        for row, header in self._iter_tsv_rows(path, kind):
            self._counts["rows_patent"] += 1
            patent_id = self._col(
                row, header, ("patent_id", "publication_number", "application_number")
            )
            if not patent_id or patent_id not in targets:
                continue
            number = self._col(
                row, header, ("patent_number", "publication_number")
            )
            title = self._col(
                row,
                header,
                (
                    "patent_title",
                    "publication_title",
                    "inventionTitle",
                    "patent_title_text",
                ),
            )
            date = self._col(
                row, header, ("patent_date", "publication_date", "grant_date", "filing_date")
            )
            if not number or not title:
                continue
            if date:
                try:
                    if int(str(date)[:4]) < self.year_cutoff:
                        continue
                except ValueError:
                    pass
            patents[patent_id] = {
                "number": number,
                "title": title,
                "date": date or None,
                "university": targets[patent_id],
            }
        return patents

    def _scan_inventors(
        self, path: Path, target_ids: set[str], kind: str
    ) -> dict[str, list[dict[str, str]]]:
        """Group inventor names by patent id for target patents."""
        grouped: dict[str, list[dict[str, str]]] = {}
        for row, header in self._iter_tsv_rows(path, kind):
            self._counts["rows_inventor"] += 1
            patent_id = self._col(
                row, header, ("patent_id", "publication_number", "application_number")
            )
            if not patent_id or patent_id not in target_ids:
                continue
            first = self._col(
                row, header, ("inventor_name_first", "inventor_first_name", "firstName")
            )
            last = self._col(
                row, header, ("inventor_name_last", "inventor_last_name", "lastName")
            )
            name = f"{first} {last}".strip()
            if not name:
                continue
            grouped.setdefault(patent_id, []).append({"name": name})
        return grouped

    # ------------------------- assembly -------------------------

    def _assemble(
        self,
        patents: dict[str, dict[str, Any]],
        inventors: dict[str, list[dict[str, str]]],
    ) -> None:
        for patent_id, patent in patents.items():
            number = re.sub(r"^0+(?=\d)", "", patent["number"])
            if not number or number in self._patent_numbers:
                continue
            self._patent_numbers.add(number)
            invs = inventors.get(patent_id) or []
            url = f"https://patents.google.com/patent/US{number}"
            self.collected_patents.append({
                "patent_number": number,
                "title": patent["title"],
                "assignee": patent["university"],
                "inventors": invs,
                "patent_date": patent["date"],
                "url": url,
            })
            topics = canonicalize_topics([patent["title"]], known_only=True)
            for inventor in invs:
                key = (inventor["name"].lower(), patent["university"].lower())
                signal = self._inventor_signals.setdefault(key, {
                    "name": inventor["name"],
                    "university": patent["university"],
                    "patent_ids": set(),
                    "topics": [],
                    "titles": [],
                })
                signal["patent_ids"].add(number)
                signal["topics"].extend(topics)
                signal["titles"].append(patent["title"])

    def _build_records(self) -> list[RawRecord]:
        records: list[RawRecord] = []
        for signal in self._inventor_signals.values():
            patent_count = len(signal["patent_ids"])
            first_url = (
                f"https://patents.google.com/patent/US"
                f"{sorted(signal['patent_ids'])[0]}"
            )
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
                source_url=first_url,
                extra={
                    "research_topics": canonicalize_topics(signal["topics"]),
                    "patent_count": patent_count,
                    "patent_titles": signal["titles"][:5],
                },
            )
            record.project_name = f"Patents ({patent_count} assigned)"
            record.project_description = signal["titles"][0] if signal["titles"] else None
            record.project_url = first_url
            records.append(record)
        return records

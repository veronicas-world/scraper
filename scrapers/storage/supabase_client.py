"""Supabase storage client.

Handles upserting builders, projects, sources, and outreach records
into the Supabase Postgres database.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Iterator

logger = logging.getLogger(__name__)


class SupabaseStorage:
    """Store and retrieve builder data from Supabase."""

    def __init__(self):
        self.url = os.environ.get("SUPABASE_URL", "")
        self.key = os.environ.get("SUPABASE_KEY", "")
        self._client = None

        if not self.url or not self.key:
            logger.warning(
                "SUPABASE_URL or SUPABASE_KEY not set — "
                "data will not be persisted. Set them in .env"
            )
        else:
            self._init_client()

    def _init_client(self):
        """Initialize the Supabase client."""
        try:
            from supabase import create_client

            self._client = create_client(self.url, self.key)
            logger.info("Supabase client initialized")
        except Exception as e:
            logger.error(f"Failed to initialize Supabase client: {e}")
            self._client = None

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    def upsert_builder(self, builder_data: dict[str, Any]) -> str | None:
        """Upsert a builder record. Returns the builder ID."""
        if not self._client:
            logger.debug("Supabase not connected, skipping upsert")
            return None

        try:
            # Check if builder already exists (by github_username or email)
            existing = None
            if builder_data.get("github_username"):
                result = self._client.table("builders").select("id").eq(
                    "github_username", builder_data["github_username"]
                ).execute()
                existing = result.data[0] if result.data else None

            if not existing and builder_data.get("email"):
                result = self._client.table("builders").select("id").eq(
                    "email", builder_data["email"]
                ).execute()
                existing = result.data[0] if result.data else None

            # Research-only builders (NIH PIs, S2 authors without GitHub)
            # have no username or email to dedupe on. Match by name +
            # university instead, mirroring the identity merger's key, so
            # daily runs update the same row instead of duplicating it.
            if (
                not existing
                and not builder_data.get("github_username")
                and not builder_data.get("email")
                and builder_data.get("name")
                and builder_data.get("university")
            ):
                result = self._client.table("builders").select("id").ilike(
                    "name", builder_data["name"]
                ).eq("university", builder_data["university"]).limit(1).execute()
                existing = result.data[0] if result.data else None

            if existing:
                # Update existing record
                builder_id = existing["id"]
                self._client.table("builders").update(
                    {**builder_data, "updated_at": "now()"}
                ).eq("id", builder_id).execute()
                logger.debug(f"Updated builder {builder_id}")
            else:
                # Insert new record
                result = self._client.table("builders").insert(builder_data).execute()
                builder_id = result.data[0]["id"] if result.data else None
                logger.debug(f"Inserted builder {builder_id}")

            return builder_id

        except Exception as e:
            logger.error(f"Failed to upsert builder: {e}")
            return None

    def upsert_project(self, project_data: dict[str, Any]) -> str | None:
        """Upsert a project record. Returns the project ID."""
        if not self._client:
            return None

        try:
            # Check if project exists by URL
            existing = None
            if project_data.get("url"):
                result = self._client.table("projects").select("id").eq(
                    "url", project_data["url"]
                ).execute()
                existing = result.data[0] if result.data else None

            if existing:
                project_id = existing["id"]
                self._client.table("projects").update(project_data).eq(
                    "id", project_id
                ).execute()
            else:
                result = self._client.table("projects").insert(project_data).execute()
                project_id = result.data[0]["id"] if result.data else None

            return project_id
        except Exception as e:
            logger.error(f"Failed to upsert project: {e}")
            return None

    def upsert_source(self, source_data: dict[str, Any]) -> str | None:
        """Upsert a source record."""
        if not self._client:
            return None

        try:
            result = self._client.table("sources").insert(source_data).execute()
            return result.data[0]["id"] if result.data else None
        except Exception as e:
            logger.debug(f"Source upsert (may be expected for dedup): {e}")
            return None

    def store_builder_full(
        self,
        builder_data: dict[str, Any],
        projects: list[dict[str, Any]],
        sources: list[dict[str, Any]],
    ) -> str | None:
        """Store a builder profile with related projects.

        Source rows are not written anymore: the append-only ``sources``
        table grew unboundedly every run and nothing reads it. The
        parameter stays so the call signature is unchanged.
        """
        builder_id = self.upsert_builder(builder_data)
        if not builder_id:
            return None

        # Store projects
        for project in projects:
            project["builder_id"] = builder_id
            self.upsert_project(project)

        _ = sources

        return builder_id

    def upsert_papers(self, papers: list[dict[str, Any]]) -> int:
        """Batch upsert paper records. Returns count of papers stored.

        Papers dedupe on whichever stable external ID they carry:
        Semantic Scholar ID, OpenAlex work ID, or DOI (preprints).
        """
        if not self._client or not papers:
            return 0

        # Group rows by the conflict target that can dedupe them.
        grouped: dict[str, list[dict[str, Any]]] = {
            "s2_paper_id": [],
            "openalex_work_id": [],
            "doi": [],
        }
        skipped = 0
        for paper in papers:
            for key in ("s2_paper_id", "openalex_work_id", "doi"):
                if paper.get(key):
                    grouped[key].append(paper)
                    break
            else:
                skipped += 1
        if skipped:
            logger.warning(
                f"Skipping {skipped} papers without any stable external ID"
            )

        stored = 0
        for conflict_key, rows in grouped.items():
            # Process in batches of 100 to avoid API limits
            for i in range(0, len(rows), 100):
                batch = rows[i:i + 100]
                try:
                    self._client.table("papers").upsert(
                        batch,
                        on_conflict=conflict_key,
                    ).execute()
                    stored += len(batch)
                except Exception as e:
                    logger.error(
                        f"Failed to upsert papers batch ({conflict_key}): {e}"
                    )
        logger.info(f"Stored {stored}/{len(papers)} papers in Supabase")
        return stored

    def upsert_grants(self, grants: list[dict[str, Any]]) -> int:
        """Batch upsert grant records (NIH/NSF). Dedupes on source + ID."""
        return self._batch_upsert("grants", grants, "source,external_id")

    def upsert_patents(self, patents: list[dict[str, Any]]) -> int:
        """Batch upsert patent records. Dedupes on patent number."""
        return self._batch_upsert("patents", patents, "patent_number")

    def upsert_company_formation_signals(
        self, signals: list[dict[str, Any]]
    ) -> int:
        """Upsert explainable public company-formation signals."""
        # Several collectors can observe the same evidence in one run. A
        # repeated conflict target inside a single upsert aborts the whole
        # batch, so collapse duplicates before writing.
        deduped: dict[tuple[Any, Any], dict[str, Any]] = {}
        for signal in signals:
            deduped[(signal.get("builder_id"), signal.get("fingerprint"))] = signal
        return self._batch_upsert(
            "company_formation_signals",
            list(deduped.values()),
            "builder_id,fingerprint",
        )

    def _batch_upsert(
        self, table: str, rows: list[dict[str, Any]], on_conflict: str
    ) -> int:
        """Shared batched upsert helper. Returns count of rows stored."""
        if not self._client or not rows:
            return 0

        stored = 0
        for i in range(0, len(rows), 100):
            batch = rows[i:i + 100]
            # PostgREST occasionally returns transient 504 gateway timeouts;
            # retry with a short backoff before giving up on the batch.
            for attempt in range(3):
                try:
                    self._client.table(table).upsert(
                        batch,
                        on_conflict=on_conflict,
                    ).execute()
                    stored += len(batch)
                    break
                except Exception as e:
                    if attempt == 2:
                        logger.error(f"Failed to upsert {table} batch: {e}")
                    else:
                        logger.warning(
                            f"{table} batch upsert failed, retrying: {e}"
                        )
                        time.sleep(3 * (attempt + 1))
        logger.info(f"Stored {stored}/{len(rows)} {table} in Supabase")
        return stored

    def record_source_run(
        self,
        source: str,
        status: str,
        records_found: int = 0,
        records_written: int = 0,
        records_failed: int = 0,
        error_message: str | None = None,
        started_at: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Append one ingestion run record for source-health visibility."""
        if not self._client:
            return
        try:
            row: dict[str, Any] = {
                "source": source,
                "status": status,
                "records_found": records_found,
                "records_written": records_written,
                "records_failed": records_failed,
                "error_message": error_message,
            }
            if started_at:
                row["started_at"] = started_at
            if metadata:
                row["metadata"] = metadata
            self._client.table("source_runs").insert(row).execute()
        except Exception as e:
            logger.error(f"Failed to record source run for {source}: {e}")

    def upsert_lab_members(self, members: list[dict[str, Any]]) -> int:
        """Batch upsert discovered lab members."""
        if not self._client or not members:
            return 0

        stored = 0
        for i in range(0, len(members), 100):
            batch = members[i:i + 100]
            try:
                self._client.table("lab_members").upsert(
                    batch,
                    # builder_id is always set by the caller, and its unique
                    # constraint is the one the table actually enforces on
                    # every row (author IDs are nullable per source).
                    on_conflict="lab_id,builder_id",
                ).execute()
                stored += len(batch)
            except Exception as e:
                logger.error(f"Failed to upsert lab members batch: {e}")
        logger.info(f"Stored {stored}/{len(members)} lab members in Supabase")
        return stored

    def get_lab_ids(self, slugs: list[str]) -> dict[str, str]:
        """Return lab IDs for configured lab slugs."""
        if not self._client or not slugs:
            return {}
        try:
            result = self._client.table("labs").select("id,slug").in_(
                "slug", slugs
            ).execute()
            return {
                row["slug"]: row["id"]
                for row in (result.data or [])
                if row.get("slug") and row.get("id")
            }
        except Exception as e:
            logger.error(f"Failed to fetch lab IDs: {e}")
            return {}

    def upsert_events(self, events: list[dict[str, Any]]) -> dict[str, str]:
        """Upsert the configured event catalog and return IDs by slug/name."""
        if not self._client or not events:
            return {}

        event_ids: dict[str, str] = {}
        for event in events:
            slug = event.get("slug")
            name = event.get("name")
            if not slug or not name:
                continue
            try:
                result = self._client.table("events").upsert(
                    event,
                    on_conflict="slug",
                ).execute()
                row = result.data[0] if result.data else None
                if row and row.get("id"):
                    event_ids[slug] = row["id"]
                    event_ids[name] = row["id"]
            except Exception as e:
                logger.error(f"Failed to upsert event {name}: {e}")
        logger.info(f"Synced {len({v for v in event_ids.values()})} events")
        return event_ids

    def upsert_event_result(self, result_data: dict[str, Any]) -> str | None:
        """Upsert one event result and return its ID."""
        if not self._client or not result_data.get("event_id"):
            return None
        try:
            result = self._client.table("event_results").upsert(
                result_data,
                on_conflict="event_id,project_url",
            ).execute()
            return result.data[0]["id"] if result.data else None
        except Exception as e:
            logger.error(
                f"Failed to upsert event result {result_data.get('project_name')}: {e}"
            )
            return None

    def link_event_result_builder(
        self, result_id: str, builder_id: str, name_snapshot: str | None
    ) -> None:
        """Link a result to a discovered builder, preserving their name at ingest."""
        if not self._client:
            return
        try:
            self._client.table("event_result_builders").upsert(
                {
                    "result_id": result_id,
                    "builder_id": builder_id,
                    "name_snapshot": name_snapshot,
                },
                on_conflict="result_id,builder_id",
            ).execute()
        except Exception as e:
            logger.error(f"Failed to link event result to builder: {e}")

    def insert_snapshot(self, snapshot_data: dict[str, Any]) -> str | None:
        """Append a point-in-time builder snapshot for momentum tracking."""
        if not self._client:
            return None

        try:
            result = self._client.table("builder_snapshots").insert(snapshot_data).execute()
            snapshot_id = result.data[0]["id"] if result.data else None
            logger.debug(f"Inserted builder snapshot {snapshot_id}")
            return snapshot_id
        except Exception as e:
            logger.error(f"Failed to insert builder snapshot: {e}")
            return None

    def iter_builders_for_formation(
        self, page_size: int = 1000, limit: int | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        """Yield pages of builders with the columns formation signals need.

        Keyset paging on the primary key keeps pages stable while a nightly
        ingest writes to the same table; offset paging would skip or repeat
        rows as scores change underneath the cursor.
        """
        if not self._client:
            return

        columns = (
            "id,name,github_username,bio,website_url,university,"
            "source_platforms,github_total_repos,github_total_commits,"
            "grant_count,patent_count,openalex_author_id,current_organization,"
            "current_organization_type,current_organization_source,"
            "current_organization_seen_at"
        )
        cursor = ""
        yielded = 0
        while True:
            size = page_size
            if limit is not None:
                size = min(page_size, limit - yielded)
                if size <= 0:
                    return
            try:
                query = (
                    self._client.table("builders")
                    .select(columns)
                    .order("id", desc=False)
                    .limit(size)
                )
                if cursor:
                    query = query.gt("id", cursor)
                page = (query.execute()).data or []
            except Exception as e:
                logger.error(f"Failed to page builders for formation: {e}")
                return

            if not page:
                return
            yield page
            yielded += len(page)
            cursor = str(page[-1].get("id") or "")
            if len(page) < size or not cursor:
                return

    def iter_builders_for_freshness(
        self, page_size: int = 1000, limit: int | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        """Yield pages of builders with the columns position flags need."""
        if not self._client:
            return

        columns = (
            "id,name,github_username,bio,source_platforms,"
            "current_organization,current_organization_type,"
            "current_organization_source,graduation_flag"
        )
        cursor = ""
        yielded = 0
        while True:
            size = page_size
            if limit is not None:
                size = min(page_size, limit - yielded)
                if size <= 0:
                    return
            try:
                query = (
                    self._client.table("builders")
                    .select(columns)
                    .order("id", desc=False)
                    .limit(size)
                )
                if cursor:
                    query = query.gt("id", cursor)
                page = (query.execute()).data or []
            except Exception as e:
                logger.error(f"Failed to page builders for freshness: {e}")
                return

            if not page:
                return
            yield page
            yielded += len(page)
            cursor = str(page[-1].get("id") or "")
            if len(page) < size or not cursor:
                return

    def iter_company_affiliation_signals(
        self, page_size: int = 1000
    ) -> Iterator[list[dict[str, Any]]]:
        """Yield stored company-affiliation signals, keyset-paged."""
        if not self._client:
            return

        cursor = ""
        while True:
            try:
                query = (
                    self._client.table("company_formation_signals")
                    .select("id,company_name")
                    .eq("signal_type", "company_affiliation")
                    .order("id", desc=False)
                    .limit(page_size)
                )
                if cursor:
                    query = query.gt("id", cursor)
                page = (query.execute()).data or []
            except Exception as e:
                logger.error(f"Failed to page affiliation signals: {e}")
                return

            if not page:
                return
            yield page
            cursor = str(page[-1].get("id") or "")
            if len(page) < page_size or not cursor:
                return

    def delete_formation_signals(self, signal_ids: list[str]) -> int:
        """Delete formation signals by ID. Returns count deleted."""
        if not self._client or not signal_ids:
            return 0

        deleted = 0
        for i in range(0, len(signal_ids), 200):
            batch = signal_ids[i : i + 200]
            try:
                self._client.table("company_formation_signals").delete().in_(
                    "id", batch
                ).execute()
                deleted += len(batch)
            except Exception as e:
                logger.error(f"Failed to delete formation signals: {e}")
        logger.info(f"Deleted {deleted}/{len(signal_ids)} formation signals")
        return deleted

    def get_projects_for_builders(
        self, builder_ids: list[str]
    ) -> dict[str, list[dict[str, Any]]]:
        """Return stored projects grouped by builder for a batch of builders."""
        if not self._client or not builder_ids:
            return {}

        grouped: dict[str, list[dict[str, Any]]] = {}
        try:
            for i in range(0, len(builder_ids), 200):
                batch = builder_ids[i:i + 200]
                rows = (
                    self._client.table("projects")
                    .select("builder_id,name,url,is_winner,hackathon_name")
                    .in_("builder_id", batch)
                    .execute()
                ).data or []
                for row in rows:
                    builder_id = row.get("builder_id")
                    if builder_id:
                        grouped.setdefault(builder_id, []).append(row)
        except Exception as e:
            logger.error(f"Failed to fetch projects for formation backfill: {e}")
        return grouped

    def iter_builders_for_sector_analysis(
        self, page_size: int = 1000
    ) -> Iterator[list[dict[str, Any]]]:
        """Yield pages of builders for sector classification.

        Every builder is in scope: formation evidence decides the ranking,
        while research topics, bios, and projects can classify researchers
        and medalists who have not (yet) formed anything publicly.
        """
        if not self._client:
            return

        columns = (
            "id,name,github_username,bio,university,company_formation_score,"
            "builder_score,formation_company,formation_role,"
            "current_organization,current_organization_type,research_topics"
        )
        cursor = ""
        while True:
            try:
                query = (
                    self._client.table("builders")
                    .select(columns)
                    .order("id", desc=False)
                    .limit(page_size)
                )
                if cursor:
                    query = query.gt("id", cursor)
                page = (query.execute()).data or []
            except Exception as e:
                logger.error(f"Failed to page builders for sector analysis: {e}")
                return

            if not page:
                return
            yield page
            cursor = str(page[-1].get("id") or "")
            if len(page) < page_size or not cursor:
                return

    def get_project_texts_for_builders(
        self, builder_ids: list[str]
    ) -> dict[str, list[dict[str, Any]]]:
        """Return project descriptive text grouped by builder for sector hints."""
        if not self._client or not builder_ids:
            return {}

        grouped: dict[str, list[dict[str, Any]]] = {}
        try:
            for i in range(0, len(builder_ids), 200):
                batch = builder_ids[i:i + 200]
                rows = (
                    self._client.table("projects")
                    .select(
                        "builder_id,name,description,tech_stack,"
                        "project_score,is_winner,hackathon_name"
                    )
                    .in_("builder_id", batch)
                    .execute()
                ).data or []
                for row in rows:
                    builder_id = row.get("builder_id")
                    if builder_id:
                        grouped.setdefault(builder_id, []).append(row)
        except Exception as e:
            logger.error(f"Failed to fetch project texts for sector analysis: {e}")
        return grouped

    def get_formation_signals_for_builders(
        self, builder_ids: list[str]
    ) -> dict[str, list[dict[str, Any]]]:
        """Return formation signals grouped by builder for a batch."""
        if not self._client or not builder_ids:
            return {}

        grouped: dict[str, list[dict[str, Any]]] = {}
        try:
            for i in range(0, len(builder_ids), 200):
                batch = builder_ids[i:i + 200]
                rows = (
                    self._client.table("company_formation_signals")
                    .select(
                        "builder_id,signal_type,company_name,role,evidence,source_url"
                    )
                    .in_("builder_id", batch)
                    .execute()
                ).data or []
                for row in rows:
                    builder_id = row.get("builder_id")
                    if builder_id:
                        grouped.setdefault(builder_id, []).append(row)
        except Exception as e:
            logger.error(f"Failed to fetch formation signals for sector analysis: {e}")
        return grouped

    def update_builder_sectors(self, rows: list[dict[str, Any]]) -> int:
        """Batch-update builders.sector/sector_source. Returns rows updated.

        Rows sharing a (sector, sector_source) payload are updated with one
        statement per id batch, so a full backfill is a few dozen round trips.
        """
        if not self._client or not rows:
            return 0

        grouped: dict[tuple[str, str], list[str]] = {}
        for row in rows:
            key = (row.get("sector") or "", row.get("sector_source") or "")
            grouped.setdefault(key, []).append(row["id"])

        updated = 0
        for (sector, source), ids in grouped.items():
            payload: dict[str, Any] = {
                "sector": sector or None,
                "sector_source": source or None,
            }
            for i in range(0, len(ids), 100):
                batch = ids[i:i + 100]
                for attempt in range(3):
                    try:
                        self._client.table("builders").update(payload).in_(
                            "id", batch
                        ).execute()
                        updated += len(batch)
                        break
                    except Exception as e:
                        if attempt == 2:
                            logger.error(f"Failed to update builder sectors: {e}")
                        else:
                            logger.warning(
                                f"Builder sector update failed, retrying: {e}"
                            )
                            time.sleep(3 * (attempt + 1))
        logger.info(f"Updated sector for {updated}/{len(rows)} builders")
        return updated

    def upsert_company_sectors(self, rows: list[dict[str, Any]]) -> int:
        """Batch upsert the company -> sector lookup table."""
        return self._batch_upsert(
            "company_sectors", rows, on_conflict="company_name"
        )

    def iter_builder_name_index(
        self, page_size: int = 1000
    ) -> Iterator[list[dict[str, Any]]]:
        """Yield pages of identity columns for every stored builder.

        Importers use this to match external records against existing
        builders by normalized name before creating new rows.
        """
        if not self._client:
            return

        columns = "id,name,github_username,highlights,source_platforms"
        cursor = ""
        while True:
            try:
                query = (
                    self._client.table("builders")
                    .select(columns)
                    .order("id", desc=False)
                    .limit(page_size)
                )
                if cursor:
                    query = query.gt("id", cursor)
                page = (query.execute()).data or []
            except Exception as e:
                logger.error(f"Failed to page builder name index: {e}")
                return

            if not page:
                return
            yield page
            cursor = str(page[-1].get("id") or "")
            if len(page) < page_size or not cursor:
                return

    def update_builder_partial(
        self, builder_id: str, fields: dict[str, Any]
    ) -> bool:
        """Update a subset of builder columns by id."""
        if not self._client or not builder_id or not fields:
            return False
        try:
            self._client.table("builders").update(fields).eq(
                "id", builder_id
            ).execute()
            return True
        except Exception as e:
            logger.error(f"Failed to update builder {builder_id}: {e}")
            return False

    def get_grant_pi_index(self) -> dict[tuple[str, str], dict[str, Any]]:
        """Index the best grant per (PI name, organization).

        Mirrors the get_builder_grants RPC match: exact lowercase PI name
        within the same organization. Loading the table once avoids one
        round trip per builder during a full backfill.
        """
        if not self._client:
            return {}

        index: dict[tuple[str, str], dict[str, Any]] = {}
        try:
            page_size = 1000
            offset = 0
            while True:
                rows = (
                    self._client.table("grants")
                    .select("source,title,organization,award_amount,url,pi_names")
                    .range(offset, offset + page_size - 1)
                    .execute()
                ).data or []
                for row in rows:
                    organization = (row.get("organization") or "").strip()
                    for pi in row.get("pi_names") or []:
                        name = (pi or {}).get("name") if isinstance(pi, dict) else None
                        if not name:
                            continue
                        key = (str(name).strip().lower(), organization)
                        current = index.get(key)
                        amount = float(row.get("award_amount") or 0)
                        if current is None or amount > float(
                            current.get("award_amount") or 0
                        ):
                            index[key] = row
                if len(rows) < page_size:
                    break
                offset += page_size
        except Exception as e:
            logger.error(f"Failed to index grants by PI: {e}")
        return index

    def get_patent_inventor_index(
        self,
    ) -> dict[tuple[str, str], dict[str, Any]]:
        """Index the first stored patent per (inventor name, assignee).

        Mirrors the get_builder_patents RPC match: exact lowercase inventor
        name within the same assignee (the canonical university). Gives the
        formation backfill a concrete public patent page to cite instead of a
        generic platform URL.
        """
        if not self._client:
            return {}
        index: dict[tuple[str, str], dict[str, Any]] = {}
        try:
            page_size = 1000
            offset = 0
            while True:
                rows = (
                    self._client.table("patents")
                    .select("patent_number,title,assignee,patent_date,url,inventors")
                    .range(offset, offset + page_size - 1)
                    .execute()
                ).data or []
                for row in rows:
                    assignee = (row.get("assignee") or "").strip()
                    if not assignee:
                        continue
                    for inv in row.get("inventors") or []:
                        name = inv.get("name") if isinstance(inv, dict) else None
                        if not name:
                            continue
                        key = (str(name).strip().lower(), assignee.lower())
                        if key not in index:
                            index[key] = row
                if len(rows) < page_size:
                    break
                offset += page_size
        except Exception as e:
            logger.error(f"Failed to index patents by inventor: {e}")
        return index

    def get_reverification_github_candidates(
        self,
        limit: int = 500,
        min_score: float = 40,
        include_all: bool = False,
    ) -> list[dict[str, Any]]:
        """Return due-priority builders whose GitHub profiles can be checked.

        The high-score/Guild lanes stay first, while ``include_all`` adds a
        rotating fallback over the rest of the known GitHub population.
        """
        if not self._client:
            return []

        columns = (
            "id,name,github_username,builder_score,tags,bio,student_status,"
            "degree_level,university,last_github_checked_at,last_reverified_at"
        )
        candidates: dict[str, dict[str, Any]] = {}
        try:
            queries = (
                self._client.table("builders")
                .select(columns)
                .gte("builder_score", min_score)
                .neq("github_username", "")
                .order("builder_score", desc=True)
                .limit(limit),
                self._client.table("builders")
                .select(columns)
                .contains("tags", ["guild_candidate"])
                .neq("github_username", "")
                .order("builder_score", desc=True)
                .limit(limit),
            )
            if include_all:
                queries += (
                    self._client.table("builders")
                    .select(columns)
                    .neq("github_username", "")
                    .order("last_github_checked_at", desc=False, nullsfirst=True)
                    .order("builder_score", desc=True)
                    .limit(limit),
                )
            for query in queries:
                result = query.execute()
                for row in result.data or []:
                    if row.get("id") and row.get("github_username"):
                        candidates[row["id"]] = row
        except Exception as e:
            logger.error(f"Failed to fetch GitHub reverify candidates: {e}")
            return []

        return sorted(
            candidates.values(),
            key=lambda row: (
                row.get("last_github_checked_at") is not None,
                -float(row.get("builder_score") or 0),
            ),
        )[:limit]

    def get_reverification_openalex_candidates(
        self, limit: int = 3000
    ) -> list[dict[str, Any]]:
        """Return builders linked to one or more OpenAlex author IDs."""
        if not self._client:
            return []

        try:
            members: list[dict[str, Any]] = []
            page_size = 1000
            for offset in range(0, limit, page_size):
                page = (
                    self._client.table("lab_members")
                    .select("builder_id,openalex_author_id")
                    .range(offset, min(offset + page_size, limit) - 1)
                    .execute()
                ).data or []
                members.extend(page)
                if len(page) < page_size:
                    break
            author_ids_by_builder: dict[str, set[str]] = {}
            for row in members:
                builder_id = row.get("builder_id")
                author_id = row.get("openalex_author_id")
                if builder_id and author_id:
                    author_ids_by_builder.setdefault(builder_id, set()).add(author_id)

            if not author_ids_by_builder:
                return []

            builder_rows: dict[str, dict[str, Any]] = {}
            builder_ids = list(author_ids_by_builder)
            columns = (
                "id,name,builder_score,student_status,degree_level,university,"
                "last_openalex_checked_at,last_reverified_at"
            )
            for i in range(0, len(builder_ids), 100):
                result = (
                    self._client.table("builders")
                    .select(columns)
                    .in_("id", builder_ids[i:i + 100])
                    .execute()
                )
                for row in result.data or []:
                    builder_rows[row["id"]] = row

            candidates = []
            for builder_id, author_ids in author_ids_by_builder.items():
                row = builder_rows.get(builder_id)
                if not row:
                    continue
                candidates.append({
                    **row,
                    "openalex_author_ids": sorted(author_ids),
                })
            return candidates
        except Exception as e:
            logger.error(f"Failed to fetch OpenAlex reverify candidates: {e}")
            return []

    def upsert_builder_freshness(self, rows: list[dict[str, Any]]) -> int:
        """Apply only freshness fields to existing builders."""
        if not self._client or not rows:
            return 0

        stored = 0
        for row in rows:
            try:
                builder_id = row.get("id")
                if not builder_id:
                    continue
                payload = {
                    key: value for key, value in row.items() if key != "id"
                }
                self._client.table("builders").update(payload).eq(
                    "id", builder_id
                ).execute()
                stored += 1
            except Exception as e:
                logger.error(
                    "Failed to update builder freshness for %s: %s",
                    row.get("id"),
                    e,
                )
        logger.info(f"Updated freshness for {stored}/{len(rows)} builders")
        return stored

    def upsert_affiliation_snapshots(
        self, rows: list[dict[str, Any]]
    ) -> int:
        """Upsert one daily affiliation observation per builder/source."""
        if not self._client or not rows:
            return 0

        stored = 0
        for i in range(0, len(rows), 100):
            batch = rows[i:i + 100]
            try:
                self._client.table("affiliation_snapshots").upsert(
                    batch,
                    on_conflict="builder_id,source,observed_on",
                ).execute()
                stored += len(batch)
            except Exception as e:
                logger.error(f"Failed to upsert affiliation snapshot batch: {e}")
        logger.info(f"Stored {stored}/{len(rows)} affiliation snapshots")
        return stored

    def refresh_freshness(self, stale_days: int = 90) -> int:
        """Mark builders stale when their last successful check has aged out."""
        if not self._client:
            return 0
        try:
            result = self._client.rpc(
                "refresh_freshness", {"p_stale_days": stale_days}
            ).execute()
            return int(result.data or 0)
        except Exception as e:
            logger.error(f"Failed to refresh builder freshness flags: {e}")
            return 0

    def get_builders(
        self, limit: int = 100, offset: int = 0, min_score: float = 0, tags: list[str] | None = None
    ) -> list[dict[str, Any]]:
        """Query builders from the database."""
        if not self._client:
            return []

        try:
            query = self._client.table("builders").select("*").gte(
                "builder_score", min_score
            )

            if tags:
                # Filter by tags (Postgres array contains)
                for tag in tags:
                    query = query.contains("tags", [tag])

            query = query.order("builder_score", desc=True).range(offset, offset + limit - 1)
            result = query.execute()
            return result.data
        except Exception as e:
            logger.error(f"Failed to query builders: {e}")
            return []

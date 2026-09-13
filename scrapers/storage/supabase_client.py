"""Supabase storage client.

Handles upserting builders, projects, sources, and outreach records
into the Supabase Postgres database.
"""

from __future__ import annotations

import logging
import os
from typing import Any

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
        """Store a complete builder profile with related projects and sources."""
        builder_id = self.upsert_builder(builder_data)
        if not builder_id:
            return None

        # Store projects
        for project in projects:
            project["builder_id"] = builder_id
            self.upsert_project(project)

        # Store sources
        for source in sources:
            source["builder_id"] = builder_id
            self.upsert_source(source)

        return builder_id

    def upsert_papers(self, papers: list[dict[str, Any]]) -> int:
        """Batch upsert paper records. Returns count of papers stored."""
        if not self._client or not papers:
            return 0

        stored = 0
        # Process in batches of 100 to avoid API limits
        for i in range(0, len(papers), 100):
            batch = papers[i:i + 100]
            try:
                # Use upsert with on_conflict to deduplicate by s2_paper_id
                self._client.table("papers").upsert(
                    batch,
                    on_conflict="s2_paper_id",
                ).execute()
                stored += len(batch)
            except Exception as e:
                logger.error(f"Failed to upsert papers batch: {e}")
        logger.info(f"Stored {stored}/{len(papers)} papers in Supabase")
        return stored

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
                    on_conflict="lab_id,s2_author_id",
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

"""Tiny offline protocol example, never automatically enabled."""
from .registry import AdapterSpec

SPEC = AdapterSpec(
    name="fixture_source", identifier_kinds=("known_item",),
    hosts=("fixture.example",), terms_url="https://fixture.example/terms",
    terms_reviewed_on="2026-11-11",
    rate_limit={"min_interval_seconds": 1.0, "documented_limit": "fixture_only"},
    max_fact_bytes=1024, fact_kinds={"public_artifact": "linked_or_discovery"},
    max_unlinked_per_run=1,
)


def collect(job, ctx):
    row = ctx.json("https://fixture.example/items/" + str(job["target"]))
    ctx.returned(1)
    ctx.emit(str(row["id"]), "https://fixture.example/items/" + str(row["id"]),
             "public_artifact", {"title": row["title"]})


def plan_jobs(record):
    return [{"source": SPEC.name, "person_id": record.get("id"), "target": value,
             "identifier_kind": "known_item"} for value in record.get("fixture_ids", [])]

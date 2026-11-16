"""ROR institution lookup and affiliation matching. No registration required.

Rate limit per official docs: 2000 requests per 5 minutes per IP; we use a
conservative 0.5s serial interval regardless.
"""
import re
from urllib.parse import quote

from .registry import AdapterSpec, SourceError

SPEC = AdapterSpec(
    name="ror",
    identifier_kinds=("ror_id", "affiliation_string"),
    hosts=("api.ror.org",),
    terms_url="https://ror.readme.io/docs/rest-api",
    terms_reviewed_on="2026-11-11",
    rate_limit={"min_interval_seconds": 0.5, "requests_per_5min_per_ip": 2000,
                "registration_required": False},
    max_fact_bytes=1024,
    fact_kinds={"institution_identity": "linked_or_discovery"},
    max_unlinked_per_run=5,
)
ROR_ID = re.compile(r"0[a-z0-9]{8}")


def _summary(org):
    if not isinstance(org, dict) or not ROR_ID.fullmatch(str(org.get("id", "")).rsplit("/", 1)[-1]):
        raise SourceError("ror_schema")
    ror_id = str(org["id"]).rsplit("/", 1)[-1]
    names = org.get("names") or []
    display = next((n.get("value") for n in names
                    if isinstance(n, dict) and "ror_display" in (n.get("types") or [])), None)
    location = (org.get("locations") or [{}])[0]
    geo = location.get("geonames_details") if isinstance(location, dict) else {}
    return ror_id, {"ror_id": ror_id, "name": display,
                    "types": [t for t in (org.get("types") or []) if isinstance(t, str)][:5],
                    "country": (geo or {}).get("country_code")}


def collect(job, ctx):
    if job["identifier_kind"] == "ror_id":
        ror_id = str(job["target"]).rsplit("/", 1)[-1].lower()
        if not ROR_ID.fullmatch(ror_id):
            raise SourceError("invalid_ror_id")
        org = ctx.json(f"https://api.ror.org/v2/organizations/{ror_id}")
        ctx.returned(1)
        rid, data = _summary(org)
        if rid != ror_id:
            raise SourceError("ror_identity_mismatch")
        ctx.emit(f"ror:{rid}", org["id"], "institution_identity", data)
        return
    if job["identifier_kind"] == "affiliation_string":
        text = str(job["target"] or "").strip()
        if not text or len(text) > 300:
            raise SourceError("invalid_affiliation_string")
        payload = ctx.json("https://api.ror.org/v2/organizations?affiliation=" + quote(text))
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise SourceError("ror_affiliation_schema")
        ctx.returned(len(items))
        chosen = [item for item in items if isinstance(item, dict) and item.get("chosen") is True]
        if not chosen:
            # No auto-match: honest empty, never a guess. Review can retry by name.
            return
        rid, data = _summary(chosen[0].get("organization"))
        data["matched_by"] = "ror_affiliation_chosen"
        ctx.emit(f"ror:{rid}", "https://ror.org/" + rid, "institution_identity", data)
        return
    raise SourceError("unsupported_identifier_kind")


def plan_jobs(record):
    jobs = []
    for key in ("ror_id", "institution_ror_id"):
        value = record.get(key)
        if isinstance(value, str) and ROR_ID.fullmatch(value.rsplit("/", 1)[-1].lower()):
            jobs.append({"source": SPEC.name, "person_id": record.get("id"),
                         "identifier_kind": "ror_id", "target": value})
            break
    institution = record.get("institution") or record.get("school")
    if not jobs and isinstance(institution, str) and institution.strip():
        jobs.append({"source": SPEC.name, "person_id": record.get("id"),
                     "identifier_kind": "affiliation_string", "target": institution.strip()})
    return jobs

"""Compact wrappers for existing ID-only APIs under the shared adapter budget."""
from urllib.error import HTTPError

from scrapers import providers
from .registry import AdapterSpec, SourceError


KINDS = {
    "hn": {"project_launch": "linked_or_discovery", "public_artifact": "linked_or_discovery",
           "source_unavailable": "linked_or_discovery"},
    "pypi": {"package_release": "linked_or_discovery"},
    "crossref": {"publication": "linked"},
    "europe_pmc": {"publication": "linked"},
}
HOSTS = {"hn": "hacker-news.firebaseio.com", "pypi": "pypi.org",
         "crossref": "api.crossref.org", "europe_pmc": "www.ebi.ac.uk"}
IDENTIFIERS = {"hn": "hn_item_id", "pypi": "pypi_package",
               "crossref": "doi", "europe_pmc": "doi"}


def register_legacy_adapters():
    from .registry import register_adapter
    for row in providers.list_providers():
        name = row["name"]
        if name not in KINDS:
            continue
        spec = AdapterSpec(name=name, identifier_kinds=(IDENTIFIERS[name],),
                           hosts=(HOSTS[name],), terms_url=row["terms_url"],
                           terms_reviewed_on=row["reviewed_on"],
                           rate_limit={"min_interval_seconds": 1.0},
                           fact_kinds=KINDS[name], max_fact_bytes=2048,
                           max_unlinked_per_run=2 if name in {"hn", "pypi"} else 0)
        register_adapter(spec, collect, plan_jobs)


def plan_jobs(record):
    jobs = []
    for source in KINDS:
        for target in providers._targets(record, source):
            jobs.append({"source": source, "person_id": record.get("id"),
                         "identifier_kind": IDENTIFIERS[source], "target": target})
    return jobs


def collect(job, ctx):
    # Legacy collectors charge inspected rows; the new shared budget counts only
    # emitted facts. Keep inspection bounds local and transport counts global.
    local = providers.RequestBudget(20, min(50, ctx.remaining_items))
    local.requests_used = 0

    def fetch(url):
        local.requests_used += 1
        return ctx.json(url)

    try:
        observations = providers._collect(job, fetch, local)
    except providers.BudgetExhausted:
        raise SourceError("item_budget_exhausted") from None
    except HTTPError as exc:
        raise SourceError("http_error", **providers._http_failure_metadata(exc)) from None
    ctx.window_limited = local.window_limited
    ctx.returned(local.items_used)
    for observation in observations:
        ctx.emit(observation["source_id"], observation["source_url"],
                 observation["kind"], observation["data"])

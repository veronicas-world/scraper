# Stargate curated catalog

The `macondo_*` catalog/document paths are retained legacy compatibility
identifiers; Stargate is the active product name. No IDs or definitions
were renamed or reimported.

The versioned starter catalog is `scrapers/config/macondo_catalog.yaml`.
It contains **definitions only**, not people, verified memberships, complete
campus coverage, verified current enrollment, or automatic collection targets.

## Research-route catalog, separate from directory definitions

`scrapers.research_sources.list_routes()` is the **single authoritative
research-route inventory** used by planning and explicit fetch. It is pure,
does not inspect credentials or make network/DB calls, and is not live health.
Do not create a second route list in mission YAML, the CLI or this document.
Inspect each row's `execution`, `gateway_fetch`, `identifier_kinds`,
`query_fields`, `structured_targets`, holds, tools and limitations.
Partial budget overrides retain gateway defaults through `normalize_budget`.

```python
from scrapers.research_sources import list_routes, normalize_budget

routes = list_routes()  # Offline inventory, not successful execution.
limits = normalize_budget({"max_requests": 1})  # Other defaults retained.
```

The current catalog includes local API/page/feed bindings, native-tool
handoffs and held rows. A binding is not a successful runtime check; see the
[source guide](macondo_sources.md) for dated actual evidence and blockers.
`research --fetch` explicitly opts into permitted source reads without DB
linkage. Native routes return `requires_native_tools`, `executed: false`,
zero HTTP and no evidence until chat actually executes the named tools.
Approved page decisions are scoped, not blanket lab/company permission.
`macondo_discovery_targets.yaml` remains the page-permission record;
`stargate_research_routes.yaml` is a limited native-page review overlay,
not a replacement permission registry or a second source catalog.
The curated definition contract below is unchanged.
New current external research needs actual source outcomes this research run;
the catalog is not that proof. The shared policy helper is
`scrapers.research_freshness.normalize_policy()`, with source-specific date
filters, not a duplicated source/date map or global day TTL. Archive/as-of
exports stay offline and retain original dates. See the
[current/archive contract](macondo.md#current-research-and-archive-exports).

## Contract, version 1

```yaml
catalog_version: 1
retrieved_on: '2026-11-10'
scope: definitions_only
entries:
  - id: school:stanford
    kind: school
    name: Stanford University
    priority: A
    lanes: [talent, research, resource, formation]
    sectors: [sector:ai_research, sector:robotics]
    source_url: https://web.startx.com/programs
    retrieved_on: '2026-11-10'
    eligibility: Directory context; verify the specific program and person's role.
    roles: [student, alumnus, researcher, faculty]
    access: public_web
    permission_status: manual_review_only
    status: active_page
    caveats: A school or program definition is not a verified person membership.
    membership_claim: none
```

Required fields are shown above. Allowed `kind` values are `school`, `program`,
`lab`, `fellowship`, `community`, `sector`, `subsector`, and `problem`.
`parent_id` optionally links another definition, never a person.
`related_ids`, `evidence_status`, `university_advantage_rank`, and
`suggested_work` are optional descriptive metadata. Importers should preserve
unknown descriptive fields instead of silently discarding them.

YAML anchors only reduce repeated text; use a safe YAML loader so each entry
resolves to a complete mapping. Stable IDs are case-sensitive, independent of
display names, and must not be recycled when a program closes or changes name.
Aliases/rebrands belong in notes or explicit related definitions, not inferred
person merges.

## Meaning of fields

- **A/B/C:** proposed first-pass, sector-led, or watch/context priority. This
  is not a university quality rank, endorsement, or configured execution order.
- **Lanes:** talent, research, resource, formation. A useful directory entry
  never needs formation evidence.
- **Sectors:** catalog IDs for proposed discovery topics, not a replacement for
  existing `sector_analysis.py` labels or scoring rules.
- **Eligibility/roles:** who a resource serves or what public evidence may
  describe. It does not establish any individual's eligibility.
- **Access:** `public_web` means the linked page is a public evidence surface,
  not a claim of a supported API, free tenancy, or automated reuse rights.
- **Permission status:** `manual_review_only` is the default. Definitions do
  not enable collectors. Provider-specific holds remain separate.
- **Status:** `active_page`, `closed_cycle`, `delayed`, `historical_only`,
  `unresolved`, or `proposal`. A live page is not proof of an open call.
- **Evidence status:** `direct_read`, `indexed`, `access_failed`, or
  `curated_proposal`. Retrieval date is when evidence was examined, not a
  promise that every fact is current on that date.
- **Membership claim:** always `none` in this catalog.

## Adding or changing a definition

1. Read the linked primary source. Record a new retrieval date, exact eligibility,
   active/closed/historical state, fees/equity where relevant, and access limits.
2. Prefer a dated cohort, project, or award page over a brand's prestige claim.
   Do not invent a roster or scrape members to fill an empty field.
3. Keep stable IDs; check parent/sector references and duplicates. Record
   contradictory official pages as caveats rather than choosing convenient terms.
4. Run `python3 -m unittest discover -s tests -p test_macondo_catalog.py -v`.
5. A later idempotent definition import may upsert definitions by `id`. It must
   not create person records, add memberships, overwrite reviewed evidence,
   enable sources, or start network requests. DB import availability and live
   migration state are separate from catalog-file validity.

For evidence and rationale, see `outputs/macondo_phase2_ecosystems.md`.
For operating safety and source acceptance, see `docs/macondo.md` and
`docs/macondo_sources.md`.

# Stargate: on-demand source and freshness rules

Macondo is a legacy alias; existing source/module/config paths and reviewed
protocol identities remain unchanged. Active CLI: `python3 -m scrapers.stargate`.

## Current operating policy

Every new current external-research question requires actual source checks
**this research run**, not only tool connection or an earlier successful call.
Use `freshness_context` for UTC run start, public scope, normalized policy,
selected sources and each source's `checked_this_run`, `checked_empty`,
`failed`, `blocked` or `not_checked` outcome with gap reasons.
Default policy: `scrapers.research_freshness.normalize_policy()` requires
current fetch, with no global day TTL; date filters are source-specific.
Planning remains offline/unexecuted. Help/config/architecture questions,
archive formatting and stored-count reads do not trigger remote research.
Stored reads keep conditional read-only bootstrap, never refresh/save.
Unmarked old exports are archive/as-of, original dates retained, never
restamped current. Keep retrieval/publication/revision/activity/event clocks
separate, unknown dates unknown and year precision intact. Old papers and
medals remain valid; fetched now is not new activity/founding/membership.
Native evidence requires actual tool calls; caller-reported receipts are
not machine-attested, and timestamps/JSON cannot authenticate execution.
No current evidence means limitations, not invented findings. See the
[current/archive contract](macondo.md#current-research-and-archive-exports).
Independent QA on November 16, 2026 (UTC) validated offline core/CLI behavior
and selected live source reads; see the
validation report (owner-local optional: `outputs/stargate_freshness_independent_validation_20261116.md`)
for the exact scope and limits.

Use current native Factory tools or explicit stateless source reads when Veronica searches, keep
temporary owner-local evidence, and produce a cited downloadable paper.
`research --query` is an offline, unexecuted plan; `research --export` writes
Markdown and optionally an explicitly selected-name CSV, not database records.
`research --fetch` is **explicit network opt-in** for one public-source query;
it never constructs a database service or needs directory identity linkage.
The single route inventory is `scrapers.research_sources.list_routes()`.
Its `supported`/`unverified` rows describe inputs and bindings, not live health.
Use its approved fields and structured targets; no private notes, contacts,
`person_id`, `tracked_entity` or invented IDs in public source queries.
No automatic refresh, startup catch-up, store/journal call or DB recording of
facts, resources, history or names. Preserve all existing data.
The weekly native job was verified paused November 12; read native
`ReadAutomation` for current status, not the old DB cache. Never resume
without new explicit user instruction.

Retain actual legacy protocol values such as `Macondo-public-metadata/1.0`,
`Macondo-public-metadata/2.0`, `MacondoPublicArtifacts` and reviewed discovery
user-agent/history fields. They are technical identities, not displayed
branding; this rename does not alter robots reviews, providers or GraphQL.

Before a provider's first use in a search, inspect the current native tool
schema and official support/version/deprecation documentation, permissions,
access and free request/item limits. Record `source_checked_at` in temporary
research evidence, distinct from publication/event and retrieval dates.
Reuse that check within the search unless a changed route/error invalidates it.
Unknown current readiness remains unknown; a working old endpoint or installed
adapter is not proof of current permission. Stop unsupported routes and
disclose limits; no automatic failover or scheduled audit crawl. Any alternative
must fit the requested research and have actual same-run source checks.
Freshness code does not connect missing live USAMO or other unsupported routes.

Use native WebSearch/PubMed/FetchUrl or currently permitted explicit fetch
routes without old find/lookup claim/finish/keep or refresh-apply flows.
Partial `--max-requests`, `--max-items`, `--max-bytes`, `--max-seconds` and
`--max-graphql-points` overrides preserve the remaining gateway defaults.
Budgets are finite; failures/pages count, provider spacing applies across
calls and paid spend stays zero. Emitted bytes are not HTTP-response bytes.
For eligible native routes, `requires_native_tools`, `executed: false`, zero HTTP and
no evidence mean **chat must execute the named tools**. The gateway does not
proxy them. Native action counts are not exposed upstream HTTP telemetry.
An exact page-permission decision is not FetchUrl execution or blanket
lab/company access. A `not_permitted` page result blocks the read; follow its
permission/robots reason rather than treating it as a ready handoff.
Temporary fetch metadata and `export_sources` still need
actual evidence-grounded prose before the offline paper export.
Use the existing professional index through read-only authorized bridge
operations when useful, not uninstalled 043 `find_index`.
Devpost, default-commercial Product Hunt, LinkedIn automation, contact
harvesting and unresolved provider/site holds remain excluded. Metadata access
does not grant abstract/full-text reuse. The
earlier November 12 tool audit (owner-local optional: `outputs/macondo_on_demand_tool_audit.md`)
maps the prior routes and gaps. Its documentation checks are **not**
proof of live credentials, current quota, backend versions or evidence freshness.
That earlier audit reused competition/program evidence from **November 11**.
New actual route checks are listed separately below, with their own scope and
times. Recheck the exact allowed page/feed path when used. Disclose missing
coverage; no source list promises completeness.
Do not carry old OpenAlex price/free-window assumptions forward as current
entitlement; consult current official authentication/access documentation.
Do not automatically upgrade an API version that remains officially supported.
Use the requested search response as the runtime check, not an extra health or
quota smoke by default. The stateless research gateway needs no person link;
older lookup contracts still do. Never invent a person ID to force output.

## Actual route evidence, November 12, 2026

This table summarizes saved source-owner evidence, not new calls made while
editing these docs. The catalog is the implemented-interface truth; these
dated receipts separately describe runtime success, partial coverage or a
blocker. **This is not an all-source green/readiness declaration.**
Use the connection acceptance matrix (owner-local optional: `outputs/stargate_connection_acceptance_matrix_20261112.md`)
for dated route acceptance and final integration/freeze evidence, not a new
research run's source checks. Every status below describes those recorded
November 12–13 checks, not today's availability or current external truth.
It supersedes readiness claims in the
historical coverage handoff (owner-local optional: `outputs/stargate_source_coverage_20261112.md`),
not that handoff's dated stored-directory snapshot. The source-owner receipts
below preserve actual calls, including newly completed checks.

| Route group | Actual verification and remaining boundary |
| --- | --- |
| Eight core APIs | Core gateway verification (owner-local optional: `outputs/stargate_core_gateway_verification_20261112.md`): all **15 advertised identifier kinds**, **15 executions / 16 HTTP 200 requests** through the actual gateway. OpenAlex, GitHub, Hugging Face, ROR, Crossref, Europe PMC, HN and PyPI returned temporary evidence/candidates. This clears the old standalone-linkage failures for these research routes, not every provider capability. |
| Funding | NIH/NSF evidence (owner-local optional: `outputs/stargate_funding_scholarly_connections.md`): known project/award, NIH profile and PI+organization, NSF PI+organization and Columbia I-Corps all passed actual gateway reads. NIH exact-MIT recent-award discovery returned HTTP 200 with **valid empty** output for that filter, not no MIT funding. Historical grants retrieved today are not new funding; I-Corps is commercialization exploration, not company financing. |
| arXiv and preprints | Scholarly evidence (owner-local optional: `outputs/stargate_funding_scholarly_connections.md`): arXiv ID/topic, both preprint servers' DOI routes, bioRxiv recent category and medRxiv recent epidemiology window passed the actual gateway. Both `10.1101` and the new `10.64898` DOI prefix work; the official Nov 2025 announcement set Dec 1, 2025 for new DOIs. Versions of one preprint are not separate papers or peer-reviewed findings. |
| Olympiads/competitions | Actual gateway results (owner-local optional: `outputs/stargate_competition_research_20261112.md`): IOI known profile (historical events 2008–2011), IMO 2026 and corrected ICPC **2025 / 49th** latest-completed route passed. ICPC is team/university-only; upcoming 2026/50th finals in April 2027 are not completed results. Resolve latest official edition again for a new current-results question. No broad IOI discovery. |
| Native Web/PubMed | Actual native proof (owner-local optional: `outputs/stargate_native_connection_proof_20261112.json`): WebSearch/FetchUrl worked; PubMed search and actual abstract retrieval of PMID **42766303** recovered at **19:02 UTC** after two transient connector limits. It is not currently described as still blocked. Abstract retrieval is not full-text reading; native handoffs alone are never this proof. |
| Semantic Scholar | **Known-paper lookup now works; topic search remains rate-blocked.** On November 13, 2026 UTC at 05:02:57, the actual gateway and same existing key returned HTTP 200 and one validated paper for `ARXIV:1706.03762` (0.328 s). After 2.21 seconds, the single topic query `robotics manipulation`, years 2025–2026, returned **HTTP 429**, zero evidence (0.136 s). This is a direct provider topic-rate/access limit, **not an MCP failure**; do not label the whole source unavailable or infer bad credentials. Preserve the two November 12 failed known-paper calls, including the recheck after **12 minutes 26 seconds**. Final S2 total: four requests, three 429s and one 200; no further calls for this task, no key rotation, fallback or retry loop. Future quota and retry timing remain unknown. |
| USPTO ODP | **External blocker: required existing key missing**, no ODP research call. Only configuration booleans are disclosed. Supplying already authorized access or deciding separately about it is an owner action; no new account or paid service is authorized. Public-web patent research is not ODP verification. |
| Programs, lab rosters and company/TTO pages | Selected live-verified routes (owner-local optional: `outputs/stargate_sources_labs_programs_formation.md`): NYU/USC each passed the actual gateway/CLI with two HTTP 200 GETs, robots respected and USC 10-second spacing. Actual native reads passed evidence validators and cited export: four roster pages (Resnick alumni/scholars, bounded GRASP, BAIR faculty only), past MIT delta v 2024/25 teams, MIT TLO/Columbia CTV directories and NYU/Jones formation statements. **CDL passed the actual gateway on November 13, 2026 UTC** at 04:57:21/24Z: two GETs returned 200, 12 feed items, 7 matches and 8 temporary evidence/export-source rows, observed/live with exit 0. All three program feeds now have actual gateway proof; feed titles are not article-body or membership evidence. These are selected page claims, not universal current membership, identity or legal incorporation proof; no comprehensive formation feed or Harmonic integration is connected. |
| Held routes | SBIR, Devpost, default-commercial Product Hunt, LinkedIn automation and contact harvesting remain held/excluded. A catalog row, fixture or alternate endpoint does not clear a hold. |

The funding/scholarly owner finished **22 actual API requests**:
NIH **6**, NSF **5**, arXiv **2**, Semantic Scholar **4**, preprints **5**;
USPTO **0**. The final six funding/preprint reads all returned HTTP 200,
including the valid-empty MIT result. These are that owner's totals, not a
combined all-source/native HTTP count. Source compatibility tests and the
final matrix remain separate acceptance gates.

The official-page checks do not lift **19 target holds** or **16 standing
host holds**. Three named-AI-agent robots refusals are precautionary because
FetchUrl's actual user agent is unknown, **not a global wildcard ban**.
Six targets still need review and three need a fresh robots read first.
Permissions and live proof apply to exact routes, not every page on a host.

Read per-result `executed`, `verification_kind`, status, errors, metrics and
limitations. `planned`, native handoff, `empty`, `bounded` and `unavailable`
are not interchangeable. A small successful page is not exhaustive coverage.
The CLI returns exit code **2** for a native handoff (also for input errors),
not a false successful fetch. Bounded/unavailable source results return
**1**; a bounded result may still contain useful explicitly partial metadata.
Always inspect the result, not just the exit code.
Keep provider quota usage/dollar-valued hints separate from actual paid spend;
zero paid spend is not an entitlement to future free calls.

## Dated source and implementation reference, not current readiness

**Baseline reviewed November 10, 2026.** Check current primary terms and the
runtime registry before a new use. Public access, API availability, permitted
purpose, retention and public redistribution are separate questions.

## Read order

1. Existing database facts and safe RPCs.
2. Private recorded observations/history for the authorized question.
3. Prior research/output files, with their original dates.
4. Bounded permitted public evidence for selected identities/artifacts.

An installed collector, legacy schedule or YAML `enabled` flag is not proof
of current source authorization. Do not invoke a broad legacy collector as
a fallback when the bounded route has no supported target.

## Historical bounded adapter registry

`scrapers/providers.py` is the runtime registry for the new targeted refresh
path. `python3 -m scrapers.macondo status --offline --json` reports capabilities.
This is not the complete inventory of historical collectors.
The November 10 baseline listed five enabled metadata adapters and two holds.
This table is historical scope evidence, not today's available-tool inventory.

| Source name | Current targeted scope | State and limits |
| --- | --- | --- |
| `github` | Selected known public software repositories/releases; bounded public repo lists for a known identity when supported | Metadata allowed. No user-profile/contact harvesting, private memberships, employment inference or broad people search |
| `pypi` | Known package JSON facts and release metadata | Metadata allowed. No package installation, code execution, maintainer contacts or download expansion |
| `hn` | Already linked official HN item IDs, minimal factual metadata | Metadata allowed. No sitewide Show HN crawl, comment/body reuse or automatic person identity from a handle |
| `crossref` | Known DOI bibliographic facts | Metadata allowed. No abstracts, author-profile expansion or contact collection |
| `europe_pmc` | Known DOI biomedical bibliographic facts through official REST | Metadata allowed. No author strings, affiliations, abstracts, article text or contact fields |
| `devpost` | None through this path | Permission hold. Do not bypass using guessed endpoints, legacy scripts or third-party mirrors |
| `product_hunt` | None through this path | Permission hold for default-commercial use; explicit commercial permission not established |

All broad discovery remains paused. `query_enabled` is a source-route capability,
not permission to ignore task scope or other approval gates.

The dedicated CLI refresh planner is offline, makes no database/provider
request and writes nothing. Applying resolves only selected stored identities.
Use explicit caps: default 5 requests/10 items, hard maximum 20 requests/50
items per job, shared across sources; failed calls consume request budget.
No retries or pagination outside that total budget.

The former refresh workflow required saving and verifying observations.
It is paused, not the current research path. **Provider fetch success is not
DB save success.** Current research must not call persistence or journal
operations; keep evidence only in the temporary local bundle and paper.
Retain the generated refresh run ID. An exact retry of an already-finished
run returns `refresh_finished` atomically; it is not a second successful
refresh. Do not generate a new journal ID or repeat HTTP requests just to
retry persistence of an already returned result.

## Other researched surfaces, not implied adapters

| Surface | Potential permitted route | Important boundary |
| --- | --- | --- |
| OpenAlex + ROR | Dated author/work/institution metadata | OpenAlex quotas depend on key/access route; author merges and affiliations need review; not current enrollment |
| Europe PMC/PubMed, arXiv, bioRxiv/medRxiv | Bibliographic metadata, IDs, versions, dates and links | Metadata rights differ from abstract/full-text/PDF rights; preprints are not peer review |
| Semantic Scholar | Existing authorized academic graph routes | Shared unauthenticated allowance is not a personal quota; release/API license and attribution matter |
| ORCID | Separately evaluated annual CC0 public file or licensed route | Public API noncommercial/revenue-product restrictions; no continuous commercial polling by assumption |
| Hugging Face | Public model/dataset/card/revision metadata | No inference spend, model weights, private/gated material or automatic employment inference |
| Papers with Code | Manual discovery on revived `paperswithcode.co` | Current automated API/feed/license not established; old endpoint/rights are not inherited |
| Official lab/institute pages | Dated limited role/affiliation references, reviewed per site | No universal open roster license; Broad reproduction and HHMI commercial-content restrictions are material |
| Official talent/competition archives | Exact award/team/year facts with permitted retention | Protect minors; distinguish camp/qualifier/medal; team result without roster is not a person result |
| University TTO and portfolios | Explicit license/startup/role claims where stated | Available technology, university investment, alumni status and patent inventorship do not imply licensed spinout/founder status |
| NSF/NIH/SBIR | Agency award metadata, recipients, phase and IDs | PI is not every participating team member; university awards are not personal/company financing |
| USPTO/PatentsView | Current authorized account/product route only | Account/MFA/profile compliance, endpoint limits and migration status; no new account creation here |
| WIPO/Google Patents | Manual verification within terms; separately approved licensed/cloud products | WIPO website automation prohibited; BigQuery can cost money; no presumed free general website API |
| Greenhouse/Lever/Ashby | Known boards, published and listed jobs | Not candidate APIs; jobs do not prove hires; Ashby unlisted jobs stay excluded |
| SEC Form D | Official filings, minimal entity/date/offering facts | Offering/sold amounts are not independently verified closed rounds; no addresses/contact collection |
| RDAP/CT | Known-domain corroboration | No global zones, redacted contacts, stealth deanonymization or ownership claims from certificates alone |
| LinkedIn | No automated route in this workflow | Do not scrape logged-in/public profiles, bypass controls or use harvested contacts |
| Commercial data providers | Only a separately approved entitlement and data-use contract | No Harmonic account/integration. No new account, free trial, paid call, upload or vendor dependency by implication |

For dated research links, quotas, costs, rights and source-specific uncertainties, use
the integrated research (owner-local optional: `outputs/macondo_phase2_research.md`) and its four
annexes, then verify current official documentation. The tables above do not
authorize new integrations automatically.

## Accepting or changing a source

1. **Define the question.** State the useful claim, existing person/artifact
   IDs, audience and why stored evidence is insufficient. Avoid contact fields.
2. **Find the official route.** Record documentation and terms URLs, provider,
   retrieval date, ownership and supported API/feed/manual access. A reachable
   endpoint is not an advertised API or a reuse grant.
3. **Review rights.** Check automated access, purpose, retention, attribution,
   display, public sharing, derived answers, external-LLM processing, deletion
   and minors/privacy rules. Mark unknowns unknown. Do not transfer private
   notes or confidential prompts just because a provider offers AI features.
4. **Check account/cost gates.** Existing credentials are not unlimited credits.
   Obtain explicit approval before a new account/trial, paid request, paid
   product, auto-top-up or recurring commitment. Do not ask for a Harmonic key.
5. **Design narrow targets.** Prefer known public artifact IDs. Specify shared
   request/item/time caps, rate/backoff, allowed hosts and safe redirect rules.
   Exclude private/local endpoints, executable downloads and sensitive fields.
6. **Preserve provenance.** Keep source/external ID, canonical evidence URL,
   observed date, published/event date where available, retrieved date,
   fact/claim type, payload fingerprint and verification/permission status.
   Source identity is not person identity.
7. **Implement and test offline first.** Fixtures must cover missing IDs,
   duplicate/repeated observations, ambiguous identity, null/absent fields,
   errors/rate limits, partial pagination, budget exhaustion, redirects,
   credential/sensitive-field redaction and holds that cannot be bypassed.
8. **Wire the safe path.** Expose the source through the bounded registry/service,
   not a default full collector. Keep global schedules paused; adding a
   definition or adapter must not start network traffic.
9. **Validate through the real entry point.** An authorized small live check
   must use the same research tool and bounds, verify retrieved evidence for
   the paper, report partial failures and leave the database untouched. Offline fixture success
   alone is not evidence of live freshness, coverage, permission or accuracy.
10. **Document the state.** Name what is implemented, enabled, held, tested and
    live-verified. Add a registry reason and update this guide. Stop if a source
    needs unapproved rights, account access, spend or broad collection.

## Evidence and change semantics

- Dates have different meanings: **event/published**, **observed** and
  **recorded/retrieved**. Never substitute an API fetch time for an actual
  graduation, job start, company launch or funding date.
- Separate a source fact, a provider inference, an identity match, a reviewer
  interpretation and a private workflow event.
- Missing, null, stale, not-found, forbidden, failed and unchecked are distinct.
  Do not erase a rich fact because an incomplete source response omits it.
- Deduplicate source IDs, DOIs/work versions and repeated evidence before
  computing counts/ranks. Preserve competing claims rather than invent a merge.
- First observation establishes a baseline. It is not automatically a new
  company, role or artifact. Unknown legacy history stays unknown.
- Record successful/failed/partial status and real request/item totals.
  A cursor is meaningful only when its associated observations were saved;
  do not advance it past unsaved work.
- Keep user review checkpoints explicit. A returned result is not an
  acknowledgment that Veronica saw or reviewed every item.

New private observations are readable with `evidence PERSON_UUID --via-factory`
after administrative execution of that read plan. To include those observations
in ranking without overwriting public profiles, use the owner-only local
`rank --input-file` bundle described in the [operating guide](macondo.md).
Public search ranking and a private evidence-bundle ranking are different
candidate/evidence views; do not imply one automatically contains the other.

## Curated sector-map import plans

Once both curated source JSON files are available, the assistant can validate
them and generate the administrative operations without executing anything:

```bash
python3 -m scrapers.scouting_sector_maps --input /absolute/outputs/macondo_sector_maps_research_led.json --input /absolute/outputs/macondo_sector_maps_engineering_led.json
```

The paths are placeholders for actual absolute repository paths. The helper
accepts the agreed version-1 `{schema_version, as_of, scope, sectors}` research
schema, not the definitions catalog. It checks actual sector IDs, public
credential-free URLs, dated claims, duplicates, professional-only metadata
and per-sector starter coverage. Each rich definition/company claim must fit
the store's 20 KB limit. The complete initial import must include all ten
sectors from both files.

Output status is `requires_factory_execution`, with ordered `operations`,
arguments and SQL: create/update stable domain-ID companies first, then save
rich map definitions and explicitly sourced company memberships. The default
budget is at most 100 operations; `--max-operations` may lower it. There is
deliberately **no `--apply`**. Planning makes no network/database request,
creates no people, writes no files and performs no live import.
Each dated sector-company claim gets its own company operation and its own
primary source citation. Shared domain IDs refer to one company, while the
separate immutable claim records retain the different sector/source snapshots.
Each payload contains only that claim's own sector context. The union of a
company's sector associations comes from its explicit map memberships, not a
batch-wide field that could manufacture an alert about an unchanged old claim.

Preserve all dated cross-sector company claims, including null/unknown
stage or funding. Labs/professors/PhD programs/programs/investors remain cited
resource references in the rich definition, not automatically matched people.
Only an explicit verified mapping to a known existing lab UUID may create a
lab link. A company is not evidence of a current student founder.

Execute requested plans through the authorized administrative bridge only
after its migration/access checks pass. Then verify all ten rich definitions,
expected company memberships and retained source claims by reading them back.
Do not call the maps imported merely because this helper ran. Repeating the
same files must not duplicate memberships/evidence or erase richer definitions;
later partial updates must preserve prior resources and claims.

Offline checks:
`python3 -m unittest discover -s tests -p test_scouting_sector_maps.py -v`.

## Curated definitions are not collectors

`scrapers/config/macondo_catalog.yaml` is an editable, versioned starter set.
Every entry's membership claim is `none` and permission defaults to manual
review. Its programs, eligibility and topics do not populate people, prove
membership, enable a source, modify scoring or justify a scrape.
See the [catalog contract](macondo_catalog.md).

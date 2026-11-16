# Stargate: on-demand research and historical expansion entry points

## Current workflow, November 12, 2026

```bash
python3 -m scrapers.stargate research --query 'robotics researchers and their recent work'
python3 -m scrapers.stargate research --fetch --source crossref --identifier-kind doi --identifier 10.1038/nphys1170 --max-requests 1 --output-file /ABS/NEW_EVIDENCE.json --json
python3 -m scrapers.stargate research --export --input-file /ABS/BUNDLE.json --output-file /ABS/PAPER.md
python3 -m scrapers.stargate research --export --input-file /ABS/BUNDLE.json --output-file /ABS/PAPER.md --names-file /ABS/SELECTED.csv
```

Planning is offline and unexecuted. `research --fetch` is explicit network
opt-in for one source/public query without DB linkage. Factory chat uses
current native WebSearch/PubMed/FetchUrl or stateless fetch routes to gather
temporary evidence, then synthesizes the cited paper. The exporter renders
validated Markdown and a separate explicitly selected-name CSV. No provider
HTTP or new paid LLM in the exporter; no database facts, journals or names.
Use the `pdf-document` skill only when an actual PDF is requested.
Read the existing professional index only through authorized read-only bridge
operations; 043 `find_index` is not required or installed by this workflow.
Verify current source/tool support and limits, recording `source_checked_at`
separately from publication dates. See the [operating guide](macondo.md).
`scrapers.macondo` and the old document paths remain compatibility aliases.
Canonical research schema: `stargate.research.v1`; legacy
`macondo.research.v1` inputs still work. The outer `macondo.v1` transport and
unchanged Macondo public DB payload are explicitly legacy, not renamed data.

Use `scrapers.research_sources.list_routes()` as the single route catalog.
Structured fetch inputs contain `{source, query, freshness?}` and approved public
target fields in an owner-only JSON file. Partial budget overrides retain
gateway defaults; failures/pages count, paid spend stays zero. Native fetch
returns `requires_native_tools`, `executed: false`, zero HTTP and no evidence;
execute the named tools in chat. Page permission decisions do not execute
FetchUrl or grant blanket lab access. Temporary `export_sources` are metadata,
not finished prose. See [current route status and blockers](macondo_sources.md).

Every new current external-research question needs actual source checks
this research run, recorded in `freshness_context` with UTC start, public
scope, normalized policy, selected sources and explicit outcomes/reasons.
Use `scrapers.research_freshness.normalize_policy()`: no global day TTL;
date filters are source-specific. Planning stays offline; help/config/
architecture, archive formatting and stored-count reads trigger no source
calls. Stored reads remain read-only, not DB refreshes.
Unmarked old exports remain archive/as-of, original dates retained, never
restamped current. Keep retrieval/publication/revision/activity/event clocks
separate, unknown dates unknown and year precision intact; old papers and
medals remain valid. Native receipts are caller-reported, not machine-attested.
No current evidence means limitations, not invented findings. See the
[current/archive contract](macondo.md#current-research-and-archive-exports);
independent QA on November 16, 2026 (UTC) validated offline core/CLI behavior
and selected live source reads; see the
validation report (owner-local optional: `outputs/stargate_freshness_independent_validation_20261116.md`)
for the exact scope and limits.

## PAUSED historical expansion reference

Everything below preserves earlier authoring interfaces. It is **not current
operating permission**: do not execute find/lookup claim/finish/keep, v2
maintenance, refresh-apply, schema installs or the prior activation gate chain.
043/044, mission-v4 and strict-profile/storage-persistence work remain paused.
The native weekly job was verified paused November 12; native status wins
over old cached DB automation fields. No automatic catch-up or recording.

These are assistant-facing interfaces. The assistant runs the commands;
Veronica does not need to type them. Local code and passing fixtures do not
establish that migrations 043/044 are installed or authorize live execution.
The administrative bridge must execute and verify each requested operation.

## Find: index first, optional live lookup, explicit keep

```bash
python3 -m scrapers.macondo find --query robotics --via-factory --json
python3 -m scrapers.macondo find --query robotics --index-file /ABS/index.json --json
python3 -m scrapers.macondo find --claim --max-lookups 10 --via-factory --json
```

The first command returns an unexecuted `find_index` plan. Execute it through
the administrative connection and save its exact response as owner-only
JSON. It is a private compact-index read, not a provider search or a review
checkpoint. Follow `after` even when a truncated scan page has no matches.
An untimestamped receipt is labeled untimestamped, never called fresh.

The claim command returns an unexecuted `lookup_claim` plan. The server must
reserve the interactive UTC-day and OpenAlex budgets **before** provider
HTTP. The default is ten lookups; thirty is the claim ceiling, not permission
to reset a daily limit. The adapter also has its own request, item, cost and
byte bounds. A single response page is at most thirty results; the adapter
library's larger ephemeral item ceiling does not enlarge that page or the
finish manifest.

After executing the claim and saving its actual receipt:

```bash
python3 -m scrapers.macondo find --query robotics \
  --index-file /ABS/index.json --live --lookup-receipt /ABS/claim.json \
  --session-file /ABS/new-session.json --json
```

The index is validated before any provider request. Refused, expired or
replayed claims cannot run HTTP. A local exclusive execution marker also
blocks reuse of the original receipt, including copied receipts. This guard
is local to this checkout; it is not a distributed execution authority.
Unknown provider usage is conservatively charged in the finish plan rather
than retried. No credentials, contacts, notes or raw provider payloads enter
the professional result projection or provider query.

OpenAlex topic lookup searches works and their authorships, not author names.
Untracked authors become compact `person_candidate` facts with
`review_only: true`, `identity_status: unconfirmed_provider_candidate` and
no person link. This creates no builder, identifier binding, lab membership
or confirmed affiliation.

The response includes an unexecuted `lookup_finish` plan with usage, bounded
error codes and a digest manifest, not raw candidate payloads. Execute finish
before keep. Optional session files use mode `0600`, exclusive creation and
a 24-hour lifetime; no file is overwritten.

```bash
python3 -m scrapers.macondo find --session-file /ABS/new-session.json \
  --keep RESULT_ID --finish-receipt /ABS/finish.json --via-factory --json
```

Only selected complete live facts enter the unexecuted `lookup_keep` plan.
Its `expected_receipt` is the opaque `keep_token.receipt_version` from the
actual returned finish receipt, never a guessed claim/finish increment.
The session, finish request and selected digests must match. Index entries
are already stored and are not saved again. Tracked-person identity
proposals do not silently become confirmed links. The server still applies
its storage, relevance and identifier non-overwrite gates. Showing results
never marks a person or list reviewed.

Known nonperson entity facts use the existing public adapter link, not name
or organization inference. Before a result is displayed or hashed, the session
validates an exact `tracked_entity: {kind,id}` and normalizes it to the locked
keep fields `entity_type` and `entity_id`. Source, URL and data stay unchanged.
Malformed, conflicting or person-plus-entity links are rejected. Older raw
sessions must be rebuilt rather than changing a fact after its digest.
Catalog existence and source/relevance admission remain server checks.
Unlinked grant/team discoveries gain no link or reviewed relevance from this
conversion, and SBIR access stays held.

All interactive plans measure the actual SQL serializer and refuse a
payload above **48,000 SQL bytes**. They do not silently save a smaller
selection or raise the cap.

## Opt-in v2 maintenance

```bash
python3 -m scrapers.macondo maintain --v2 --json
python3 -m scrapers.macondo maintain --v2 --input-file /ABS/plan.json --json
```

The first command returns only an unexecuted `bootstrap_expansion` read.
The second is offline. Its owner-only plan must contain a contract-v3
`provider_plan`, selected target IDs, scheduler version, batch sequence and
the explicit six-dimension `v2_budget` from the approved policy.
Resource claims also require exactly one `resource_job` descriptor containing
only `source`, `identifier_kind`, `target`, and `tracked_entity: {kind,id}`.
Its singleton target ID is `source:sha256(...)`, using canonical UTF-8 JSON
of `[source, identifier_kind, target, tracked_entity]`. The preflight checks
that exact binding, the complete descriptor's 2,048-byte cap and the three
approved program feed IDs. The server, not a local definition, verifies that
the exact tracked entity exists and source permission remains valid. People
claims forbid both this descriptor and the optional resource payload bound.

Plain `--apply --via-factory` is an embedded-Python interface requiring
explicit administrative-operation and actual automation-reader callbacks.
It is not the Factory scheduled-job entry point. The production Factory
workflow uses the staged file handoff below, with no Python callbacks or
administrative credentials in the local process.

### Build a people plan from the original directory

New sidecar `bootstrap_expansion.candidates` are identifier routes, not a copy
of the historical people directory. An empty route index does not erase
existing GitHub or OpenAlex identifiers. Do not bulk-copy people into it.

After the mandatory candidate-free private startup bootstrap, run:

```bash
python3 -m scrapers.macondo maintain --v2 --build-plan --json
```

This returns two **unexecuted** private read plans: original `bootstrap`
with a fair cohort of at most 40, and candidate-free `bootstrap_expansion`.
Execute both through native Supabase and save their actual result objects
as `/ABS/bootstrap.json` and `/ABS/expansion.json`, mode `0600`. The installed
expansion policy and slot state must be present. A local mission candidate,
missing migration, storage hold, completed slot or stopped slot is a blocker,
not permission to invent a plan.

```bash
python3 -m scrapers.macondo maintain --v2 --build-plan \
  --input-file /ABS/bootstrap.json --expansion-file /ABS/expansion.json \
  --output-file /ABS/new-plan.json --json
```

This reuses `context_from_bootstrap` and `plan_maintenance(adapter_mode=True)`.
GitHub handles and existing artifact URLs come from the original fair cohort.
The existing original-directory reader performs one bounded `builders`
read, selecting **only `id,openalex_author_id`** for those exact cohort IDs.
It does not search names, rank a different population, traverse all people,
infer identities, copy directory rows or make provider requests. The planner
retains its existing fair 20-person selection per pure planner call, then
combines bounded slices so **all policy-eligible people in the original
40-person window**, and all their source jobs, remain in the saved plan.
Execution still shares one installed budget; this does not promise all jobs
can run in that budget or authorize scanning past unfinished jobs.
The builder probes the entire bounded original cohort with that pure planner
before selecting routable people. Route-less first entries therefore cannot
hide a later known GitHub or GitHub-less OpenAlex identity in the same
40-person window. Missing or held identifiers stay unknown, never fresh.
An entirely route-empty original window produces a plan with no provider
jobs. Its staged execution may request one metadata-only claim/commit through
the existing v2 operations. A zero-person population returns `no_candidates`
without saving an invented scan window. Planning itself never advances a
database cursor.

To avoid even that local directory request, add
`--directory-file /ABS/directory.json`. It must contain an actual bounded
read receipt shaped as `{"people":[{"id":"UUID","openalex_author_id":null}]}`,
with exactly one row for every bootstrap cohort ID, no extra fields or
people. Non-null author values must be stored `A<digits>` IDs or their
`https://openalex.org/A<digits>` forms, never name matches. Only existing
GitHub and OpenAlex routes are requested by this narrow entry.

The exclusive owner-only output contains the contract-v3 provider plan.
Scheduler version, batch sequence and slot come directly from the expansion
receipt, not the older bootstrap version or arithmetic. The six-dimensional
window budget uses the lower installed slot/day ceiling in all six dimensions,
with bytes additionally bounded by measured storage headroom. Provider leaves
and individual claims retain batch caps (at most 20 requests, 50 items and
64,000 bytes), source caps and the 48,000-byte SQL limit. The window is not
silently reduced to the legacy 20-request/50-item total.
These are planning ceilings, **not** a reconstructed remaining ledger:
the actual claim still enforces current shared day/slot/source capacity,
legacy reservations and storage. No counters are reset. No lists or maps
are automatically reviewed. Feed this saved plan into staged `prepare`.

This entry has cold-process fixture coverage. It is not evidence that
043/044 or the candidate policy have been installed in production.

### Production native-tool handoff

The assistant, not Veronica, performs these steps. Every input, receipt,
automation proof and saved state is an absolute regular owner-only (`0600`)
JSON file. Output state paths must be new; existing files are never replaced.
Do not use the historical first-maintenance UUID or replay a completed slot.

1. Read actual local `ReadAutomation` for
   `macondo-weekly-refresh-and-coverage-review`. Save its full exact returned
   text as `raw_read_automation`, alongside `read_at` (aware UTC ISO time),
   `automation_id` and `execution_location: "local"`. This is evidence of a
   native read, not a request to enable or change the automation. The proof
   must be at most 120 seconds old when used for a new claim or provider
   group. Paused, missing, stale or unknown status blocks new work.
2. Use `--build-plan` above with the actual installed policy and bounded
   original bootstrap selection. Then run:

   ```bash
   python3 -m scrapers.macondo maintain --v2 --stage prepare \
     --input-file /ABS/plan.json --automation-file /ABS/automation.json \
     --output-file /ABS/state-1.json --json
   ```

   This performs no HTTP or database request. It freezes a stable run UUID,
   preflights the whole group and returns `pending_plan.sql` for
   `maintenance_claim_v2`.
3. Execute that exact SQL with the connected native Supabase
   `execute_query` tool for project `cmwdbmkgkjzszpegduhe`. Save only the
   actual operation's `result` object, not a generated plan or MCP wrapper,
   as `/ABS/claim.json`. Read actual `ReadAutomation` again and save a fresh
   proof before executing:

   ```bash
   python3 -m scrapers.macondo maintain --v2 --stage execute \
     --input-file /ABS/state-1.json --claim-file /ABS/claim.json \
     --automation-file /ABS/automation-fresh.json \
     --output-file /ABS/state-2.json --apply --via-factory --json
   ```

   The local process does not call Supabase. It validates the actual first
   claim, budget, source, lease and native automation proof. Immediately
   before HTTP it creates an exclusive one-shot marker. It persists the
   whole returned group before building `pending_plan.sql` for
   `maintenance_commit_v2`. A copied pre-execution state cannot rerun HTTP.
   If automation was paused after a real claim arrived, the handoff accepts
   that authority only to produce an honest zero-HTTP, nonfinal settlement,
   with no source-health update or completeness cursor. Its local authority
   is consumed too, so resuming the automation cannot make an older copied
   state execute HTTP. Unknown or stale status likewise never permits HTTP.
   Such settlements send `visited_target_ids: []`, so nobody is falsely
   marked checked and the deferred selection stays available for a later
   properly authorized run.
4. Execute that exact commit SQL through the native Supabase tool. On
   uncertain outcome, read back the existing run/receipt, or retry that same
   commit SQL only. Never rerun the provider. Save the actual result object
   as `/ABS/commit.json`, obtain fresh automation proof, then run:

   ```bash
   python3 -m scrapers.macondo maintain --v2 --stage advance \
     --input-file /ABS/state-2.json --commit-file /ABS/commit.json \
     --automation-file /ABS/automation-next.json \
     --output-file /ABS/state-3.json --json
   ```

   This replays saved groups locally with cached results only. It advances
   exclusively from the server's `scheduler.version` and
   `next_batch_sequence`. It returns the next claim SQL, or a completed or
   blocked result. Repeat steps 3–4 only for that returned pending plan.
5. Read back private compact slot status, health and gaps with the native
   bridge. Passing local tests or producing SQL never proves installation,
   authorization, a successful database write or fresh coverage.

State journals preserve claims, results, commit arguments and receipts.
They bind the original plan and exact regenerated SQL with SHA-256 hashes.
Actual receipts must match run, slot, lane and batch sequence, include the
claim policy hash, and expose the separate claim/commit storage components.
Public normal commit status is `skipped` for zero HTTP with no facts/resources,
otherwise the submitted result status (default `observed`). `committed` is an
internal run state, not the public success status. Staged advance checks the
exact public status against the frozen result; scans require `scanned`/`no_op`.
When present, the nonnegative integer control charge is a third component:
total equals claim plus commit plus control, within the reservation.
Resource receipts must include the authoritative 20,000-byte slot budget;
its post-commit remainder is not reduced by the claim a second time.

Metadata scans are people-only, use the exact next original ordered prefix
of 1–40 IDs and reserve bytes only. A claimed scan has
`execute_provider_reads: false`, which is valid metadata settlement authority.
It never invokes a provider callback. A `scanned` commit advances only the
original scan frontier; a post-claim pause produces `no_op` without advancing.
Both keep visited IDs, provider results, health, errors, gaps and usage empty
and default to `slot_final: false`. Normal zero-HTTP provider settlements never
advance that frontier. Historical replay preserves the saved scanned/no-op
choice, but cannot authorize any future claim without fresh active proof.
The client scans only past people whose required source attempts actually
settled, including intentionally bounded attempts with all emitted facts
committed; bounded-history diagnostics remain, not fake freshness or backfill.
Local tests do not prove the corresponding SQL is installed or activated.
The local marker is a checkout crash/replay guard, not a distributed
authority. Unknown provider outcome or over-limit settlement stops without
inventing zero usage or retrying HTTP. State paths appear in the compact CLI
response; the private result journal is not printed in full.

`expansion_planner.preflight_v2_claim` selects a bounded ordered target
prefix **before** claim/HTTP. The caller must supply an adapter-derived
maximum fact count per target. It never assumes one fact for an arbitrary
source. The wire bound includes conservative astral-Unicode escaping and
metadata overhead. Provider jobs must be rebuilt for only that selected
prefix.

After HTTP, `pack_v2_commit` treats the entire executed job/shared request
group as indivisible. It emits one complete commit plan, or retains the
original facts, provenance and shared usage without executable SQL or a
provider retry. Cross-claim zero-HTTP settlement is deliberately unavailable
until its authority and accounting contract are approved.

People targets use UUIDs. Resource targets are explicit bounded IDs;
resource result objects keep their role, funding and provenance context.
Resource work remains limited to ten requests, twenty items and **20,000
charged-growth bytes per slot**, cumulatively enforced by the runner and
server. Serialized payload size never substitutes for server storage growth.
Only authoritative receipt scheduler fields advance the next batch; a
claim version is not a scheduler version.

## Known Hugging Face rank identifiers

An owner-only ranking bundle may project an existing explicit private route
value into `people[].huggingface_username`. The CLI validates that handle
with the same pure parser as the Hugging Face adapter and preserves it only
as local rank context. It is not a `builders` column or database select.
Names, equal GitHub usernames and repository links do not create an HF
account identity. A matching known namespace remains artifact association,
not verified authorship. No ranking weights change.

# Stargate across new chats

Stargate is a **people tracker and talent/research/resource directory**.
Company formation adds context; it is not required. Medalists, nonfounders,
researchers, labs, programs and useful resources remain valuable independently.

**Current local workflow, November 12, 2026:** choose research tools when
Veronica searches, gather temporary evidence, synthesize a cited downloadable
paper, and export explicitly selected names separately. No automatic refresh,
startup catch-up or database recording. Existing data stays intact.
The local seed `2026-11-16.stargate.3` is **not installed in the database**.
The existing DB mission remains historical v1 metadata.

Macondo is the legacy product alias. Keep the single mission at
`scrapers/config/macondo_mission.yaml`, the existing helper
`scrapers/macondo_startup.py`, hook and linked `docs/macondo*.md` paths.
The canonical CLI is `python3 -m scrapers.stargate`; the old module remains
compatible. These retained names do not duplicate mission state.

## What loads automatically

| Layer | File or operation | What it does |
| --- | --- | --- |
| Optional personal routing (machine-local) | `~/.factory/AGENTS.md` (not distributed) | Routes Stargate and legacy Macondo questions to this project; leaves unrelated work alone |
| Project instructions | [`../AGENTS.md`](../AGENTS.md) | Establishes purpose, evidence rules, startup steps and authorization limits for repository chats |
| Declarative seed | [`../scrapers/config/macondo_mission.yaml`](../scrapers/config/macondo_mission.yaml) | Versions the mission and policy; contains no private people, credentials, live counts or automatic-update claim |
| Project SessionStart hook | [`../.factory/hooks.json`](../.factory/hooks.json) | Runs the read-only [`startup helper`](../scrapers/macondo_startup.py) at startup/resume/clear/compact and adds local context |
| Legacy anonymous-safe public purpose | `public.macondo_agent_manifest()` | Unchanged Macondo-branded generic payload, labeled legacy; never private mission, counts, gaps, list names or activity |
| Read-only private bootstrap | `public.macondo_chat_operation('bootstrap', arguments)` | Orients questions about the existing stored directory; old maintenance/automation metadata never authorizes a refresh |

The hook reads the fixed mission seed and may use the existing local anonymous
credential for **one** read-only public purpose request. The request has a
three-second wall-time cap and a 16 KiB response cap, with no retries, redirects
or proxies. Only an allowlisted generic static manifest can enter the context.
The hook never uses a service-role credential, prints a credential, reads
private records, calls a provider, writes files or schedules a task.
If the request fails validation or is unavailable, context clearly labels the
local mission fallback **NOT LIVE DATABASE STATE**. Even a successful public
purpose read does not establish private coverage, freshness or update status.
The public function must be deployed and match the strict generic manifest
contract before the live branch can succeed. A missing or changed function
causes the explicit local fallback, not a live-purpose claim.
`python3 -B` avoids writing Python bytecode caches.
The hook input's working directory, transcript path and other fields never
select a file to read or a command to run.

The active marker is `STARGATE_SESSIONSTART_V1`. A validated old public payload
uses `STARGATE_LEGACY_PUBLIC_MANIFEST_LIVE_V1` and
`public_purpose_source=legacy_live_public_manifest`; its JSON still contains
`"product":"Macondo"` exactly. Do not rewrite it to Stargate or claim a DB
rebrand. Without that read, `STARGATE_PUBLIC_MANIFEST_UNAVAILABLE_V1` labels the
local fallback. Old `MACONDO_*` markers below are dated historical proofs only.

Personal routing is outside Git and applies on this machine only. The project
files must be present in the checkout used by a new chat. They are not an
organization-wide setting, a database-only memory feature or a deployment.
Do not promise that another machine has the personal routing file.

## Required first read

For a question about the existing stored directory, coverage or private state:

1. Load the project instructions and the [operating guide](macondo.md).
2. Execute the private `bootstrap` operation through the connected Supabase
   administrative tool for the correct project. Default arguments are
   `{"include_candidates": false, "candidate_limit": 20}`. This is a read,
   not authorization for a collector or mutation.
3. Inspect the returned `checked_at`, mission, policy, runtime, coverage,
   maintenance, gaps, automation and next actions before answering.
4. Read relevant stored evidence without changing it. Old due-policy, mission
   and cached automation fields are historical configuration, not current
   operating permission. Never claim or commit maintenance from this read.
5. If the connection or operation is unavailable, say so. A local seed or
   historical verified snapshot must be labeled local/dated, not current.

The operation returns schema version 1:

```text
schema_version, checked_at, mission, policy, runtime, coverage,
maintenance: {
  scheduler: {cursor, version, last_run_id},
  candidates: [], due_lists: [], due_maps: []
},
gaps: [], automation, next_actions: []
```

Candidates are omitted by default. Routine research does not request a
maintenance candidate cohort or execute a claim.
Do not put private candidate details into the public mission seed or startup
context. Private reads use the administrative bridge, never the anonymous
local key. A generated SQL/Factory plan is **not** an executed bootstrap.

For “best people” in the existing directory, bootstrap is the orientation step, not the complete
ranking evidence. Continue with the selected cohort's private observations
and the actual evidence-based ranker as described in the operating guide.

## On-demand research and current tools

Public-only research does not require a private database connection.
Planning and export stay offline. Only explicit `research --fetch` opts into
source-network reads for the requested public research:

```bash
python3 -m scrapers.stargate research --query 'robotics researchers and their recent work'
python3 -m scrapers.stargate research --fetch --source crossref --identifier-kind doi --identifier 10.1038/nphys1170 --max-requests 1 --output-file /ABS/NEW_EVIDENCE.json --json
python3 -m scrapers.stargate research --export --input-file /ABS/BUNDLE.json --output-file /ABS/PAPER.md
python3 -m scrapers.stargate research --export --input-file /ABS/BUNDLE.json --output-file /ABS/PAPER.md --names-file /ABS/SELECTED.csv
```

Planning returns an **offline, unexecuted** source/tool plan. Fetch selects
one catalog source and approved public query, with no DB linkage or private
notes/contacts. Use `scrapers.research_sources.list_routes()` as the single
route catalog. Partial budget overrides retain gateway defaults; failed
calls/pages count and paid spend remains zero. Eligible native routes return
`requires_native_tools`, `executed: false`, zero HTTP and no evidence.
Factory chat must actually call the named WebSearch/PubMed/FetchUrl tools;
the gateway does not proxy them. A page permission decision is not a read
or blanket lab access. Fetch metadata is not yet a paper or identity proof.
Chat synthesizes cited prose, not a paid LLM service or the exporter. Keep
evidence temporary and local, cite what was actually retrieved, and use the
`pdf-document` skill only when an actual PDF is requested.
Selected-name CSV export is separate, explicit and never a database save.
No facts, resources, journals, history or names are recorded in the DB.
Do not route through uninstalled `find_index`, lookup claim/finish/keep,
`refresh --apply`, or 043/044 maintenance.

Every new current external-research question requires actual source checks
**this research run**, with UTC start, public scope, normalized policy,
selected sources and explicit `source_outcomes` in `freshness_context`:
`checked_this_run`, `checked_empty`, `failed`, `blocked` or `not_checked`,
with reasons for gaps. Use `scrapers.research_freshness.normalize_policy()`:
require current fetch by default, no global day TTL, source-specific filters.
Planning remains offline; help/config/architecture, archive formatting and
stored-count reads do not trigger remote research. Bootstrap stays read-only.
Unmarked old exports are archive/as-of, original dates retained, never
restamped current. Keep retrieval/publication/revision/activity/event clocks
separate, unknown dates unknown and year precision intact; old papers and
medals remain valid. Fetched now is not new activity/founding/membership.
Native receipts are caller-reported, not machine-attested; timestamps/JSON
do not prove tool calls. No current evidence means limitations, not invented
findings. The [current/archive contract](macondo.md#current-research-and-archive-exports)
defines the bundle, not a new schedule or DB write. Independent QA on
November 16, 2026 (UTC) validated offline core/CLI behavior and selected live
source reads; see the validation report (owner-local optional: `outputs/stargate_freshness_independent_validation_20261116.md`)
for the exact scope and limits.

Before using a source in a search, inspect its current tool schema and
official API support/version, deprecations, access, free limits and reuse
rules. Record `source_checked_at`, separately from publication/event and
evidence-retrieval dates. A static adapter list, old audit, successful
historical smoke or working retired endpoint is not current authorization.
Disclose unavailable/unverified routes; no automatic failover, fabricated
source use or quiet retry. Any permitted alternative still needs an actual
same-run check within the requested research.
The November 12 tool audit (owner-local optional: `outputs/macondo_on_demand_tool_audit.md`)
is an earlier dated route guide, not proof of live credentials/quota or source freshness.
The [current source guide](macondo_sources.md) links newer actual route
verification and remaining blockers; do not treat earlier failures as ongoing
after documented recovery or infer all-source readiness from selected successes.
Use the connection acceptance matrix (owner-local optional: `outputs/stargate_connection_acceptance_matrix_20261112.md`)
for dated acceptance/final-gate evidence, not this run's source checks or the
old coverage handoff's runtime claims. Stored counts remain dated evidence.
Do not upgrade an API solely because a newer version exists while the current
one remains officially supported. An incomplete result is not complete coverage.

Read relevant stored evidence through the read-only bridge if it helps the
question. A missing paper, artifact, lab roster or company is a coverage
limit, not negative evidence about talent. Keep the
[source/privacy rules](macondo_sources.md); metadata access does not grant
abstract/full-text reuse. Never send private notes or contacts to providers.

Recommend an additional API only for a concrete unmet need. State what it
would add, why existing stored/public sources are insufficient, and its
access, price and reuse limits. No Harmonic account, key or allowance exists
or is required; its documentation is reference architecture only. Do not
create accounts, begin trials, buy access, collect contacts or override source
holds without the relevant explicit authorization.

## Automatic work is paused

At **2026-11-12T17:22:49.155Z**, fresh native `ReadAutomation` verified
`macondo-weekly-refresh-and-coverage-review` (displayed UUID
`fe7097eb-8198-4b07-8431-c8e2eaae744d`) **paused**. Only its status changed;
prompt, name, cron and delivery matched the prior exposed readback.
See the sanitized evidence (owner-local optional: `outputs/macondo_automation_pause_20261112T172249155Z.json`).
This dated receipt is not a perpetual live-status assertion. For a current
status question, read the native job again; the old DB automation cache was
not synchronized and may still say active.

Display-name-only rename verified **2026-11-12T18:31:47.091Z**:
**Stargate weekly refresh and coverage review**, still paused; prompt, cron,
delivery and legacy slug/UUID unchanged. See
rename evidence (owner-local optional: `outputs/stargate_automation_rename_20261112T183147091Z.json`).
The prompt's old Macondo wording was deliberately preserved, not executed.

The previous Monday 18:00 UTC / current-slot policy is historical, not
current permission. **No automatic refresh or recording, regardless of old
due-policy.** Never resume without a new explicit user instruction.
Legacy schedules, startup catch-up, strict-profile/storage-persistence work
and 043/044/mission-v4 activation stay paused. Preserve all existing data,
protected prospects and the completed November 9 slot.

## Verification and troubleshooting

Run the focused offline checks from the repository:

```bash
python3 -m unittest tests.test_macondo_startup tests.test_macondo_docs
```

The unit tests exercise the actual helper from a different working directory,
all four lifecycle sources, malformed/oversized input and seed errors, fixed
file selection, and bounded public-manifest behavior without private reads,
provider calls or writes. Manual hook execution
alone does **not** prove a new chat loads it.

A separate `droid exec` process is the fresh-chat check. Use its default
read-only mode, a repository `--cwd`, no session/fork or appended prompt
files, and a minimal instruction-loading question that forbids tools.
The answer should identify on-demand research, separate selected-name export,
no automatic work or database recording, scoped read-only bootstrap,
the local seed not installed in the DB, and the hook-only marker. Repeat
outside the repository to check personal routing. Never add a mission recap
to the test prompt and then call the answer proof of persistence.

### Historical startup proofs, not verification of the new local workflow

The following pre-rebrand proofs remain dated evidence; a new genuine chat
must verify the Stargate branding separately, without relabeling an old run.

**Local-only baseline verified November 11, 2026:** separate fresh headless chats passed in the
repository and in a directory outside the repository. The first
identified the hook-only marker `MACONDO_SESSIONSTART_V1`, the mission and
the exact candidate-free bootstrap arguments. The second identified the
project and personal routing, with no project hook marker. Both said local
context was not live database state and automation was not assumed enabled;
the outside chat also said unrelated work must not be redirected. These
were instruction-loading checks, not live bootstrap or automation runs.
**Live public purpose verified November 11, 2026:** a later genuinely fresh
repository chat loaded `MACONDO_PUBLIC_MANIFEST_LIVE_V1` from the deployed
database manifest, not the local fallback. Its observed transport made exactly
one GET, returned HTTP 200 and **426 bytes**, and did not redirect. The helper
accepted the exact locked generic literal, with `private_bootstrap: true`.
A new outside-repository chat routed Macondo questions correctly; an unrelated
outside chat answered only its arithmetic question without redirecting it.
This proves live generic purpose loading, not private bootstrap execution,
current coverage or automation status. The proof does not depend on whether
the automation is paused or active.
See the verification record (owner-local optional: `outputs/macondo_startup_verification.md`).

Owner-local optional evidence is dated provenance, not a distributed repository
dependency. Clean checkouts use the project instructions, mission and offline
checks in `tests/test_macondo_startup.py` and `tests/test_macondo_docs.py`.
The personal-routing installation integration is skipped by default; set
`STARGATE_TEST_PERSONAL_ROUTING=1` only to check an explicitly configured
`~/.factory/AGENTS.md`. That global file is neither required nor distributed.
Project policy and freshness assertions always run.

Factory snapshots hooks at session startup. Review `/hooks` when modifying
them in a running chat; do not assume an existing session reloaded them.
`hooksDisabled` or organization-managed hook restrictions can prevent
project hooks from loading. Diagnose that explicitly rather than changing
autonomy, bypassing restrictions or silently upgrading Droid.

Official Factory references:
[instruction discovery](https://docs.factory.com/harness/agents-md),
[hooks](https://docs.factory.com/harness/hooks), and
[headless execution](https://docs.factory.com/droid-exec/overview).
Automation limits: [run health and alerts](https://docs.factory.com/automations/custom#run-health-and-alerts).

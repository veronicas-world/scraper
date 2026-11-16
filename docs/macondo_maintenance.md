# Stargate weekly maintenance, paused legacy reference

## PAUSED historical workflow, November 12, 2026

**Do not execute the workflows below.** They preserve the earlier design and
dated evidence, not current operating instructions. Stargate now uses research
tools on demand, temporary evidence, a cited downloadable paper and separate
explicit selected-name export. No automatic refresh, startup catch-up,
fact/resource/journal/history/name recording or old claim/commit execution.
Existing data and protected prospects stay intact.

Native `macondo-weekly-refresh-and-coverage-review` was verified **paused**
at 2026-11-12T17:22:49.155Z; only status changed. See
pause evidence (owner-local optional: `outputs/macondo_automation_pause_20261112T172249155Z.json`).
Its display name became **Stargate weekly refresh and coverage review** at
2026-11-12T18:31:47.091Z, with paused status and every other exposed setting
unchanged; rename evidence (owner-local optional: `outputs/stargate_automation_rename_20261112T183147091Z.json`).
The native slug/UUID and old prompt are retained compatibility identifiers.
For current status, read native `ReadAutomation`: cached DB mission/due-policy
and automation fields may still describe the old workflow and cannot authorize
it. Never resume without a new explicit user instruction. Do not record a new
DB automation status just to reconcile this documentation.
043/044 and prior strict-profile/activation/recovery work remain paused.
The completed November 9 slot must never repeat. See the current
[operating guide](macondo.md) and [startup policy](macondo_startup.md).

## Historical maintenance design, not current permission

Macondo tracks people, talent, research, resources, and formation evidence.
Maintenance adds dated facts about existing people. It does not enroll people
in maps, mark anything reviewed, contact anyone, or run the paused legacy
scrapers.

## Schedule and availability

The approved schedule is **Mondays at 18:00 UTC** (`0 18 * * 1`). The Factory
automation is `macondo-weekly-refresh-and-coverage-review`, delivered to the
existing shared Factory session. It was created and verified paused while
the implementation and database checks were being completed. Read its actual
current settings before claiming that it is active.

This automation uses this machine and working tree, including local
uncommitted code. The desktop app and machine must be awake and online.
This is not a deployed, continuously available cloud service.

On a relevant new chat, load the live private bootstrap first. Catch up only
the **current overdue weekly slot**, using the shared database claim. Do not
run merely because some long-tail profiles are stale, run on every chat, or
replay a backlog of missed weeks. A completed current slot means no new run.
The next scheduled slot is the following Monday at 18:00 UTC.

## Budgets and permissions

- Automatic work shares a **20-provider-request / 50-item UTC-day budget**.
  The database reserves it before external reads, across sessions and runs.
  Database/bootstrap reads are separate from provider requests.
- Never reset this allowance per person, source, chat, or retry. Use the
  available automatic allowance returned by the database. Do not assume that
  all historical manual requests are tracked, or subtract known usage twice.
- One provider executor shares the run budget, including failed requests.
  Permission holds, rate limits, unavailable credentials, and uncertain
  reuse rights remain blockers.
- Approved metadata can include repository listings for a person's
  **already stored GitHub username**, plus known repositories, DOI records,
  packages, and linked launch items. It never means profile/contact
  harvesting, name guessing, or discovering new people.
- Association with a repository is not proof of authorship or company
  formation. Missing data is unknown, not a negative score.
- New campus program/lab/funding discovery is currently **unconfigured**.
  Report this gap. Static resource definitions are not newly verified
  resources. Do not buy APIs, create accounts, or enable paid dependencies.

## Factory execution workflow

Use the connected Supabase management tool for private reads and writes.
The local anonymous credential cannot perform them, and no new key is
required. A printed SQL plan is **not an executed operation**.

Keep every handoff JSON file at an absolute path, owned by the current user,
mode **600**, and under the 4 MB input limit. Use unique files in `tmp/`;
never overwrite a user's file. When redirecting a command, set `umask 077`
first. Save the actual result object, not the management tool's outer wrapper.
Do not print prospect dumps, private notes, credentials, or provider bodies.

### 0. Verify and record actual Factory status

Read `macondo-weekly-refresh-and-coverage-review` with Factory's
`ReadAutomation` tool. Verify the real status, `0 18 * * 1` schedule,
local execution, and delivery to the existing shared session.

Prepare `factory_sql_plan("record_automation_status", arguments)` using the
actual readback and these exact argument names:

- `automation_id`
- `status`: actual `active`, `paused`, `failed`, `missing`, or `unreachable`
- `schedule`: actual cron string
- `execution_location`: `local` for this approved setup
- `delivery_session_id`: actual shared delivery session

Execute that typed operation through the connected management tool and
verify its returned record. The database requires a verified **active**
job and a readback **less than 15 minutes old** before a claim.

The initial verified state is **paused**. Paused, missing, failed,
unreachable, stale, or mismatched settings stop this maintenance flow:
no claim or provider request. If the status cannot be recorded, stop and
report the blocker. A harmless public purpose-manifest GET remains allowed.
Never infer active status from a seed, old documentation, or remembered
approval, and never activate the job as a workaround.

### 1. Read mission and current state

For a compact chat bootstrap:

```bash
python3 -m scrapers.macondo bootstrap --via-factory --json
```

Execute its typed `bootstrap` SQL plan. Read purpose, policy, freshness,
current weekly slot, source health, gaps, and next actions. Public startup
manifest information is not a substitute for this private read.

For a due maintenance run:

```bash
python3 -m scrapers.macondo bootstrap --include-candidates --limit 50 --via-factory --json
```

Execute that read and save the actual bootstrap response as owner-only JSON.
Candidates must be existing people selected through the bounded fair
directory window. Lists and maps are read/check targets, never automatic
review checkpoints.

### 2. Prepare a frozen plan, without provider requests

```bash
python3 -m scrapers.macondo maintain --input-file /absolute/private/bootstrap.json --max-requests 20 --max-items 50 --json
```

Save this entire output as a new owner-only prepared-plan JSON file.
It contains `maintenance_plan`, a stable `run_id`, and `claim_plan`.
Preparation performs no provider requests or database writes.

If the result says `not_due`, stop. If no provider budget is available,
report that limit; do not call a slot refreshed. Inspect holds and gaps
before proceeding. Use a smaller explicit request/item allowance only when
the database's current available budget requires it.

An entirely held or identifier-less cohort is different from pending work
with an exhausted budget. Its frozen job list is empty, so the planner
reserves **zero provider requests** while retaining the requested registered
provider names in the claim. With a verified active Factory job, it can
commit a metadata-only gap/rotation check. This prevents the first held
cohort from hiding later people with usable sources.

The planner gives each selected person a first job before second jobs.
It uses per-person target sequences to avoid repeatedly choosing the same
repositories or source when cohort sizes align. Budget-deferred people
must not be silently skipped: the visited people form an ordered prefix.

### 3. Execute the database claim

Execute the saved `claim_plan` SQL through Factory and save the **actual**
receipt in a separate owner-only JSON file.

Only a first `status: claimed` receipt with
`execute_provider_reads: true`, a matching run ID, a valid future lease,
the exact ordered person IDs, matching target counters, and the reserved
budget authorizes external execution. A plan,
`already_claimed`, a finished receipt, a busy lease, a changed scheduler,
or an expired lease does not authorize another fetch.

The only false-`execute_provider_reads` exception is a **new** claimed
receipt for that same frozen empty-job plan with a **zero** request budget.
It authorizes a metadata-only skip commit, never a provider call. Already
claimed, paused, or unknown state does not qualify.

The server owns daily reservation, current-slot identity, list/map
selection, and cursor versions. Never manufacture a receipt or substitute
a guessed version.

### 4. Execute the prepared plan once

```bash
python3 -m scrapers.macondo maintain --input-file /absolute/private/prepared.json --claim-file /absolute/private/claim-receipt.json --apply --via-factory --json
```

The command validates the receipt and existing identities. Before any
provider request it atomically creates a local mode-600 execution marker.
The same claimed run cannot consume network budget twice, even if invoked
concurrently.

The command passes an internal per-request deadline equal to the earlier
of lease expiry and UTC midnight, minus a 60-second commit margin. It
refuses to start inside that margin. Each actual provider call checks the
deadline; facts already obtained are retained as partial without pretending
the source window is complete. No new flag or human timer is needed.

For a metadata-only plan, no provider function runs at all. The skip commit
records considered people and gaps, advances fair rotation, and records
zero facts and requests. It never advances a source-completeness cursor or
marks an API healthy.

The output is a compact summary containing `persistence_plan_file`.
That owner-only file contains the typed `maintenance_commit` plan, including
the exact observations and `visited_person_ids`. It has **not** been
executed yet. Read/execute it programmatically through Factory without
dumping its entire evidence payload into chat.

### 5. Commit and read back

Execute the saved commit SQL once through the connected management tool.
Its server transaction validates the ordered visited prefix, lease, counts,
and source scope, then atomically saves facts, usage journal, source health,
current gaps, fair rotation, and its immutable receipt.

Only complete source work may advance a source-completeness cursor. Partial
facts can still be saved without pretending the source window is complete.
Checking a list or map is not reviewing it, and definitions do not prove
membership.

Save the actual commit receipt. Read the compact private bootstrap again
and verify the recorded run, counts, current-slot completion, next due date,
source holds, and gaps. Read newly recorded person evidence when needed.
Report actual changes, not the number of facts merely waiting in a file.
Do not claim a ranking improvement unless saved evidence supports it.

## Recovery

- **Before a claim succeeds:** no provider read is allowed. Read current
  bootstrap and report the specific quota, permission, or state blocker.
- **Repeated claim:** `execute_provider_reads: false` means no fetching.
- **Local execution marker exists:** never delete it to retry. Recover the
  pending commit file or verify the database receipt.
- **Commit response lost:** replay the **same saved commit**, not provider
  execution. An identical canonical commit returns the existing receipt;
  changed content conflicts rather than rewriting a finished run.
- **Crash or missing result:** reserved usage is **unknown, not zero**.
  Keep the reservation. Never refund it by assumption or repeat the same
  run's provider calls.
- **Expired lease or conflicting commit:** report unconfirmed persistence.
  Do not force a cursor, bypass the claim, overwrite a finished run, obtain
  a service key, or silently refetch.
- **UTC-day boundary or near-expiry hold:** stop without provider requests.
  Do not shorten the margin or retry early. Recheck live state on the next
  relevant permitted catch-up, targeting only the current weekly slot.
- **403/429 or invalid retry timing:** retain valid partial facts, persist
  sanitized timing metadata, and honor the recorded hold. Unknown or invalid
  deadlines require review, not an invented earlier retry. Never rotate
  identities or buy access to get around a hold.

## Weekly coverage review

Report concrete gaps with evidence and a next action: missing artifact
identifiers, blocked permission, unknown API cost, missing review baselines,
unconfigured resource discovery, quota pressure, and local availability.
Recommend public alternatives before proposing another API. Do not purchase
or enable one automatically.

Capacity is not exhaustive freshness. For **2,498 people with stored nonempty
GitHub usernames** (not newly verified identities), selecting 20 people once a
week takes at least **125 weeks** for
one ideal pass. At two requests per person, 20 requests allow only ten people,
or at least **250 weeks**. Fact caps, failures, partial windows, and changing
data can lengthen both. Prioritize active lists and state these limits
plainly; never promise that every profile refreshes weekly.

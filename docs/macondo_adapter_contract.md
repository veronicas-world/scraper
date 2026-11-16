# Stargate source adapter contract, version 3

Macondo-prefixed module paths, reviewed user-agent values and GraphQL operation
names remain legacy protocol identifiers. This display rebrand changes none of
those contracts and does not authorize persistence or automatic maintenance.

Explicit public `research --fetch` uses a separate stateless gateway,
`scrapers.research_sources`, and its single `list_routes()` inventory.
It emits `stargate.source_evidence.v1`, `persistable: false`,
`persistence_mode: research` without DB identity linkage. This does not
relax the legacy observation/linkage/storage contracts below. Native
`requires_native_tools` is an unexecuted handoff, not an API/page call.
`scrapers.research_freshness` supplies the shared pure policy/sidecar contract:
same-run current evidence versus offline archive/as-of exports, without a
global day TTL or duplicate source/date map. Retrieval dates do not replace
publication/revision/activity/event dates or improve unknown precision.
Native receipts remain caller-reported, not machine-attested; schema/timestamp
validation cannot authenticate arbitrary supplied evidence. Freshness sidecars
sit outside the compact record cap, not inside legacy storage contracts.

`CONTRACT_VERSION = 3` in `scrapers.sources.registry`; each SPEC declares
`contract_version=3` (the default). Registration rejects version mismatches.

New modules live in `scrapers/sources/`. Baseline provider/maintenance defaults
remain unchanged. Compact adapter plans require explicit `adapter_mode=True`;
this local integration does not activate automation or migrate the database.
Importing a module must not read credentials, make HTTP requests or write data.

## G0: storage wins over rotation

Every `SPEC` declares `max_fact_bytes` (default **1024**, hard maximum **2048**
bytes for the complete emitted UTF-8 JSON fact), `fact_kinds` mapping each emitted
kind to `linked`, `unlinked_discovery`, or `linked_or_discovery`, and
`max_unlinked_per_run` (default zero; hard maximum 25 for automatic persistence).
Ephemeral lookup does not inherit the persistence discovery cap. Typical facts should stay
under 600 bytes. The cap includes provenance and linkage, not just `data`.
`ctx.emit` rejects raw bodies/HTML/contact fields, undeclared kinds, overlarge
facts and budget overflow. Page facts contain a content hash and bounded
extracted fields, never a page snapshot.

The planner supplies `max_bytes_per_run` alongside HTTP/items (default 16384).
Automatic claims must first reserve bytes in SQL. Result `bytes_emitted` is the
sum of canonical compact UTF-8 facts, not Postgres indexes, row/history or receipt
overhead. Each fact has `storage_class`; linking to a known lab, program,
company or institution uses job `tracked_entity: {kind, id}`. A known person UUID implies linked
person evidence. The store can refuse/drop unlinked facts when headroom is tight.
Upsert unchanged facts without a new write; bounded retention is database-owned.

`execute_source_plan(..., mode="lookup")` (the default mode) returns bounded results with
`persistable=False`, `persistence_mode="lookup"`: **never commit this envelope**.
Keeping selected results is a separate explicit keep action subject to
relevance/storage gates. Neither execution mode writes to the database.
Lookup plans permit at most **100** ephemeral outputs; a response page contains
at most **30** facts and candidates combined. `cursor.lookup_items_used` tracks
the total and `cursor.output_offset` resumes within a job by replaying its
bounded read and skipping the already returned prefix. Every replay counts
against its explicit request/cost budgets; no raw provider response is retained.
Changing provider data between pages may change ordering. A cursor is not a snapshot.
Byte limits remain authoritative, and smaller pages are explicitly `bounded`,
never silently truncated at the automatic 25-discovery limit.

Only the OpenAlex adapter may use `ctx.propose(candidate)` for author-shaped
raw candidates; other adapters must use the strict structured-claim entry point.
Unknown/fake claim schemas cannot fall back to the raw-author path.
Identity candidates return only in `candidates`,
never automatic observations or stored raw. Each wrapper is `{person_id,
candidate}`. The candidate is exactly `{author:{id,display_name,orcid},
works:[{doi or openalex_work_id,publication_year,authorship_position,
institution_ror_ids}], affiliations:[{ror_id,start_year,end_year}],
coauthors:[openalex_author_id or orcid]}`. At most 25 works and bounded
affiliations/coauthors; OpenAlex searches select at most five authors per query.
`candidate_bytes` counts canonical UTF-8 wrappers separately from facts;
both consume the same `max_bytes_per_run`. No abstracts.

`ctx.propose_claim(kind, subject_ref, claims, evidence_url=..., observed_at=...)`
accepts exactly `published_name`, `competition_result` and `lab_membership`,
all through the shared strict validator. The exact
candidate keys are `schema`, `kind`, `subject_ref`, `claims`, `evidence`.
`schema` is `identity_claim.v1`, and the subject is
`result:<ICPC|IOI|IMO>:<stable ASCII person-result id, at most 100 characters>`.
Claims require `name`, `competition`, `year`, `result_id`; optional keys are
`country_code`, `award`, `institution_ror`. Team identities are not person claims.
The boundary calls `scrapers.identity_claims.validate_claim_candidate` and
uses its normalized copy without weakening its strict content/UTC/host rules.
Competition and published-name evidence uses only the validator's fixed official
hosts. Only lab-membership claims may add the reviewed adapter's own hosts.
The boundary and validator both measure canonical UTF-8 bytes, not ASCII escapes.
Each `SPEC.claim_kinds` explicitly declares a unique tuple drawn from those
three kinds; the default is empty. Undeclared kinds fail before validation,
URL checks or candidate counters. IOI and IMO declare only competition results.
ICPC, Hugging Face and the program feed declare none. No lab adapter currently
has an enabled membership-claim route; owning a host is not authority to assert
every kind of claim.
Without that validator it fails closed with `claim_validation_unavailable`
before changing candidate state. Candidate size is at most **2048 bytes**.
Generic claims are review-only regardless of any automatic-link setting;
review-only is a workflow/scorer rule, not an extra candidate payload field.
Published-name subjects are `hf_username:<known username>` with `name` and
`arxiv_id`. Lab subjects are `lab:<stable lab id>` with `name`, `institution_ror`,
`role`, `is_current`, and optional `start_year`/`end_year`. The validator owns
the exact role/award/country/ROR rules and approved evidence hosts.
Other claim kinds and grant PI-name identity claims are not enabled here.

`providers.materialize_person_candidates(result, observed_at=...)` is a pure,
offline helper returning complete compact `person_candidate` facts from
untracked OpenAlex lookup authors. It skips tracked wrappers and generic claims.
Each fact has `person_id=None`, `storage_class="unlinked_discovery"`, canonical
author provenance, `identity_status="unconfirmed_provider_candidate"` and
`review_only=True` in its data. Only a bounded name/author ID, optional
provider-asserted ORCID, up to five ROR IDs and up to three strong work references
are retained. Deterministic optional-work removal enforces **2048 bytes** for the
complete fact. Queries, contacts and raw candidates are never copied. The input
is not mutated. An explicit selected keep records reviewed relevance only,
not confirmed identity, and creates no builder, route or identifier link.

GitHub emits one compact **per-person summary**, not one fact per repository:
counts, a small top-N original-repository sample under a stated rule, latest
release dates and provenance. Forks without contribution proof get no original-
work credit. Storage ceiling always wins over the rotation target.

## Module interface

Export `SPEC: AdapterSpec`, `collect(job, ctx) -> None`, and optionally
`plan_jobs(record) -> list[dict]`. Register explicitly:

```python
from scrapers.sources.registry import register_adapter
register_adapter(module.SPEC, module.collect, getattr(module, "plan_jobs", None))
```

`SPEC` declares canonical source name, `identifier_kinds`, exact allowed `hosts`,
`terms_url`, `terms_reviewed_on`, `rate_limit` (including conservative
`min_interval_seconds` and documented quotas/costs), `credential_env`, and
`access="allowed_metadata"` or a hold. Public page sources additionally require
`page_fetch=True`, `robots_policy="required"`, and publisher-specific reviewed
terms. API sources declare `robots_policy="not_applicable_api"`.
Unknown rights are a hold, not permission inferred from a public URL.

`rate_limit` is machine-readable metadata, not a promise of available quota.
The planner supplies per-source, per-slot and free-allowance budgets. The runner
does not schedule, persist, infer identity, enroll people, or send outreach.

## Input

```python
plan = {
    "jobs": [{
        "source": "canonical_source", "person_id": None,  # known UUID or unlinked
        "identifier_kind": "declared_kind", "target": "validated_source_id",
        # Optional adapter-specific structured identifiers, never private notes.
    }],
    "max_requests": 20, "max_items": 50,  # policy input, not new fixed ceilings
    "max_graphql_points": 5000, "max_cost_usd": 0.0,
    "max_bytes_per_run": 16384,
    "cursor": {"next_job": 0},
}
```

Never fabricate a person UUID. Unlinked resource/result/candidate evidence uses
`person_id=None`; the new additive database foundation must retain it without
asserting a person membership. Never overwrite or auto-link identifiers from
name search. An explicit known URL is exclusive scope when the caller requests it.

## Counted shared context

`collect` uses only `ctx.json(url, method="GET", headers=None, body=None,
estimated_cost_usd=0.0, secret_query=None)` or `ctx.text(url)` for HTTP.
Direct requests/httpx/urllib calls, hidden retries and redirect following are
forbidden inside adapters. `ctx.text` first fetches and counts robots.txt once
per origin, checks access with the declared user agent, and fails closed.
Do not bypass it with `ctx.json` for HTML pages.

`ctx.text(url, etag=..., last_modified=..., min_interval=...)` sends conditional
headers. Malformed validators fail before HTTP, including robots reads.
HTTP 304 returns the exported `NOT_MODIFIED` sentinel, not an error or page body.
Adapters emit nothing for that page and retain existing compact facts.
`ctx.response_validators` exposes bounded validators; the run caches them in
`ctx.state["validators"][url]`. Persisting selected validators is caller-owned.
Production spacing is shared by **host**, across adapters, and is the maximum
of the spec interval, per-target minimum and robots Crawl-delay for our user
agent. A wait that would cross the deadline blocks before another request.

`ctx.remaining_items` bounds requested pages/nodes before sending.
`ctx.returned(n)` counts returned candidate/artifact facts separately.
`ctx.graphql_points(n)` records the actual provider-reported query cost.

GitHub's maintenance reservation is calculated by the same pure
`github_graphql.build_query(entries)` that builds the executed POST. Its
reviewed shape fetches two public repositories per user and one release per
repository. The fully expanded maximum for 20 user aliases is
`20 * (1 repositories fetch + 2 releases fetches) = 60` connection requests,
not merely 40 connection-field declarations. Twenty explicit two-repository
entries require 40 releases fetches; ten user and ten two-repository entries
require 50. These bounds include nested fanout.
GitHub's documented primary-cost calculation divides connection requests by
100, rounds and applies a minimum of one point. Our conservative ceiling
instead of rounding is still one for every supported shape:
`max(1, ceil(expanded_connection_requests / 100))`.
Source: GitHub Docs, [Predicting the point value of a query](https://docs.github.com/en/graphql/overview/rate-limits-and-node-limits-for-the-graphql-api#predicting-the-point-value-of-a-query).
The prior local design notes also record a one-point 20-user example in
`docs/macondo_expansion_planner_design.md`; the reservation derives from the
query shape and documented model, not that measured sample.

Reserve that bound before each claim, recomputing after any pre-HTTP prefix
reduction. A zero/insufficient point remainder defers before claim or HTTP.
The installed slot ceiling is unchanged, and point/request/item reservations
are not locally refunded. The query builder rejects unreviewed repository
fragments or fanout caps before producing authority; tests pin exact query
text and execute all three worst-case shapes through fixture transports.
Actual usage remains the provider's `rateLimit.cost`, never the estimate.
Unexpected actual usage above the reservation retains the original outcome
and fails closed without a commit or retry.

Maintenance batch `fact_payload_bytes` is the validated server receipt's
changed-fact metric, including zero for unchanged re-observations.
`submitted_fact_payload_bytes` separately describes the complete input size
and is only an upper bound when validating that receipt, not charged storage
or proof that any fact changed.

`ctx.emit(source_id, source_url, kind, data, person_id=...)` appends a whitelisted
fact immediately, so later failures cannot erase prior valid facts.
Use stable provider IDs, UTC event dates when known and public canonical URLs.
No contact fields, free text biographies, private notes or article/model bodies.
`data` must be a dict and cannot contain `kind`.
Set `ctx.window_limited=True` for capped pages/partial coverage.
Raise `SourceError(fixed_code, **sanitized_metadata)` for partial/errors;
never put raw exceptions, provider messages, headers or response bodies in it.

Call `execute_source_plan(plan, allow_network=False, transport=None,
deadline_at=None, budget=None, mode="lookup")`. Default execution is offline. The injected
offline hook is `transport(public_url, *, method, headers, body, response_type)`
and returns a decoded payload or `SourceResponse(payload, headers, status)`.
It must never send a live request. One `SourceBudget` can be shared across jobs.

`deadline_at` is an aware UTC datetime, offset zero. The maintenance caller
passes the earlier validated lease/UTC-day deadline minus its 60-second commit
margin. The shared transport checks before **every** HTTP invocation, including
robots/pagination/nested releases, and after production throttle waits. It
charges the request immediately before transport. Blocked attempts charge
nothing; failed real requests count. No automatic redirects or retries.
Completed partial facts remain available when deadline/budget/errors stop work.

## Result: compatible provider envelope

```python
{
  "status": "observed",  # planned/observed/empty/bounded/partial/failed
  "observations": [{
    "source": "canonical_source", "source_id": "stable-id",
    "source_url": "https://official.example/item", "observed_at": "UTC ISO8601",
    "person_id": None, "kind": "fixed_evidence_kind", "data": {}
  }],
  "errors": [], "source_runs": [{
    "source": "canonical_source", "status": "observed",
    "records_found": 1, "complete": True
  }],
  "cursor": {"next_job": 1}, "complete": True, "window_limited": False,
  "requests_used": 1, "items_used": 1, "bytes_emitted": 400,
  "persistence_mode": "lookup", "persistable": False, "candidates": [],
  "candidate_bytes": 0,
  "telemetry": {"graphql_cost": 0, "cost_usd": 0.0,
                "returned_facts": 1, "saved_facts": 1}
}
```

`items_used` counts emitted facts, including per-person fan-out, not HTTP calls.
Telemetry is additive; compatible field names do not establish database acceptance.
Partial data is never complete/fresh. The current unfinished job cursor does
not advance. A capped page is `bounded`, not a claim that all results were read.
An actual empty response differs from no identifier/no HTTP.
The baseline database still enforces 20 requests/50 observations until the
new policy-cap migrations and bridge are applied; never feed larger batches
to its old commit contract merely because this new runner accepts a policy.
The opt-in maintenance planner reports `persistence_status="requires_v2_bridge"`;
it must not execute through the old baseline commit contract.

## Saved v2 orchestration, offline by default

`maintenance.run_maintenance_v2(plan, operation=..., automation_status=...)`
is a saved opt-in claim → one whole provider job/shared HTTP group → commit flow.
It requires explicit administrative operations, an actual automation-status read,
an explicit six-dimensional approved budget, and `allow_network=True`.
It does not discover credentials, call a connector, activate automation or migrate
SQL. Claim refusals/replays never reread HTTP. The runner checks the actual
automation status before claim and again before HTTP, and honors the lease margin.
Next batches consume the receipt's `scheduler.version` and `next_batch_sequence`,
never an invented relationship to the opaque claim version.

Preflight uses adapter fan-out and complete-fact bounds before claiming. The
people runner derives the bound from the actual adapter SPEC and selects its
largest transport-safe item cap before any claim or HTTP. Five published IOI
year results therefore fit one indivisible group rather than repeating three.
An incomplete job remains visible with its original provider cursor; a count of
committed facts is not a resume token. A larger history reports `bounded`,
`complete=False` and an open `history_window_limited` coverage gap. This is
intentional compact automatic coverage, not a complete archive or a queued
weekly backfill. Explicit on-demand lookup can request a larger bounded
`max_items` to inspect older results without saving or linking them implicitly.
The actual full SQL serializer is checked again after execution, at **48,000 bytes**.
One executed group's original facts and shared request/cost usage are indivisible.
Invalid association, oversized transport, unknown usage or uncertain commit
retains the complete original group for settlement; it never replays HTTP or
manufactures zero-HTTP health. Zero-HTTP settlement does not advance source health.
If automation pauses after a claim but before HTTP, the runner settles with an
empty visited-target prefix, no source-health/cursor advance and `slot_final=False`.
It retains the unexecuted job as deferred rather than considering it visited.
People grant claims use the actual adapter identifier kind: NIH
`nih_profile_id` / `project_num` and NSF `nsf_award_id`. Each must intersect
the real allowed adapter SPEC and reviewed SQL route authority. Legacy grant
aliases and PI/name/organization discovery do not become people refresh routes;
GitHub and competition route conventions are unchanged.

`plan_resource_maintenance(context)` accepts explicit identifier-only private
catalog/entity context and no person IDs. `materialize_resource_facts` preserves
every fact's data/provenance and exact planned entity link in strict
`resource_upsert` grammar. Resource IDs are `source:source_id`, or
`source:sha256:<digest>` when the combined ID exceeds 200 characters.
Each complete resource is at most **2048 bytes**. Missing, mismatched or oversized
associations hold the entire group rather than dropping evidence.

The resource lane has separate cumulative ceilings of **10 requests, 20 items
and 20,000 charged storage bytes per slot**. It reserves the remaining byte
envelope. Claim `bytes.charged_growth_bytes` is claim-only; commit
`bytes.charged_growth_bytes` is commit-only, with explicit
`claim_charged_growth_bytes` and `total_charged_growth_bytes` components.
The next claim uses authoritative `resource_budget.remaining_bytes` (or a
smaller explicit caller ceiling), without subtracting the claim twice.
Nonfinal `resource_budget.reserved_bytes` can include a retained 2048-byte
closing-control obligation inside the same 20,000-byte ceiling. It is not spent
payload and must not be subtracted again when the server later releases it.
Missing or inconsistent claim storage receipts stop before provider HTTP.
It does not treat canonical resource bytes as database
growth or refund provider reservations locally. `fact_payload_bytes` remains
the locked fact-only metric; resource canonical bytes are reported separately.
The database must revalidate every real entity and enforce total charged growth,
including control records. Fixture bridge tests are not proof of those SQL rules.
Resource claims include the identifier-only `resource_job` descriptor and
`max_resource_payload_bytes`, an aggregate upper bound over all complete
converted resources in the indivisible group. The target key is the source plus
SHA-256 of canonical UTF-8 `[source, identifier_kind, target, tracked_entity]`.
Six program feed facts reserve at most 6144 complete payload bytes, not the
smaller observed average. The server must cover keys/events and closing control
before allowing HTTP, or return an explicit capacity refusal without reads.
An emitted ROR fact does not guarantee a complete source run: the framework
checks the deadline after collection. A late response, parse or post-emission
deadline can leave one valid resource plus a truthful partial/error result.
Closing controls must cover that state rather than forbidding its evidence.
Those late states have no history-gap delta in the current one-job runner:
ROR does not set a native window limit, and all item/byte checks precede its
single emit. This does not permit dropping errors or inventing completion.
Resource routes use the exact job identifier kind and must be declared by both
the actual adapter and reviewed SQL registry. Legacy people-route aliases are
not substituted. The reviewed caller routes are NIH `org_recent_awards` and
`project_num`, and NSF `nsf_award_id`; PI/name-search routes are not added.
Real offline resource fixtures cover those exact identifiers, whole-group
conversion and strict links. The saved SQL registry has matching grant route
declarations. Disposable SQL persistence remains a separate acceptance gate.

`program_cohorts` is registered for exactly `program:cdl`,
`program:nyu_launchpad` and `program:usc_garage` through the validated discovery
registry. It performs live robots checks and conditional official RSS reads,
stores compact feed state and up to five locally relevance-matched items,
and never infers a person's identity or membership. Lab and technology-transfer
routes remain held. Registration is not a live schedule or a completeness claim.

Offline Python fixtures exercise the real people/resource adapters and SQL
serializer, including multi-batch shared accounting, paused/held states, complete
feed groups and retained unknown outcomes. Actual disposable SQL integration,
full control-record accounting and resource changes read-back are separate
release gates; do not label mock bridge success as live persistence.

## Provider facade and typed lookup

Existing `plan_refresh` / `execute_refresh` calls and the five-source default
remain on the baseline runner. `plan_refresh(..., adapter_mode=True)` creates a
v3 plan with `persistence_mode="lookup"` by default. Automatic mode is explicit.
Provider-facade automatic ceilings remain 20 HTTP requests/50 emitted facts.
`list_providers(include_adapters=True)` exposes opt-in capabilities, not live health.

```python
from scrapers.providers import plan_lookup, execute_refresh
plan = plan_lookup({
    "source": "openalex", "identifier_kind": "people_search",
    "target": {"query": "robotics", "ror_id": "00f54p054"},
}, max_requests=10, max_items=10, max_cost_usd=0.001)
result = execute_refresh(plan)  # offline; no calls or writes
```

Enabled execution requires explicit `allow_network=True`. The typed OpenAlex
`people_search` route searches **works by topic**, then selects authorships,
not an author-name query. It returns transient candidates with work/affiliation
evidence and never automatic identity links. `name_institution` remains a
separate explicit candidate-only route. `openalex_author` refreshes an existing
author ID; DOI evidence links only to an exact existing expected author ID,
otherwise it returns candidate alternatives. ROR affiliation matching requires
the provider's `chosen=True` and does not establish person membership.
OpenAlex estimates are $0 singleton, $0.0001 list/filter, $0.001 search per call;
the default cost allowance is zero, so paid-metered operations require an explicit
bounded allowance within an approved free tier. No account or paid spend is created.

Sanitized errors use fixed `code`/`type`/`message` and optional:
`http_status` integer, `retry_after_seconds` 0–604800,
`rate_limit_reset_at` bounded UTC epoch integer,
`rate_limit_remaining` bounded integer, `backoff_requires_review` boolean.
Invalid, duplicated or excessive timing hints require review, not shorter retry.
GraphQL HTTP-200 rate errors must map to effective 429 (or permission 403) with
safe timing metadata. No arbitrary provider error text is retained.

## Secrets

Use `credential("ENV_NAME")` from the registry, only during enabled execution.
It reads environment and the ignored root `.env` without printing values.
Prefer authentication headers wherever officially supported. Never put secrets
in observation/source URLs, plans, errors, logs, fixtures or handoffs. If a
provider only supports query authentication, `secret_query` appends it only at
real send time; the fixture hook receives the public URL. Never log Request
objects or raw HTTP exceptions. Do not create accounts or spend paid funds.

## Tiny example and offline conformance

`scrapers/sources/fake.py` is the complete tiny adapter. Run:

```bash
python3 -m unittest tests.test_source_contract tests.test_source_contract_v3 -v
```

Other agents can import `assert_adapter_conforms` from
`tests.test_source_contract` in their own fixture tests:

```python
result = assert_adapter_conforms(
    self, module, job, lambda url, **kwargs: fixture_payload)
```

Also test source-specific schemas/identity, all partial/error branches,
rate/robots holds, deadlines between calls, worst-case budgets, candidate-only
identity output and absence of contact/credential fields. Smoke tests have
separate explicit bounded budgets and must report exact calls and failures.

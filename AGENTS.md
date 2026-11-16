# AGENTS.md

## Stargate: current operating instructions (legacy Macondo)

Stargate is the active product name. Use `python3 -m scrapers.stargate`.
The old `scrapers.macondo` CLI, `macondo_*` technical paths and
`public.macondo_chat_operation` remain compatibility identifiers.
The single local mission stays at `scrapers/config/macondo_mission.yaml`;
do not create a second mission truth. The unchanged public DB manifest still
says Macondo and must be labeled as legacy, not rewritten into live Stargate
state. No database rename or migration is part of this rebrand.

- New chats must load the mission, not rely on conversation memory. Read
  `docs/macondo_startup.md` and `scrapers/config/macondo_mission.yaml`.
  The project SessionStart hook loads local policy and may make one bounded
  read of the anonymous-safe static purpose manifest. Neither supplies private
  coverage, gaps or activity. A local fallback is **not live state**.
  Before answering current stored-directory, coverage or private-state questions,
  run the private `bootstrap` operation through the connected Supabase
  administrative tool with `include_candidates: false`, `candidate_limit: 20`.
  Inspect `checked_at`, mission/policy, runtime, coverage, maintenance, gaps,
  automation and next actions. If access fails, disclose it. Never assume
  planned automatic updates are enabled or a local seed is database memory.
  Bootstrap is **read-only**, never a trigger for maintenance, even if the old
  database policy says due. Public-only research needs no private DB connection.
  The new local mission is **not installed in the database**. The native weekly
  job was verified paused November 12, 2026; `ReadAutomation`, not a cached
  database status, is authoritative. Never resume it without a new explicit
  user instruction. No automatic refresh, startup catch-up or database recording.
- Current workflow: **research tools when Veronica searches → temporary
  evidence → cited downloadable paper**, with explicitly selected names in a
  separate export. `python3 -m scrapers.stargate research --query '...'` emits
  an **offline, unexecuted** source/tool plan. `research --fetch` is explicit
  network opt-in for one public-source query, without DB linkage or
  store/journal calls. Use `scrapers.research_sources.list_routes()` as the
  single authoritative route catalog, not a second hard-coded source list.
  Partial request/item/byte/time/GraphQL budget overrides retain gateway
  defaults; count failures/pages and keep paid spend zero. Fetch accepts
  public query fields, never private notes, contacts, `person_id` or
  `tracked_entity`. Eligible native routes return `requires_native_tools`,
  `executed: false`, zero HTTP and no evidence: Factory chat must actually
  execute the named WebSearch/PubMed/FetchUrl tools. A permission decision
  or handoff is not a page read. `research --export
  --input-file BUNDLE --output-file PAPER.md [--names-file SELECTED.csv]`
  validates and exports local evidence; it does not fetch, call a paid LLM or
  save database records. Use the `pdf-document` skill when an actual PDF is
  requested, not a new PDF engine.
- For every **new current external-research question**, obtain actual source
  checks **this research run**, not just a connection or old successful receipt.
  Record UTC `research_started_at`, the public question `scope`, normalized
  `policy`, `selected_sources` and `source_outcomes` in `freshness_context`.
  Each selected source needs `checked_this_run`, `checked_empty`, `failed`,
  `blocked` or `not_checked`, with reasons for gaps. No current evidence means
  disclose limitations, not invented findings. Planning is still offline
  and unexecuted; explicit fetch or actual native tool calls do the research.
  Help/config/architecture questions, archive formatting and stored-count
  reads do not trigger remote research. Stored reads keep conditional
  read-only bootstrap and never refresh/save the DB.
- Unmarked old bundles and `{"mode":"archive"}` exports stay **archive/as-of**
  and offline, with original dates retained, never restamped current.
  Current bundles use `mode: current`; paragraphs may declare
  `claim_scope: historical_context` instead of the default current scope.
  Use `scrapers.research_freshness.normalize_policy()` for defaults:
  `require_current_fetch: true`, `date_basis: null`, `since: null`,
  `until: null`. There is no global day TTL; date filters are source-specific.
  Keep retrieval/publication/revision/activity/event clocks separate, unknown
  dates unknown and year precision intact. Old papers and medals remain valid.
  Fetched now does not prove new activity, founding or current membership.
  Native execution receipts are caller-reported, not machine-attested:
  timestamps and arbitrary JSON cannot authenticate a claimed tool call.
- Fetch evidence and `export_sources` are temporary source metadata, not
  a finished paper, full-text reading, verified identity, current membership
  or exhaustive coverage. Synthesize cited prose from actual retrieved
  evidence before offline export. Read the current route-level evidence in
  `docs/macondo_sources.md`; catalog support is not live health. Verify exact
  page permissions, holds and robots; no blanket lab/company scraping.
- Check current tool schemas and official API support, deprecations, access,
  free limits and reuse rules at search time. Keep `source_checked_at` separate
  from publication/event dates. Installed adapters and old audits are not proof
  of current readiness. Disclose unavailable/unverified sources, never fabricate
  tool use or citations. Research must not archive facts, resources, journals,
  history or names in the DB; selected names are a separate explicit export.
  Preserve all existing data. 043/044, strict-profile/storage-persistence work
  and expansion activation are paused, not dependencies for this workflow.
- Stargate is a **people tracker and talent/research/resource directory**.
  Company formation is additive. Keep medalists, nonfounders, researchers,
  labs and resources valuable in their own right.
- Read `docs/macondo.md`, `docs/macondo_sources.md` and the current README
  notice before acting. Read relevant stored evidence without mutation when
  useful, then retrieve permitted evidence on demand. Use `python3 -m scrapers.stargate`;
  default/help and the research plan do not scrape. Legacy scraper
  quick-start and `dry-run` commands are not routine operating instructions.
- Existing private lists, notes, maps and recorded changes remain available
  through authorized reads. Research does not update them, record outreach or
  mark reviews. Database writes require a separate explicit task; exporting
  selected names is not a database save. Definitions never prove membership.
- Rank with dated evidence and explain missing/stale coverage. Keep talent,
  research and formation distinct; do not overwrite legacy scores or reviewed
  priority. A missing company/provider record is not negative talent evidence.
- For ranking the existing stored directory, use the bounded public candidate pool, then
  retrieve private observations for the selected cohort through the Factory
  bridge. Use `--full-evidence` when preparing an owner-only `0600`
  professional-evidence bundle (no contacts
  or notes) and run `rank --input-file` so existing evidence informs the answer.
  If private evidence is unavailable, disclose the older-data fallback and
  staleness rather than presenting legacy scores as the complete current view.
- The local anonymous key cannot save private workflow data. `--via-factory`
  returns an unexecuted plan for `public.macondo_chat_operation`; execute
  requested operations with the connected Supabase administrative tool and
  verify the result/read-back before claiming success. No key copying,
  anonymous-write workaround or silent in-memory fallback.
- Keep private notes/lists/outreach/history out of public answers and provider
  requests. Outreach logging never sends a message. Follow source holds:
  Devpost/default-commercial Product Hunt expansion stays held; known public
  GitHub artifact facts are allowed through the bounded path, not blanket
  permission for people/contact harvesting or identity inference.
- No Harmonic account/key/allowance exists or is needed. Its docs are a design
  reference only. Do not add a Harmonic integration or paid-vendor dependency,
  create accounts/trials, spend money, collect contacts, deploy, or run
  broad/recurring scrapes without the relevant explicit authorization.
- Routine authorized reversible implementation can proceed. Keep legacy/broad
  scraper schedules paused and protected prospects intact. The native weekly
  job is paused; automatic maintenance and startup catch-up are disabled by
  current local policy, even if historical DB metadata says otherwise.
  Before any separately authorized schema/access changes verify
  an appropriately scoped recoverable checkpoint and rollback; report its
  actual limits, never call a same-database DDL checkpoint a full/offsite backup.
- Curated starter definitions: `scrapers/config/macondo_catalog.yaml`;
  contract: `docs/macondo_catalog.md`. Do not replace existing university/lab/
  scoring configuration or infer memberships from catalog entries.
- The verified live database/import snapshot and scoped checkpoint limits are
  in `docs/macondo.md`. Web changes remain local; no deployment or cache purge
  was performed. Do not confuse live database permissions with a validated
  remote UI or assume later operations preserve the snapshot automatically.
- Owner-local optional research provenance (not distributed or required for
  a clean checkout): `outputs/macondo_phase1_audit.md` and
  `outputs/macondo_phase2_research.md`. Markdown is sufficient unless another
  format helps or is requested; do not assume every answer requires CSV/PDF.

## Who you're working with

Veronica is a nontechnical builder. She directs this project fluently — she
knows the schema, the sources, the scoring logic, and what the data means —
but she does not write code by hand. Explain changes in plain language, name
the files you touched, and never assume she ran a command herself unless she
says so. When something breaks, say what broke and what you'll do, not just
the error.

## What this project is

A student-builder discovery platform: Python collectors (Devpost, GitHub,
arXiv, Semantic Scholar, OpenAlex, bioRxiv/medRxiv, NIH RePORTER, NSF,
USPTO ODP, olympiad archives, lab rosters) feeding a Supabase Postgres
database, with evidence-based scoring and sector classification. It supports
Factory scouting work and, more broadly, mapping campus ecosystems: where
strong student builders, researchers, and future founders cluster.

## Hard rules

- **Public deliverables (essays, PDFs, briefs, posts) must never mention
  Dorm Room Fund or "DRF".** Frame the work as Factory scouting and campus
  ecosystem mapping. Internal filenames may contain `drf_`; do not rename or
  delete them, but never let the term leak into public-facing content.
- **Never print, copy, or commit secrets.** `.env` holds live credentials
  (Supabase, GitHub, Semantic Scholar). Read it programmatically when needed;
  never echo values.
- **Protected prospects are protected.** Several migrations exist solely to
  protect reviewed/high-score builders from deletion. Never run destructive
  SQL, truncation, or downsizing without explicit, specific approval first.
- The database is a shared, live resource. Prefer read-only queries and the
  existing RPC layer (`web/lib/queries.ts` lists them) for analysis; ask
  before writes that aren't clearly part of the task.
- Legacy scheduled scraping and broad scrapes remain paused (migration 033,
  US-only downsize). Don't re-enable those legacy jobs or kick off full
  scrapes without being asked. The former weekly/current-slot exception is
  paused, not current operating permission. No automatic updates, recording
  or list/map reviews; preserve all data and the completed November 9 slot.

## Working conventions

- Read `README.md` first; it is kept current (sources, scoring, migrations,
  run commands). The migration table there is the schema history.
- Database access for analysis: call the PostgREST RPCs with credentials
  from `.env` (see `tmp/essay_stats.py` for a working pattern).
- Deliverables go in `outputs/` (CSV + MD + PDF). Working files go in `tmp/`
  (not committed).
- For an actual PDF request, use the `pdf-document` skill. The older pdfmake
  pattern (`tmp/drf_convert.js` + a doc-definition JSON) is historical, not a
  requirement to build another renderer. Charts can use matplotlib (installed
  under `python3 --user`). Editorial, serif-forward styling is preferred.
- The web dashboard (`web/`, Next.js on Vercel) is maintained but the
  primary working interface is now conversational: questions asked in chat,
  answered with on-demand tools and optional read-only stored evidence,
  delivered as cited papers. Don't assume new UI pages
  are wanted; ask.

## Deliverable style

Veronica writes long-form, first-person essays (see
veronicalucia.com/writings). When producing anything in her voice: personal
and honest about being nontechnical, philosophically curious but grounded,
exact real numbers in bold, self-deprecating humor in parentheticals,
sectioned with headers, ends with what's next. Not salesy — about Factory or
anything else. Credit tools as collaborators with specific, truthful
examples, including where they fell short.

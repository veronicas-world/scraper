# Stargate

## Stargate: current chat-first workflow

Stargate is a **people tracker and talent/research/resource directory**,
not a company-only system. Factory chat is the main interface; company
formation is an additional evidence lane. Medalists, nonfounders, researchers,
labs, programs and useful resources remain in scope.

Formerly Macondo. The canonical command is `python3 -m scrapers.stargate`;
`scrapers.macondo`, existing `macondo_*` config/helper/docs paths and public
database RPC names remain technical compatibility aliases. There is one local
mission file, not duplicated state. The unchanged live public manifest still
says Macondo and is labeled legacy; no database rebrand or migration occurred.

**Current local policy, November 12, 2026:** research tools when you search,
temporary evidence, a cited downloadable paper, and explicitly selected names
in a separate export. No automatic refresh, startup catch-up or database
recording. Existing data stays intact. The native weekly job was verified
paused at 17:22:49.155 UTC; current native Factory status, not an old DB cache,
is authoritative. The new local mission is **not installed in the database**;
043/044 and expansion activation remain paused.

Start with the [operating guide](docs/macondo.md),
[durable new-chat startup](docs/macondo_startup.md),
[source and refresh rules](docs/macondo_sources.md), and
[curated catalog contract](docs/macondo_catalog.md).
The Phase 2 research synthesis (owner-local optional: `outputs/macondo_phase2_research.md`) links the
source, provider and ecosystem assessments. No Harmonic account, key or
integration is needed.

For an offline capability check, the assistant can run:

```bash
python3 -m scrapers.stargate status --offline --json
python3 -m scrapers.stargate catalog --kind school --limit 30
python3 -m scrapers.stargate research --query 'robotics researchers and their recent work'
python3 -m scrapers.stargate research --export --input-file /ABS/BUNDLE.json --output-file /ABS/PAPER.md --names-file /ABS/SELECTED.csv
```

`research --query` only plans, offline and unexecuted. Factory chat checks
current native tool schemas and official API support/permissions/free limits,
retrieves permitted evidence and synthesizes the paper. `source_checked_at`
is not a publication date. `research --export` renders validated local
Markdown and selected-name CSV, without provider calls, a paid LLM or DB saves.
Use the `pdf-document` skill when an actual PDF is requested.

For a question that needs a supported public API, **explicit network opt-in**:

```bash
python3 -m scrapers.stargate research --fetch --source crossref --identifier-kind doi --identifier 10.1038/nphys1170 --max-requests 1 --output-file /ABS/NEW_EVIDENCE.json --json
```

The assistant runs this only for the requested research. Exactly one source;
public query fields only, no DB linkage, store/journal or automatic recording.
Partial budget flags retain gateway defaults. The single route inventory is
`scrapers.research_sources.list_routes()`, not the old collector list.
Eligible native routes return `requires_native_tools`, `executed: false`, zero HTTP
and no evidence; chat must actually call the named tools. Temporary metadata
is not yet a cited paper. Planning and export remain offline.
See [current route evidence and blockers](docs/macondo_sources.md): several
routes have actual Nov 12 proof, but this is **not all-source readiness**.
Source holds, exact page permissions, the paused job and zero paid spend remain.

**Current versus archive:** every new current external-research question
requires actual source checks **this research run**, with UTC run start and
an outcome for every selected source in `freshness_context`. Planning remains
offline and unexecuted; explicit fetch or actual native calls execute research.
No source calls for help/config/architecture, archive formatting or stored-count
reads. Stored DB reads remain read-only, not a refresh or save.
Unmarked old exports stay **archive/as-of**, original dates retained, never
restamped current. Keep retrieval/publication/revision/activity/event clocks
separate, unknown dates unknown and year precision intact. Old papers and
medals remain valid; fetched now is not new activity/founding/membership.
Native receipts are caller-reported, not machine-attested. No current evidence
means disclose limitations, not invented findings. See the
[current/archive contract](docs/macondo.md#current-research-and-archive-exports).
Source-specific date filters have no global day TTL. Independent QA on
November 16, 2026 (UTC) validated offline core/CLI behavior and selected live
source reads; see the validation report (owner-local optional: `outputs/stargate_freshness_independent_validation_20261116.md`)
for the exact scope and limits.

**The legacy setup, full-scrape commands and source descriptions below are
preserved as historical implementation reference, not current permission to
run them.** Schedules and broad scrapes remain paused. Some old `dry-run`
paths write; use the offline research planner instead. New accounts,
paid calls, source holds, private-workflow permissions and deployments have
separate gates. A generated Factory SQL plan is not a completed operation;
the assistant must execute and verify it through the authorized connection.
Local files/tests do not establish live migration or deployment status.

**Verified November 11, 2026 UTC:** the database access changes and private
chat workflow are live. The curated import saved 127 definitions, 10 rich
sector maps, 29 companies and 30 dated company claims/memberships, with all
21 original table counts and checksums preserved. See the operating guide's
verified snapshot for evidence and backup limits. Web changes remain local;
the web deployment and old caches were not updated.

A Python-powered scraping platform that discovers, enriches, scores, and tracks top student builders (grad and undergrad) across multiple sources, with a web dashboard for prospecting.

Built for two use cases:
1. **Factory.ai Guild recruiting** — finding top student builders for the guild program
2. **Dorm Room Fund investment scouting** — sourcing the next generation of student founders

## Quick Start

### 1. Set up the database (Supabase)

1. Create a new project at [supabase.com](https://supabase.com) (or use an existing one)
2. Open the SQL Editor in the Supabase dashboard
3. Copy and paste the contents of `schema.sql` and run it
4. Go to Settings > API to get your project URL and anon key

For an existing deployment, run the migrations in order instead:

| Migration | Adds |
| --- | --- |
| `migrations/001_harmonic_profile_history.sql` | Profile evidence columns and the `builder_snapshots` history table |
| `migrations/002_dashboard_aggregates.sql` | School, score-distribution, source, and outreach-funnel rollups |
| `migrations/003_overview_rollup.sql` | Single-pass overview counts plus supporting indexes |
| `migrations/004_normalize_universities.sql` | Normalize messy university values (lab names, bootcamps) to canonical names |
| `migrations/005_labs.sql` | Labs, lab_members, and lab_spinouts tables with 29 seeded top labs and 15 known spinouts |
| `migrations/006_papers.sql` | Papers table with importance scoring and aggregate RPCs |
| `migrations/007_add_notes.sql` | Notes column on builders table for manual profile annotations |
| `migrations/008_us_canada_only.sql` | Remove non-US/Canada builders and international labs |
| `migrations/009_protected_prospects.sql` | Protect manually reviewed prospects from accidental deletion |
| `migrations/010_protect_top_prospects.sql` | Protect high-score, high-confidence student prospects |
| `migrations/011_auto_protect_top_prospects.sql` | Automatically protect future top prospects as scores update |
| `migrations/012_events.sql` | Events directory and structured result/team linkage |
| `migrations/013_research_search.sql` | Degree, research-topic, paper-impact fields for advanced search |
| `migrations/014_research_data_ingestion.sql` | Research table permissions for scraper and dashboard roles |
| `migrations/015_source_runs.sql` | Ingestion run tracking and the `get_source_health()` dashboard RPC |
| `migrations/016_openalex_papers.sql` | OpenAlex/DOI paper identity so non-S2 papers dedupe cleanly |
| `migrations/017_commercialization.sql` | Grants and patents tables plus builder funding rollups |
| `migrations/018_builder_commercialization.sql` | `get_builder_grants()` / `get_builder_patents()` profile RPCs |
| `migrations/019_lab_members_openalex.sql` | OpenAlex author IDs on lab members; clears the name-matched rosters |
| `migrations/020_rpc_statement_timeout.sql` | 60s statement timeout on dashboard RPCs so a busy database degrades to slow, never to zeros |
| `migrations/021_search_papers.sql` | `search_papers()` RPC: title/author search, field, venue, year, and citation filters with sorting and pagination |
| `migrations/022_builder_freshness.sql` | Reverification flags, current-position evidence, daily affiliation snapshots, and freshness rollups |
| `migrations/023_freshness_rpc_timeout.sql` | 60s statement timeout for the freshness overview RPC |
| `migrations/024_freshness_refresh_timeout.sql` | 60s statement timeout for stale-flag refreshes |
| `migrations/025_company_formation_signals.sql` | Explainable founder, product, team, commercialization, and company-formation evidence |
| `migrations/026_formation_leaders.sql` | `get_formation_leaders()` and `get_formation_signal_counts()` RPCs behind the `/formation` ranking and coverage |
| `migrations/027_formation_overview.sql` | `get_formation_overview()` RPC so coverage totals load in one round trip and missing data is distinguishable from zero |
| `migrations/028_url_normalization_and_hiring_signal.sql` | Normalize protocol-less URLs, purge bad-source signals, allow signal deletes, add the hiring signal weight |
| `migrations/029_dashboard_perf_indexes.sql` | Trigram indexes for name/university/GitHub search and btree indexes for the dashboard's sort columns |
| `migrations/030_paper_school_perf.sql` | Index-only school/field rollups and a restructured `search_papers()` that walks sort-key indexes instead of sorting the corpus |
| `migrations/031_formation_perf_indexes.sql` | Formation-ranking indexes so `/formation` sorts walk indexes instead of sorting the full table |
| `migrations/032_company_signal_scope_and_watchlist.sql` | Separate grant awards from company formation in scoring, plus the per-visitor builder watchlist |
| `migrations/033_us_only_downsize.sql` | US-only downsize: purge snapshot/source history, keep US builders with GitHub or company evidence, vacuum to reclaim disk |

Then rerun the scraper to populate profile evidence and snapshots.

### 2. Configure environment variables

```bash
cp .env.example .env
# Edit .env with your GITHUB_TOKEN and Supabase credentials
```

Get a GitHub token at: https://github.com/settings/tokens (needs `public_repo` and `read:user` scopes)

### 3. Install Python dependencies

```bash
pip install -r requirements.txt
```

### 4. Run the scraper

```bash
# Run all collectors (Devpost + GitHub)
python -m scrapers.main

# Run specific collectors only
python -m scrapers.main --sources devpost
python -m scrapers.main --sources github

# Dry run (scrape but don't store to Supabase)
python -m scrapers.main --dry-run --export output/builders.json

# Derive company-formation signals for builders already stored, without
# calling any external API. Idempotent, so it is safe to re-run.
python -m scrapers.backfill_formation --dry-run
python -m scrapers.backfill_formation

# Remove stored company-affiliation signals that actually name a school
# (e.g. a GitHub company field of "MIT"), then re-derive position flags
# (current student / possibly graduated) from stored bios. Neither calls
# an external API.
python -m scrapers.backfill_formation --purge-academic --dry-run
python -m scrapers.backfill_freshness --dry-run
python -m scrapers.backfill_freshness
```

### 5. Set up the web dashboard

```bash
cd web
cp .env.local.example .env.local
# Edit .env.local with your Supabase URL and anon key

npm install
npm run dev
```

Open http://localhost:3000 to see the dashboard.

The Search page accepts structured filters and plain-language intent such as
`top robotics PhD students with recent papers`, `undergrads in computer vision`,
or `top biotech researchers at Stanford`. The parser is deterministic and
does not require a paid AI API.

### 6. Deploy to Vercel

1. Push this repo to GitHub
2. Go to [vercel.com](https://vercel.com) and import the repo
3. Set the root directory to `web/`
4. Add environment variables (`NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_KEY`)
5. Deploy

### 7. Set up automated scraping (GitHub Actions)

1. In your GitHub repo, go to Settings > Secrets and Variables > Actions
2. Add the following secrets:
   - `SUPABASE_URL` — your Supabase project URL
   - `SUPABASE_KEY` — your Supabase anon key
   - `SEMANTIC_SCHOLAR_API_KEY` — optional key for higher Semantic Scholar limits
   - `OPENALEX_EMAIL` — optional contact email for the OpenAlex polite pool
   - `ODP_API_KEY` — optional USPTO Open Data Portal API key for the patent source (link a USPTO.gov account with ID.me, then view your key at https://data.uspto.gov/apikey/key-reveal; old `PATENTSVIEW_API_KEY` values are not accepted)
   - `GITHUB_TOKEN` is automatically provided by GitHub Actions
3. The scraper no longer runs on a schedule (paused after the US-only downsize in migration 033)
4. Trigger it manually from the Actions tab when you want a scrape

## Architecture

```
student-builder-discovery/
├── scrapers/                   # Python scraping backend
│   ├── collectors/             # Source-specific scrapers
│   │   ├── base.py             # Base collector interface
│   │   ├── devpost.py          # Devpost hackathon scraper
│   │   └── github_users.py     # GitHub user search + profile enrichment
│   ├── identity/               # Student identity detection + merging
│   │   ├── student_detector.py # Detect student status from bios, emails, locations
│   │   └── identity_merger.py  # Merge records across platforms into unified profiles
│   ├── enrichment/             # Profile enrichment
│   │   ├── github_enricher.py  # Deep-dive GitHub repos for quality signals
│   │   └── project_scorer.py   # Score individual projects
│   ├── scoring/                # Builder scoring engine
│   │   ├── builder_scorer.py   # Calculate unified 0-100 builder score
│   │   └── tagger.py           # Apply guild_candidate / investment_candidate tags
│   ├── storage/                # Database layer
│   │   └── supabase_client.py  # Upsert/query builders and projects in Supabase
│   ├── config/                 # YAML configuration
│   │   ├── sources.yaml        # Which sources, events, and hackathons to scrape
│   │   ├── scoring.yaml        # Scoring weights and tag thresholds
│   │   └── universities.yaml   # University reference data for student detection
│   ├── olympiad_seed.py       # Olympiad seed-list collector (reads public archives, writes files)
│   ├── olympiad_import.py    # Import medalist seeds as builders + olympiad_medal signals
│   ├── olympiad_github_match.py # Resolve medalists to GitHub accounts by name search
│   ├── sector_analysis.py     # Classify builders into sectors from stored evidence
│   └── main.py                # Orchestrator: collect → merge → enrich → score → store
├── .github/workflows/
│   └── scrape.yml              # Manual-run workflow (scheduled runs paused)
├── web/                        # Next.js web dashboard
│   ├── app/                    # App router pages
│   │   ├── page.tsx            # Guided, URL-backed discovery landing
│   │   ├── dashboard/          # Operational metrics and ingestion health
│   │   ├── search/             # Advanced search with saved searches
│   │   ├── leaderboard/        # Scoring leaderboard
│   │   ├── schools/            # University rollup
│   │   ├── sectors/            # Sector clustering overview + drill-down
│   │   ├── labs/               # Top research labs and spinouts
│   │   ├── papers/             # Formative papers ranked by importance
│   │   ├── add/                # Add new builder manually
│   │   └── builders/[id]/      # Builder profile pages
│   ├── components/             # React components (Rail, TopBar, ui, tables)
│   └── lib/
│       ├── supabase.ts         # Supabase client + TypeScript types
│       └── queries.ts          # Cached aggregate/rollup queries
├── migrations/                 # Additive SQL migrations for live deployments
├── schema.sql                  # Database schema (run in Supabase SQL editor)
├── requirements.txt            # Python dependencies
└── .env.example                # Environment variable template
```

## Data Sources

### Currently implemented:
- **Devpost** — scrapes recent submissions plus explicit public winner galleries from company, VC-backed, and university events; extracts team members, public GitHub links, tech stacks, winner status, prizes, and descriptions
- **Events directory** — tracks hackathons, accelerator demo days, and robotics/lab showcases with links to public results and linked builder teams when structured results are available
- **GitHub Search** — searches for users by location, language, bio keywords, followers; enriches with full GraphQL profile data (repos, stars, commits, languages)
- **arXiv** — searches recent papers by category and lab affiliation for grad student discovery
- **Semantic Scholar** — searches papers by topic and batch-fetches author affiliations, citations, and h-indexes at target universities
- **OpenAlex** — samples recent works across AI/ML and biotech topics, keeps authors at US institutions, and stores papers with OpenAlex IDs, DOIs, and citation counts
- **bioRxiv / medRxiv** — captures recent preprints in biotech categories (bioinformatics, genomics, neuroscience, synthetic biology, bioengineering, systems biology) as an early-signal lane; powers paper/topic momentum rather than identity discovery
- **NIH RePORTER** — finds PIs with active federal grants in AI/biotech topics at US organizations; grants and funding totals roll up onto builder profiles
- **NSF Awards** — tracks I-Corps and Partnerships for Innovation awards at target universities, an explicit commercialization signal, including public PI contact info
- **USPTO ODP** — tracks university-assigned patents and their inventors from the USPTO Open Data Portal bulk datasets, replacing the retired PatentsView search API (requires an ODP API key via USPTO.gov + ID.me; skips cleanly without one)
- **Lab rosters** — resolves research-lab membership from the affiliation text printed on publications (OpenAlex `raw_affiliation_strings`), the only free surface that matches below the institution level; aliases live in `scrapers/config/labs.yaml`
- **Reverification** — refreshes public GitHub company/bio fields for the high-conviction shortlist, then rotates through the wider known GitHub population, plus dated OpenAlex affiliations for lab-linked builders; it records evidence without silently changing scores or student status
- **Company formation signals** — records public founder language, company affiliations, shipped projects, team formation, hackathon wins, accelerator batches (e.g. "YC W24"), hiring language, grants, and patents as source-linked evidence separate from research impact; academic names in company fields ("MIT", "UCSD") are recognized as schools via the universities catalog rather than counted as companies
- **Olympiad medalists** — collects public result archives (IMO, IOI, IPhO, USACO camp/EGOI, ICPC World Finals via cphof, USAMO via AoPS, USAPhO U.S. Physics Team) into a tiered seed list, imports tier A+B medalists as builders with an `olympiad_medal` signal weighted at 14 in the formation rollup, and resolves them to GitHub accounts via GraphQL user search with strict name matching — ambiguous names and already-claimed logins are never attached, and every decision lands in a review CSV
- **Sector classification** — classifies every builder with stored evidence (formation companies, bios, projects, research topics) into a fixed sector taxonomy via transparent keyword rules plus a hand-reviewed override table; the `/sectors` dashboard page shows where formation signal clusters by sector, with per-sector builder and researcher watch lists and a sector filter in search

### Ingestion health:
Every collector and storage step writes a row to `source_runs`, and the
dashboard shows a **Source health** panel with the latest status, records
written, and time since the last successful run — so a failed ingestion is
visible instead of showing up as a silently empty section.

### Planned (Phase 3):
- ETHGlobal hackathon showcase scraper
- MLH event + project gallery scraper
- YC companies + Startup School
- arXiv research papers (for grad student discovery)
- Twitter/X bios
- University pitch competition results
- Student club/organization scraping

## Customization

### University list
Edit `scrapers/config/universities.yaml` to add/remove universities. You can:
- Add your existing prospecting list (undergrad schools)
- Add grad student ecosystems (research universities, labs)
- Add university email domains for .edu detection
- Add campus cities for location-based matching

### Hackathon targets
Edit `scrapers/config/sources.yaml` to:
- Add specific Devpost hackathon URLs or event objects with a host and type
- Add school, company, VC-backed, or Canada-wide hackathons to the public winner catalog
- Adjust the `days_back` and `max_pages` for Devpost scraping
- Adjust `winners_only`, per-event page/project caps, and the global profile lookup cap

### Scoring weights
Edit `scrapers/config/scoring.yaml` to:
- Adjust the weight of each score component
- Change tag thresholds (min score for guild/investment candidates)
- Add/remove required signals for each tag
- Modify tech stack target lists

## How Scoring Works

Each builder gets a **unified score (0-100)** from 7 weighted components:

| Component | Weight | What it measures |
|-----------|--------|-----------------|
| GitHub activity | 20% | Contribution frequency, repo count, recency |
| Project quality | 20% | Stars, forks, README quality, originality |
| Hackathon performance | 20% | Wins, prizes, number of hackathons |
| Tech stack relevance | 15% | Alignment with target stacks (AI/ML, full-stack, etc.) |
| Student verification | 10% | Confidence of student status |
| Online presence | 10% | Twitter, papers, product launches |
| Network signals | 5% | Cross-platform presence, team collaborations |

**Tags** are applied automatically:
- `guild_candidate` — high GitHub activity + relevant tech stack + verified student
- `investment_candidate` — has projects + hackathon wins + team formation
- `both` — meets criteria for both

## Based on prior work

This project builds on approaches from:
- [jayrav13/devpost-scraper](https://github.com/jayrav13/devpost-scraper) — Devpost JSON API scraping approach
- [sodalabsio/github_scrape](https://github.com/sodalabsio/github_scrape) — GitHub user search by location via GraphQL
- [Apify hackathon-winner-repo-extractor](https://apify.com/gabrielaxy/hackathon-winner-repo-extractor) — reference for multi-platform hackathon extraction
- [Dorm Room Fund's sourcing methodology](https://blog.dormroomfund.com/post/how-we-source-finding-founders) — informs the scoring and tag logic

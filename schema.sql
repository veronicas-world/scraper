-- Student Builder Discovery Platform — Supabase Database Schema
-- Run this in the Supabase SQL editor to create all tables.

-- Enable UUID extension (if not already enabled)
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- === BUILDERS ===
-- The core table: one row per discovered student builder.
CREATE TABLE IF NOT EXISTS builders (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name TEXT,
    github_username TEXT UNIQUE,
    email TEXT,
    twitter_handle TEXT,
    linkedin_url TEXT,
    bio TEXT,
    location TEXT,
    university TEXT,
    degree_level TEXT,
    research_topics TEXT[] NOT NULL DEFAULT '{}',
    paper_count INT NOT NULL DEFAULT 0,
    total_citations INT NOT NULL DEFAULT 0,
    research_h_index INT NOT NULL DEFAULT 0,
    latest_paper_year INT,
    recent_paper_count INT NOT NULL DEFAULT 0,
    research_impact_score FLOAT NOT NULL DEFAULT 0,
    student_status TEXT DEFAULT 'unverified' CHECK (student_status IN ('verified', 'unverified', 'alumni')),
    student_confidence FLOAT DEFAULT 0.0,
    student_signals TEXT[] DEFAULT '{}',
    highlights TEXT[] DEFAULT '{}',
    builder_score FLOAT DEFAULT 0.0,
    component_scores JSONB DEFAULT '{}'::jsonb,
    component_details JSONB DEFAULT '{}'::jsonb,
    tags TEXT[] DEFAULT '{}',
    github_followers INT DEFAULT 0,
    github_following INT DEFAULT 0,
    github_total_repos INT DEFAULT 0,
    github_total_commits INT DEFAULT 0,
    github_total_prs INT DEFAULT 0,
    source_platforms TEXT[] DEFAULT '{}',
    website_url TEXT,
    is_protected BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Index for common queries
CREATE INDEX IF NOT EXISTS idx_builders_score ON builders(builder_score DESC);
CREATE INDEX IF NOT EXISTS idx_builders_university ON builders(university);
CREATE INDEX IF NOT EXISTS idx_builders_github ON builders(github_username);
CREATE INDEX IF NOT EXISTS idx_builders_tags ON builders USING GIN(tags);
CREATE INDEX IF NOT EXISTS idx_builders_degree_level ON builders(degree_level);
CREATE INDEX IF NOT EXISTS idx_builders_research_topics ON builders USING GIN(research_topics);
CREATE INDEX IF NOT EXISTS idx_builders_research_impact ON builders(research_impact_score DESC);
CREATE INDEX IF NOT EXISTS idx_builders_protected ON builders(is_protected)
    WHERE is_protected = TRUE;

-- Manually reviewed prospects cannot be deleted by cleanup jobs by accident.
CREATE OR REPLACE FUNCTION prevent_protected_builder_delete()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.is_protected THEN
        RAISE EXCEPTION
            'Protected builder "%" (%) cannot be deleted; unset is_protected first',
            COALESCE(OLD.name, OLD.github_username, OLD.id::text),
            OLD.id;
    END IF;
    RETURN OLD;
END;
$$;

DROP TRIGGER IF EXISTS protect_builder_delete ON builders;
CREATE TRIGGER protect_builder_delete
    BEFORE DELETE ON builders
    FOR EACH ROW
    EXECUTE FUNCTION prevent_protected_builder_delete();

CREATE OR REPLACE FUNCTION auto_protect_top_prospect()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.builder_score >= 50 AND NEW.student_confidence >= 0.8 THEN
        NEW.is_protected := TRUE;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS auto_protect_top_prospect ON builders;
CREATE TRIGGER auto_protect_top_prospect
    BEFORE INSERT OR UPDATE OF builder_score, student_confidence ON builders
    FOR EACH ROW
    EXECUTE FUNCTION auto_protect_top_prospect();

-- Additive migration for databases created before the profile history fields existed.
ALTER TABLE builders ADD COLUMN IF NOT EXISTS student_signals TEXT[] DEFAULT '{}';
ALTER TABLE builders ADD COLUMN IF NOT EXISTS highlights TEXT[] DEFAULT '{}';
ALTER TABLE builders ADD COLUMN IF NOT EXISTS component_scores JSONB DEFAULT '{}'::jsonb;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS component_details JSONB DEFAULT '{}'::jsonb;
CREATE INDEX IF NOT EXISTS idx_builders_highlights ON builders USING GIN(highlights);

-- === BUILDER SNAPSHOTS ===
-- Append-only history used for momentum and score change tracking.
CREATE TABLE IF NOT EXISTS builder_snapshots (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    builder_id UUID NOT NULL REFERENCES builders(id) ON DELETE CASCADE,
    builder_score FLOAT NOT NULL DEFAULT 0.0,
    component_scores JSONB DEFAULT '{}'::jsonb,
    component_details JSONB DEFAULT '{}'::jsonb,
    tags TEXT[] DEFAULT '{}',
    student_confidence FLOAT DEFAULT 0.0,
    student_signals TEXT[] DEFAULT '{}',
    github_followers INT DEFAULT 0,
    github_total_repos INT DEFAULT 0,
    github_total_commits INT DEFAULT 0,
    github_total_prs INT DEFAULT 0,
    commits_last_90d INT DEFAULT 0,
    total_stars INT DEFAULT 0,
    total_forks INT DEFAULT 0,
    source_platforms TEXT[] DEFAULT '{}',
    snapshot_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_builder_snapshots_builder
    ON builder_snapshots(builder_id);
CREATE INDEX IF NOT EXISTS idx_builder_snapshots_at
    ON builder_snapshots(snapshot_at DESC);

-- === PROJECTS ===
-- Projects built by student builders (hackathon projects, GitHub repos, etc.)
CREATE TABLE IF NOT EXISTS projects (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    builder_id UUID REFERENCES builders(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT,
    url TEXT,
    repo_url TEXT,
    tech_stack TEXT[] DEFAULT '{}',
    is_winner BOOLEAN DEFAULT FALSE,
    prize TEXT,
    hackathon_name TEXT,
    stars INT DEFAULT 0,
    forks INT DEFAULT 0,
    project_score FLOAT DEFAULT 0.0,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_projects_builder ON projects(builder_id);
CREATE INDEX IF NOT EXISTS idx_projects_winner ON projects(is_winner) WHERE is_winner = TRUE;
CREATE INDEX IF NOT EXISTS idx_projects_hackathon ON projects(hackathon_name);

-- === EVENTS ===
-- Public hackathons, demo days, and showcases tracked for prospecting.
CREATE TABLE IF NOT EXISTS events (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'hackathon'
        CHECK (kind IN ('hackathon', 'demo_day', 'showcase')),
    organizer TEXT,
    institution TEXT,
    description TEXT,
    event_date DATE,
    location TEXT,
    website_url TEXT,
    results_url TEXT,
    source_platform TEXT NOT NULL DEFAULT 'manual',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS event_results (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    project_name TEXT NOT NULL,
    project_url TEXT,
    project_description TEXT,
    placement TEXT,
    prize TEXT,
    is_winner BOOLEAN NOT NULL DEFAULT FALSE,
    source_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(event_id, project_url)
);

CREATE TABLE IF NOT EXISTS event_result_builders (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    result_id UUID NOT NULL REFERENCES event_results(id) ON DELETE CASCADE,
    builder_id UUID NOT NULL REFERENCES builders(id) ON DELETE CASCADE,
    name_snapshot TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(result_id, builder_id)
);

CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind);
CREATE INDEX IF NOT EXISTS idx_events_date ON events(event_date DESC);
CREATE INDEX IF NOT EXISTS idx_event_results_event ON event_results(event_id);
CREATE INDEX IF NOT EXISTS idx_event_result_builders_result ON event_result_builders(result_id);

ALTER TABLE events ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_result_builders ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE ON events TO anon;
GRANT SELECT, INSERT, UPDATE ON event_results TO anon;
GRANT SELECT, INSERT, UPDATE ON event_result_builders TO anon;

DROP POLICY IF EXISTS "Public read access for events" ON events;
CREATE POLICY "Public read access for events" ON events FOR SELECT USING (true);
DROP POLICY IF EXISTS "Public read access for event_results" ON event_results;
CREATE POLICY "Public read access for event_results" ON event_results FOR SELECT USING (true);
DROP POLICY IF EXISTS "Public read access for event_result_builders" ON event_result_builders;
CREATE POLICY "Public read access for event_result_builders"
    ON event_result_builders FOR SELECT USING (true);
DROP POLICY IF EXISTS "Anon write access for events" ON events;
CREATE POLICY "Anon write access for events" ON events
    FOR INSERT WITH CHECK (true);
DROP POLICY IF EXISTS "Anon update access for events" ON events;
CREATE POLICY "Anon update access for events" ON events
    FOR UPDATE USING (true);
DROP POLICY IF EXISTS "Anon write access for event_results" ON event_results;
CREATE POLICY "Anon write access for event_results" ON event_results
    FOR INSERT WITH CHECK (true);
DROP POLICY IF EXISTS "Anon update access for event_results" ON event_results;
CREATE POLICY "Anon update access for event_results" ON event_results
    FOR UPDATE USING (true);
DROP POLICY IF EXISTS "Anon write access for event_result_builders"
    ON event_result_builders;
CREATE POLICY "Anon write access for event_result_builders"
    ON event_result_builders FOR INSERT WITH CHECK (true);
DROP POLICY IF EXISTS "Anon update access for event_result_builders"
    ON event_result_builders;
CREATE POLICY "Anon update access for event_result_builders"
    ON event_result_builders FOR UPDATE USING (true);

CREATE OR REPLACE FUNCTION get_events_overview()
RETURNS TABLE (
    id UUID,
    slug TEXT,
    name TEXT,
    kind TEXT,
    organizer TEXT,
    institution TEXT,
    description TEXT,
    event_date DATE,
    location TEXT,
    website_url TEXT,
    results_url TEXT,
    source_platform TEXT,
    result_count BIGINT,
    builder_count BIGINT
)
LANGUAGE sql
STABLE
AS $$
    SELECT e.id, e.slug, e.name, e.kind, e.organizer, e.institution,
        e.description, e.event_date, e.location, e.website_url,
        e.results_url, e.source_platform,
        COUNT(DISTINCT r.id)::BIGINT,
        COUNT(DISTINCT rb.builder_id)::BIGINT
    FROM events e
    LEFT JOIN event_results r ON r.event_id = e.id
    LEFT JOIN event_result_builders rb ON rb.result_id = r.id
    WHERE e.is_active = TRUE
    GROUP BY e.id
    ORDER BY e.event_date DESC NULLS LAST, e.name;
$$;
GRANT EXECUTE ON FUNCTION get_events_overview() TO anon;

CREATE OR REPLACE FUNCTION get_event_results(event_slug TEXT)
RETURNS TABLE (
    result_id UUID,
    event_id UUID,
    project_name TEXT,
    project_url TEXT,
    project_description TEXT,
    placement TEXT,
    prize TEXT,
    is_winner BOOLEAN,
    source_url TEXT,
    builder_id UUID,
    builder_name TEXT,
    github_username TEXT,
    builder_score FLOAT,
    university TEXT,
    student_confidence FLOAT
)
LANGUAGE sql
STABLE
AS $$
    SELECT r.id, r.event_id, r.project_name, r.project_url,
        r.project_description, r.placement, r.prize, r.is_winner,
        r.source_url, rb.builder_id, COALESCE(b.name, rb.name_snapshot),
        b.github_username, b.builder_score, b.university,
        b.student_confidence
    FROM events e
    JOIN event_results r ON r.event_id = e.id
    LEFT JOIN event_result_builders rb ON rb.result_id = r.id
    LEFT JOIN builders b ON b.id = rb.builder_id
    WHERE e.slug = event_slug
    ORDER BY r.is_winner DESC, r.placement NULLS LAST,
        b.builder_score DESC NULLS LAST, r.project_name;
$$;
GRANT EXECUTE ON FUNCTION get_event_results(TEXT) TO anon;

-- === SOURCES ===
-- Tracks where each builder/project was discovered from
CREATE TABLE IF NOT EXISTS sources (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    builder_id UUID REFERENCES builders(id) ON DELETE CASCADE,
    project_id UUID REFERENCES projects(id) ON DELETE CASCADE,
    platform TEXT NOT NULL,
    url TEXT,
    raw_data JSONB,
    scraped_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_sources_builder ON sources(builder_id);
CREATE INDEX IF NOT EXISTS idx_sources_platform ON sources(platform);

-- === OUTREACH ===
-- Tracks outreach/contact attempts for each builder
CREATE TABLE IF NOT EXISTS outreach (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    builder_id UUID REFERENCES builders(id) ON DELETE CASCADE,
    status TEXT DEFAULT 'not_contacted' CHECK (status IN ('not_contacted', 'contacted', 'responded', 'meeting_scheduled', 'passed', 'accepted')),
    context TEXT CHECK (context IN ('guild', 'drf', 'both')),
    notes TEXT,
    contacted_by TEXT,
    contacted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_outreach_builder ON outreach(builder_id);
CREATE INDEX IF NOT EXISTS idx_outreach_status ON outreach(status);

-- === SCRAPE RUNS ===
-- Log of scraper execution history
CREATE TABLE IF NOT EXISTS scrape_runs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    sources_run TEXT[] DEFAULT '{}',
    records_collected INT DEFAULT 0,
    builders_found INT DEFAULT 0,
    builders_stored INT DEFAULT 0,
    status TEXT DEFAULT 'running' CHECK (status IN ('running', 'completed', 'failed')),
    error_message TEXT,
    started_at TIMESTAMPTZ DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

-- === UPDATED_AT TRIGGER ===
-- Auto-update updated_at on row changes
CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS builders_updated_at ON builders;
CREATE TRIGGER builders_updated_at
    BEFORE UPDATE ON builders
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

DROP TRIGGER IF EXISTS outreach_updated_at ON outreach;
CREATE TRIGGER outreach_updated_at
    BEFORE UPDATE ON outreach
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- === RLS (Row Level Security) ===
-- Enable RLS and allow anon access (adjust for your security needs)
ALTER TABLE builders ENABLE ROW LEVEL SECURITY;
ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE outreach ENABLE ROW LEVEL SECURITY;
ALTER TABLE scrape_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE builder_snapshots ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT ON TABLE builder_snapshots TO anon;

-- Allow anon key to read builders and projects
CREATE POLICY "Public read access for builders" ON builders
    FOR SELECT USING (true);

CREATE POLICY "Public read access for projects" ON projects
    FOR SELECT USING (true);

CREATE POLICY "Public read access for sources" ON sources
    FOR SELECT USING (true);

-- Allow anon key to insert/update (for the scraper)
CREATE POLICY "Anon insert for builders" ON builders
    FOR INSERT WITH CHECK (true);

CREATE POLICY "Anon update for builders" ON builders
    FOR UPDATE USING (true);

CREATE POLICY "Anon insert for projects" ON projects
    FOR INSERT WITH CHECK (true);

CREATE POLICY "Anon update for projects" ON projects
    FOR UPDATE USING (true);

CREATE POLICY "Anon insert for sources" ON sources
    FOR INSERT WITH CHECK (true);

-- Snapshot history is public-read for the dashboard and append-only for scrapers.
DROP POLICY IF EXISTS "Public read access for builder_snapshots" ON builder_snapshots;
CREATE POLICY "Public read access for builder_snapshots" ON builder_snapshots
    FOR SELECT USING (true);

DROP POLICY IF EXISTS "Anon insert for builder_snapshots" ON builder_snapshots;
CREATE POLICY "Anon insert for builder_snapshots" ON builder_snapshots
    FOR INSERT WITH CHECK (true);

-- Outreach: allow read and write
CREATE POLICY "Public read access for outreach" ON outreach
    FOR SELECT USING (true);

CREATE POLICY "Anon insert for outreach" ON outreach
    FOR INSERT WITH CHECK (true);

CREATE POLICY "Anon update for outreach" ON outreach
    FOR UPDATE USING (true);

-- Scrape runs: allow read and write
CREATE POLICY "Public read access for scrape_runs" ON scrape_runs
    FOR SELECT USING (true);

CREATE POLICY "Anon insert for scrape_runs" ON scrape_runs
    FOR INSERT WITH CHECK (true);

CREATE POLICY "Anon update for scrape_runs" ON scrape_runs
    FOR UPDATE USING (true);

-- === Dashboard aggregate helpers ===
-- Kept in sync with migrations/002_dashboard_aggregates.sql and
-- migrations/003_overview_rollup.sql.

CREATE INDEX IF NOT EXISTS idx_builders_sources
    ON builders USING gin (source_platforms);
CREATE INDEX IF NOT EXISTS idx_builders_student_status
    ON builders USING btree (student_status);
CREATE INDEX IF NOT EXISTS idx_builders_updated
    ON builders USING btree (updated_at DESC);

CREATE OR REPLACE FUNCTION get_overview()
RETURNS TABLE (
    total bigint,
    guild bigint,
    investment bigint,
    both_programs bigint,
    verified bigint,
    high_score bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        count(*)::bigint,
        count(*) FILTER (WHERE 'guild_candidate' = ANY (tags))::bigint,
        count(*) FILTER (WHERE 'investment_candidate' = ANY (tags))::bigint,
        count(*) FILTER (
            WHERE 'guild_candidate' = ANY (tags)
              AND 'investment_candidate' = ANY (tags)
        )::bigint,
        count(*) FILTER (WHERE student_status = 'verified')::bigint,
        count(*) FILTER (WHERE builder_score >= 40)::bigint
    FROM builders;
$$;

CREATE OR REPLACE FUNCTION get_school_stats(limit_count integer DEFAULT 40)
RETURNS TABLE (
    university text,
    builders bigint,
    avg_score numeric,
    top_score numeric,
    guild bigint,
    investment bigint,
    verified bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        b.university,
        count(*)::bigint,
        round(avg(b.builder_score)::numeric, 1),
        round(max(b.builder_score)::numeric, 1),
        count(*) FILTER (WHERE 'guild_candidate' = ANY (b.tags))::bigint,
        count(*) FILTER (WHERE 'investment_candidate' = ANY (b.tags))::bigint,
        count(*) FILTER (WHERE b.student_status = 'verified')::bigint
    FROM builders b
    WHERE b.university IS NOT NULL AND btrim(b.university) <> ''
    GROUP BY b.university
    ORDER BY count(*) DESC, avg(b.builder_score) DESC
    LIMIT limit_count;
$$;

CREATE OR REPLACE FUNCTION get_score_distribution()
RETURNS TABLE (
    bucket text,
    low integer,
    builders bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        buckets.label,
        buckets.low,
        count(b.id)::bigint
    FROM (
        VALUES
            ('0-19', 0, 20),
            ('20-39', 20, 40),
            ('40-59', 40, 60),
            ('60-79', 60, 80),
            ('80-100', 80, 101)
    ) AS buckets(label, low, high)
    LEFT JOIN builders b
        ON b.builder_score >= buckets.low AND b.builder_score < buckets.high
    GROUP BY buckets.label, buckets.low
    ORDER BY buckets.low;
$$;

CREATE OR REPLACE FUNCTION get_source_counts()
RETURNS TABLE (
    platform text,
    builders bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT platform, count(*)::bigint
    FROM (
        SELECT unnest(b.source_platforms) AS platform
        FROM builders b
    ) expanded
    WHERE platform IS NOT NULL AND btrim(platform) <> ''
    GROUP BY platform
    ORDER BY count(*) DESC;
$$;

CREATE OR REPLACE FUNCTION get_outreach_funnel()
RETURNS TABLE (
    context text,
    status text,
    records bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        coalesce(o.context, 'unspecified'),
        coalesce(o.status, 'unspecified'),
        count(*)::bigint
    FROM outreach o
    GROUP BY 1, 2
    ORDER BY 1, 3 DESC;
$$;

GRANT EXECUTE ON FUNCTION get_overview() TO anon;
GRANT EXECUTE ON FUNCTION get_school_stats(integer) TO anon;
GRANT EXECUTE ON FUNCTION get_score_distribution() TO anon;
GRANT EXECUTE ON FUNCTION get_source_counts() TO anon;
GRANT EXECUTE ON FUNCTION get_outreach_funnel() TO anon;

-- === BUILDER FRESHNESS ===
-- Kept in sync with migrations/022_builder_freshness.sql.

ALTER TABLE builders
    ADD COLUMN IF NOT EXISTS openalex_author_id text,
    ADD COLUMN IF NOT EXISTS last_reverified_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_student_evidence_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_openalex_checked_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_github_checked_at timestamptz,
    ADD COLUMN IF NOT EXISTS needs_reverification boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS graduation_flag text NOT NULL DEFAULT 'unknown',
    ADD COLUMN IF NOT EXISTS graduation_evidence text,
    ADD COLUMN IF NOT EXISTS current_organization text,
    ADD COLUMN IF NOT EXISTS current_organization_type text,
    ADD COLUMN IF NOT EXISTS current_organization_source text,
    ADD COLUMN IF NOT EXISTS current_organization_seen_at timestamptz;

DO $$
BEGIN
    ALTER TABLE builders
        ADD CONSTRAINT builders_graduation_flag_check
        CHECK (graduation_flag IN ('current_student', 'possibly_graduated', 'unknown'));
EXCEPTION
    WHEN duplicate_object THEN NULL;
END;
$$;

CREATE INDEX IF NOT EXISTS idx_builders_reverification
    ON builders(needs_reverification, builder_score DESC)
    WHERE needs_reverification = TRUE;
CREATE INDEX IF NOT EXISTS idx_builders_graduation_flag
    ON builders(graduation_flag);
CREATE INDEX IF NOT EXISTS idx_builders_openalex_author
    ON builders(openalex_author_id)
    WHERE openalex_author_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS affiliation_snapshots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    builder_id uuid NOT NULL REFERENCES builders(id) ON DELETE CASCADE,
    source text NOT NULL,
    external_id text,
    observed_on date NOT NULL DEFAULT CURRENT_DATE,
    organization_name text,
    organization_type text,
    country_code text,
    years integer[] DEFAULT '{}',
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (builder_id, source, observed_on)
);

CREATE INDEX IF NOT EXISTS idx_affiliation_snapshots_builder
    ON affiliation_snapshots(builder_id, observed_on DESC);
CREATE INDEX IF NOT EXISTS idx_affiliation_snapshots_source
    ON affiliation_snapshots(source, observed_on DESC);

ALTER TABLE affiliation_snapshots ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE ON affiliation_snapshots TO anon;

DROP POLICY IF EXISTS "Public read access for affiliation_snapshots"
    ON affiliation_snapshots;
CREATE POLICY "Public read access for affiliation_snapshots"
    ON affiliation_snapshots FOR SELECT USING (true);

DROP POLICY IF EXISTS "Anon insert for affiliation_snapshots"
    ON affiliation_snapshots;
CREATE POLICY "Anon insert for affiliation_snapshots"
    ON affiliation_snapshots FOR INSERT WITH CHECK (true);

DROP POLICY IF EXISTS "Anon update for affiliation_snapshots"
    ON affiliation_snapshots;
CREATE POLICY "Anon update for affiliation_snapshots"
    ON affiliation_snapshots FOR UPDATE USING (true);

CREATE OR REPLACE FUNCTION refresh_freshness(
    p_stale_days integer DEFAULT 90
)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    changed_count integer;
BEGIN
    UPDATE builders
    SET needs_reverification = (
        last_reverified_at IS NULL
        OR last_reverified_at < now() - make_interval(days => p_stale_days)
    )
    WHERE needs_reverification IS DISTINCT FROM (
        last_reverified_at IS NULL
        OR last_reverified_at < now() - make_interval(days => p_stale_days)
    );

    GET DIAGNOSTICS changed_count = ROW_COUNT;
    RETURN changed_count;
END;
$$;

GRANT EXECUTE ON FUNCTION refresh_freshness(integer) TO anon;
ALTER FUNCTION refresh_freshness(integer) SET statement_timeout = '60s';

CREATE OR REPLACE FUNCTION get_freshness_overview()
RETURNS TABLE (
    needs_reverification bigint,
    possibly_graduated bigint,
    current_students bigint,
    openalex_checked bigint,
    github_checked bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        count(*) FILTER (WHERE needs_reverification)::bigint,
        count(*) FILTER (WHERE graduation_flag = 'possibly_graduated')::bigint,
        count(*) FILTER (WHERE graduation_flag = 'current_student')::bigint,
        count(*) FILTER (WHERE last_openalex_checked_at IS NOT NULL)::bigint,
        count(*) FILTER (WHERE last_github_checked_at IS NOT NULL)::bigint
    FROM builders;
$$;

GRANT EXECUTE ON FUNCTION get_freshness_overview() TO anon;
ALTER FUNCTION get_freshness_overview() SET statement_timeout = '60s';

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
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Index for common queries
CREATE INDEX IF NOT EXISTS idx_builders_score ON builders(builder_score DESC);
CREATE INDEX IF NOT EXISTS idx_builders_university ON builders(university);
CREATE INDEX IF NOT EXISTS idx_builders_github ON builders(github_username);
CREATE INDEX IF NOT EXISTS idx_builders_tags ON builders USING GIN(tags);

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

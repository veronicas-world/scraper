-- Additive migration for existing deployments.
-- Run this once in the Supabase SQL editor before rerunning the scraper.

ALTER TABLE builders ADD COLUMN IF NOT EXISTS student_signals TEXT[] DEFAULT '{}';
ALTER TABLE builders ADD COLUMN IF NOT EXISTS highlights TEXT[] DEFAULT '{}';
ALTER TABLE builders ADD COLUMN IF NOT EXISTS component_scores JSONB DEFAULT '{}'::jsonb;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS component_details JSONB DEFAULT '{}'::jsonb;

CREATE INDEX IF NOT EXISTS idx_builders_highlights
    ON builders USING GIN(highlights);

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

ALTER TABLE builder_snapshots ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT ON TABLE builder_snapshots TO anon;

DROP POLICY IF EXISTS "Public read access for builder_snapshots" ON builder_snapshots;
CREATE POLICY "Public read access for builder_snapshots"
    ON builder_snapshots FOR SELECT USING (true);

DROP POLICY IF EXISTS "Anon insert for builder_snapshots" ON builder_snapshots;
CREATE POLICY "Anon insert for builder_snapshots"
    ON builder_snapshots FOR INSERT WITH CHECK (true);

-- Advanced research-aware search fields.
-- Migration 013: Persist degree, research topics, and paper impact signals.

ALTER TABLE builders ADD COLUMN IF NOT EXISTS degree_level text;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS research_topics text[] NOT NULL DEFAULT '{}';
ALTER TABLE builders ADD COLUMN IF NOT EXISTS paper_count integer NOT NULL DEFAULT 0;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS total_citations integer NOT NULL DEFAULT 0;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS research_h_index integer NOT NULL DEFAULT 0;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS latest_paper_year integer;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS recent_paper_count integer NOT NULL DEFAULT 0;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS research_impact_score numeric NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_builders_degree_level
    ON builders(degree_level);
CREATE INDEX IF NOT EXISTS idx_builders_research_topics
    ON builders USING GIN(research_topics);
CREATE INDEX IF NOT EXISTS idx_builders_research_impact
    ON builders(research_impact_score DESC);
CREATE INDEX IF NOT EXISTS idx_builders_recent_papers
    ON builders(recent_paper_count DESC);

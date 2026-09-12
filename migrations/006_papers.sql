-- Paper importance ranking system.
-- Migration 006: Create papers table to store and rank papers by formative impact.

CREATE TABLE IF NOT EXISTS papers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    s2_paper_id text UNIQUE,
    title text NOT NULL,
    year integer,
    venue text,
    venue_type text,
    citation_count integer DEFAULT 0,
    influential_citation_count integer DEFAULT 0,
    reference_count integer DEFAULT 0,
    authors jsonb DEFAULT '[]'::jsonb,
    fields_of_study text[] DEFAULT '{}',
    lab_id uuid REFERENCES labs(id) ON DELETE SET NULL,
    importance_score numeric DEFAULT 0,
    is_open_access boolean DEFAULT false,
    s2_url text,
    external_ids jsonb DEFAULT '{}'::jsonb,
    created_at timestamptz DEFAULT now(),
    updated_at timestamptz DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_papers_score ON papers(importance_score DESC);
CREATE INDEX IF NOT EXISTS idx_papers_year ON papers(year DESC);
CREATE INDEX IF NOT EXISTS idx_papers_lab ON papers(lab_id);
CREATE INDEX IF NOT EXISTS idx_papers_s2_id ON papers(s2_paper_id);

-- RLS Policies
ALTER TABLE papers ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Public read access for papers" ON papers;
CREATE POLICY "Public read access for papers" ON papers
    FOR SELECT USING (true);

DROP POLICY IF EXISTS "Anon insert for papers" ON papers;
CREATE POLICY "Anon insert for papers" ON papers
    FOR INSERT WITH CHECK (true);

DROP POLICY IF EXISTS "Anon update for papers" ON papers;
CREATE POLICY "Anon update for papers" ON papers
    FOR UPDATE USING (true);

-- Aggregate: top papers by score
CREATE OR REPLACE FUNCTION get_top_papers(limit_count integer DEFAULT 50, min_year integer DEFAULT 2020)
RETURNS TABLE (
    id uuid,
    title text,
    year integer,
    venue text,
    venue_type text,
    citation_count integer,
    influential_citation_count integer,
    importance_score numeric,
    authors jsonb,
    fields_of_study text[],
    s2_url text,
    is_open_access boolean
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        p.id,
        p.title,
        p.year,
        p.venue,
        p.venue_type,
        p.citation_count,
        p.influential_citation_count,
        p.importance_score,
        p.authors,
        p.fields_of_study,
        p.s2_url,
        p.is_open_access
    FROM papers p
    WHERE p.importance_score > 0
      AND (min_year IS NULL OR (p.year IS NOT NULL AND p.year >= min_year))
    ORDER BY p.importance_score DESC
    LIMIT limit_count;
$$;

GRANT EXECUTE ON FUNCTION get_top_papers(integer, integer) TO anon;

-- Paper count by field of study
CREATE OR REPLACE FUNCTION get_paper_field_stats()
RETURNS TABLE (
    field text,
    paper_count bigint,
    avg_importance numeric
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        field,
        count(*)::bigint,
        round(avg(importance_score)::numeric, 1)
    FROM (
        SELECT unnest(fields_of_study) AS field, importance_score
        FROM papers
        WHERE importance_score > 0
    ) expanded
    WHERE field IS NOT NULL AND btrim(field) <> ''
    GROUP BY field
    ORDER BY count(*) DESC;
$$;

GRANT EXECUTE ON FUNCTION get_paper_field_stats() TO anon;

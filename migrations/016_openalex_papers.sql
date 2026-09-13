-- OpenAlex and preprint paper identity.
-- Migration 016: Let papers from OpenAlex and bioRxiv/medRxiv dedupe on
-- their own stable IDs instead of the Semantic Scholar ID alone.

ALTER TABLE papers ADD COLUMN IF NOT EXISTS openalex_work_id text;
ALTER TABLE papers ADD COLUMN IF NOT EXISTS doi text;

-- Postgres unique indexes allow multiple NULLs, so papers from one source
-- do not conflict with papers that lack the other source's ID.
CREATE UNIQUE INDEX IF NOT EXISTS idx_papers_openalex_id
    ON papers(openalex_work_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_papers_doi
    ON papers(doi);

-- Return the DOI so non-S2 papers (OpenAlex, preprints) still get a link.
-- CREATE OR REPLACE cannot change a function's return type, so drop first.
DROP FUNCTION IF EXISTS get_top_papers(integer, integer);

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
    doi text,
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
        p.doi,
        p.is_open_access
    FROM papers p
    WHERE p.importance_score > 0
      AND (min_year IS NULL OR (p.year IS NOT NULL AND p.year >= min_year))
    ORDER BY p.importance_score DESC
    LIMIT limit_count;
$$;

GRANT EXECUTE ON FUNCTION get_top_papers(integer, integer) TO anon;

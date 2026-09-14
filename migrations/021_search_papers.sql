-- Paper search for the Papers page.
-- Migration 021: search_papers() filters and ranks the full papers corpus in
-- one round trip: title or author-name search, field of study, venue type,
-- year floor, citation floor, and a sort key. Every returned row carries the
-- total match count (window count) so the page can paginate without a second
-- count query. Papers are not linked to labs or institutions today, so there
-- is deliberately no school filter here.

CREATE OR REPLACE FUNCTION search_papers(
    p_search text DEFAULT NULL,
    p_field text DEFAULT NULL,
    p_venue_type text DEFAULT NULL,
    p_min_year integer DEFAULT NULL,
    p_min_citations integer DEFAULT NULL,
    p_sort text DEFAULT 'citations',
    p_limit_count integer DEFAULT 25,
    p_offset_count integer DEFAULT 0
)
RETURNS TABLE (
    total bigint,
    id uuid,
    s2_paper_id text,
    title text,
    year integer,
    venue text,
    venue_type text,
    citation_count integer,
    influential_citation_count integer,
    reference_count integer,
    authors jsonb,
    fields_of_study text[],
    importance_score numeric,
    is_open_access boolean,
    s2_url text,
    doi text
)
LANGUAGE sql
STABLE
AS $$
    WITH matched AS (
        SELECT p.*
        FROM papers p
        WHERE (p_search IS NULL OR btrim(p_search) = ''
               OR p.title ILIKE '%' || btrim(p_search) || '%'
               OR EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements(
                        CASE WHEN jsonb_typeof(p.authors) = 'array'
                             THEN p.authors ELSE '[]'::jsonb END
                    ) AS a(author)
                    WHERE a.author->>'name' ILIKE '%' || btrim(p_search) || '%'
               ))
          AND (p_field IS NULL OR btrim(p_field) = ''
               OR p_field = ANY (p.fields_of_study))
          AND (p_venue_type IS NULL OR btrim(p_venue_type) = ''
               OR p.venue_type = p_venue_type)
          AND (p_min_year IS NULL OR p.year >= p_min_year)
          AND (p_min_citations IS NULL OR p.citation_count >= p_min_citations)
    )
    SELECT
        count(*) OVER () AS total,
        m.id,
        m.s2_paper_id,
        m.title,
        m.year,
        m.venue,
        m.venue_type,
        m.citation_count,
        m.influential_citation_count,
        m.reference_count,
        m.authors,
        m.fields_of_study,
        m.importance_score,
        m.is_open_access,
        m.s2_url,
        m.doi
    FROM matched m
    ORDER BY
        CASE p_sort
            WHEN 'year' THEN m.year::double precision
            WHEN 'importance' THEN m.importance_score::double precision
            ELSE m.citation_count::double precision
        END DESC NULLS LAST,
        m.year DESC NULLS LAST,
        m.citation_count DESC NULLS LAST,
        m.title ASC
    LIMIT p_limit_count OFFSET p_offset_count;
$$;

GRANT EXECUTE ON FUNCTION search_papers(text, text, text, integer, integer, text, integer, integer) TO anon;

-- Match the dashboard RPC timeout policy from migration 020.
ALTER FUNCTION search_papers(text, text, text, integer, integer, text, integer, integer)
    SET statement_timeout = '60s';

-- Index-only rollups and an index-walk search_papers() for the papers and
-- schools dashboards.
--
-- After migration 029 the remaining hotspots were aggregate/sort queries that
-- touched the heap: on this Supabase tier a bitmap heap fetch of the builders
-- table cost ~6.6s and a sequential scan of papers ~5s, while index-only scans
-- ran in tens of milliseconds. Data only changes on the nightly scrape (next
-- scheduled October), so these queries are worth covering outright rather than
-- optimizing per request.
--
--   * get_school_stats(): 7.2s -> ~80ms  (index-only GroupAggregate)
--   * get_paper_field_stats(): 3.1s -> ~390ms  (index-only unnest)
--   * search_papers() unfiltered sorts: 5.3s -> ~10ms  (sort-key index walk)
--
-- idx_builders_school_rollup and several indexes below were verified and
-- timed against production first; CREATE INDEX IF NOT EXISTS keeps this
-- migration safe to replay on a fresh clone.

-- School rollup: every aggregation in get_school_stats() can be satisfied
-- from (university, builder_score, student_status, tags).
CREATE INDEX IF NOT EXISTS idx_builders_school_rollup
    ON builders (university, builder_score, student_status)
    INCLUDE (tags)
    WHERE university IS NOT NULL AND btrim(university) <> '';

-- Paper field rollup: get_paper_field_stats() only touches papers with
-- importance_score > 0 and only reads importance_score + fields_of_study.
CREATE INDEX IF NOT EXISTS idx_papers_field_rollup
    ON papers (importance_score)
    INCLUDE (fields_of_study)
    WHERE importance_score > 0;

-- Sort-key indexes so search_papers() can walk the index instead of sorting
-- the whole corpus. Column order mirrors the ORDER BY clauses in the
-- function below (citations / year / importance, each with the same
-- year/title tie-breakers).
CREATE INDEX IF NOT EXISTS idx_papers_sort_citations
    ON papers (citation_count DESC NULLS LAST, year DESC NULLS LAST, title);
CREATE INDEX IF NOT EXISTS idx_papers_sort_importance
    ON papers (importance_score DESC NULLS LAST, year DESC NULLS LAST,
               citation_count DESC NULLS LAST, title);
CREATE INDEX IF NOT EXISTS idx_papers_sort_year
    ON papers (year DESC NULLS LAST, citation_count DESC NULLS LAST, title);

-- Paper title search shares the builders trigram pattern from 029.
CREATE INDEX IF NOT EXISTS idx_papers_title_trgm
    ON papers USING gin (title gin_trgm_ops);

-- Restructured search_papers(): the old implementation selected p.* into a
-- CTE and computed count(*) OVER () over every matched row, dragging
-- external_ids / timestamps through the window and forcing a full sort even
-- for LIMIT 25, because the ORDER BY CASE dispatcher wrapped the sort keys
-- in a cast the indexes can't match. The new version:
--   * counts matches with a separate cheap query (no window function);
--   * selects only the return columns (no p.*; external_ids and the like
--     never leave the heap);
--   * builds ORDER BY in plpgsql from a whitelist so the sort key is a raw
--     column the indexes above can serve, then walks the index for only the
--     requested page.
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
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    v_limit int := GREATEST(p_limit_count, 1);
    v_offset int := GREATEST(p_offset_count, 0);
    v_search text := NULLIF(btrim(COALESCE(p_search, '')), '');
    v_field text := NULLIF(btrim(COALESCE(p_field, '')), '');
    v_venue text := NULLIF(btrim(COALESCE(p_venue_type, '')), '');
    v_sort text := COALESCE(p_sort, 'citations');
    v_filters text := 'TRUE';
    v_order text;
    v_total bigint;
BEGIN
    IF v_search IS NOT NULL THEN
        v_filters := format(
            '(%s) AND (title ILIKE %L OR EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(authors) = ''array'' THEN authors ELSE ''[]''::jsonb END) AS a(author) WHERE a.author->>''name'' ILIKE %L))',
            v_filters, '%' || v_search || '%', '%' || v_search || '%'
        );
    END IF;
    IF v_field IS NOT NULL THEN
        v_filters := format('(%s) AND (fields_of_study @> ARRAY[%L])', v_filters, v_field);
    END IF;
    IF v_venue IS NOT NULL THEN
        v_filters := format('(%s) AND (venue_type = %L)', v_filters, v_venue);
    END IF;
    IF p_min_year IS NOT NULL THEN
        v_filters := format('(%s) AND (year >= %s)', v_filters, p_min_year);
    END IF;
    IF p_min_citations IS NOT NULL THEN
        v_filters := format('(%s) AND (citation_count >= %s)', v_filters, p_min_citations);
    END IF;

    CASE v_sort
        WHEN 'year' THEN
            v_order := 'year DESC NULLS LAST, citation_count DESC NULLS LAST, title ASC';
        WHEN 'importance' THEN
            v_order := 'importance_score DESC NULLS LAST, year DESC NULLS LAST, citation_count DESC NULLS LAST, title ASC';
        ELSE
            v_order := 'citation_count DESC NULLS LAST, year DESC NULLS LAST, title ASC';
    END CASE;

    EXECUTE format('SELECT count(*)::bigint FROM papers WHERE %s', v_filters)
        INTO v_total;

    RETURN QUERY EXECUTE format(
        'SELECT %s::bigint AS total,
                q.id, q.s2_paper_id, q.title, q.year, q.venue, q.venue_type,
                q.citation_count, q.influential_citation_count, q.reference_count,
                q.authors, q.fields_of_study, q.importance_score,
                q.is_open_access, q.s2_url, q.doi
         FROM (
            SELECT id, s2_paper_id, title, year, venue, venue_type,
                   citation_count, influential_citation_count, reference_count,
                   authors, fields_of_study, importance_score,
                   is_open_access, s2_url, doi
            FROM papers
            WHERE %s
            ORDER BY %s
            LIMIT %s OFFSET %s
         ) q
         ORDER BY %s',
        v_total, v_filters, v_order, v_limit, v_offset, v_order
    );
END;
$$;

GRANT EXECUTE ON FUNCTION search_papers(text, text, text, integer, integer, text, integer, integer) TO anon;

-- Match the dashboard RPC timeout policy from migration 020.
ALTER FUNCTION search_papers(text, text, text, integer, integer, text, integer, integer)
    SET statement_timeout = '60s';

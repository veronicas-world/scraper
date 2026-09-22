-- Fix the multi-second cold paths measured in production (2026-09-22):
--   get_overview               9.7s  (layout: blocks every page)
--   get_formation_overview     1.8s  (landing)
--   get_formation_signal_counts 1.6s (landing)
--   get_source_health          1.4s  (layout)
-- Same treatment migrations 029/030 gave the school/paper rollups: the
-- nightly collectors churn the wide builders table until heap scans crawl,
-- so every hot count must be answerable from an index alone.

-- 1. get_overview: single-pass FILTER counts force one seq scan of 93k wide
-- rows and cannot use idx_builders_tags. Split into separate subqueries so
-- each count picks its own index (pkey, GIN tags, student_status, score).
CREATE OR REPLACE FUNCTION public.get_overview()
 RETURNS TABLE(total bigint, guild bigint, investment bigint, both_programs bigint, verified bigint, high_score bigint)
 LANGUAGE sql
 STABLE
 SET statement_timeout TO '60s'
AS $function$
    SELECT
        (SELECT count(*) FROM builders),
        (SELECT count(*) FROM builders WHERE tags @> ARRAY['guild_candidate']::text[]),
        (SELECT count(*) FROM builders WHERE tags @> ARRAY['investment_candidate']::text[]),
        (SELECT count(*) FROM builders WHERE tags @> ARRAY['guild_candidate', 'investment_candidate']::text[]),
        (SELECT count(*) FROM builders WHERE student_status = 'verified'),
        (SELECT count(*) FROM builders WHERE builder_score >= 40)
$function$;

-- 2. Formation overview: the existing btree on company_formation_score still
-- walks the heap, so count from a narrow partial index that is answerable
-- index-only. The bare count over the TOAST-heavy signals table goes through
-- the existing builder_id btree index-only.
CREATE INDEX IF NOT EXISTS idx_builders_formation_signal
    ON public.builders (id)
    WHERE company_formation_score > 0;

CREATE OR REPLACE FUNCTION public.get_formation_overview()
 RETURNS TABLE(builders_with_signals bigint, total_signals bigint)
 LANGUAGE sql
 STABLE
 SET statement_timeout TO '60s'
AS $function$
    SELECT
        (SELECT count(*) FROM builders WHERE company_formation_score > 0),
        (SELECT count(*) FROM company_formation_signals)
$function$;

-- 3. Signal counts: GROUP BY type + count(DISTINCT builder_id) walks the heap
-- of a TOAST-heavy table. A covering composite index makes the whole
-- aggregate index-only.
CREATE INDEX IF NOT EXISTS idx_company_formation_type_builder
    ON public.company_formation_signals (signal_type, builder_id);

-- 4. Source health: the correlated per-row max() subquery becomes a single
-- indexed pass.
CREATE OR REPLACE FUNCTION public.get_source_health()
 RETURNS TABLE(source text, last_status text, last_run_at timestamp with time zone, records_found integer, records_written integer, records_failed integer, error_message text, hours_since_success numeric)
 LANGUAGE sql
 STABLE
 SET statement_timeout TO '60s'
AS $function$
    WITH latest AS (
        SELECT DISTINCT ON (sr.source)
            sr.source,
            sr.status AS last_status,
            sr.finished_at AS last_run_at,
            sr.records_found,
            sr.records_written,
            sr.records_failed,
            sr.error_message
        FROM source_runs sr
        ORDER BY sr.source, sr.finished_at DESC
    ),
    last_success AS (
        SELECT source, max(finished_at) AS success_at
        FROM source_runs
        WHERE status = 'success'
        GROUP BY source
    )
    SELECT
        l.source,
        l.last_status,
        l.last_run_at,
        l.records_found,
        l.records_written,
        l.records_failed,
        l.error_message,
        round((
            extract(epoch FROM (now() - COALESCE(s.success_at, l.last_run_at))) / 3600.0
        )::numeric, 1) AS hours_since_success
    FROM latest l
    LEFT JOIN last_success s USING (source)
    ORDER BY l.source
$function$;

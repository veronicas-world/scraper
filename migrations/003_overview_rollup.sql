-- Single-pass overview counts plus the indexes the dashboard filters rely on.
-- Replaces six separate exact-count queries that timed out against 40k+ rows.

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

GRANT EXECUTE ON FUNCTION get_overview() TO anon;

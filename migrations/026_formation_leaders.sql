-- Server-side company-formation ranking and coverage.
-- Migration 026: the dedicated formation page cannot aggregate client side.
-- PostgREST caps a plain select at 1000 rows, so counting signal types in the
-- app undercounts, and filtering builders through an id list long enough to
-- cover a whole signal type exceeds the request URL limit. Both belong in SQL.

CREATE OR REPLACE FUNCTION get_formation_signal_counts()
RETURNS TABLE (
    signal_type text,
    signals bigint,
    builders bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        s.signal_type,
        count(*) AS signals,
        count(DISTINCT s.builder_id) AS builders
    FROM company_formation_signals s
    GROUP BY s.signal_type
    ORDER BY count(*) DESC;
$$;

CREATE OR REPLACE FUNCTION get_formation_leaders(
    p_signal_type text DEFAULT NULL,
    limit_count integer DEFAULT 40
)
RETURNS SETOF builders
LANGUAGE sql
STABLE
AS $$
    SELECT b.*
    FROM builders b
    WHERE b.company_formation_score > 0
      AND (
          p_signal_type IS NULL
          OR EXISTS (
              SELECT 1
              FROM company_formation_signals s
              WHERE s.builder_id = b.id
                AND s.signal_type = p_signal_type
          )
      )
    ORDER BY b.company_formation_score DESC, b.builder_score DESC
    LIMIT limit_count;
$$;

-- Match migration 020: dashboard-facing RPCs get a generous timeout so a busy
-- database degrades to slow rather than to an empty page.
ALTER FUNCTION get_formation_signal_counts() SET statement_timeout = '60s';
ALTER FUNCTION get_formation_leaders(text, integer) SET statement_timeout = '60s';

GRANT EXECUTE ON FUNCTION get_formation_signal_counts() TO anon, authenticated;
GRANT EXECUTE ON FUNCTION get_formation_leaders(text, integer)
    TO anon, authenticated;

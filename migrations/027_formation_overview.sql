-- Company-formation coverage totals in one round trip.
-- Migration 027: the page previously counted with two head requests and fell
-- back to zeros when either failed, so a transient error cached "0 builders"
-- next to a populated ranking. One RPC lets the app tell missing data apart
-- from real zero coverage.

CREATE OR REPLACE FUNCTION get_formation_overview()
RETURNS TABLE (
    builders_with_signals bigint,
    total_signals bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        (SELECT count(*) FROM builders WHERE company_formation_score > 0),
        (SELECT count(*) FROM company_formation_signals);
$$;

ALTER FUNCTION get_formation_overview() SET statement_timeout = '60s';

GRANT EXECUTE ON FUNCTION get_formation_overview() TO anon, authenticated;

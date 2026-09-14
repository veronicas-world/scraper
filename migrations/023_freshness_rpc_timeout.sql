-- The freshness overview scans the full builders table, just like the
-- dashboard aggregates. Keep cold builds from baking a failed overview.
ALTER FUNCTION get_freshness_overview() SET statement_timeout = '60s';

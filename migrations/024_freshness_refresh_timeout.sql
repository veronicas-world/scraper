-- Refreshing stale flags updates the full builders table and can exceed the
-- default PostgREST statement timeout during a cold run.
ALTER FUNCTION refresh_freshness(integer) SET statement_timeout = '60s';

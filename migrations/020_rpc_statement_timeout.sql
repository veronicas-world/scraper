-- Dashboard aggregate RPCs inherit the API statement timeout (~8s). When a
-- Vercel build coincides with a heavy ingest, they time out and the build
-- bakes empty tiles into the static pages. Give every dashboard RPC its own
-- generous timeout so a busy database degrades to slow, never to zeros.
-- Migration 020.

ALTER FUNCTION get_overview() SET statement_timeout = '60s';
ALTER FUNCTION get_school_stats(integer) SET statement_timeout = '60s';
ALTER FUNCTION get_score_distribution() SET statement_timeout = '60s';
ALTER FUNCTION get_source_counts() SET statement_timeout = '60s';
ALTER FUNCTION get_outreach_funnel() SET statement_timeout = '60s';
ALTER FUNCTION get_labs_overview() SET statement_timeout = '60s';
ALTER FUNCTION get_paper_field_stats() SET statement_timeout = '60s';
ALTER FUNCTION get_events_overview() SET statement_timeout = '60s';
ALTER FUNCTION get_source_health() SET statement_timeout = '60s';
ALTER FUNCTION get_top_papers(integer, integer) SET statement_timeout = '60s';
ALTER FUNCTION get_builder_grants(text, text, integer) SET statement_timeout = '60s';
ALTER FUNCTION get_builder_patents(text, text, integer) SET statement_timeout = '60s';

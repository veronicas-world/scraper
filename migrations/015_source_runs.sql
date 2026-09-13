-- Source run health tracking.
-- Migration 015: Record every collector/storage run so ingestion failures
-- surface on the dashboard instead of showing as silently empty sections.

CREATE TABLE IF NOT EXISTS source_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'success',
    records_found integer NOT NULL DEFAULT 0,
    records_written integer NOT NULL DEFAULT 0,
    records_failed integer NOT NULL DEFAULT 0,
    error_message text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_source_runs_source
    ON source_runs(source, finished_at DESC);

-- RLS policies (read publicly, written by the scraper role)
ALTER TABLE source_runs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Public read access for source_runs" ON source_runs;
CREATE POLICY "Public read access for source_runs" ON source_runs
    FOR SELECT USING (true);

DROP POLICY IF EXISTS "Anon insert for source_runs" ON source_runs;
CREATE POLICY "Anon insert for source_runs" ON source_runs
    FOR INSERT WITH CHECK (true);

GRANT SELECT, INSERT ON public.source_runs TO anon, authenticated;

-- Latest run per source, plus time since the last fully successful run.
CREATE OR REPLACE FUNCTION get_source_health()
RETURNS TABLE (
    source text,
    last_status text,
    last_run_at timestamptz,
    records_found integer,
    records_written integer,
    records_failed integer,
    error_message text,
    hours_since_success numeric
)
LANGUAGE sql
STABLE
AS $$
    SELECT DISTINCT ON (sr.source)
        sr.source,
        sr.status AS last_status,
        sr.finished_at AS last_run_at,
        sr.records_found,
        sr.records_written,
        sr.records_failed,
        sr.error_message,
        round((
            EXTRACT(EPOCH FROM (
                now() - COALESCE(
                    (
                        SELECT max(ok.finished_at)
                        FROM source_runs ok
                        WHERE ok.source = sr.source
                          AND ok.status = 'success'
                    ),
                    sr.finished_at
                )
            )) / 3600.0
        )::numeric, 1) AS hours_since_success
    FROM source_runs sr
    ORDER BY sr.source, sr.finished_at DESC;
$$;

GRANT EXECUTE ON FUNCTION get_source_health() TO anon;

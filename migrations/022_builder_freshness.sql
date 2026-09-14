-- Builder freshness and current-position evidence.
-- Migration 022: add bounded re-verification state without changing the
-- existing student_status field or silently demoting protected prospects.

ALTER TABLE builders
    ADD COLUMN IF NOT EXISTS openalex_author_id text,
    ADD COLUMN IF NOT EXISTS last_reverified_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_student_evidence_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_openalex_checked_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_github_checked_at timestamptz,
    ADD COLUMN IF NOT EXISTS needs_reverification boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS graduation_flag text NOT NULL DEFAULT 'unknown',
    ADD COLUMN IF NOT EXISTS graduation_evidence text,
    ADD COLUMN IF NOT EXISTS current_organization text,
    ADD COLUMN IF NOT EXISTS current_organization_type text,
    ADD COLUMN IF NOT EXISTS current_organization_source text,
    ADD COLUMN IF NOT EXISTS current_organization_seen_at timestamptz;

DO $$
BEGIN
    ALTER TABLE builders
        ADD CONSTRAINT builders_graduation_flag_check
        CHECK (graduation_flag IN ('current_student', 'possibly_graduated', 'unknown'));
EXCEPTION
    WHEN duplicate_object THEN NULL;
END;
$$;

CREATE INDEX IF NOT EXISTS idx_builders_reverification
    ON builders(needs_reverification, builder_score DESC)
    WHERE needs_reverification = TRUE;
CREATE INDEX IF NOT EXISTS idx_builders_graduation_flag
    ON builders(graduation_flag);
CREATE INDEX IF NOT EXISTS idx_builders_openalex_author
    ON builders(openalex_author_id)
    WHERE openalex_author_id IS NOT NULL;

-- One daily, source-specific observation per builder keeps reruns idempotent
-- while retaining a position/affiliation history across days.
CREATE TABLE IF NOT EXISTS affiliation_snapshots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    builder_id uuid NOT NULL REFERENCES builders(id) ON DELETE CASCADE,
    source text NOT NULL,
    external_id text,
    observed_on date NOT NULL DEFAULT CURRENT_DATE,
    organization_name text,
    organization_type text,
    country_code text,
    years integer[] DEFAULT '{}',
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (builder_id, source, observed_on)
);

CREATE INDEX IF NOT EXISTS idx_affiliation_snapshots_builder
    ON affiliation_snapshots(builder_id, observed_on DESC);
CREATE INDEX IF NOT EXISTS idx_affiliation_snapshots_source
    ON affiliation_snapshots(source, observed_on DESC);

ALTER TABLE affiliation_snapshots ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE ON affiliation_snapshots TO anon;

DROP POLICY IF EXISTS "Public read access for affiliation_snapshots"
    ON affiliation_snapshots;
CREATE POLICY "Public read access for affiliation_snapshots"
    ON affiliation_snapshots FOR SELECT USING (true);

DROP POLICY IF EXISTS "Anon insert for affiliation_snapshots"
    ON affiliation_snapshots;
CREATE POLICY "Anon insert for affiliation_snapshots"
    ON affiliation_snapshots FOR INSERT WITH CHECK (true);

DROP POLICY IF EXISTS "Anon update for affiliation_snapshots"
    ON affiliation_snapshots;
CREATE POLICY "Anon update for affiliation_snapshots"
    ON affiliation_snapshots FOR UPDATE USING (true);

-- Recompute the review queue from the last successful position check. The
-- scraper also sets this flag immediately for the rows it touches; this
-- function catches rows that age past the threshold between runs.
CREATE OR REPLACE FUNCTION refresh_freshness(
    p_stale_days integer DEFAULT 90
)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    changed_count integer;
BEGIN
    UPDATE builders
    SET needs_reverification = (
        last_reverified_at IS NULL
        OR last_reverified_at < now() - make_interval(days => p_stale_days)
    )
    WHERE needs_reverification IS DISTINCT FROM (
        last_reverified_at IS NULL
        OR last_reverified_at < now() - make_interval(days => p_stale_days)
    );

    GET DIAGNOSTICS changed_count = ROW_COUNT;
    RETURN changed_count;
END;
$$;

GRANT EXECUTE ON FUNCTION refresh_freshness(integer) TO anon;

CREATE OR REPLACE FUNCTION get_freshness_overview()
RETURNS TABLE (
    needs_reverification bigint,
    possibly_graduated bigint,
    current_students bigint,
    openalex_checked bigint,
    github_checked bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        count(*) FILTER (WHERE needs_reverification)::bigint,
        count(*) FILTER (WHERE graduation_flag = 'possibly_graduated')::bigint,
        count(*) FILTER (WHERE graduation_flag = 'current_student')::bigint,
        count(*) FILTER (WHERE last_openalex_checked_at IS NOT NULL)::bigint,
        count(*) FILTER (WHERE last_github_checked_at IS NOT NULL)::bigint
    FROM builders;
$$;

GRANT EXECUTE ON FUNCTION get_freshness_overview() TO anon;

-- Keep research funding visible without presenting it as company formation.
-- Grant awards are useful context, but they do not mean a builder is starting
-- a company. The formation rollup and default leaders therefore exclude them.

CREATE OR REPLACE FUNCTION refresh_company_formation_rollup(target_builder_id UUID)
RETURNS VOID
LANGUAGE plpgsql
SECURITY INVOKER
AS $$
DECLARE
    signal_count INTEGER;
    weighted_score NUMERIC;
    best_company TEXT;
    best_role TEXT;
BEGIN
    SELECT COUNT(*)::INTEGER
    INTO signal_count
    FROM company_formation_signals
    WHERE builder_id = target_builder_id
      AND signal_type <> 'grant_award';

    SELECT LEAST(
        100,
        COALESCE(SUM(
            CASE signal_type
                WHEN 'founder_language' THEN 35
                WHEN 'company_affiliation' THEN 25
                WHEN 'accelerator_participation' THEN 22
                WHEN 'public_project' THEN 18
                WHEN 'research_translation' THEN 18
                WHEN 'patent' THEN 16
                WHEN 'hackathon_win' THEN 14
                WHEN 'hiring_signal' THEN 12
                WHEN 'team_formation' THEN 10
                WHEN 'shipping_activity' THEN 8
                ELSE 0
            END * confidence
        ), 0)
    )
    INTO weighted_score
    FROM (
        SELECT DISTINCT ON (signal_type, COALESCE(company_name, ''), COALESCE(source_url, ''))
            signal_type,
            confidence
        FROM company_formation_signals
        WHERE builder_id = target_builder_id
          AND signal_type <> 'grant_award'
        ORDER BY signal_type, COALESCE(company_name, ''), COALESCE(source_url, ''),
            observed_at DESC
    ) ranked;

    SELECT company_name, role
    INTO best_company, best_role
    FROM company_formation_signals
    WHERE builder_id = target_builder_id
      AND signal_type <> 'grant_award'
      AND (company_name IS NOT NULL OR role IS NOT NULL)
    ORDER BY confidence DESC, observed_at DESC
    LIMIT 1;

    UPDATE builders
    SET formation_signal_count = signal_count,
        company_formation_score = COALESCE(weighted_score, 0),
        formation_company = best_company,
        formation_role = best_role,
        updated_at = NOW()
    WHERE id = target_builder_id;
END;
$$;

-- Do not bulk rewrite every historical builder record here. That creates
-- enough write amplification to exhaust a small project's Disk IO budget.
-- The default ranking below filters grant-only builders immediately, and
-- subsequent signal writes refresh the scoped rollup one builder at a time.

DROP FUNCTION IF EXISTS get_formation_overview();

CREATE OR REPLACE FUNCTION get_formation_overview()
RETURNS TABLE (
    company_builders bigint,
    company_signals bigint,
    research_funded_builders bigint,
    research_funding_signals bigint,
    builders_with_signals bigint,
    total_signals bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        (SELECT count(*) FROM builders WHERE company_formation_score > 0),
        (SELECT count(*) FROM company_formation_signals WHERE signal_type <> 'grant_award'),
        (SELECT count(DISTINCT builder_id)
         FROM company_formation_signals
         WHERE signal_type = 'grant_award'),
        (SELECT count(*) FROM company_formation_signals WHERE signal_type = 'grant_award'),
        (SELECT count(*) FROM builders WHERE company_formation_score > 0),
        (SELECT count(*) FROM company_formation_signals WHERE signal_type <> 'grant_award');
$$;

ALTER FUNCTION get_formation_overview() SET statement_timeout = '60s';
GRANT EXECUTE ON FUNCTION get_formation_overview() TO anon, authenticated;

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
    WHERE (
        (
            p_signal_type IS NULL
            AND b.company_formation_score > 0
            AND EXISTS (
                SELECT 1
                FROM company_formation_signals s
                WHERE s.builder_id = b.id
                  AND s.signal_type <> 'grant_award'
            )
        )
        OR (
            p_signal_type IS NOT NULL
            AND EXISTS (
                SELECT 1
                FROM company_formation_signals s
                WHERE s.builder_id = b.id
                  AND s.signal_type = p_signal_type
            )
        )
    )
    ORDER BY b.company_formation_score DESC, b.builder_score DESC
    LIMIT limit_count;
$$;

ALTER FUNCTION get_formation_leaders(text, integer) SET statement_timeout = '60s';

-- A guest browser gets a random visitor id and can keep a private-to-that-id
-- list. This is intentionally separate from outreach: saving is a personal
-- view preference, not a contact action.
CREATE TABLE IF NOT EXISTS builder_watchlist (
    visitor_id TEXT NOT NULL CHECK (char_length(visitor_id) BETWEEN 16 AND 128),
    builder_id UUID NOT NULL REFERENCES builders(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (visitor_id, builder_id)
);

CREATE INDEX IF NOT EXISTS idx_builder_watchlist_visitor
    ON builder_watchlist(visitor_id);

ALTER TABLE builder_watchlist ENABLE ROW LEVEL SECURITY;

GRANT SELECT, INSERT, DELETE ON builder_watchlist TO anon, authenticated;

DROP POLICY IF EXISTS "Public watchlist access" ON builder_watchlist;
CREATE POLICY "Public watchlist access"
    ON builder_watchlist
    FOR ALL
    USING (true)
    WITH CHECK (true);

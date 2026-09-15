-- Explainable company-formation evidence from public sources.

CREATE TABLE IF NOT EXISTS company_formation_signals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    builder_id UUID NOT NULL REFERENCES builders(id) ON DELETE CASCADE,
    signal_type TEXT NOT NULL,
    company_name TEXT,
    role TEXT,
    evidence TEXT NOT NULL,
    source_url TEXT,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    confidence NUMERIC NOT NULL DEFAULT 0.5
        CHECK (confidence >= 0 AND confidence <= 1),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    fingerprint TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (builder_id, fingerprint)
);

CREATE INDEX IF NOT EXISTS idx_company_formation_builder
    ON company_formation_signals(builder_id);
CREATE INDEX IF NOT EXISTS idx_company_formation_type
    ON company_formation_signals(signal_type);

ALTER TABLE builders
    ADD COLUMN IF NOT EXISTS formation_signal_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE builders
    ADD COLUMN IF NOT EXISTS company_formation_score NUMERIC NOT NULL DEFAULT 0;
ALTER TABLE builders
    ADD COLUMN IF NOT EXISTS formation_company TEXT;
ALTER TABLE builders
    ADD COLUMN IF NOT EXISTS formation_role TEXT;

CREATE INDEX IF NOT EXISTS idx_company_formation_score
    ON builders(company_formation_score DESC);

ALTER TABLE company_formation_signals ENABLE ROW LEVEL SECURITY;

GRANT SELECT, INSERT, UPDATE ON company_formation_signals TO anon, authenticated;

DROP POLICY IF EXISTS "Public read access for company formation signals"
    ON company_formation_signals;
CREATE POLICY "Public read access for company formation signals"
    ON company_formation_signals FOR SELECT USING (true);
DROP POLICY IF EXISTS "Anon insert for company formation signals"
    ON company_formation_signals;
CREATE POLICY "Anon insert for company formation signals"
    ON company_formation_signals FOR INSERT WITH CHECK (true);
DROP POLICY IF EXISTS "Anon update for company formation signals"
    ON company_formation_signals;
CREATE POLICY "Anon update for company formation signals"
    ON company_formation_signals FOR UPDATE USING (true);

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
    WHERE builder_id = target_builder_id;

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
                WHEN 'grant_award' THEN 16
                WHEN 'hackathon_win' THEN 14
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
        ORDER BY signal_type, COALESCE(company_name, ''), COALESCE(source_url, ''),
            observed_at DESC
    ) ranked;

    SELECT company_name, role
    INTO best_company, best_role
    FROM company_formation_signals
    WHERE builder_id = target_builder_id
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

CREATE OR REPLACE FUNCTION refresh_company_formation_rollup_trigger()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM refresh_company_formation_rollup(OLD.builder_id);
        RETURN OLD;
    END IF;
    PERFORM refresh_company_formation_rollup(NEW.builder_id);
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS company_formation_rollup_after_write
    ON company_formation_signals;
CREATE TRIGGER company_formation_rollup_after_write
AFTER INSERT OR UPDATE OR DELETE ON company_formation_signals
FOR EACH ROW EXECUTE FUNCTION refresh_company_formation_rollup_trigger();

GRANT EXECUTE ON FUNCTION refresh_company_formation_rollup(UUID)
    TO anon, authenticated;

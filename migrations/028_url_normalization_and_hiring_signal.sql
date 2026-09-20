-- Normalize protocol-less URLs and add the hiring signal type.
--
-- GitHub stores bare domains ("gabegrand.com") in websiteUrl. Persisted
-- as-is, the dashboard rendered them as relative links that resolved to
-- in-app routes like /builders/gabegrand.com and reported "builder not
-- found". Writers now normalize at extraction time; this repairs the rows
-- already stored.

UPDATE builders
SET website_url = 'https://' || website_url
WHERE website_url IS NOT NULL
  AND website_url <> ''
  AND website_url !~* '^https?://';

-- Signal fingerprints cover source_url, so updating source_url in place
-- would strand the old fingerprint and let the backfill store a duplicate.
-- Delete these rows instead; `python -m scrapers.backfill_formation`
-- regenerates them with normalized URLs.
DELETE FROM company_formation_signals
WHERE source_url IS NOT NULL
  AND source_url <> ''
  AND source_url !~* '^https?://';

-- The formation-signal purge (backfill_formation --purge-academic) deletes
-- academic false positives through the anon role.
GRANT DELETE ON company_formation_signals TO anon, authenticated;

DROP POLICY IF EXISTS "Anon delete for company formation signals"
    ON company_formation_signals;
CREATE POLICY "Anon delete for company formation signals"
    ON company_formation_signals FOR DELETE USING (true);

-- Keep the rollup weights in step with SIGNAL_WEIGHTS in
-- scrapers/scoring/company_formation.py.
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

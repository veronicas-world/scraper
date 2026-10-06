-- Olympiad medals as a company-formation signal type.
--
-- scrapers/olympiad_import.py attaches one olympiad_medal signal per
-- competition to imported medalists and to existing builders whose names
-- match the seed list. A medal is a talent signal rather than direct
-- formation evidence, but it is among the strongest public predictors of
-- technical founding trajectories, and — importantly — it is the evidence
-- that lets these builders survive signal-gated purge rules before their
-- GitHub profiles get enriched.
--
-- Weight matches hackathon_win (14): a top-tier competitive achievement,
-- below affiliation and founder language.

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
                WHEN 'olympiad_medal' THEN 14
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

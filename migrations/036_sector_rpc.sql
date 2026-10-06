-- Sector analytics RPCs for the dashboard, backed by the sector tags the
-- scrapers/sector_analysis.py run writes to builders.sector and the
-- company_sectors lookup table.

CREATE OR REPLACE FUNCTION get_sector_overview()
RETURNS TABLE (
    sector TEXT,
    builders INTEGER,
    with_formation INTEGER,
    companies INTEGER,
    sum_formation NUMERIC,
    mean_formation NUMERIC,
    max_formation NUMERIC,
    founders INTEGER
)
LANGUAGE sql STABLE
AS $$
    SELECT
        b.sector,
        COUNT(*)::INTEGER,
        COUNT(*) FILTER (WHERE b.company_formation_score > 0)::INTEGER,
        (SELECT COUNT(*) FROM company_sectors c WHERE c.sector = b.sector)::INTEGER,
        ROUND(COALESCE(SUM(b.company_formation_score), 0)::NUMERIC, 1),
        ROUND(COALESCE(
            AVG(b.company_formation_score) FILTER (
                WHERE b.company_formation_score > 0
            ), 0)::NUMERIC, 1),
        ROUND(COALESCE(MAX(b.company_formation_score), 0)::NUMERIC, 1),
        COUNT(*) FILTER (
            WHERE b.formation_role ~* '(co[\s-]?founder|founder|ceo|cto|coo|cpo)'
               OR EXISTS (
                   SELECT 1 FROM company_formation_signals s
                   WHERE s.builder_id = b.id AND s.signal_type = 'founder_language'
               )
        )::INTEGER
    FROM builders b
    WHERE b.sector IS NOT NULL
    GROUP BY b.sector
    ORDER BY SUM(b.company_formation_score) DESC NULLS LAST
$$;

CREATE OR REPLACE FUNCTION get_sector_builders(
    p_sector TEXT,
    limit_count INTEGER DEFAULT 120
)
RETURNS TABLE (
    id UUID,
    name TEXT,
    github_username TEXT,
    university TEXT,
    location TEXT,
    builder_score DOUBLE PRECISION,
    company_formation_score NUMERIC,
    formation_company TEXT,
    formation_role TEXT,
    research_topics TEXT[],
    is_protected BOOLEAN,
    graduation_flag TEXT
)
LANGUAGE sql STABLE
AS $$
    SELECT
        b.id, b.name, b.github_username, b.university, b.location,
        b.builder_score, b.company_formation_score,
        b.formation_company, b.formation_role,
        b.research_topics, b.is_protected, b.graduation_flag
    FROM builders b
    WHERE b.sector = p_sector AND b.company_formation_score > 0
    ORDER BY b.company_formation_score DESC, b.builder_score DESC NULLS LAST
    LIMIT GREATEST(limit_count, 0)
$$;

-- Researchers and imported medalists classified into a sector who have no
-- formation evidence yet: the pre-company population worth watching.
CREATE OR REPLACE FUNCTION get_sector_researchers(
    p_sector TEXT,
    limit_count INTEGER DEFAULT 8
)
RETURNS TABLE (
    id UUID,
    name TEXT,
    github_username TEXT,
    university TEXT,
    location TEXT,
    builder_score DOUBLE PRECISION,
    research_topics TEXT[],
    graduation_flag TEXT
)
LANGUAGE sql STABLE
AS $$
    SELECT
        b.id, b.name, b.github_username, b.university, b.location,
        b.builder_score, b.research_topics, b.graduation_flag
    FROM builders b
    WHERE b.sector = p_sector AND b.company_formation_score = 0
    ORDER BY b.builder_score DESC NULLS LAST
    LIMIT GREATEST(limit_count, 0)
$$;

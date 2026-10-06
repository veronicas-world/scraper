-- Sector classification for company-formation analytics.
--
-- Sectors are derived offline by scrapers/sector_analysis.py from stored
-- evidence (formation company names, bios, project descriptions, research
-- topics) plus a documented manual review of top unclear companies, then
-- written back here so the dashboard can filter and group by sector later.
-- builders.sector is null for builders with no formation evidence.

ALTER TABLE builders
    ADD COLUMN IF NOT EXISTS sector TEXT;
ALTER TABLE builders
    ADD COLUMN IF NOT EXISTS sector_source TEXT;

COMMENT ON COLUMN builders.sector IS
    'Sector slug assigned by scrapers/sector_analysis.py (null = unclassified)';
COMMENT ON COLUMN builders.sector_source IS
    'Evidence lane that produced the sector: manual, company-name, bio, projects, or research';

CREATE INDEX IF NOT EXISTS idx_builders_sector ON builders(sector);

-- One row per distinct formation-company string (cleaned), so sector
-- lookups from company_formation_signals joins stay cheap.
CREATE TABLE IF NOT EXISTS company_sectors (
    company_name TEXT PRIMARY KEY,
    sector TEXT NOT NULL,
    source TEXT NOT NULL,
    builder_count INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE company_sectors ENABLE ROW LEVEL SECURITY;

GRANT SELECT, INSERT, UPDATE ON company_sectors TO anon, authenticated;

DROP POLICY IF EXISTS "Public read access for company sectors"
    ON company_sectors;
CREATE POLICY "Public read access for company sectors"
    ON company_sectors FOR SELECT USING (true);
DROP POLICY IF EXISTS "Anon insert for company sectors"
    ON company_sectors;
CREATE POLICY "Anon insert for company sectors"
    ON company_sectors FOR INSERT WITH CHECK (true);
DROP POLICY IF EXISTS "Anon update for company sectors"
    ON company_sectors;
CREATE POLICY "Anon update for company sectors"
    ON company_sectors FOR UPDATE USING (true);

-- Commercialization signals: grants, patents, and builder funding rollups.
-- Migration 017: Track NIH/NSF awards and university-assigned patents as
-- translation signals alongside the existing research signals.

CREATE TABLE IF NOT EXISTS grants (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL,                -- nih_reporter | nsf
    external_id text NOT NULL,           -- NIH appl_id or NSF award id
    title text NOT NULL,
    organization text,
    pi_names jsonb NOT NULL DEFAULT '[]'::jsonb,
    award_amount numeric,
    fiscal_year integer,
    start_date date,
    end_date date,
    topics text[] NOT NULL DEFAULT '{}',
    url text,
    created_at timestamptz DEFAULT now(),
    updated_at timestamptz DEFAULT now(),
    UNIQUE (source, external_id)
);

CREATE INDEX IF NOT EXISTS idx_grants_org ON grants(organization);
CREATE INDEX IF NOT EXISTS idx_grants_year ON grants(fiscal_year DESC);

CREATE TABLE IF NOT EXISTS patents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patent_number text UNIQUE NOT NULL,
    title text NOT NULL,
    assignee text,
    inventors jsonb NOT NULL DEFAULT '[]'::jsonb,
    patent_date date,
    url text,
    created_at timestamptz DEFAULT now(),
    updated_at timestamptz DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_patents_assignee ON patents(assignee);
CREATE INDEX IF NOT EXISTS idx_patents_date ON patents(patent_date DESC);

-- Per-builder translation rollups, aggregated by the identity merger.
ALTER TABLE builders ADD COLUMN IF NOT EXISTS grant_count integer NOT NULL DEFAULT 0;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS patent_count integer NOT NULL DEFAULT 0;
ALTER TABLE builders ADD COLUMN IF NOT EXISTS funding_total numeric NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_builders_grant_count ON builders(grant_count DESC);

-- RLS policies
ALTER TABLE grants ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Public read access for grants" ON grants;
CREATE POLICY "Public read access for grants" ON grants
    FOR SELECT USING (true);
DROP POLICY IF EXISTS "Anon insert for grants" ON grants;
CREATE POLICY "Anon insert for grants" ON grants
    FOR INSERT WITH CHECK (true);
DROP POLICY IF EXISTS "Anon update for grants" ON grants;
CREATE POLICY "Anon update for grants" ON grants
    FOR UPDATE USING (true);

ALTER TABLE patents ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Public read access for patents" ON patents;
CREATE POLICY "Public read access for patents" ON patents
    FOR SELECT USING (true);
DROP POLICY IF EXISTS "Anon insert for patents" ON patents;
CREATE POLICY "Anon insert for patents" ON patents
    FOR INSERT WITH CHECK (true);
DROP POLICY IF EXISTS "Anon update for patents" ON patents;
CREATE POLICY "Anon update for patents" ON patents
    FOR UPDATE USING (true);

GRANT SELECT, INSERT, UPDATE ON public.grants TO anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.patents TO anon, authenticated;

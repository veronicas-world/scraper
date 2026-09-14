-- Lab rosters now come from OpenAlex affiliation matching instead of the
-- Semantic Scholar author-name search, which returned name lookalikes
-- ("W. Bair" for Berkeley BAIR) rather than real lab members.
-- Migration 019: track the OpenAlex author ID and clear the bad rows.

ALTER TABLE lab_members
    ADD COLUMN IF NOT EXISTS openalex_author_id text;

CREATE UNIQUE INDEX IF NOT EXISTS lab_members_lab_openalex_author_key
    ON lab_members(lab_id, openalex_author_id)
    WHERE openalex_author_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_lab_members_openalex_author
    ON lab_members(openalex_author_id);

-- Rosters are rebuilt from scratch on the next collector run.
DELETE FROM lab_members WHERE source = 'semantic_scholar';

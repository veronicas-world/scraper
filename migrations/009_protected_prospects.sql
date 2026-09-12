-- Protect manually reviewed prospects from cleanup or accidental deletion.
-- Migration 009: Retain high-value builder profiles.

ALTER TABLE builders
  ADD COLUMN IF NOT EXISTS is_protected boolean NOT NULL DEFAULT false;

CREATE INDEX IF NOT EXISTS idx_builders_protected
  ON builders(is_protected)
  WHERE is_protected = true;

CREATE OR REPLACE FUNCTION prevent_protected_builder_delete()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  IF OLD.is_protected THEN
    RAISE EXCEPTION
      'Protected builder "%" (%) cannot be deleted; unset is_protected first',
      COALESCE(OLD.name, OLD.github_username, OLD.id::text),
      OLD.id;
  END IF;
  RETURN OLD;
END;
$$;

DROP TRIGGER IF EXISTS protect_builder_delete ON builders;
CREATE TRIGGER protect_builder_delete
  BEFORE DELETE ON builders
  FOR EACH ROW
  EXECUTE FUNCTION prevent_protected_builder_delete();

-- Gabe Grand is a manually reviewed top prospect.
UPDATE builders
SET is_protected = true
WHERE github_username = 'gabegrand'
   OR email = 'grandg@mit.edu';

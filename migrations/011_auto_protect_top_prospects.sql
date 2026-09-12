-- Automatically retain future high-score, high-confidence prospects.

CREATE OR REPLACE FUNCTION auto_protect_top_prospect()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  IF NEW.builder_score >= 50 AND NEW.student_confidence >= 0.8 THEN
    NEW.is_protected := true;
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS auto_protect_top_prospect ON builders;
CREATE TRIGGER auto_protect_top_prospect
  BEFORE INSERT OR UPDATE OF builder_score, student_confidence ON builders
  FOR EACH ROW
  EXECUTE FUNCTION auto_protect_top_prospect();

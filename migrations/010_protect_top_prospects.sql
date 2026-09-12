-- Protect the current high-confidence top prospect set.
-- Manual protection remains available for profiles outside this threshold.

UPDATE builders
SET is_protected = true
WHERE builder_score >= 50
  AND student_confidence >= 0.8;

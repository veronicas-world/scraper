-- Add notes column to builders table for manual profile annotations.
-- Migration 007

ALTER TABLE builders ADD COLUMN IF NOT EXISTS notes text;

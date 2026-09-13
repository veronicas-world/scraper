-- Research data ingestion permissions and lab membership visibility.
-- Migration 014: Allow the scraper/dashboard roles to read and upsert
-- research tables created by migrations 005 and 006.

GRANT SELECT, INSERT, UPDATE ON public.labs TO anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.lab_members TO anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.lab_spinouts TO anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.papers TO anon, authenticated;

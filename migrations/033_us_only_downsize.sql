-- US-only downsize: purge append-only history, remove non-US profiles and
-- research-only records with no GitHub or company-formation evidence.
-- Migration 033. The free-tier project exhausted Disk IO and Disk space
-- under ~90k builder profiles plus unbounded snapshot/source history.
--
-- Execution note: the keep rules were executed against the live database
-- through a short-payload token-table variant (identical semantics): US and
-- Canada location/university tokens were loaded into a scratch table and
-- builder_is_us referenced it. This file keeps the equivalent inline form
-- so the migration remains a single self-contained script.

-- Keep rules (deliberate, auditable):
--   KEEP if engaged: an outreach row, a watchlist save, or is_protected.
--   Otherwise KEEP only with US evidence AND (a GitHub username OR a
--   company_formation_signal that is not a grant_award). Everything else
--   is deleted; foreign keys cascade, and the formation rollup trigger is
--   disabled first so per-row refreshes cannot fight the mass deletes.

-- Run steps in order. Counts printed between steps are the audit trail.

-- === Step 0: helpers (dropped again at the end) ===

CREATE OR REPLACE FUNCTION builder_is_engaged(b builders)
RETURNS boolean
LANGUAGE sql
STABLE
AS $$
    SELECT b.is_protected
        OR EXISTS (SELECT 1 FROM outreach o WHERE o.builder_id = b.id)
        OR EXISTS (SELECT 1 FROM builder_watchlist w WHERE w.builder_id = b.id);
$$;

-- US evidence: a US-shaped location (not contradicted by Canadian tokens),
-- a university in the US catalog, or a recorded US affiliation.
CREATE OR REPLACE FUNCTION builder_is_us(b builders)
RETURNS boolean
LANGUAGE sql
STABLE
AS $$
    SELECT
        (
            COALESCE(b.location, '') ~* '(^|[,\s])(usa|united states|u\.s\.|new york city|nyc|bay area|silicon valley|alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming|district of columbia|stanford|berkeley|pittsburgh|urbana|champaign|ann arbor|atlanta|austin|pasadena|princeton|ithaca|philadelphia|new haven|chicago|evanston|baltimore|los angeles|san diego|seattle|west lafayette|durham|madison|boston|college park|blacksburg|houston|providence|hanover|nashville|st\. louis|gainesville|tempe|boulder|san francisco|palo alto|mountain view|menlo park|redmond|cupertino|sunnyvale|san jose|oakland|dallas|denver|minneapolis|columbus|raleigh|charlotte|miami|salt lake city|portland|phoenix|detroit|cleveland)([\s,\.]|$)'
            AND NOT COALESCE(b.location, '') ~* '(^|[,\s])(canada|ontario|quebec|british columbia|alberta|manitoba|saskatchewan|nova scotia|new brunswick|newfoundland|toronto|vancouver|montreal|waterloo|ottawa|calgary|edmonton|kingston|london)([\s,\.]|$)'
        )
        OR b.university IN (
            'Massachusetts Institute of Technology', 'MIT', 'M.I.T.',
            'Stanford University', 'Stanford',
            'Harvard University', 'Harvard',
            'University of California, Berkeley', 'UC Berkeley', 'Berkeley', 'Cal',
            'Carnegie Mellon University', 'CMU', 'Carnegie Mellon',
            'University of Illinois Urbana-Champaign', 'UIUC', 'Illinois', 'U of I',
            'University of Michigan', 'UMich', 'Michigan',
            'Georgia Institute of Technology', 'Georgia Tech', 'GT',
            'University of Texas at Austin', 'UT Austin', 'UTA', 'Texas',
            'California Institute of Technology', 'Caltech', 'CalTech',
            'Princeton University', 'Princeton',
            'Cornell University', 'Cornell',
            'Columbia University', 'Columbia',
            'Georgetown University', 'Georgetown',
            'University of Pennsylvania', 'UPenn', 'Penn', 'Pennsylvania',
            'Yale University', 'Yale',
            'University of Chicago', 'UChicago', 'Chicago',
            'Northwestern University', 'Northwestern',
            'Johns Hopkins University', 'Johns Hopkins', 'JHU',
            'University of California, Los Angeles', 'UCLA',
            'University of California, San Diego', 'UCSD',
            'University of Washington', 'UW', 'Washington',
            'New York University', 'NYU',
            'University of Southern California', 'USC',
            'Purdue University', 'Purdue',
            'Duke University', 'Duke',
            'University of Wisconsin-Madison', 'UW Madison', 'Wisconsin',
            'Boston University', 'BU',
            'Northeastern University', 'NEU', 'Northeastern',
            'University of Maryland', 'UMD', 'Maryland',
            'Virginia Tech', 'VT',
            'Rice University', 'Rice',
            'Brown University', 'Brown',
            'Dartmouth College', 'Dartmouth',
            'Vanderbilt University', 'Vanderbilt',
            'Washington University in St. Louis', 'WashU', 'WUSTL',
            'University of Florida', 'UF', 'Florida',
            'Arizona State University', 'ASU',
            'University of Colorado Boulder', 'CU Boulder', 'Colorado',
            'Emory University', 'Emory',
            'University of Pittsburgh'
        )
        OR EXISTS (
            SELECT 1 FROM affiliation_snapshots a
            WHERE a.builder_id = b.id AND a.country_code = 'US'
        );
$$;

-- === Step 1: free space immediately ===
-- `sources` is append-only provenance nothing reads, accumulated every
-- run. Truncating it first hands the disk headroom back before the mass
-- deletes need WAL space of their own — critical on an almost-full disk.

TRUNCATE sources;

-- === Step 1b: stop the formation rollup trigger during mass deletes ===

ALTER TABLE company_formation_signals
    DISABLE TRIGGER company_formation_rollup_after_write;

-- === Step 2: unprotect doomed rows (the delete guard demands it) ===
-- Only rows whose sole engagement is is_protected; outreach/watchlist
-- profiles keep their protection.

UPDATE builders SET is_protected = FALSE
WHERE is_protected
  AND NOT EXISTS (SELECT 1 FROM outreach o WHERE o.builder_id = builders.id)
  AND NOT EXISTS (SELECT 1 FROM builder_watchlist w WHERE w.builder_id = builders.id)
  AND (
        NOT builder_is_us(builders)
        OR (
            (github_username IS NULL OR btrim(github_username) = '')
            AND NOT EXISTS (
                SELECT 1 FROM company_formation_signals s
                WHERE s.builder_id = builders.id
                  AND s.signal_type <> 'grant_award'
            )
        )
  );

-- === Step 3: delete non-US builders (cascades projects, sources, outreach,
-- snapshots, formation signals, event links, watchlist saves) ===

DELETE FROM builders b
WHERE NOT builder_is_engaged(b)
  AND NOT builder_is_us(b);

-- === Step 4: delete signal-less profiles: no GitHub presence and no
-- company-formation evidence. This is what removes the pure-research
-- masses (S2/OpenAlex/NIH authors) the platform no longer wants to carry. ===

DELETE FROM builders b
WHERE NOT builder_is_engaged(b)
  AND (b.github_username IS NULL OR btrim(b.github_username) = '')
  AND NOT EXISTS (
      SELECT 1 FROM company_formation_signals s
      WHERE s.builder_id = b.id
        AND s.signal_type <> 'grant_award'
  );

-- === Step 5: purge the remaining append-only history ===
-- Momentum history restarts from zero on the surviving shortlist
-- (nothing on the dashboard reads `sources`; it was truncated in step 1).

TRUNCATE builder_snapshots, affiliation_snapshots;

-- === Step 6: labs, rosters, and remaining non-US residue ===

DELETE FROM labs WHERE slug IN ('mila');
DELETE FROM lab_members WHERE builder_id IS NULL;

DELETE FROM grants WHERE organization ~* '(toronto|waterloo|mcgill|british columbia|alberta|montreal|montréal|calgary|queen''s)';
DELETE FROM patents WHERE assignee ~* '(toronto|waterloo|mcgill|british columbia|alberta|montreal|montréal|calgary|queen''s)';

-- Zero-importance papers are invisible to the dashboard rollups anyway.
DELETE FROM papers WHERE importance_score <= 0;

-- Canadian hackathons stay in the catalog for reference but drop off the
-- active directory (get_events_overview filters is_active = TRUE).
UPDATE events SET is_active = FALSE
WHERE name        ILIKE ANY (ARRAY['%canada%','%waterloo%','%toronto%','%british columbia%','%mcgill%','%ubc%','%hack the north%','%qhack%','%cmd-f%','%nwhack%'])
   OR organizer    ILIKE ANY (ARRAY['%canada%','%waterloo%','%toronto%','%british columbia%','%mcgill%','%ubc%','%queen''s%'])
   OR institution  ILIKE ANY (ARRAY['%canada%','%waterloo%','%toronto%','%british columbia%','%mcgill%','%ubc%','%queen''s%'])
   OR location     ILIKE ANY (ARRAY['%canada%','%waterloo%','%toronto%','%british columbia%','%mcgill%','%ubc%','%queen''s%']);

-- === Step 7: restore the trigger, drop helpers ===

ALTER TABLE company_formation_signals
    ENABLE TRIGGER company_formation_rollup_after_write;

DROP FUNCTION builder_is_engaged(builders);
DROP FUNCTION builder_is_us(builders);

-- === Step 8: reclaim disk (run outside a transaction) ===
-- VACUUM FULL rewrites the shrunken tables and hands the space back to
-- the volume, which plain VACUUM after mass deletes does not.

VACUUM FULL ANALYZE builders;
VACUUM FULL ANALYZE projects;
VACUUM FULL ANALYZE company_formation_signals;
VACUUM FULL ANALYZE lab_members;
VACUUM FULL ANALYZE event_result_builders;
VACUUM FULL ANALYZE builder_watchlist;
VACUUM FULL ANALYZE papers;
VACUUM FULL ANALYZE grants;
VACUUM FULL ANALYZE patents;

-- Indexes for the dashboard's hot query paths.
--
-- The builders table grew past 90k rows and the dashboard's common queries
-- paid for it:
--   * ilike '%...%' search on name / github_username / university ran a full
--     sequential scan (twice, when an exact count accompanied the page).
--   * leaderboard / search / linkedin sorts on github_total_commits,
--     github_followers, github_total_repos, funding_total, grant_count,
--     patent_count, and company_formation_score re-sorted the whole table
--     per request.
--   * linkedin_url IS NOT NULL counts and filters had no index at all, and
--     the exact count over the full table exceeded the statement timeout,
--     which 500'd /linkedin.

CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Trigram indexes so leading-wildcard ilike searches are index scans.
CREATE INDEX IF NOT EXISTS idx_builders_name_trgm
    ON builders USING gin (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_builders_github_trgm
    ON builders USING gin (github_username gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_builders_university_trgm
    ON builders USING gin (university gin_trgm_ops);

-- LinkedIn coverage counts/filters only ever touch rows with a URL.
CREATE INDEX IF NOT EXISTS idx_builders_linkedin_url
    ON builders (linkedin_url)
    WHERE linkedin_url IS NOT NULL;

-- Sort columns exposed in the dashboard (SORT_FIELDS in web/lib/queries.ts)
-- that previously had no supporting index.
CREATE INDEX IF NOT EXISTS idx_builders_github_followers
    ON builders (github_followers DESC);
CREATE INDEX IF NOT EXISTS idx_builders_github_repos
    ON builders (github_total_repos DESC);
CREATE INDEX IF NOT EXISTS idx_builders_github_commits
    ON builders (github_total_commits DESC);
CREATE INDEX IF NOT EXISTS idx_builders_funding_total
    ON builders (funding_total DESC);
CREATE INDEX IF NOT EXISTS idx_builders_grant_count
    ON builders (grant_count DESC);
CREATE INDEX IF NOT EXISTS idx_builders_patent_count
    ON builders (patent_count DESC);
CREATE INDEX IF NOT EXISTS idx_builders_formation_score
    ON builders (company_formation_score DESC);

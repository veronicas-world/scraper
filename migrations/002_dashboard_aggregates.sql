-- Aggregate helpers for the dashboard sections.
-- Additive: creates read-only functions and grants them to the anon role.

-- Per-university rollup used by the Schools section.
CREATE OR REPLACE FUNCTION get_school_stats(limit_count integer DEFAULT 40)
RETURNS TABLE (
    university text,
    builders bigint,
    avg_score numeric,
    top_score numeric,
    guild bigint,
    investment bigint,
    verified bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        b.university,
        count(*)::bigint,
        round(avg(b.builder_score)::numeric, 1),
        round(max(b.builder_score)::numeric, 1),
        count(*) FILTER (WHERE 'guild_candidate' = ANY (b.tags))::bigint,
        count(*) FILTER (WHERE 'investment_candidate' = ANY (b.tags))::bigint,
        count(*) FILTER (WHERE b.student_status = 'verified')::bigint
    FROM builders b
    WHERE b.university IS NOT NULL AND btrim(b.university) <> ''
    GROUP BY b.university
    ORDER BY count(*) DESC, avg(b.builder_score) DESC
    LIMIT limit_count;
$$;

-- Score histogram used by the dashboard and pipeline sections.
CREATE OR REPLACE FUNCTION get_score_distribution()
RETURNS TABLE (
    bucket text,
    low integer,
    builders bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        buckets.label,
        buckets.low,
        count(b.id)::bigint
    FROM (
        VALUES
            ('0-19', 0, 20),
            ('20-39', 20, 40),
            ('40-59', 40, 60),
            ('60-79', 60, 80),
            ('80-100', 80, 101)
    ) AS buckets(label, low, high)
    LEFT JOIN builders b
        ON b.builder_score >= buckets.low AND b.builder_score < buckets.high
    GROUP BY buckets.label, buckets.low
    ORDER BY buckets.low;
$$;

-- Source-platform counts used by the dashboard coverage panel.
CREATE OR REPLACE FUNCTION get_source_counts()
RETURNS TABLE (
    platform text,
    builders bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT platform, count(*)::bigint
    FROM (
        SELECT unnest(b.source_platforms) AS platform
        FROM builders b
    ) expanded
    WHERE platform IS NOT NULL AND btrim(platform) <> ''
    GROUP BY platform
    ORDER BY count(*) DESC;
$$;

-- Outreach funnel counts, split by Guild / DRF context.
CREATE OR REPLACE FUNCTION get_outreach_funnel()
RETURNS TABLE (
    context text,
    status text,
    records bigint
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        coalesce(o.context, 'unspecified'),
        coalesce(o.status, 'unspecified'),
        count(*)::bigint
    FROM outreach o
    GROUP BY 1, 2
    ORDER BY 1, 3 DESC;
$$;

GRANT EXECUTE ON FUNCTION get_school_stats(integer) TO anon;
GRANT EXECUTE ON FUNCTION get_score_distribution() TO anon;
GRANT EXECUTE ON FUNCTION get_source_counts() TO anon;
GRANT EXECUTE ON FUNCTION get_outreach_funnel() TO anon;

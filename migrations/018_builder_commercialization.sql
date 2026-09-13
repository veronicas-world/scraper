-- Builder commercialization lookups.
-- Migration 018: RPCs to fetch the grants and patents attached to a
-- builder profile by PI/inventor name within their organization.

CREATE OR REPLACE FUNCTION get_builder_grants(p_name text, p_org text, limit_count integer DEFAULT 20)
RETURNS TABLE (
    id uuid,
    source text,
    title text,
    organization text,
    award_amount numeric,
    fiscal_year integer,
    url text,
    topics text[]
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        g.id,
        g.source,
        g.title,
        g.organization,
        g.award_amount,
        g.fiscal_year,
        g.url,
        g.topics
    FROM grants g
    WHERE p_name IS NOT NULL
      AND (p_org IS NULL OR g.organization = p_org)
      AND EXISTS (
          SELECT 1
          FROM jsonb_array_elements(g.pi_names) pi
          WHERE lower(pi->>'name') = lower(p_name)
      )
    ORDER BY g.award_amount DESC NULLS LAST
    LIMIT limit_count;
$$;

GRANT EXECUTE ON FUNCTION get_builder_grants(text, text, integer) TO anon;

CREATE OR REPLACE FUNCTION get_builder_patents(p_name text, p_assignee text, limit_count integer DEFAULT 20)
RETURNS TABLE (
    id uuid,
    patent_number text,
    title text,
    assignee text,
    patent_date date,
    url text
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        p.id,
        p.patent_number,
        p.title,
        p.assignee,
        p.patent_date,
        p.url
    FROM patents p
    WHERE p_name IS NOT NULL
      AND (p_assignee IS NULL OR p.assignee = p_assignee)
      AND EXISTS (
          SELECT 1
          FROM jsonb_array_elements(p.inventors) inv
          WHERE lower(inv->>'name') = lower(p_name)
      )
    ORDER BY p.patent_date DESC NULLS LAST
    LIMIT limit_count;
$$;

GRANT EXECUTE ON FUNCTION get_builder_patents(text, text, integer) TO anon;

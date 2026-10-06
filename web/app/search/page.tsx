import Link from "next/link";
import { BuilderTable } from "@/components/BuilderTable";
import { FilterBar } from "@/components/FilterBar";
import { Pagination } from "@/components/Pagination";
import { EmptyState, PageHead, Panel, UnavailableState } from "@/components/ui";
import {
  BuilderFilters,
  fetchBuilders,
  fetchSchoolStats,
  parseSearchIntent,
  schoolSlug,
} from "@/lib/queries";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 25;

const SAVED_SEARCHES = [
  {
    label: "High-conviction Guild",
    href: "/search?tag=guild_candidate&min_score=40",
    hint: "Guild flagged, score 40+",
  },
  {
    label: "DRF shortlist",
    href: "/search?tag=investment_candidate&min_score=30",
    hint: "Investment flagged, score 30+",
  },
  {
    label: "Active on GitHub",
    href: "/search?source=github&sort=commits",
    hint: "GitHub sourced, most commits",
  },
  {
    label: "Verified students",
    href: "/search?student_status=verified&sort=updated",
    hint: "Verified, recently updated",
  },
  {
    label: "Needs re-verification",
    href: "/search?freshness=needs_review&sort=score",
    hint: "Profiles whose public position evidence is stale",
  },
  {
    label: "Research-heavy",
    href: "/search?source=arxiv&min_score=30",
    hint: "arXiv sourced, score 30+",
  },
  {
    label: "Potential founders",
    href: "/search?min_formation_score=20&sort=formation",
    hint: "Public founder, product, team, or commercialization evidence",
  },
];

export default async function SearchPage({
  searchParams,
}: {
  searchParams: BuilderFilters;
}) {
  const filters: BuilderFilters = {
    ...parseSearchIntent({ ...searchParams }).filters,
    search: searchParams.search,
  };
  const hasQuery = Boolean(
    filters.search ||
      filters.university ||
      filters.topic ||
      filters.degree_level ||
      filters.min_papers ||
      filters.min_citations ||
      filters.recent_papers ||
      filters.tag ||
      filters.source ||
      filters.student_status ||
      filters.freshness ||
      filters.min_score ||
      filters.min_formation_score ||
      filters.sector ||
      filters.sort
  );

  const [{ builders, count, page }, schools] = await Promise.all([
    hasQuery
      ? fetchBuilders(filters, PAGE_SIZE)
      : Promise.resolve({ builders: [], count: 0, page: 1 }),
    hasQuery
      ? Promise.resolve(null)
      : fetchSchoolStats(12),
  ]);

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Search"
        description="Query the full builder index by name, university, source platform, program flag, and score threshold."
      />

      <FilterBar action="/search" filters={filters} matches={count} />

      {!hasQuery ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <Panel title="Saved searches" flush>
            <div>
              {SAVED_SEARCHES.map((saved, idx) => (
                <Link
                  key={saved.href}
                  href={saved.href}
                  className="row-link"
                  style={{
                    display: "block",
                    padding: "13px 18px",
                    borderBottom:
                      idx === SAVED_SEARCHES.length - 1
                        ? "none"
                        : "1px solid var(--line-soft)",
                  }}
                >
                  <span style={{ fontSize: "14.5px" }}>{saved.label}</span>
                  <span
                    style={{
                      display: "block",
                      fontSize: "11.5px",
                      color: "var(--sepia-2)",
                      marginTop: "3px",
                    }}
                  >
                    {saved.hint}
                  </span>
                </Link>
              ))}
            </div>
          </Panel>

          <Panel title="Browse by school" href="/schools">
            <div className="flex flex-wrap gap-2">
              {schools === null ? (
                <UnavailableState label="School coverage" />
              ) : schools.length === 0 ? (
                <EmptyState title="No university data yet." />
              ) : (
                schools.map((school) => (
                  <Link
                    key={school.university}
                    href={`/schools/${schoolSlug(school.university)}`}
                    className="chip"
                    style={{ textTransform: "none", letterSpacing: "0.02em" }}
                  >
                    {school.university}
                    <span style={{ color: "var(--sepia-3)" }}>
                      {school.builders.toLocaleString()}
                    </span>
                  </Link>
                ))
              )}
            </div>
          </Panel>
        </div>
      ) : (
        <>
          <div className="panel">
            <div className="panel-head">
              <p className="label-mono" style={{ fontSize: "10.5px" }}>
                Results
              </p>
              <span
                className="num"
                style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
              >
                {count.toLocaleString()} matches
              </span>
            </div>
            <div className="panel-body-flush">
              <BuilderTable
                builders={builders}
                rankOffset={(page - 1) * PAGE_SIZE}
                showRank={false}
              />
            </div>
          </div>

          <Pagination
            basePath="/search"
            filters={filters}
            page={page}
            totalPages={Math.ceil(count / PAGE_SIZE)}
          />
        </>
      )}
    </div>
  );
}

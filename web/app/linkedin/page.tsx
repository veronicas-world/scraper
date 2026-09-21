import { BuilderTable } from "@/components/BuilderTable";
import { FilterBar } from "@/components/FilterBar";
import { Pagination } from "@/components/Pagination";
import { PageHead, Panel, MetricTile, EmptyState } from "@/components/ui";
import {
  fetchLinkedInBuilders,
  fetchLinkedInStats,
  fetchMissingLinkedInBuilders,
  type BuilderFilters,
} from "@/lib/queries";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 50;

export default async function LinkedInPage({
  searchParams,
}: {
  searchParams: BuilderFilters;
}) {
  const filters: BuilderFilters = { ...searchParams };

  const [result, stats, missing] = await Promise.all([
    fetchLinkedInBuilders(filters, PAGE_SIZE),
    fetchLinkedInStats(),
    fetchMissingLinkedInBuilders(15),
  ]);

  const { builders, count, page } = result;
  const totalPages = Math.ceil(count / PAGE_SIZE);
  const coveragePct = stats && stats.total > 0
    ? Math.round((stats.withLinkedIn / stats.total) * 100)
    : 0;

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="LinkedIn Discovery"
        description={
          stats
            ? `Finding and tracking student builders on LinkedIn. ${stats.withLinkedIn.toLocaleString()} of ${stats.total.toLocaleString()} tracked builders (${coveragePct}%) have a LinkedIn profile linked. LinkedIn URLs are discovered from GitHub profiles and personal websites — no LinkedIn scraping required.`
            : "Finding and tracking student builders on LinkedIn. LinkedIn URLs are discovered from GitHub profiles and personal websites — no LinkedIn scraping required."
        }
      />

      {/* Stats */}
      <div className="metric-row" style={{ marginBottom: "24px" }}>
        <MetricTile
          label="With LinkedIn"
          value={stats ? stats.withLinkedIn : "—"}
          sub={stats ? `${coveragePct}% coverage` : undefined}
        />
        <MetricTile
          label="Verified Students"
          value={stats ? stats.verifiedWithLinkedIn : "—"}
          sub="with LinkedIn"
        />
        <MetricTile
          label="Missing LinkedIn"
          value={stats ? stats.total - stats.withLinkedIn : "—"}
          sub="discovery opportunity"
        />
        <MetricTile
          label="Total Builders"
          value={stats ? stats.total : "—"}
        />
      </div>

      {/* Missing LinkedIn — high-priority discovery targets */}
      {missing.length > 0 && (
        <div style={{ marginBottom: "24px" }}>
        <Panel
          title="High-Score Builders Missing LinkedIn"
          meta="Top by score · discovery targets"
        >
          <p
            className="lede"
            style={{ fontSize: "13.5px", marginBottom: "16px", color: "var(--sepia-2)" }}
          >
            These are the highest-scoring builders who don&apos;t have a LinkedIn URL
            yet. Search for them on LinkedIn by name + university to expand coverage.
          </p>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {missing.map((builder) => (
              <a
                key={builder.id}
                href={`https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent(
                  `${builder.name || ""} ${builder.university || ""}`
                )}`}
                target="_blank"
                rel="noopener noreferrer"
                className="lab-card"
                style={{ padding: "14px 16px" }}
              >
                <p style={{ fontSize: "14px", fontWeight: 500, color: "var(--ink)" }}>
                  {builder.name || builder.github_username || "Unknown"}
                </p>
                {builder.github_username && (
                  <p style={{ fontSize: "11.5px", color: "var(--sepia-3)", marginTop: "2px" }}>
                    @{builder.github_username}
                  </p>
                )}
                <div className="flex items-baseline justify-between" style={{ marginTop: "8px", gap: "8px" }}>
                  <span
                    style={{
                      fontSize: "12px",
                      color: "var(--sepia-2)",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                      maxWidth: "140px",
                    }}
                  >
                    {builder.university || "—"}
                  </span>
                  <span className="num" style={{ fontSize: "14px", fontWeight: 500 }}>
                    {builder.builder_score.toFixed(1)}
                  </span>
                </div>
                <p style={{ fontSize: "11px", color: "var(--sepia-3)", marginTop: "6px" }}>
                  Search on LinkedIn →
                </p>
              </a>
            ))}
          </div>
        </Panel>
        </div>
      )}

      {/* Filtered builder table */}
      <div className="panel">
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            Builders with LinkedIn
          </p>
          <span
            className="num"
            style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
          >
            {count.toLocaleString()} builders
          </span>
        </div>
        <div className="panel-body" style={{ paddingBottom: "16px" }}>
          <FilterBar action="/linkedin" filters={filters} matches={count} />
        </div>
        <div className="panel-body-flush">
          {builders.length === 0 ? (
            <div className="panel-body">
              <EmptyState
                title="No builders with LinkedIn match these filters."
                hint="Try clearing filters or check back after the next scraper run discovers more LinkedIn URLs."
              />
            </div>
          ) : (
            <BuilderTable
              builders={builders}
              rankOffset={(page - 1) * PAGE_SIZE}
            />
          )}
        </div>
      </div>

      {totalPages > 1 && (
        <Pagination
          basePath="/linkedin"
          filters={filters}
          page={page}
          totalPages={totalPages}
        />
      )}
    </div>
  );
}

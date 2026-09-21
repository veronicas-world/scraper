import { BuilderTable } from "@/components/BuilderTable";
import { FilterBar } from "@/components/FilterBar";
import { Pagination } from "@/components/Pagination";
import { ChipRow, PageHead } from "@/components/ui";
import {
  BuilderFilters,
  buildQueryString,
  fetchBuilders,
  fetchOverview,
} from "@/lib/queries";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 50;

export default async function LeaderboardPage({
  searchParams,
}: {
  searchParams: BuilderFilters;
}) {
  const filters: BuilderFilters = { ...searchParams };

  const [{ builders, count, page }, overview] = await Promise.all([
    fetchBuilders(filters, PAGE_SIZE),
    fetchOverview(),
  ]);

  const chip = (label: string, overrides: Partial<BuilderFilters>, active: boolean) => ({
    label,
    href: `/leaderboard${buildQueryString(filters, { ...overrides, page: undefined })}`,
    active,
  });

  const chips = [
    {
      label: "All",
      href: `/leaderboard${buildQueryString(filters, { tag: undefined, page: undefined })}`,
      active: !filters.tag,
    },
    chip("Guild", { tag: "guild_candidate" }, filters.tag === "guild_candidate"),
    chip(
      "DRF",
      { tag: "investment_candidate" },
      filters.tag === "investment_candidate"
    ),
    chip("Both", { tag: "both" }, filters.tag === "both"),
  ];

  const totalPages = Math.ceil(count / PAGE_SIZE);

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Scoring Leaderboard"
        description={
          overview
            ? `Ranked by builder score across ${overview.total.toLocaleString()} tracked profiles. Every score is backed by persisted component detail and snapshot history.`
            : "Ranked by builder score across all tracked profiles. Every score is backed by persisted component detail and snapshot history."
        }
      />

      <div style={{ marginBottom: "16px" }}>
        <ChipRow chips={chips} />
      </div>

      <FilterBar action="/leaderboard" filters={filters} matches={count} />

      <div className="panel">
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            Ranking
          </p>
          <span
            className="num"
            style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
          >
            {count.toLocaleString()} builders
          </span>
        </div>
        <div className="panel-body-flush">
          <BuilderTable
            builders={builders}
            rankOffset={(page - 1) * PAGE_SIZE}
          />
        </div>
      </div>

      <Pagination
        basePath="/leaderboard"
        filters={filters}
        page={page}
        totalPages={totalPages}
      />
    </div>
  );
}

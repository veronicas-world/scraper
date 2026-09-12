import Link from "next/link";
import { EmptyState, MetricTile, PageHead } from "@/components/ui";
import { fetchSchoolStats } from "@/lib/queries";

export const revalidate = 60;
export const dynamic = "force-dynamic";

export default async function SchoolsPage({
  searchParams,
}: {
  searchParams: { sort?: string };
}) {
  const schools = await fetchSchoolStats(60);

  const sort = searchParams.sort || "builders";
  const sorted = [...schools].sort((a, b) => {
    if (sort === "avg") return b.avg_score - a.avg_score;
    if (sort === "top") return b.top_score - a.top_score;
    if (sort === "guild") return b.guild - a.guild;
    if (sort === "drf") return b.investment - a.investment;
    return b.builders - a.builders;
  });

  const totalBuilders = schools.reduce((sum, s) => sum + s.builders, 0);
  const totalGuild = schools.reduce((sum, s) => sum + s.guild, 0);
  const totalDrf = schools.reduce((sum, s) => sum + s.investment, 0);
  const bestAvg = schools.reduce(
    (best, s) => (s.avg_score > best.avg_score ? s : best),
    schools[0] || { university: "—", avg_score: 0 }
  );

  const sortOptions = [
    { key: "builders", label: "Builders" },
    { key: "avg", label: "Avg score" },
    { key: "top", label: "Top score" },
    { key: "guild", label: "Guild" },
    { key: "drf", label: "DRF" },
  ];

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Schools"
        description="University-level coverage of the builder index, ranked by volume and score quality. Use it to decide where to run Guild recruiting pushes."
      />

      <div className="metric-grid">
        <MetricTile label="Universities tracked" value={schools.length} />
        <MetricTile label="Builders with a school" value={totalBuilders} />
        <MetricTile label="Guild candidates" value={totalGuild} />
        <MetricTile label="DRF candidates" value={totalDrf} />
        <MetricTile
          label="Strongest avg score"
          value={bestAvg.avg_score ? bestAvg.avg_score.toFixed(1) : "—"}
          sub={bestAvg.university}
        />
      </div>

      <div className="flex flex-wrap gap-2" style={{ margin: "20px 0 16px" }}>
        {sortOptions.map((option) => (
          <Link
            key={option.key}
            href={`/schools?sort=${option.key}`}
            className={`chip${sort === option.key ? " active" : ""}`}
          >
            {option.label}
          </Link>
        ))}
      </div>

      <div className="panel">
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            University rollup
          </p>
          <span
            className="num"
            style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
          >
            {sorted.length} schools
          </span>
        </div>
        <div className="panel-body-flush">
          {sorted.length === 0 ? (
            <EmptyState
              title="No university data yet."
              hint="Run the scraper to populate school affiliations."
            />
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table className="dtable">
                <thead>
                  <tr>
                    <th style={{ width: "56px" }}>#</th>
                    <th>University</th>
                    <th>Builders</th>
                    <th>Avg score</th>
                    <th>Top score</th>
                    <th>Guild</th>
                    <th>DRF</th>
                    <th>Verified</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {sorted.map((school, idx) => (
                    <tr key={school.university}>
                      <td className="rank">{idx + 1}</td>
                      <td>
                        <Link
                          href={`/leaderboard?university=${encodeURIComponent(school.university)}`}
                          className="inline-link"
                          style={{ fontSize: "14.5px" }}
                        >
                          {school.university}
                        </Link>
                      </td>
                      <td className="num">{school.builders.toLocaleString()}</td>
                      <td className="num">{school.avg_score.toFixed(1)}</td>
                      <td className="num">{school.top_score.toFixed(1)}</td>
                      <td>
                        {school.guild > 0 ? (
                          <span className="badge badge-guild">
                            {school.guild.toLocaleString()}
                          </span>
                        ) : (
                          <span style={{ color: "var(--sepia-3)" }}>—</span>
                        )}
                      </td>
                      <td>
                        {school.investment > 0 ? (
                          <span className="badge badge-drf">
                            {school.investment.toLocaleString()}
                          </span>
                        ) : (
                          <span style={{ color: "var(--sepia-3)" }}>—</span>
                        )}
                      </td>
                      <td className="num" style={{ color: "var(--sepia)" }}>
                        {school.verified.toLocaleString()}
                      </td>
                      <td>
                        <Link
                          href={`/groups?university=${encodeURIComponent(school.university)}`}
                          className="eyebrow"
                          style={{ color: "var(--sepia)" }}
                        >
                          Groups →
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

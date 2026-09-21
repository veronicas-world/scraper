import Link from "next/link";
import { EmptyState, MetricTile, PageHead, UnavailableState } from "@/components/ui";
import { fetchSchoolStats, schoolSlug } from "@/lib/queries";

export const dynamic = "force-dynamic";

const DESCRIPTION =
  "University-level coverage of the builder index, ranked by volume and score quality. Use it to decide where to run Guild recruiting pushes.";

export default async function SchoolsPage({
  searchParams,
}: {
  searchParams: { sort?: string };
}) {
  const schools = await fetchSchoolStats(500);

  if (schools === null) {
    return (
      <div>
        <PageHead eyebrow="Discover" title="Schools" description={DESCRIPTION} />
        <div className="panel">
          <UnavailableState label="School coverage" />
        </div>
      </div>
    );
  }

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
        description={DESCRIPTION}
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
        <div className="panel-body">
          {sorted.length === 0 ? (
            <EmptyState
              title="No university data yet."
              hint="Run the scraper to populate school affiliations."
            />
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
              {sorted.map((school, idx) => (
                <Link
                  key={school.university}
                  href={`/schools/${schoolSlug(school.university)}`}
                  className="school-card"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <span className="eyebrow" style={{ color: "var(--sepia-2)" }}>
                        School {String(idx + 1).padStart(2, "0")}
                      </span>
                      <p style={{ fontSize: "17px", margin: "7px 0 0" }}>
                        {school.university}
                      </p>
                    </div>
                    <span className="badge">Open →</span>
                  </div>
                  <div
                    className="flex flex-wrap gap-3"
                    style={{
                      marginTop: "18px",
                      color: "var(--sepia)",
                      fontSize: "12px",
                    }}
                  >
                    <span className="num">{school.builders.toLocaleString()} builders</span>
                    <span className="num">avg {school.avg_score.toFixed(1)}</span>
                    <span className="num">top {school.top_score.toFixed(1)}</span>
                  </div>
                  <div className="flex flex-wrap gap-1" style={{ marginTop: "12px" }}>
                    {school.guild > 0 && (
                      <span className="badge badge-guild">
                        {school.guild.toLocaleString()} Guild
                      </span>
                    )}
                    {school.investment > 0 && (
                      <span className="badge badge-drf">
                        {school.investment.toLocaleString()} DRF
                      </span>
                    )}
                    <span className="badge">
                      {school.verified.toLocaleString()} verified
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

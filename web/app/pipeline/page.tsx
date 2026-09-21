import Link from "next/link";
import { Builder } from "@/lib/supabase";
import { BuilderTable } from "@/components/BuilderTable";
import {
  BarRow,
  ChipRow,
  EmptyState,
  MetricTile,
  PageHead,
  Panel,
  UnavailableState,
} from "@/components/ui";
import {
  fetchBuilders,
  fetchOutreachFunnel,
  fetchOverview,
  fetchSchoolStats,
  fetchTopBuilders,
} from "@/lib/queries";

export const dynamic = "force-dynamic";

const PROGRAMS = {
  guild: {
    label: "Guild",
    tag: "guild_candidate",
    context: "guild",
    accent: "guild" as const,
    blurb:
      "Student builders worth recruiting into the Guild: strong shipping cadence, credible student signal, and public work we can point at.",
  },
  drf: {
    label: "Dorm Room Fund",
    tag: "investment_candidate",
    context: "drf",
    accent: "drf" as const,
    blurb:
      "Student founders worth an investment conversation: momentum, distribution, and projects that look like companies rather than coursework.",
  },
};

function ProgramColumn({
  program,
  builders,
  schools,
  funnel,
}: {
  program: (typeof PROGRAMS)[keyof typeof PROGRAMS];
  builders: Builder[] | null;
  schools: { university: string; count: number }[] | null;
  funnel: { status: string; records: number }[] | null;
}) {
  const maxSchool = Math.max(1, ...(schools ?? []).map((s) => s.count));

  return (
    <div className="space-y-4">
      <Panel
        title={`${program.label} shortlist`}
        href={`/leaderboard?tag=${program.tag}`}
        flush
      >
        {builders === null ? (
          <UnavailableState label={`${program.label} shortlist`} />
        ) : builders.length === 0 ? (
          <EmptyState title="No candidates flagged yet." />
        ) : (
          <div>
            {builders.map((builder, idx) => (
              <Link
                key={builder.id}
                href={`/builders/${builder.id}`}
                className="row-link"
                style={{
                  display: "flex",
                  alignItems: "baseline",
                  justifyContent: "space-between",
                  gap: "14px",
                  padding: "12px 18px",
                  borderBottom:
                    idx === builders.length - 1
                      ? "none"
                      : "1px solid var(--line-soft)",
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <span style={{ fontSize: "14.5px" }}>
                    {builder.name || builder.github_username || "Unknown"}
                  </span>
                  <span
                    style={{
                      display: "block",
                      fontSize: "11.5px",
                      color: "var(--sepia-2)",
                      marginTop: "3px",
                    }}
                  >
                    {(builder.highlights || [])[0] ||
                      builder.university ||
                      "No evidence recorded"}
                  </span>
                </div>
                <span
                  className="num"
                  style={{
                    fontSize: "16px",
                    color:
                      program.accent === "guild"
                        ? "var(--guild)"
                        : "var(--drf)",
                  }}
                >
                  {builder.builder_score.toFixed(1)}
                </span>
              </Link>
            ))}
          </div>
        )}
      </Panel>

      <Panel title={`${program.label} by school`}>
        {schools === null ? (
          <UnavailableState label="School coverage" />
        ) : schools.length === 0 ? (
          <EmptyState title="No school concentration yet." />
        ) : (
          <div className="space-y-3">
            {schools.map((school) => (
              <BarRow
                key={school.university}
                label={school.university}
                value={school.count}
                max={maxSchool}
                variant={program.accent}
              />
            ))}
          </div>
        )}
      </Panel>

      <Panel title={`${program.label} outreach`} href="/outreach">
        {funnel === null ? (
          <UnavailableState label="Outreach totals" />
        ) : funnel.length === 0 ? (
          <EmptyState title="No outreach logged for this program." />
        ) : (
          <div className="flex flex-wrap gap-1">
            {funnel.map((row) => (
              <span
                key={row.status}
                className={`badge badge-${program.accent}`}
              >
                {row.status.replace(/_/g, " ")} · {row.records}
              </span>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}

export default async function PipelinePage({
  searchParams,
}: {
  searchParams: { program?: string };
}) {
  const focus =
    searchParams.program === "guild" || searchParams.program === "drf"
      ? searchParams.program
      : null;

  const [overview, schools, funnel, guildTop, drfTop] = await Promise.all([
    fetchOverview(),
    fetchSchoolStats(60),
    fetchOutreachFunnel(),
    fetchTopBuilders("guild_candidate", 10),
    fetchTopBuilders("investment_candidate", 10),
  ]);

  const focusList = focus
    ? await fetchBuilders(
        { tag: PROGRAMS[focus].tag, sort: "score" },
        50
      )
    : null;

  const guildSchools = (schools ?? [])
    .filter((s) => s.guild > 0)
    .sort((a, b) => b.guild - a.guild)
    .slice(0, 6)
    .map((s) => ({ university: s.university, count: s.guild }));

  const drfSchools = (schools ?? [])
    .filter((s) => s.investment > 0)
    .sort((a, b) => b.investment - a.investment)
    .slice(0, 6)
    .map((s) => ({ university: s.university, count: s.investment }));

  const funnelFor = (context: string) =>
    (funnel ?? [])
      .filter((row) => row.context === context)
      .map((row) => ({ status: row.status, records: row.records }));

  const guildOnly = overview ? Math.max(0, overview.guild - overview.both) : 0;
  const drfOnly = overview
    ? Math.max(0, overview.investment - overview.both)
    : 0;

  const chips = [
    { label: "Side by side", href: "/pipeline", active: !focus },
    {
      label: "Guild only",
      href: "/pipeline?program=guild",
      active: focus === "guild",
    },
    { label: "DRF only", href: "/pipeline?program=drf", active: focus === "drf" },
  ];

  return (
    <div>
      <PageHead
        eyebrow="Pipeline"
        title="Guild vs DRF"
        description="Two programs, one index. Guild looks for builders to recruit; Dorm Room Fund looks for founders to back. This view compares both pipelines and shows where they overlap."
      />

      {overview === null ? (
        <div className="panel">
          <UnavailableState label="Pipeline totals" />
        </div>
      ) : (
        <div className="metric-grid">
          <MetricTile
            label="Guild only"
            value={guildOnly}
            sub="Recruiting track"
            href="/leaderboard?tag=guild_candidate"
          />
          <MetricTile
            label="DRF only"
            value={drfOnly}
            sub="Investment track"
            href="/leaderboard?tag=investment_candidate"
          />
          <MetricTile
            label="Both programs"
            value={overview.both}
            sub="Highest priority"
            href="/leaderboard?tag=both"
          />
          <MetricTile
            label="Total flagged"
            value={guildOnly + drfOnly + overview.both}
            sub={`of ${overview.total.toLocaleString()} tracked`}
          />
        </div>
      )}

      <div style={{ margin: "20px 0 16px" }}>
        <ChipRow chips={chips} />
      </div>

      {focus && focusList ? (
        <div className="panel">
          <div className="panel-head">
            <p className="label-mono" style={{ fontSize: "10.5px" }}>
              {PROGRAMS[focus].label} candidates
            </p>
            <span
              className="num"
              style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
            >
              {focusList.count.toLocaleString()} flagged
            </span>
          </div>
          <div className="panel-body" style={{ paddingBottom: 0 }}>
            <p className="lede" style={{ fontSize: "14.5px" }}>
              {PROGRAMS[focus].blurb}
            </p>
          </div>
          <div className="panel-body-flush">
            <BuilderTable builders={focusList.builders} />
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div>
            <div style={{ marginBottom: "12px" }}>
              <span className="badge badge-guild">Guild</span>
              <p
                className="lede"
                style={{ fontSize: "14px", marginTop: "10px" }}
              >
                {PROGRAMS.guild.blurb}
              </p>
            </div>
            <ProgramColumn
              program={PROGRAMS.guild}
              builders={guildTop}
              schools={schools === null ? null : guildSchools}
              funnel={funnel === null ? null : funnelFor("guild")}
            />
          </div>

          <div>
            <div style={{ marginBottom: "12px" }}>
              <span className="badge badge-drf">Dorm Room Fund</span>
              <p
                className="lede"
                style={{ fontSize: "14px", marginTop: "10px" }}
              >
                {PROGRAMS.drf.blurb}
              </p>
            </div>
            <ProgramColumn
              program={PROGRAMS.drf}
              builders={drfTop}
              schools={schools === null ? null : drfSchools}
              funnel={funnel === null ? null : funnelFor("drf")}
            />
          </div>
        </div>
      )}
    </div>
  );
}

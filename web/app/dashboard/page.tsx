import Link from "next/link";
import { Builder } from "@/lib/supabase";
import type { SourceHealth } from "@/lib/queries";
import {
  fetchFreshnessOverview,
  fetchFormationOverview,
  fetchOverview,
  fetchSchoolStats,
  fetchScoreDistribution,
  fetchSourceCounts,
  fetchSourceHealth,
  fetchTopBuilders,
  SOURCE_LABELS,
} from "@/lib/queries";
import {
  BarRow,
  EmptyState,
  MetricTile,
  PageHead,
  Panel,
  TagBadges,
  UnavailableState,
} from "@/components/ui";

export const revalidate = 300;

function BuilderRows({
  builders,
  accent,
}: {
  builders: Builder[] | null;
  accent: "guild" | "drf";
}) {
  if (builders === null) {
    return <UnavailableState label="Candidate rankings" />;
  }
  if (builders.length === 0) {
    return <EmptyState title="No candidates scored yet." />;
  }
  return (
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
            gap: "16px",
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
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {builder.university || builder.location || "Unaffiliated"}
            </span>
          </div>
          <span
            className="num"
            style={{
              fontSize: "16px",
              color: accent === "guild" ? "var(--guild)" : "var(--drf)",
            }}
          >
            {builder.builder_score.toFixed(1)}
          </span>
        </Link>
      ))}
    </div>
  );
}

function HealthRows({ health }: { health: SourceHealth[] | null }) {
  if (health === null) {
    return <UnavailableState label="Source health" />;
  }
  if (health.length === 0) {
    return (
      <EmptyState
        title="No ingestion runs recorded yet."
        hint="Run the scraper once after applying migration 015."
      />
    );
  }
  const statusColor = (status: string) =>
    status === "success"
      ? "var(--drf)"
      : status === "partial"
        ? "var(--guild)"
        : status === "skipped"
          ? "var(--sepia-2)"
          : "#9c2b1b";
  return (
    <div>
      {health.map((row, idx) => (
        <div
          key={row.source}
          style={{
            display: "flex",
            alignItems: "baseline",
            justifyContent: "space-between",
            gap: "16px",
            padding: "11px 18px",
            borderBottom:
              idx === health.length - 1 ? "none" : "1px solid var(--line-soft)",
          }}
        >
          <div style={{ minWidth: 0 }}>
            <span style={{ fontSize: "13.5px" }}>
              {SOURCE_LABELS[row.source] || row.source}
            </span>
            <span
              style={{
                display: "block",
                fontSize: "11px",
                color: "var(--sepia-2)",
                marginTop: "2px",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {row.errorMessage ||
                `${row.recordsFound.toLocaleString()} found · ${row.recordsWritten.toLocaleString()} written` +
                  (row.recordsFailed > 0
                    ? ` · ${row.recordsFailed.toLocaleString()} failed`
                    : "")}
            </span>
          </div>
          <div style={{ textAlign: "right", flexShrink: 0 }}>
            <span
              className="label-mono"
              style={{ fontSize: "11px", color: statusColor(row.lastStatus) }}
            >
              {row.lastStatus}
            </span>
            <span
              className="num"
              style={{
                display: "block",
                fontSize: "11px",
                color: "var(--sepia-2)",
                marginTop: "2px",
              }}
            >
              {row.hoursSinceSuccess != null
                ? row.hoursSinceSuccess < 1
                  ? "just ran"
                  : `${Math.round(row.hoursSinceSuccess)}h ago`
                : "never"}
            </span>
          </div>
        </div>
      ))}
    </div>
  );
}

export default async function DashboardPage() {
  const [
    overview,
    distribution,
    sources,
    schools,
    guildTop,
    drfTop,
    health,
    freshness,
    formation,
  ] = await Promise.all([
    fetchOverview(),
    fetchScoreDistribution(),
    fetchSourceCounts(),
    fetchSchoolStats(6),
    fetchTopBuilders("guild_candidate", 6),
    fetchTopBuilders("investment_candidate", 6),
    fetchSourceHealth(),
    fetchFreshnessOverview(),
    fetchFormationOverview(),
  ]);

  const maxBucket = Math.max(1, ...(distribution ?? []).map((d) => d.builders));
  const maxSource = Math.max(1, ...(sources ?? []).map((s) => s.builders));
  const maxSchool = Math.max(1, ...(schools ?? []).map((s) => s.builders));

  return (
    <div>
      <PageHead
        eyebrow="Overview"
        title="Dashboard"
        description={
          overview
            ? `${overview.total.toLocaleString()} student builders tracked across arXiv, GitHub, Devpost, and Semantic Scholar. Scored weekly for source health and builder discovery.`
            : "Student builders tracked across arXiv, GitHub, Devpost, and Semantic Scholar. Scored weekly for source health and builder discovery."
        }
        actions={
          <>
            <Link href="/search" className="btn">
              Search
            </Link>
            <Link href="/leaderboard" className="btn btn-primary">
              Open leaderboard
            </Link>
          </>
        }
      />

      <div className="metric-grid">
        <MetricTile
          label="Total builders"
          value={overview ? overview.total : "—"}
          href="/leaderboard"
        />
        <MetricTile
          label="Guild candidates"
          value={overview ? overview.guild : "—"}
          sub={
            overview
              ? `${overview.both.toLocaleString()} also flagged for DRF`
              : undefined
          }
          href="/search?tag=guild_candidate"
        />
        <MetricTile
          label="DRF candidates"
          value={overview ? overview.investment : "—"}
          href="/search?tag=investment_candidate"
        />
        <MetricTile
          label="Verified students"
          value={overview ? overview.verified : "—"}
          href="/leaderboard?student_status=verified"
        />
        <MetricTile
          label="Score 40+"
          value={overview ? overview.highScore : "—"}
          sub="High-conviction shortlist"
          href="/leaderboard?min_score=40"
        />
        <MetricTile
          label="Needs re-verification"
          value={freshness ? freshness.needsReverification : "—"}
          sub={
            freshness
              ? `${freshness.possiblyGraduated.toLocaleString()} possibly graduated`
              : undefined
          }
          href="/search?freshness=needs_review"
        />
        <MetricTile
          label="Company-building builders"
          value={formation ? formation.companyBuilders : "—"}
          sub={
            formation
              ? `${formation.companySignals.toLocaleString()} company signals · ${formation.researchFundedBuilders.toLocaleString()} research-funded`
              : "Coverage temporarily unavailable"
          }
          href="/formation"
        />
      </div>

      <div
        className="grid grid-cols-1 lg:grid-cols-2 gap-4"
        style={{ marginTop: "16px" }}
      >
        <Panel
          title="Score distribution"
          meta={overview ? `${overview.total.toLocaleString()} builders` : undefined}
        >
          {distribution === null ? (
            <UnavailableState label="Score distribution" />
          ) : (
            <div className="space-y-3">
              {distribution.map((bucket) => (
                <BarRow
                  key={bucket.bucket}
                  label={`Score ${bucket.bucket}`}
                  value={bucket.builders}
                  max={maxBucket}
                />
              ))}
            </div>
          )}
        </Panel>

        <Panel
          title="Source coverage"
          meta={sources ? `${sources.length} platforms` : undefined}
        >
          {sources === null ? (
            <UnavailableState label="Source coverage" />
          ) : (
            <div className="space-y-3">
              {sources.map((source) => (
                <BarRow
                  key={source.platform}
                  label={SOURCE_LABELS[source.platform] || source.platform}
                  value={source.builders}
                  max={maxSource}
                />
              ))}
            </div>
          )}
        </Panel>
      </div>

      <div
        className="grid grid-cols-1 lg:grid-cols-2 gap-4"
        style={{ marginTop: "16px" }}
      >
        <Panel title="Top Guild candidates" href="/search?tag=guild_candidate" flush>
          <BuilderRows builders={guildTop} accent="guild" />
        </Panel>
        <Panel title="Top DRF candidates" href="/search?tag=investment_candidate" flush>
          <BuilderRows builders={drfTop} accent="drf" />
        </Panel>
      </div>

      <div style={{ marginTop: "16px" }}>
        <Panel title="Leading schools" href="/schools">
          <div className="space-y-3">
            {schools === null ? (
              <UnavailableState label="School coverage" />
            ) : schools.length === 0 ? (
              <EmptyState title="No university data yet." />
            ) : (
              schools.map((school) => (
                <BarRow
                  key={school.university}
                  label={`${school.university} · avg ${school.avg_score.toFixed(1)}`}
                  value={school.builders}
                  max={maxSchool}
                />
              ))
            )}
          </div>
        </Panel>
      </div>

      <div style={{ marginTop: "16px" }}>
        <Panel
          title="Source health"
          meta={health ? `${health.length} pipelines` : undefined}
          flush
        >
          <HealthRows health={health} />
        </Panel>
      </div>
    </div>
  );
}

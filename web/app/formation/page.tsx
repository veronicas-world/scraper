import Link from "next/link";
import { BarRow, ChipRow, EmptyState, PageHead, Panel } from "@/components/ui";
import {
  FORMATION_SIGNAL_TYPES,
  fetchFormationLeaders,
  fetchFormationOverview,
  fetchFormationSignalCounts,
} from "@/lib/queries";
import { normalizeExternalUrl } from "@/lib/urls";

export const dynamic = "force-dynamic";

const LEAD_LIMIT = 50;

const SIGNAL_TYPE_LABELS: Record<string, string> = {
  founder_language: "Founder language",
  company_affiliation: "Company affiliation",
  public_project: "Public product",
  shipping_activity: "Shipping activity",
  hackathon_win: "Hackathon win",
  team_formation: "Team formation",
  accelerator_participation: "Accelerator",
  hiring_signal: "Hiring",
  grant_award: "Grant",
  patent: "Patent",
};

function signalLabel(type: string): string {
  return SIGNAL_TYPE_LABELS[type] || type.replace(/_/g, " ");
}

export default async function FormationPage({
  searchParams,
}: {
  searchParams: { type?: string };
}) {
  const requestedType =
    typeof searchParams.type === "string" &&
    FORMATION_SIGNAL_TYPES.includes(
      searchParams.type as (typeof FORMATION_SIGNAL_TYPES)[number]
    )
      ? searchParams.type
      : undefined;

  const [leaders, overview, counts] = await Promise.all([
    fetchFormationLeaders(requestedType, LEAD_LIMIT),
    fetchFormationOverview(),
    fetchFormationSignalCounts(),
  ]);

  const chips = [
    { label: "All signals", href: "/formation", active: !requestedType },
    ...FORMATION_SIGNAL_TYPES.map((type) => ({
      label: signalLabel(type),
      href: `/formation?type=${type}`,
      active: requestedType === type,
    })),
  ];

  const countByType = new Map(counts.map((row) => [row.signal_type, row]));
  const companySignalTypes = FORMATION_SIGNAL_TYPES.filter(
    (type) => type !== "grant_award"
  );
  const maxTypeCount = Math.max(
    0,
    ...companySignalTypes.map((type) => countByType.get(type)?.signals || 0)
  );
  const grantCount = countByType.get("grant_award");

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Company Formation"
        description="Student builders with public company-building signals: founder language, company affiliations, products, teams, patents, accelerators, and hackathon wins. Research grants are tracked separately as context. Evidence populates as the weekly ingestion and GitHub re-verification sweeps re-examine profiles."
        actions={
          <Link
            href="/search?min_formation_score=20&sort=formation"
            className="btn"
          >
            Open in search
          </Link>
        }
      />

      <div style={{ marginBottom: "16px" }}>
        <ChipRow chips={chips} />
      </div>

      <Panel
        title="Company-signal coverage"
        meta={
          overview
            ? `${overview.companyBuilders.toLocaleString()} company-building builders · ${overview.companySignals.toLocaleString()} evidence records`
            : // The per-type counts come from their own query, so they still
              // total correctly when the overview is unavailable.
              `${companySignalTypes
                .map((type) => countByType.get(type)?.signals || 0)
                .reduce((sum, row) => sum + row, 0)
                .toLocaleString()} evidence records`
        }
      >
        <div className="space-y-3">
          {companySignalTypes.map((type) => {
            const row = countByType.get(type);
            return (
              <BarRow
                key={type}
                label={signalLabel(type)}
                value={row?.signals || 0}
                max={maxTypeCount}
                suffix={
                  row && row.builders !== row.signals
                    ? ` · ${row.builders.toLocaleString()} builders`
                    : undefined
                }
              />
            );
          })}
        </div>
        {grantCount && (
          <p
            style={{
              marginTop: "16px",
              paddingTop: "12px",
              borderTop: "1px solid var(--line-soft)",
              fontSize: "12px",
              color: "var(--sepia-2)",
            }}
          >
            Research funding, tracked separately:{" "}
            {grantCount.signals.toLocaleString()} grant awards ·{" "}
            {grantCount.builders.toLocaleString()} builders.
          </p>
        )}
      </Panel>

      <div className="panel" style={{ marginTop: "16px" }}>
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            {requestedType
              ? `Ranked · ${signalLabel(requestedType)}`
              : "Top formation signals"}
          </p>
          <span
            className="num"
            style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
          >
            {leaders.length > 0
              ? `${leaders.length} builders with signals`
              : "No signals recorded"}
          </span>
        </div>
        <div className="panel-body-flush">
          {leaders.length === 0 ? (
            <EmptyState
              title={
                requestedType
                  ? `No builder has a ${signalLabel(requestedType).toLowerCase()} signal yet.`
                  : "No company-formation signals recorded yet."
              }
              hint={
                requestedType
                  ? "This evidence type depends on a source that has not produced a match yet. Coverage above shows which types are populated."
                  : "Evidence appears here after the next weekly scraper or GitHub re-verification run examines profiles. Every signal is stored with its public source, so rankings appear only once real evidence is recorded."
              }
            />
          ) : (
            <ol
              style={{
                listStyle: "none",
                margin: 0,
                padding: 0,
              }}
            >
              {leaders.map(({ builder, signals }, index) => {
                const signalTypes = Array.from(
                  new Set(signals.map((signal) => signal.signal_type))
                );
                const meta = [
                  builder.university,
                  builder.degree_level,
                  builder.location,
                ]
                  .filter(Boolean)
                  .join(" · ");
                const identity = builder.github_username
                  ? `@${builder.github_username}`
                  : null;

                return (
                  <li
                    key={builder.id}
                    style={{
                      borderBottom: "1px solid var(--line-soft)",
                      padding: "16px",
                    }}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div style={{ minWidth: 0 }}>
                        <div className="flex items-center gap-3">
                          <span
                            className="num"
                            style={{
                              fontSize: "16px",
                              color: "var(--sepia-2)",
                              minWidth: "26px",
                            }}
                          >
                            {index + 1}
                          </span>
                          <div style={{ minWidth: 0 }}>
                            <Link
                              href={`/builders/${builder.id}`}
                              className="row-link"
                              style={{ fontSize: "15px" }}
                            >
                              {builder.name ||
                                builder.github_username ||
                                "Unknown builder"}
                            </Link>
                            <p
                              style={{
                                marginTop: "3px",
                                fontSize: "11.5px",
                                color: "var(--sepia-2)",
                              }}
                            >
                              {[meta, identity].filter(Boolean).join(" · ")}
                            </p>
                          </div>
                        </div>
                        {(builder.formation_company ||
                          builder.formation_role) && (
                          <p
                            style={{
                              marginTop: "8px",
                              marginLeft: "38px",
                              fontSize: "12px",
                              color: "var(--ink-2)",
                            }}
                          >
                            {[
                              builder.formation_role,
                              builder.formation_company,
                            ]
                              .filter(Boolean)
                              .join(" at ")}
                          </p>
                        )}
                      </div>
                      <span
                        className="num"
                        style={{
                          color: "var(--guild)",
                          fontSize: "18px",
                          flexShrink: 0,
                        }}
                      >
                        {builder.company_formation_score.toFixed(0)}
                      </span>
                    </div>

                    {signalTypes.length > 0 && (
                      <div
                        className="flex flex-wrap gap-1"
                        style={{ marginTop: "10px", marginLeft: "38px" }}
                      >
                        {signalTypes.map((type) => (
                          <Link
                            key={type}
                            href={`/formation?type=${type}`}
                            className="badge"
                            style={{ textDecoration: "none" }}
                          >
                            {signalLabel(type)}
                          </Link>
                        ))}
                      </div>
                    )}

                    {signals.slice(0, 3).map((signal) => (
                      <div
                        key={signal.id}
                        style={{
                          marginTop: "10px",
                          marginLeft: "38px",
                          padding: "10px 12px",
                          borderLeft: "2px solid var(--line)",
                          background: "var(--bg-sunk)",
                          borderRadius: "0 6px 6px 0",
                        }}
                      >
                        <p style={{ fontSize: "13px", lineHeight: 1.5 }}>
                          {signal.evidence}
                        </p>
                        <p
                          className="label-mono"
                          style={{
                            marginTop: "5px",
                            fontSize: "9px",
                            color: "var(--sepia-2)",
                          }}
                        >
                          {signalLabel(signal.signal_type)} ·{" "}
                          {Math.round(signal.confidence * 100)}% confidence ·{" "}
                          observed{" "}
                          {new Date(signal.observed_at).toLocaleDateString()}
                          {normalizeExternalUrl(signal.source_url) ? (
                            <>
                              {" · "}
                              <a
                                href={normalizeExternalUrl(signal.source_url)!}
                                target="_blank"
                                rel="noopener"
                                className="inline-link"
                              >
                                source
                              </a>
                            </>
                          ) : null}
                        </p>
                      </div>
                    ))}
                  </li>
                );
              })}
            </ol>
          )}
        </div>
      </div>
    </div>
  );
}

import Link from "next/link";
import {
  BarRow,
  ChipRow,
  EmptyState,
  PageHead,
  Panel,
  UnavailableState,
} from "@/components/ui";
import {
  SECTOR_LABELS,
  fetchSectorBuilders,
  fetchSectorOverview,
  fetchSectorResearchers,
  sectorLabel,
} from "@/lib/queries";

export const dynamic = "force-dynamic";

const BUILDER_LIMIT = 12;
const RESEARCHER_LIMIT = 8;

function statLine(value: number): string {
  return value.toLocaleString();
}

export default async function SectorsPage({
  searchParams,
}: {
  searchParams: { sector?: string };
}) {
  const requested =
    typeof searchParams.sector === "string" &&
    SECTOR_LABELS[searchParams.sector]
      ? searchParams.sector
      : undefined;

  const overview = await fetchSectorOverview();

  if (requested) {
    const [builders, researchers] = await Promise.all([
      fetchSectorBuilders(requested, BUILDER_LIMIT),
      fetchSectorResearchers(requested, RESEARCHER_LIMIT),
    ]);
    const stat = overview.find((row) => row.sector === requested);
    const label = sectorLabel(requested);

    return (
      <div>
        <Link
          href="/sectors"
          className="eyebrow"
          style={{ color: "var(--sepia)" }}
        >
          ← All sectors
        </Link>
        <PageHead
          eyebrow="Companies"
          title={label}
          description={
            stat
              ? `${stat.builders.toLocaleString()} builders in this sector · ${stat.with_formation.toLocaleString()} with formation evidence · ${stat.companies.toLocaleString()} named companies · ${stat.founders.toLocaleString()} with founder signals. Formation score ranks public company-building evidence: founder language, affiliations, products, teams, and medals.`
              : "Sector analytics classify builders from their formation companies, bios, projects, and research topics."
          }
          actions={
            <Link
              href={`/search?sector=${requested}&sort=formation`}
              className="btn"
            >
              Open in search
            </Link>
          }
        />

        <div style={{ marginBottom: "16px" }}>
          <ChipRow
            chips={overview.slice(0, 8).map((row) => ({
              label: sectorLabel(row.sector),
              href: `/sectors?sector=${row.sector}`,
              active: row.sector === requested,
            }))}
          />
        </div>

        <div className="panel">
          <div className="panel-head">
            <p className="label-mono" style={{ fontSize: "10.5px" }}>
              Top company-builders · ranked by formation score
            </p>
            <span
              className="num"
              style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
            >
              {stat ? `${stat.with_formation.toLocaleString()} with evidence` : ""}
            </span>
          </div>
          <div className="panel-body-flush">
            {builders.length === 0 ? (
              <EmptyState
                title={`No builder with formation evidence is classified in ${label} yet.`}
                hint="Sectors come from the analysis run over stored evidence; this one may only hold researchers so far."
              />
            ) : (
              <ol style={{ listStyle: "none", margin: 0, padding: 0 }}>
                {builders.map((builder, index) => {
                  const meta = [
                    builder.university,
                    builder.location,
                    builder.github_username
                      ? `@${builder.github_username}`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(" · ");
                  return (
                    <li
                      key={builder.id}
                      style={{
                        borderBottom: "1px solid var(--line-soft)",
                        padding: "14px 16px",
                      }}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div style={{ minWidth: 0 }}>
                          <div className="flex items-center gap-3">
                            <span
                              className="num"
                              style={{
                                fontSize: "15px",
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
                                style={{ fontSize: "14.5px" }}
                              >
                                {builder.name || builder.github_username}
                              </Link>
                              <p
                                style={{
                                  marginTop: "2px",
                                  fontSize: "11.5px",
                                  color: "var(--sepia-2)",
                                }}
                              >
                                {meta}
                              </p>
                            </div>
                          </div>
                          {builder.formation_company && (
                            <p
                              style={{
                                marginTop: "6px",
                                marginLeft: "38px",
                                fontSize: "12px",
                                color: "var(--ink-2)",
                              }}
                            >
                              {[builder.formation_role, builder.formation_company]
                                .filter(Boolean)
                                .join(" at ")}
                            </p>
                          )}
                        </div>
                        <span
                          className="num"
                          style={{
                            color: "var(--guild)",
                            fontSize: "17px",
                            flexShrink: 0,
                          }}
                        >
                          {Number(
                            builder.company_formation_score || 0
                          ).toFixed(0)}
                        </span>
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
          </div>
        </div>

        <div className="panel" style={{ marginTop: "16px" }}>
          <div className="panel-head">
            <p className="label-mono" style={{ fontSize: "10.5px" }}>
              Researchers & medalists to watch · no formation evidence yet
            </p>
            <span
              className="num"
              style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
            >
              ranked by builder score
            </span>
          </div>
          <div className="panel-body-flush">
            {researchers.length === 0 ? (
              <EmptyState
                title={`Everyone classified in ${label} has formation evidence.`}
                hint="This list surfaces the pre-company population: researchers and imported olympiad medalists awaiting enrichment."
              />
            ) : (
              <ol style={{ listStyle: "none", margin: 0, padding: 0 }}>
                {researchers.map((person, index) => {
                  const meta = [
                    person.university,
                    person.location,
                    person.github_username
                      ? `@${person.github_username}`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(" · ");
                  return (
                    <li
                      key={person.id}
                      style={{
                        borderBottom: "1px solid var(--line-soft)",
                        padding: "12px 16px",
                      }}
                    >
                      <div className="flex items-center gap-3">
                        <span
                          className="num"
                          style={{
                            fontSize: "14px",
                            color: "var(--sepia-2)",
                            minWidth: "26px",
                          }}
                        >
                          {index + 1}
                        </span>
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <Link
                            href={`/builders/${person.id}`}
                            className="row-link"
                            style={{ fontSize: "13.5px" }}
                          >
                            {person.name || person.github_username}
                          </Link>
                          <p
                            style={{
                              marginTop: "2px",
                              fontSize: "11px",
                              color: "var(--sepia-2)",
                            }}
                          >
                            {meta}
                          </p>
                        </div>
                        <span
                          className="num"
                          style={{
                            color: "var(--sepia)",
                            fontSize: "15px",
                            flexShrink: 0,
                          }}
                        >
                          {Number(person.builder_score || 0).toFixed(0)}
                        </span>
                      </div>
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

  // Overview mode: every sector with formation signal mass.
  const maxSum = Math.max(0, ...overview.map((row) => row.sum_formation));

  return (
    <div>
      <PageHead
        eyebrow="Companies"
        title="Sectors"
        description="Where builders and prospected people cluster, divided by what they are building: formation companies, bios, projects, and research topics. Company-builders carry formation evidence; researchers and imported olympiad medalists are classified from what they work on and rank in the watch lists."
        actions={
          <Link href="/formation" className="btn">
            Formation signals
          </Link>
        }
      />

      {overview.length === 0 ? (
        <UnavailableState label="Sector analytics" />
      ) : (
        <>
          <Panel
            title="Formation signal by sector"
            meta={`${statLine(
              overview.reduce((sum, row) => sum + row.builders, 0)
            )} classified builders across ${overview.length} sectors`}
          >
            <div className="space-y-3">
              {overview.slice(0, 10).map((row) => (
                <BarRow
                  key={row.sector}
                  label={sectorLabel(row.sector)}
                  value={row.sum_formation}
                  max={maxSum}
                  suffix={` · ${row.with_formation.toLocaleString()}/${row.builders.toLocaleString()} builders`}
                />
              ))}
            </div>
          </Panel>

          <div className="panel" style={{ marginTop: "16px" }}>
            <div className="panel-head">
              <p className="label-mono" style={{ fontSize: "10.5px" }}>
                Ranked by total formation score
              </p>
              <span
                className="num"
                style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
              >
                {overview.length} sectors
              </span>
            </div>
            <div className="panel-body-flush">
              <div
                className="grid"
                style={{
                  gridTemplateColumns:
                    "28px minmax(120px, 1.4fr) repeat(5, minmax(56px, 1fr))",
                  gap: "8px",
                  padding: "10px 16px",
                  borderBottom: "1px solid var(--line)",
                  fontSize: "10px",
                }}
              >
                <span className="label-mono">#</span>
                <span className="label-mono">Sector</span>
                <span className="label-mono">Builders</span>
                <span className="label-mono">w/ formation</span>
                <span className="label-mono">Σ formation</span>
                <span className="label-mono">mean</span>
                <span className="label-mono">Founders</span>
              </div>
              {overview.map((row, index) => (
                <Link
                  key={row.sector}
                  href={`/sectors?sector=${row.sector}`}
                  className="row-link"
                  style={{
                    display: "grid",
                    gridTemplateColumns:
                      "28px minmax(120px, 1.4fr) repeat(5, minmax(56px, 1fr))",
                    gap: "8px",
                    padding: "12px 16px",
                    borderBottom: "1px solid var(--line-soft)",
                    alignItems: "baseline",
                  }}
                >
                  <span className="num" style={{ color: "var(--sepia-2)" }}>
                    {index + 1}
                  </span>
                  <span style={{ fontSize: "13.5px" }}>
                    {sectorLabel(row.sector)}
                  </span>
                  <span className="num" style={{ fontSize: "12.5px" }}>
                    {row.builders.toLocaleString()}
                  </span>
                  <span className="num" style={{ fontSize: "12.5px" }}>
                    {row.with_formation.toLocaleString()}
                  </span>
                  <span
                    className="num"
                    style={{ fontSize: "12.5px", color: "var(--guild)" }}
                  >
                    {row.sum_formation.toLocaleString()}
                  </span>
                  <span className="num" style={{ fontSize: "12.5px" }}>
                    {row.mean_formation.toFixed(1)}
                  </span>
                  <span className="num" style={{ fontSize: "12.5px" }}>
                    {row.founders.toLocaleString()}
                  </span>
                </Link>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

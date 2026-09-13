import Link from "next/link";
import { PageHead, Panel, EmptyState, BarRow } from "@/components/ui";
import { fetchTopPapers, fetchPaperFieldStats } from "@/lib/queries";

export const revalidate = 300;

export default async function PapersPage() {
  const [papers, fieldStats] = await Promise.all([
    fetchTopPapers(100, 2020),
    fetchPaperFieldStats(),
  ]);

  const maxFieldCount = Math.max(...fieldStats.map((f) => f.paper_count), 1);

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Formative Papers"
        description="Papers ranked by importance — combining influential citation count (how many papers substantively build on this work), citation velocity, and venue prestige. Data from Semantic Scholar."
      />

      {papers.length === 0 ? (
        <EmptyState
          title="No papers ranked yet."
          hint="Papers are collected and scored during Semantic Scholar scraper runs. Trigger a manual run from GitHub Actions to populate this page."
        />
      ) : (
        <div className="flex flex-col" style={{ gap: "24px" }}>
          {/* Field stats */}
          {fieldStats.length > 0 && (
            <Panel title="Fields of Study" meta={`${fieldStats.length} fields`}>
              <div className="flex flex-col" style={{ gap: "10px" }}>
                {fieldStats.slice(0, 8).map((stat) => (
                  <BarRow
                    key={stat.field}
                    label={stat.field}
                    value={stat.paper_count}
                    max={maxFieldCount}
                    suffix={` papers · avg ${stat.avg_importance}`}
                  />
                ))}
              </div>
            </Panel>
          )}

          {/* Ranked papers table */}
          <div className="panel">
            <div className="panel-head">
              <p className="label-mono" style={{ fontSize: "10.5px" }}>
                Top Papers by Importance
              </p>
              <span
                className="num"
                style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
              >
                {papers.length} papers
              </span>
            </div>
            <div className="panel-body-flush">
              <div style={{ overflowX: "auto" }}>
                <table className="dtable">
                  <thead>
                    <tr>
                      <th style={{ width: "48px" }}>#</th>
                      <th>Paper</th>
                      <th style={{ width: "100px" }}>Year</th>
                      <th style={{ width: "140px" }}>Venue</th>
                      <th style={{ width: "80px" }}>Citations</th>
                      <th style={{ width: "80px" }}>Influential</th>
                      <th style={{ width: "80px" }}>Score</th>
                      <th>Authors</th>
                    </tr>
                  </thead>
                  <tbody>
                    {papers.map((paper, idx) => (
                      <tr key={paper.id}>
                        <td className="rank">{idx + 1}</td>
                        <td style={{ minWidth: "200px" }}>
                          {paper.s2_url || paper.doi ? (
                            <a
                              href={
                                paper.s2_url || `https://doi.org/${paper.doi}`
                              }
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-link"
                              style={{ fontSize: "14px", fontWeight: 400 }}
                            >
                              {paper.title}
                            </a>
                          ) : (
                            <span style={{ fontSize: "14px" }}>{paper.title}</span>
                          )}
                          {paper.is_open_access && (
                            <span
                              className="badge"
                              style={{ marginLeft: "6px", fontSize: "10px" }}
                            >
                              OA
                            </span>
                          )}
                        </td>
                        <td style={{ color: "var(--sepia-2)", fontSize: "13px" }}>
                          {paper.year || "—"}
                        </td>
                        <td
                          style={{
                            color: "var(--sepia)",
                            fontSize: "12px",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                            maxWidth: "140px",
                          }}
                          title={paper.venue || undefined}
                        >
                          {paper.venue || "—"}
                        </td>
                        <td>
                          <span className="num" style={{ fontSize: "14px" }}>
                            {paper.citation_count.toLocaleString()}
                          </span>
                        </td>
                        <td>
                          {paper.influential_citation_count > 0 ? (
                            <span
                              className="num"
                              style={{ fontSize: "14px", fontWeight: 500, color: "var(--ink)" }}
                            >
                              {paper.influential_citation_count}
                            </span>
                          ) : (
                            <span style={{ color: "var(--sepia-3)" }}>—</span>
                          )}
                        </td>
                        <td>
                          <span
                            className="num"
                            style={{
                              fontSize: "16px",
                              fontWeight: 500,
                              color:
                                paper.importance_score >= 50
                                  ? "var(--ink)"
                                  : "var(--sepia)",
                            }}
                          >
                            {paper.importance_score.toFixed(1)}
                          </span>
                        </td>
                        <td
                          style={{
                            fontSize: "12px",
                            color: "var(--sepia-2)",
                            maxWidth: "200px",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {paper.authors
                            .slice(0, 3)
                            .map((a) => a.name)
                            .join(", ")}
                          {paper.authors.length > 3 &&
                            ` +${paper.authors.length - 3}`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

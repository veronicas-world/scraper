import { PageHead, Panel, EmptyState, BarRow } from "@/components/ui";
import { Pagination } from "@/components/Pagination";
import { PaperFilterBar } from "@/components/PaperFilterBar";
import {
  fetchPapers,
  fetchPaperFieldStats,
  type PaperFilters,
} from "@/lib/queries";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 25;

export default async function PapersPage({
  searchParams,
}: {
  searchParams: PaperFilters;
}) {
  const [{ papers, count, page }, fieldStats] = await Promise.all([
    fetchPapers(searchParams, PAGE_SIZE),
    fetchPaperFieldStats(),
  ]);

  const totalPages = Math.max(1, Math.ceil(count / PAGE_SIZE));
  const maxFieldCount = Math.max(
    ...(fieldStats ?? []).map((f) => f.paper_count),
    1
  );

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Papers"
        description="Search the full research corpus by title, author, field, venue, year, and citations, then rank it by citations, importance score, or recency. Importance scoring combines influential citations, citation velocity, and venue prestige."
      />

      <PaperFilterBar filters={searchParams} matches={count} />

      {papers.length === 0 ? (
        <EmptyState
          title="No papers match these filters."
          hint="Try clearing a filter or searching a different title or author name."
        />
      ) : (
        <div className="flex flex-col" style={{ gap: "24px" }}>
          {/* Field stats */}
          {fieldStats !== null && fieldStats.length > 0 && (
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
                Papers
              </p>
              <span
                className="num"
                style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
              >
                {count.toLocaleString()} papers · page{" "}
                {page.toLocaleString()} of {totalPages.toLocaleString()}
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
                        <td className="rank">
                          {(page - 1) * PAGE_SIZE + idx + 1}
                        </td>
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

          <Pagination
            basePath="/papers"
            filters={searchParams}
            page={page}
            totalPages={totalPages}
          />
        </div>
      )}
    </div>
  );
}

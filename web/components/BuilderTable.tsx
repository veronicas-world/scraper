import Link from "next/link";
import { Builder } from "@/lib/supabase";
import { formatMoney } from "@/lib/queries";
import { EmptyState, TagBadges } from "@/components/ui";

export function BuilderTable({
  builders,
  rankOffset = 0,
  showRank = true,
}: {
  builders: Builder[];
  rankOffset?: number;
  showRank?: boolean;
}) {
  if (builders.length === 0) {
    return (
      <EmptyState
        title="No builders match these filters."
        hint="Try widening the score range or clearing the search term."
      />
    );
  }

  return (
    <div style={{ overflowX: "auto" }}>
      <table className="dtable">
        <thead>
          <tr>
            {showRank && <th style={{ width: "56px" }}>#</th>}
            <th>Builder</th>
            <th>University</th>
            <th>Research</th>
            <th style={{ width: "90px" }}>Score</th>
            <th>Programs</th>
            <th>Evidence</th>
            <th>GitHub</th>
            <th>Sources</th>
          </tr>
        </thead>
        <tbody>
          {builders.map((builder, idx) => (
            <tr key={builder.id}>
              {showRank && (
                <td className="rank">{rankOffset + idx + 1}</td>
              )}
              <td>
                <Link
                  href={`/builders/${builder.id}`}
                  className="inline-link"
                  style={{ fontSize: "14.5px", fontWeight: 400 }}
                >
                  {builder.name || builder.github_username || "Unknown"}
                </Link>
                {builder.github_username && (
                  <div
                    style={{
                      fontSize: "11.5px",
                      marginTop: "3px",
                      color: "var(--sepia-2)",
                    }}
                  >
                    @{builder.github_username}
                  </div>
                )}
              </td>
              <td
                style={{
                  color: "var(--ink-3)",
                  maxWidth: "220px",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
                title={builder.university || undefined}
              >
                {builder.university ? (
                  builder.university
                ) : (
                  <span style={{ color: "var(--sepia-3)" }}>—</span>
                )}
              </td>
              <td style={{ minWidth: "170px" }}>
                {(builder.research_topics || []).length > 0 ? (
                  <div className="flex flex-wrap gap-1">
                    {builder.research_topics.slice(0, 2).map((topic) => (
                      <span key={topic} className="badge">
                        {topic.replace(/-/g, " ")}
                      </span>
                    ))}
                  </div>
                ) : (
                  <span style={{ color: "var(--sepia-3)" }}>—</span>
                )}
                {builder.paper_count > 0 && (
                  <div
                    className="num"
                    style={{ fontSize: "11px", color: "var(--sepia-2)", marginTop: "4px" }}
                  >
                    {builder.paper_count} papers · {builder.total_citations.toLocaleString()} citations
                  </div>
                )}
                {builder.grant_count > 0 && (
                  <div
                    className="num"
                    style={{ fontSize: "11px", color: "var(--guild)", marginTop: "3px" }}
                  >
                    {builder.grant_count} grant{builder.grant_count !== 1 ? "s" : ""}
                    {builder.funding_total > 0 &&
                      ` · ${formatMoney(builder.funding_total)}`}
                    {builder.patent_count > 0 &&
                      ` · ${builder.patent_count} patent${builder.patent_count !== 1 ? "s" : ""}`}
                  </div>
                )}
              </td>
              <td>
                {builder.company_formation_score > 0 && (
                  <div
                    className="num"
                    style={{ fontSize: "11px", color: "var(--guild)", marginTop: "3px" }}
                  >
                    {builder.company_formation_score.toFixed(0)} formation signal score
                    {builder.formation_company
                      ? ` · ${builder.formation_company}`
                      : ""}
                  </div>
                )}
                <span
                  className="num"
                  style={{ fontSize: "17px", fontWeight: 400 }}
                >
                  {builder.builder_score.toFixed(1)}
                </span>
              </td>
              <td>
                <TagBadges tags={builder.tags || []} />
              </td>
              <td
                style={{
                  fontSize: "11.5px",
                  color: "var(--sepia)",
                  lineHeight: 1.5,
                  maxWidth: "220px",
                }}
              >
                <div>
                  {(builder.highlights || []).length > 0
                    ? builder.highlights.slice(0, 2).join(" · ")
                    : <span style={{ color: "var(--sepia-3)" }}>—</span>}
                </div>
                {builder.needs_reverification && (
                  <span
                    className="badge"
                    style={{ marginTop: "5px", color: "var(--drf)" }}
                  >
                    Needs re-verification
                  </span>
                )}
                {builder.graduation_flag === "possibly_graduated" && (
                  <span
                    className="badge"
                    style={{ marginTop: "5px", color: "var(--sepia)" }}
                  >
                    Possibly graduated
                  </span>
                )}
              </td>
              <td style={{ color: "var(--sepia)", fontSize: "13px" }}>
                {builder.github_followers > 0 ? (
                  <span className="num">
                    {builder.github_followers.toLocaleString()} followers
                  </span>
                ) : (
                  <span style={{ color: "var(--sepia-3)" }}>—</span>
                )}
              </td>
              <td>
                <div className="flex flex-wrap gap-1">
                  {(builder.source_platforms || []).map((src) => (
                    <span key={src} className="badge">
                      {src.replace(/_/g, " ")}
                    </span>
                  ))}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

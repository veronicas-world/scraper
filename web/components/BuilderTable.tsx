"use client";

import Link from "next/link";
import { Builder } from "@/lib/supabase";

export function BuilderTable({ builders }: { builders: Builder[] }) {
  if (builders.length === 0) {
    return (
      <div className="text-center" style={{ padding: "80px 0" }}>
        <p className="text-sepia" style={{ fontSize: "18px", fontWeight: 300 }}>
          No builders found.
        </p>
        <p className="text-sepia-2" style={{ fontSize: "14px", marginTop: "8px" }}>
          Try adjusting your filters or search query.
        </p>
      </div>
    );
  }

  return (
    <div style={{ borderTop: "1px solid var(--line)" }}>
      <table className="w-full" style={{ borderCollapse: "collapse" }}>
        <thead>
          <tr style={{ borderBottom: "1px solid var(--line)" }}>
            {["#", "Builder", "University", "Score", "Tags", "GitHub", "Sources"].map((h) => (
              <th
                key={h}
                className="label-mono text-sepia"
                style={{
                  textAlign: "left",
                  padding: "14px 12px",
                  fontWeight: 500,
                  fontSize: "10.5px",
                  letterSpacing: "0.12em",
                }}
              >
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {builders.map((builder, idx) => (
            <tr
              key={builder.id}
              className="row-link"
              style={{ borderBottom: "1px solid var(--line-soft)" }}
            >
              <td className="text-sepia-2" style={{ padding: "18px 12px", fontSize: "13px", fontWeight: 300 }}>
                {idx + 1}
              </td>
              <td style={{ padding: "18px 12px" }}>
                <Link
                  href={`/builders/${builder.id}`}
                  className="text-ink hover:text-ink transition-colors"
                  style={{ fontSize: "15px", fontWeight: 400, borderBottom: "1px solid transparent" }}
                >
                  {builder.name || builder.github_username || "Unknown"}
                </Link>
                {builder.github_username && (
                  <div className="text-sepia-2" style={{ fontSize: "12px", marginTop: "2px" }}>
                    {builder.github_username}
                  </div>
                )}
              </td>
              <td className="text-ink-3" style={{ padding: "18px 12px", fontSize: "14px", fontWeight: 300 }}>
                {builder.university ? (
                  builder.university.length > 30 ? builder.university.slice(0, 30) + "…" : builder.university
                ) : (
                  <span className="text-sepia-3">—</span>
                )}
              </td>
              <td style={{ padding: "18px 12px" }}>
                <span className="text-ink" style={{ fontSize: "18px", fontWeight: 400 }}>
                  {builder.builder_score.toFixed(1)}
                </span>
              </td>
              <td style={{ padding: "18px 12px" }}>
                <div className="flex flex-wrap gap-1">
                  {builder.tags.map((tag) => (
                    <span
                      key={tag}
                      className="label-mono"
                      style={{
                        border: "1px solid var(--line)",
                        borderRadius: "100px",
                        padding: "3px 10px",
                        fontSize: "9.5px",
                        color: "var(--sepia)",
                      }}
                    >
                      {tag === "guild_candidate" ? "Guild" : tag === "investment_candidate" ? "Invest" : tag}
                    </span>
                  ))}
                </div>
                {(builder.highlights || []).length > 0 && (
                  <div className="text-sepia-2" style={{ fontSize: "10px", marginTop: "7px", lineHeight: 1.4 }}>
                    {builder.highlights.slice(0, 2).join(" · ")}
                  </div>
                )}
              </td>
              <td className="text-sepia" style={{ padding: "18px 12px", fontSize: "13px", fontWeight: 300 }}>
                {builder.github_followers > 0 ? (
                  <span>{builder.github_followers.toLocaleString()} followers</span>
                ) : (
                  <span className="text-sepia-3">—</span>
                )}
              </td>
              <td style={{ padding: "18px 12px" }}>
                <div className="flex flex-wrap gap-1">
                  {builder.source_platforms.map((src) => (
                    <span
                      key={src}
                      className="label-mono text-sepia-2"
                      style={{ fontSize: "9.5px" }}
                    >
                      {src}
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

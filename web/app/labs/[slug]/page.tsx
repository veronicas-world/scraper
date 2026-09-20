import Link from "next/link";
import { notFound } from "next/navigation";
import { PageHead, Panel, EmptyState, TagBadges } from "@/components/ui";
import {
  fetchLabBySlug,
  fetchLabMembers,
  fetchLabSpinouts,
} from "@/lib/queries";
import { normalizeExternalUrl } from "@/lib/urls";
import { Builder } from "@/lib/supabase";
import { supabase } from "@/lib/supabase";

export const revalidate = 300;

export default async function LabDetailPage({
  params,
}: {
  params: { slug: string };
}) {
  const lab = await fetchLabBySlug(params.slug);
  if (!lab) notFound();

  const [members, spinouts] = await Promise.all([
    fetchLabMembers(lab.id),
    fetchLabSpinouts(lab.id),
  ]);

  // Fetch linked builder profiles for members that have builder_id
  const builderIds = members.map((m) => m.builder_id).filter(Boolean) as string[];
  let buildersById: Record<string, Builder> = {};
  if (builderIds.length > 0) {
    try {
      const { data } = await supabase
        .from("builders")
        .select("*")
        .in("id", builderIds);
      if (data) {
        for (const b of data as Builder[]) {
          buildersById[b.id] = b;
        }
      }
    } catch (e) {
      console.error("Failed to fetch linked builders:", e);
    }
  }

  const currentMembers = members.filter((m) => m.is_current);
  const alumniMembers = members.filter((m) => !m.is_current);

  return (
    <div>
      <PageHead
        eyebrow={lab.university}
        title={lab.name}
        description={lab.description || undefined}
        actions={
          normalizeExternalUrl(lab.website_url) ? (
            <a
              href={normalizeExternalUrl(lab.website_url)!}
              target="_blank"
              rel="noopener noreferrer"
              className="btn"
              style={{ fontSize: "13px" }}
            >
              Lab website →
            </a>
          ) : undefined
        }
      />

      <div className="flex flex-wrap gap-2" style={{ marginBottom: "24px" }}>
        {lab.focus_areas.map((area) => (
          <span key={area} className="badge">{area}</span>
        ))}
        {lab.department && (
          <span style={{ fontSize: "13px", color: "var(--sepia-2)", alignSelf: "center" }}>
            {lab.department}
          </span>
        )}
      </div>

      <div className="flex flex-col" style={{ gap: "24px" }}>
        {/* Spinouts */}
        {spinouts.length > 0 && (
          <Panel title="Notable Spinouts" meta={`${spinouts.length} companies`}>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {spinouts.map((spinout) => (
                <div key={spinout.id} className="spinout-card">
                  <div className="flex items-baseline justify-between" style={{ gap: "8px" }}>
                    <p style={{ fontSize: "15px", fontWeight: 500, color: "var(--ink)" }}>
                      {spinout.name}
                    </p>
                    {spinout.year_founded && (
                      <span className="num" style={{ fontSize: "12px", color: "var(--sepia-2)" }}>
                        {spinout.year_founded}
                      </span>
                    )}
                  </div>
                  {spinout.description && (
                    <p style={{ fontSize: "13px", marginTop: "6px", color: "var(--sepia)", lineHeight: 1.5 }}>
                      {spinout.description}
                    </p>
                  )}
                  {spinout.founders.length > 0 && (
                    <p style={{ fontSize: "12px", marginTop: "8px", color: "var(--sepia-2)" }}>
                      Founded by {spinout.founders.join(", ")}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </Panel>
        )}

        {/* Current members */}
        <Panel
          title="Lab Members"
          meta={`${currentMembers.length} current${alumniMembers.length > 0 ? ` · ${alumniMembers.length} alumni` : ""}`}
          flush
        >
          {members.length === 0 ? (
            <div className="panel-body">
              <EmptyState
                title="No members tracked yet."
                hint="Run the lab roster collector to populate members from Semantic Scholar."
              />
            </div>
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table className="dtable">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Role</th>
                    <th>Years</th>
                    <th>Score</th>
                    <th>Programs</th>
                    <th>Profile</th>
                  </tr>
                </thead>
                <tbody>
                  {currentMembers.map((member) => {
                    const builder = member.builder_id
                      ? buildersById[member.builder_id]
                      : null;
                    return (
                      <tr key={member.id}>
                        <td style={{ fontWeight: 500, color: "var(--ink)" }}>
                          {member.name}
                        </td>
                        <td style={{ color: "var(--sepia)", fontSize: "13px" }}>
                          {member.role || "—"}
                        </td>
                        <td style={{ color: "var(--sepia-2)", fontSize: "12px" }}>
                          {member.start_year || "—"}
                          {member.end_year ? `–${member.end_year}` : "–present"}
                        </td>
                        <td>
                          {builder ? (
                            <span className="num" style={{ fontSize: "15px" }}>
                              {builder.builder_score.toFixed(1)}
                            </span>
                          ) : (
                            <span style={{ color: "var(--sepia-3)" }}>—</span>
                          )}
                        </td>
                        <td>
                          {builder ? (
                            <TagBadges tags={builder.tags || []} />
                          ) : (
                            <span style={{ color: "var(--sepia-3)" }}>—</span>
                          )}
                        </td>
                        <td>
                          {builder ? (
                            <Link
                              href={`/builders/${builder.id}`}
                              className="inline-link"
                              style={{ fontSize: "13px" }}
                            >
                              View profile →
                            </Link>
                          ) : (
                            <span style={{ color: "var(--sepia-3)" }}>—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {alumniMembers.map((member) => {
                    const builder = member.builder_id
                      ? buildersById[member.builder_id]
                      : null;
                    return (
                      <tr key={member.id} style={{ opacity: 0.6 }}>
                        <td style={{ fontWeight: 500, color: "var(--ink)" }}>
                          {member.name}
                        </td>
                        <td style={{ color: "var(--sepia)", fontSize: "13px" }}>
                          {member.role || "Alumni"}
                        </td>
                        <td style={{ color: "var(--sepia-2)", fontSize: "12px" }}>
                          {member.start_year || "—"}
                          {member.end_year ? `–${member.end_year}` : ""}
                        </td>
                        <td>
                          {builder ? (
                            <span className="num" style={{ fontSize: "15px" }}>
                              {builder.builder_score.toFixed(1)}
                            </span>
                          ) : (
                            <span style={{ color: "var(--sepia-3)" }}>—</span>
                          )}
                        </td>
                        <td>
                          {builder ? (
                            <TagBadges tags={builder.tags || []} />
                          ) : (
                            <span style={{ color: "var(--sepia-3)" }}>—</span>
                          )}
                        </td>
                        <td>
                          {builder ? (
                            <Link
                              href={`/builders/${builder.id}`}
                              className="inline-link"
                              style={{ fontSize: "13px" }}
                            >
                              View profile →
                            </Link>
                          ) : (
                            <span style={{ color: "var(--sepia-3)" }}>—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}

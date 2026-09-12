import Link from "next/link";
import { PageHead, Panel, EmptyState } from "@/components/ui";
import { fetchLabsOverview, type LabOverview } from "@/lib/queries";

export const revalidate = 300;

export default async function LabsPage() {
  const labs = await fetchLabsOverview();

  // Group by university
  const byUniversity = new Map<string, LabOverview[]>();
  for (const lab of labs) {
    const group = byUniversity.get(lab.university) || [];
    group.push(lab);
    byUniversity.set(lab.university, group);
  }

  const totalSpinouts = labs.reduce((sum, l) => sum + l.spinout_count, 0);
  const totalMembers = labs.reduce((sum, l) => sum + l.member_count, 0);

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Top Research Labs"
        description={`${labs.length} labs across ${byUniversity.size} universities, tracking ${totalSpinouts} notable spinout companies and ${totalMembers} affiliated researchers. These are the labs where the next generation of frontier AI and robotics companies are being built.`}
      />

      {labs.length === 0 ? (
        <EmptyState
          title="No labs loaded yet."
          hint="Lab data is seeded via migration 005. Run the lab roster collector to populate members."
        />
      ) : (
        <div className="flex flex-col" style={{ gap: "24px" }}>
          {Array.from(byUniversity.entries()).map(([university, uniLabs]) => (
            <Panel
              key={university}
              title={university}
              meta={`${uniLabs.length} lab${uniLabs.length > 1 ? "s" : ""}`}
            >
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {uniLabs.map((lab) => (
                  <Link
                    key={lab.id}
                    href={`/labs/${lab.slug}`}
                    className="lab-card"
                  >
                    <div className="flex items-start justify-between" style={{ gap: "12px" }}>
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <p style={{ fontSize: "16px", fontWeight: 500, color: "var(--ink)" }}>
                          {lab.name}
                        </p>
                        {lab.description && (
                          <p
                            style={{
                              fontSize: "13px",
                              marginTop: "6px",
                              color: "var(--sepia-2)",
                              lineHeight: 1.5,
                              display: "-webkit-box",
                              WebkitLineClamp: 3,
                              WebkitBoxOrient: "vertical",
                              overflow: "hidden",
                            }}
                          >
                            {lab.description}
                          </p>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap gap-1" style={{ marginTop: "10px" }}>
                      {lab.focus_areas.slice(0, 4).map((area) => (
                        <span key={area} className="badge">{area}</span>
                      ))}
                    </div>

                    <div
                      className="flex items-center"
                      style={{ gap: "16px", marginTop: "12px", fontSize: "12px", color: "var(--sepia)" }}
                    >
                      {lab.spinout_count > 0 && (
                        <span className="num">
                          {lab.spinout_count} spinout{lab.spinout_count > 1 ? "s" : ""}
                        </span>
                      )}
                      {lab.member_count > 0 && (
                        <span className="num">
                          {lab.member_count} member{lab.member_count > 1 ? "s" : ""}
                        </span>
                      )}
                    </div>
                  </Link>
                ))}
              </div>
            </Panel>
          ))}
        </div>
      )}
    </div>
  );
}

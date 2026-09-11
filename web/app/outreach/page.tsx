import { supabase, Outreach, Builder } from "@/lib/supabase";
import Link from "next/link";

export const revalidate = 60;

export default async function OutreachPage() {
  let outreachRecords: any[] = [];

  try {
    const { data, error } = await supabase
      .from("outreach")
      .select("*, builders:builder_id(*)")
      .order("created_at", { ascending: false })
      .limit(100);
    if (error) throw error;
    outreachRecords = data || [];
  } catch (e) {
    console.error("Failed to fetch outreach records:", e);
  }

  return (
    <div className="space-y-10">
      <div style={{ borderBottom: "1px solid var(--line)", paddingBottom: "40px" }}>
        <p className="label-mono text-sepia" style={{ marginBottom: "12px" }}>Discovery Platform</p>
        <h1 className="text-ink" style={{ fontWeight: 300, fontSize: "clamp(30px, 4.6vw, 52px)", lineHeight: 1.05, letterSpacing: "-0.02em", margin: 0 }}>
          Outreach Tracker
        </h1>
        <p className="text-sepia" style={{ fontSize: "17px", fontWeight: 300, lineHeight: 1.62, marginTop: "16px" }}>
          Track contact attempts for Guild recruiting and DRF investment scouting.
        </p>
      </div>

      {outreachRecords.length === 0 ? (
        <div className="text-center" style={{ padding: "80px 0" }}>
          <p className="text-sepia" style={{ fontSize: "18px", fontWeight: 300 }}>No outreach logged yet.</p>
          <p className="text-sepia-2" style={{ fontSize: "14px", marginTop: "8px" }}>
            Visit a builder profile to log your first outreach attempt.
          </p>
        </div>
      ) : (
        <div style={{ borderTop: "1px solid var(--line)" }}>
          {outreachRecords.map((record) => {
            const builder = record.builders as unknown as Builder;
            return (
              <div
                key={record.id}
                className="row-link"
                style={{ borderBottom: "1px solid var(--line-soft)", padding: "22px 0" }}
              >
                <div className="flex items-start justify-between">
                  <div>
                    <Link
                      href={`/builders/${record.builder_id}`}
                      className="text-ink hover:text-ink"
                      style={{ fontSize: "16px", fontWeight: 400, borderBottom: "1px solid transparent" }}
                    >
                      {builder?.name || builder?.github_username || "Unknown Builder"}
                    </Link>
                    {builder?.university && (
                      <p className="text-sepia" style={{ fontSize: "13px", marginTop: "4px" }}>{builder.university}</p>
                    )}
                    {record.notes && (
                      <p className="text-ink-3" style={{ fontSize: "14px", fontWeight: 300, lineHeight: 1.5, marginTop: "8px" }}>{record.notes}</p>
                    )}
                    <div className="flex gap-4 mt-3">
                      <span className="label-mono text-sepia" style={{ fontSize: "10px" }}>{record.status}</span>
                      <span className="label-mono text-sepia-2" style={{ fontSize: "10px" }}>{record.context}</span>
                      {record.contacted_by && <span className="label-mono text-sepia-2" style={{ fontSize: "10px" }}>by {record.contacted_by}</span>}
                    </div>
                  </div>
                  <span className="label-mono text-sepia-2" style={{ fontSize: "10px" }}>
                    {new Date(record.created_at).toLocaleDateString()}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

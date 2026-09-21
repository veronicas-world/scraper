import Link from "next/link";
import { supabase, Builder } from "@/lib/supabase";
import { fetchOutreachFunnel } from "@/lib/queries";
import { EmptyState, MetricTile, PageHead } from "@/components/ui";

export const dynamic = "force-dynamic";

interface OutreachRow {
  id: string;
  builder_id: string;
  status: string;
  context: string | null;
  notes: string | null;
  contacted_by: string | null;
  created_at: string;
  builders: Builder | null;
}

export default async function OutreachPage({
  searchParams,
}: {
  searchParams: { context?: string; status?: string };
}) {
  let records: OutreachRow[] = [];

  try {
    let query = supabase
      .from("outreach")
      .select("*, builders:builder_id(*)")
      .order("created_at", { ascending: false })
      .limit(200);
    if (searchParams.context) query = query.eq("context", searchParams.context);
    if (searchParams.status) query = query.eq("status", searchParams.status);
    const { data, error } = await query;
    if (error) throw error;
    records = (data || []) as unknown as OutreachRow[];
  } catch (e) {
    console.error("Failed to fetch outreach records:", e);
  }

  const funnel = await fetchOutreachFunnel();
  const funnelRows = funnel ?? [];
  const total = funnelRows.reduce((sum, row) => sum + row.records, 0);
  const guildTotal = funnelRows
    .filter((row) => row.context === "guild")
    .reduce((sum, row) => sum + row.records, 0);
  const drfTotal = funnelRows
    .filter((row) => row.context === "drf")
    .reduce((sum, row) => sum + row.records, 0);
  const responded = funnelRows
    .filter((row) =>
      ["responded", "meeting_scheduled", "accepted"].includes(row.status)
    )
    .reduce((sum, row) => sum + row.records, 0);

  const contextChips = [
    { label: "All", value: "" },
    { label: "Guild", value: "guild" },
    { label: "DRF", value: "drf" },
    { label: "Both", value: "both" },
  ];

  return (
    <div>
      <PageHead
        eyebrow="Pipeline"
        title="Outreach"
        description="Every logged touchpoint for Guild recruiting and Dorm Room Fund scouting, newest first. Log new contacts from a builder profile."
      />

      <div className="metric-grid">
        <MetricTile label="Touchpoints" value={funnel ? total : "—"} />
        <MetricTile label="Guild" value={funnel ? guildTotal : "—"} />
        <MetricTile label="DRF" value={funnel ? drfTotal : "—"} />
        <MetricTile
          label="Positive replies"
          value={funnel ? responded : "—"}
          sub={
            funnel && total > 0
              ? `${Math.round((responded / total) * 100)}% of logged contacts`
              : undefined
          }
        />
      </div>

      <div className="flex flex-wrap gap-2" style={{ margin: "20px 0 16px" }}>
        {contextChips.map((chip) => (
          <Link
            key={chip.label}
            href={chip.value ? `/outreach?context=${chip.value}` : "/outreach"}
            className={`chip${
              (searchParams.context || "") === chip.value ? " active" : ""
            }`}
          >
            {chip.label}
          </Link>
        ))}
      </div>

      <div className="panel">
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            Activity log
          </p>
          <span
            className="num"
            style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
          >
            {records.length.toLocaleString()} shown
          </span>
        </div>
        <div className="panel-body-flush">
          {records.length === 0 ? (
            <EmptyState
              title="No outreach logged yet."
              hint="Open a builder profile and log your first contact attempt."
            />
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table className="dtable">
                <thead>
                  <tr>
                    <th>Builder</th>
                    <th>Program</th>
                    <th>Status</th>
                    <th>Notes</th>
                    <th>By</th>
                    <th>Date</th>
                  </tr>
                </thead>
                <tbody>
                  {records.map((record) => (
                    <tr key={record.id}>
                      <td>
                        <Link
                          href={`/builders/${record.builder_id}`}
                          className="inline-link"
                          style={{ fontSize: "14.5px" }}
                        >
                          {record.builders?.name ||
                            record.builders?.github_username ||
                            "Unknown builder"}
                        </Link>
                        {record.builders?.university && (
                          <div
                            style={{
                              fontSize: "11.5px",
                              color: "var(--sepia-2)",
                              marginTop: "3px",
                            }}
                          >
                            {record.builders.university}
                          </div>
                        )}
                      </td>
                      <td>
                        <span
                          className={
                            record.context === "guild"
                              ? "badge badge-guild"
                              : record.context === "drf"
                                ? "badge badge-drf"
                                : "badge"
                          }
                        >
                          {record.context || "—"}
                        </span>
                      </td>
                      <td>
                        <span className="badge">
                          {(record.status || "").replace(/_/g, " ")}
                        </span>
                      </td>
                      <td
                        style={{
                          maxWidth: "340px",
                          color: "var(--ink-3)",
                          lineHeight: 1.5,
                        }}
                      >
                        {record.notes || (
                          <span style={{ color: "var(--sepia-3)" }}>—</span>
                        )}
                      </td>
                      <td style={{ color: "var(--sepia)", fontSize: "13px" }}>
                        {record.contacted_by || "—"}
                      </td>
                      <td
                        className="num"
                        style={{ color: "var(--sepia-2)", fontSize: "12.5px" }}
                      >
                        {new Date(record.created_at).toLocaleDateString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

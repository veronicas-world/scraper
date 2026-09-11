import { supabase } from "@/lib/supabase";
import { clsx } from "clsx";

export const dynamic = "force-dynamic";
export const revalidate = 60;

export default async function GroupsPage({
  searchParams,
}: {
  searchParams: { university?: string; type?: string };
}) {
  let groups: any[] = [];
  let universities: string[] = [];

  try {
    let query = supabase.from("student_groups").select("*").order("university").order("group_name");
    if (searchParams.university) {
      query = query.ilike("university", `%${searchParams.university}%`);
    }
    if (searchParams.type) {
      query = query.eq("group_type", searchParams.type);
    }
    const { data, error } = await query.limit(400);
    if (error) throw error;
    groups = data || [];

    const { data: uniData } = await supabase
      .from("student_groups")
      .select("university")
      .order("university");
    universities = Array.from(new Set((uniData || []).map((d: any) => d.university)));
  } catch (e) {
    console.error("Failed to fetch student groups:", e);
  }

  const byUniversity: Record<string, any[]> = {};
  groups.forEach((g) => {
    if (!byUniversity[g.university]) byUniversity[g.university] = [];
    byUniversity[g.university].push(g);
  });

  const typeLabels: Record<string, string> = {
    hackathon: "Hackathons", ai_ml: "AI/ML", entrepreneurship: "Entrepreneurship",
    robotics: "Robotics", blockchain: "Blockchain", product: "Product",
    software_dev: "Software Dev", cs_club: "CS Clubs", other: "Other",
  };

  return (
    <div className="space-y-10">
      <div style={{ borderBottom: "1px solid var(--line)", paddingBottom: "40px" }}>
        <p className="label-mono text-sepia" style={{ marginBottom: "12px" }}>Discovery Platform</p>
        <h1 className="text-ink" style={{ fontWeight: 300, fontSize: "clamp(30px, 4.6vw, 52px)", lineHeight: 1.05, letterSpacing: "-0.02em", margin: 0 }}>
          Student Groups
        </h1>
        <p className="text-sepia" style={{ fontSize: "17px", fontWeight: 300, lineHeight: 1.62, marginTop: "16px" }}>
          {groups.length} organizations across {Object.keys(byUniversity).length} universities with contact emails.
        </p>
      </div>

      {/* Type filters */}
      <div className="flex flex-wrap gap-2">
        <a href="/groups" className="label-mono" style={{
          cursor: "pointer", border: "1px solid rgba(21,17,13,0.22)", borderRadius: "100px",
          padding: "7px 16px", fontSize: "11px", letterSpacing: "0.1em", textTransform: "uppercase",
          color: !searchParams.type ? "var(--bg)" : "var(--sepia)",
          background: !searchParams.type ? "var(--ink)" : "transparent",
          borderColor: !searchParams.type ? "var(--ink)" : "rgba(21,17,13,0.22)",
        }}>All Types</a>
        {Object.entries(typeLabels).map(([type, label]) => {
          const count = groups.filter((g) => g.group_type === type).length;
          if (count === 0) return null;
          const active = searchParams.type === type;
          return (
            <a key={type} href={`/groups?type=${type}`} className="label-mono" style={{
              cursor: "pointer", border: "1px solid rgba(21,17,13,0.22)", borderRadius: "100px",
              padding: "7px 16px", fontSize: "11px", letterSpacing: "0.1em", textTransform: "uppercase",
              color: active ? "var(--bg)" : "var(--sepia)",
              background: active ? "var(--ink)" : "transparent",
              borderColor: active ? "var(--ink)" : "rgba(21,17,13,0.22)",
            }}>{label} ({count})</a>
          );
        })}
      </div>

      {/* Groups by university */}
      <div className="space-y-8">
        {Object.entries(byUniversity).map(([university, uniGroups]) => (
          <div key={university}>
            <div className="flex items-baseline justify-between" style={{ borderTop: "1px solid var(--line)", paddingTop: "16px" }}>
              <h3 className="text-ink" style={{ fontSize: "20px", fontWeight: 400 }}>{university}</h3>
              <span className="label-mono text-sepia-2" style={{ fontSize: "11px" }}>{uniGroups.length}</span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 mt-4">
              {uniGroups.map((group) => (
                <div key={group.id} className="row-link" style={{
                  border: "1px solid var(--line-soft)", borderRadius: "4px", padding: "14px 16px",
                }}>
                  <div className="text-ink" style={{ fontSize: "14px", fontWeight: 400 }}>{group.group_name}</div>
                  {group.description && (
                    <p className="text-sepia" style={{ fontSize: "12px", fontWeight: 300, lineHeight: 1.5, marginTop: "6px" }}>
                      {group.description.slice(0, 80)}{group.description.length > 80 ? "…" : ""}
                    </p>
                  )}
                  <div className="flex items-center justify-between mt-3">
                    <span className="label-mono text-sepia-2" style={{ fontSize: "9.5px" }}>{typeLabels[group.group_type] || group.group_type}</span>
                    {group.contact_email && (
                      <a href={`mailto:${group.contact_email}`} className="inline-link text-ink-2" style={{ fontSize: "12px" }}>
                        {group.contact_email.length > 28 ? group.contact_email.slice(0, 28) + "…" : group.contact_email}
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      {groups.length === 0 && (
        <div className="text-center" style={{ padding: "80px 0" }}>
          <p className="text-sepia" style={{ fontSize: "18px" }}>No student groups found.</p>
        </div>
      )}
    </div>
  );
}

import Link from "next/link";
import { supabase } from "@/lib/supabase";
import {
  ChipRow,
  EmptyState,
  MetricTile,
  PageHead,
  Panel,
} from "@/components/ui";

export const revalidate = 60;
export const dynamic = "force-dynamic";

interface StudentGroup {
  id: string;
  university: string;
  group_name: string;
  contact_email: string | null;
  description: string | null;
  group_type: string;
}

const TYPE_LABELS: Record<string, string> = {
  hackathon: "Hackathons",
  ai_ml: "AI/ML",
  entrepreneurship: "Entrepreneurship",
  robotics: "Robotics",
  blockchain: "Blockchain",
  product: "Product",
  software_dev: "Software Dev",
  cs_club: "CS Clubs",
  other: "Other",
};

export default async function GroupsPage({
  searchParams,
}: {
  searchParams: { university?: string; type?: string };
}) {
  let groups: StudentGroup[] = [];

  try {
    let query = supabase
      .from("student_groups")
      .select("*")
      .order("university")
      .order("group_name")
      .limit(500);
    if (searchParams.university) {
      query = query.ilike("university", `%${searchParams.university}%`);
    }
    if (searchParams.type) {
      query = query.eq("group_type", searchParams.type);
    }
    const { data, error } = await query;
    if (error) throw error;
    groups = (data || []) as StudentGroup[];
  } catch (e) {
    console.error("Failed to fetch student groups:", e);
  }

  const byUniversity: Record<string, StudentGroup[]> = {};
  groups.forEach((group) => {
    if (!byUniversity[group.university]) byUniversity[group.university] = [];
    byUniversity[group.university].push(group);
  });

  const withEmail = groups.filter((g) => g.contact_email).length;

  const typeChips = [
    {
      label: "All types",
      href: searchParams.university
        ? `/groups?university=${encodeURIComponent(searchParams.university)}`
        : "/groups",
      active: !searchParams.type,
    },
    ...Object.entries(TYPE_LABELS)
      .map(([type, label]) => {
        const count = groups.filter((g) => g.group_type === type).length;
        return { type, label, count };
      })
      .filter((entry) => entry.count > 0 || searchParams.type === entry.type)
      .map((entry) => ({
        label: `${entry.label} ${entry.count}`,
        href: `/groups?type=${entry.type}${
          searchParams.university
            ? `&university=${encodeURIComponent(searchParams.university)}`
            : ""
        }`,
        active: searchParams.type === entry.type,
      })),
  ];

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Student Groups"
        description="Campus organizations with contact emails, grouped by university. The fastest way to reach a whole cohort instead of one builder at a time."
        actions={
          searchParams.university ? (
            <Link href="/groups" className="btn">
              Clear school filter
            </Link>
          ) : undefined
        }
      />

      <div className="metric-grid">
        <MetricTile label="Groups listed" value={groups.length} />
        <MetricTile
          label="Universities"
          value={Object.keys(byUniversity).length}
        />
        <MetricTile
          label="With contact email"
          value={withEmail}
          sub={
            groups.length > 0
              ? `${Math.round((withEmail / groups.length) * 100)}% reachable`
              : undefined
          }
        />
      </div>

      <div style={{ margin: "20px 0 16px" }}>
        <ChipRow chips={typeChips} />
      </div>

      {groups.length === 0 ? (
        <div className="panel">
          <EmptyState
            title="No student groups found."
            hint="Adjust the filters or seed the student_groups table."
          />
        </div>
      ) : (
        <div className="space-y-4">
          {Object.entries(byUniversity).map(([university, uniGroups]) => (
            <Panel
              key={university}
              title={university}
              meta={`${uniGroups.length} groups`}
            >
              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                {uniGroups.map((group) => (
                  <div
                    key={group.id}
                    style={{
                      border: "1px solid var(--line-soft)",
                      borderRadius: "6px",
                      padding: "14px 16px",
                      background: "var(--bg)",
                    }}
                  >
                    <p style={{ fontSize: "14.5px", margin: 0 }}>
                      {group.group_name}
                    </p>
                    {group.description && (
                      <p
                        style={{
                          fontSize: "12px",
                          lineHeight: 1.5,
                          color: "var(--sepia)",
                          marginTop: "6px",
                        }}
                      >
                        {group.description.slice(0, 90)}
                        {group.description.length > 90 ? "…" : ""}
                      </p>
                    )}
                    <div
                      className="flex items-center justify-between gap-2"
                      style={{ marginTop: "12px" }}
                    >
                      <span className="badge">
                        {TYPE_LABELS[group.group_type] || group.group_type}
                      </span>
                      {group.contact_email && (
                        <a
                          href={`mailto:${group.contact_email}`}
                          className="inline-link"
                          style={{ fontSize: "11.5px" }}
                        >
                          Email
                        </a>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </Panel>
          ))}
        </div>
      )}
    </div>
  );
}

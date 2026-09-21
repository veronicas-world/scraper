import Link from "next/link";
import { notFound } from "next/navigation";
import { BuilderTable } from "@/components/BuilderTable";
import { Pagination } from "@/components/Pagination";
import {
  EmptyState,
  MetricTile,
  PageHead,
  Panel,
  UnavailableState,
} from "@/components/ui";
import {
  fetchLabsOverview,
  fetchSchoolBuilders,
  fetchSchoolStats,
  fetchStudentGroups,
  schoolSlug,
  type LabOverview,
  type SchoolStat,
  type StudentGroup,
} from "@/lib/queries";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 25;

const GROUP_TYPE_LABELS: Record<string, string> = {
  hackathon: "Hackathons",
  ai_ml: "AI/ML",
  entrepreneurship: "Entrepreneurship",
  robotics: "Robotics",
  blockchain: "Blockchain",
  product: "Product",
  software_dev: "Software development",
  cs_club: "CS club",
  other: "Other",
};

function CollapsibleHeader({
  title,
  count,
}: {
  title: string;
  count: number;
}) {
  return (
    <summary
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: "16px",
        cursor: "pointer",
        listStyle: "none",
        padding: "16px 18px",
      }}
    >
      <span className="label-mono" style={{ fontSize: "10.5px" }}>
        {title}
      </span>
      <span className="num" style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}>
        {count}
      </span>
    </summary>
  );
}

function GroupCards({ groups }: { groups: StudentGroup[] }) {
  if (groups.length === 0) {
    return <EmptyState title="No student groups found for this school." />;
  }
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      {groups.map((group) => (
        <div
          key={group.id}
          style={{
            border: "1px solid var(--line-soft)",
            borderRadius: "6px",
            padding: "14px 16px",
          }}
        >
          <p style={{ fontSize: "14px", margin: 0 }}>{group.group_name}</p>
          {group.description && (
            <p
              style={{
                color: "var(--sepia)",
                fontSize: "12px",
                lineHeight: 1.5,
                marginTop: "6px",
              }}
            >
              {group.description.slice(0, 120)}
              {group.description.length > 120 ? "…" : ""}
            </p>
          )}
          <div className="flex items-center justify-between gap-2" style={{ marginTop: "12px" }}>
            <span className="badge">
              {GROUP_TYPE_LABELS[group.group_type] || group.group_type}
            </span>
            {group.contact_email && (
              <a href={`mailto:${group.contact_email}`} className="inline-link" style={{ fontSize: "11.5px" }}>
                Email
              </a>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

function LabCards({ labs }: { labs: LabOverview[] }) {
  if (labs.length === 0) {
    return <EmptyState title="No research labs linked to this school." />;
  }
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      {labs.map((lab) => (
        <Link key={lab.id} href={`/labs/${lab.slug}`} className="lab-card">
          <p style={{ fontSize: "15px", margin: 0 }}>{lab.name}</p>
          {lab.description && (
            <p style={{ color: "var(--sepia)", fontSize: "12px", lineHeight: 1.5, marginTop: "6px" }}>
              {lab.description.slice(0, 130)}
              {lab.description.length > 130 ? "…" : ""}
            </p>
          )}
          <div className="flex flex-wrap gap-1" style={{ marginTop: "10px" }}>
            {lab.focus_areas.slice(0, 4).map((area) => (
              <span key={area} className="badge">{area}</span>
            ))}
          </div>
          <div className="num" style={{ color: "var(--sepia-2)", fontSize: "11.5px", marginTop: "10px" }}>
            {lab.member_count} members · {lab.spinout_count} spinouts
          </div>
        </Link>
      ))}
    </div>
  );
}

export default async function SchoolDetailPage({
  params,
  searchParams,
}: {
  params: { slug: string };
  searchParams: { page?: string };
}) {
  const stats = await fetchSchoolStats(100);
  if (stats === null) {
    // The school exists; the rollup read failed transiently. A 404 would
    // claim otherwise, so say the data is unavailable instead.
    return (
      <div>
        <Link
          href="/schools"
          className="eyebrow"
          style={{ color: "var(--sepia)" }}
        >
          ← Schools
        </Link>
        <div className="panel" style={{ marginTop: "14px" }}>
          <UnavailableState label="School data" />
        </div>
      </div>
    );
  }
  const school: SchoolStat | undefined = stats.find(
    (entry) => schoolSlug(entry.university) === params.slug
  );
  if (!school) notFound();

  const page = Math.max(1, parseInt(searchParams.page || "1", 10) || 1);
  const [{ builders, count }, groups, allLabs] = await Promise.all([
    fetchSchoolBuilders(school.university, page, PAGE_SIZE),
    fetchStudentGroups(school.university),
    fetchLabsOverview(),
  ]);
  const labs = (allLabs ?? []).filter(
    (lab) => lab.university.toLowerCase() === school.university.toLowerCase()
  );

  const paginationFilters = { page: undefined };

  return (
    <div>
      <Link href="/schools" className="eyebrow" style={{ color: "var(--sepia)" }}>
        ← Schools
      </Link>

      <PageHead
        eyebrow="School directory"
        title={school.university}
        actions={
          <Link
            href={`/search?university=${encodeURIComponent(school.university)}`}
            className="btn"
          >
            Search this school
          </Link>
        }
      />

      <div className="metric-grid">
        <MetricTile label="Builders" value={school.builders} />
        <MetricTile label="Average score" value={school.avg_score.toFixed(1)} />
        <MetricTile label="Top score" value={school.top_score.toFixed(1)} />
        <MetricTile label="Guild candidates" value={school.guild} />
        <MetricTile label="DRF candidates" value={school.investment} />
      </div>

      <div className="panel" style={{ marginTop: "16px" }}>
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            Builders from this school
          </p>
          <span className="num" style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}>
            {count.toLocaleString()} total
          </span>
        </div>
        <div className="panel-body-flush">
          <BuilderTable builders={builders} showRank rankOffset={(page - 1) * PAGE_SIZE} />
        </div>
      </div>

      <Pagination
        basePath={`/schools/${params.slug}`}
        filters={paginationFilters}
        page={page}
        totalPages={Math.ceil(count / PAGE_SIZE)}
      />

      <div className="flex flex-col gap-3" style={{ marginTop: "20px" }}>
        <details className="panel">
          <CollapsibleHeader title="Student groups" count={groups.length} />
          <div className="panel-body">
            <GroupCards groups={groups} />
          </div>
        </details>

        <details className="panel">
          <CollapsibleHeader title="Research labs" count={labs.length} />
          <div className="panel-body">
            {allLabs === null ? (
              <UnavailableState label="Lab data" />
            ) : (
              <LabCards labs={labs} />
            )}
          </div>
        </details>
      </div>
    </div>
  );
}

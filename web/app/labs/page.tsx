import { PageHead, EmptyState, UnavailableState } from "@/components/ui";
import { LabsExplorer } from "@/components/LabsExplorer";
import { fetchLabsOverview } from "@/lib/queries";

export const revalidate = 300;

export default async function LabsPage() {
  const labs = await fetchLabsOverview();

  const universities = new Set((labs ?? []).map((lab) => lab.university));
  const totalSpinouts = (labs ?? []).reduce(
    (sum, lab) => sum + lab.spinout_count,
    0
  );
  const totalMembers = (labs ?? []).reduce(
    (sum, lab) => sum + lab.member_count,
    0
  );

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Top Research Labs"
        description={
          labs
            ? `${labs.length} labs across ${universities.size} universities, tracking ${totalSpinouts} notable spinout companies and ${totalMembers.toLocaleString()} affiliated researchers. Filter by university, focus area, or size — these are the labs where the next generation of frontier AI and robotics companies are being built.`
            : "Top research labs across universities, tracking notable spinout companies and affiliated researchers. Filter by university, focus area, or size — these are the labs where the next generation of frontier AI and robotics companies are being built."
        }
      />

      {labs === null ? (
        <UnavailableState label="Lab data" />
      ) : labs.length === 0 ? (
        <EmptyState
          title="No labs loaded yet."
          hint="Lab data is seeded via migration 005. Run the lab roster collector to populate members."
        />
      ) : (
        <LabsExplorer labs={labs} />
      )}
    </div>
  );
}

import { AddBuilderForm } from "@/components/AddBuilderForm";
import { PageHead, Panel } from "@/components/ui";

export const dynamic = "force-dynamic";

export default function AddBuilderPage() {
  return (
    <div style={{ maxWidth: "640px" }}>
      <PageHead
        eyebrow="Discover"
        title="Add Builder"
        description="Manually add a student builder to the database. Useful for prospects found on LinkedIn, at events, or through referrals. The builder will be marked as a verified student with a manual entry signal."
      />
      <Panel title="New Builder Profile">
        <AddBuilderForm />
      </Panel>
    </div>
  );
}

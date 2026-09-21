import Link from "next/link";
import { EmptyState, PageHead, Panel, UnavailableState } from "@/components/ui";
import { EventsExplorer } from "@/components/EventsExplorer";
import { fetchEventsOverview } from "@/lib/queries";

export const revalidate = 300;

export default async function EventsPage() {
  const events = await fetchEventsOverview();

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Events"
        description="Public hackathons, accelerator demo days, and lab or robotics showcases where promising student builders surface. Filter by kind, organizer, institution, or location."
        actions={
          <Link href="/leaderboard?source=devpost" className="btn">
            View hackathon builders →
          </Link>
        }
      />

      {events === null ? (
        <UnavailableState label="The event directory" />
      ) : events.length === 0 ? (
        <EmptyState
          title="No events are visible yet."
          hint="Apply migration 012, then run the scraper to sync the event catalog and link public results."
        />
      ) : (
        <div className="flex flex-col" style={{ gap: "24px" }}>
          <Panel
            title="Event directory"
            meta={`${events.length} tracked events`}
          >
            <div
              style={{
                background: "var(--bg-sunk)",
                borderRadius: "5px",
                color: "var(--sepia)",
                fontSize: "13px",
                lineHeight: 1.6,
                padding: "12px 14px",
              }}
            >
              Hackathon results are linked automatically when a public source
              exposes named teams and a builder identity. Demo days and
              showcases remain visible even when their public result lists need
              manual curation.
            </div>
          </Panel>

          <EventsExplorer events={events} />
        </div>
      )}
    </div>
  );
}

import Link from "next/link";
import { EmptyState, PageHead, Panel } from "@/components/ui";
import { Event } from "@/lib/supabase";
import { fetchEventsOverview } from "@/lib/queries";

export const revalidate = 300;

const KIND_LABELS: Record<Event["kind"], string> = {
  hackathon: "Hackathons",
  demo_day: "Demo Days",
  showcase: "Showcases",
};

function EventCard({ event }: { event: Event }) {
  return (
    <Link
      href={`/events/${event.slug}`}
      style={{
        display: "block",
        border: "1px solid var(--line)",
        borderRadius: "8px",
        padding: "17px 18px",
        background: "var(--bg-warm)",
        transition: "border-color 0.16s, transform 0.16s",
      }}
      className="event-card"
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <p style={{ fontSize: "16px", margin: 0 }}>{event.name}</p>
          <p
            style={{
              color: "var(--sepia-2)",
              fontSize: "12px",
              margin: "5px 0 0",
            }}
          >
            {event.organizer || event.institution || "Public event"}
          </p>
        </div>
        <span className="badge">
          {event.source_platform === "devpost" ? "Devpost" : "Official"}
        </span>
      </div>
      {event.description && (
        <p
          style={{
            color: "var(--sepia)",
            fontSize: "13px",
            lineHeight: 1.5,
            margin: "12px 0 0",
          }}
        >
          {event.description}
        </p>
      )}
      <div
        className="flex flex-wrap gap-3"
        style={{
          color: "var(--sepia-2)",
          fontSize: "11.5px",
          marginTop: "13px",
        }}
      >
        <span className="num">{event.result_count} results</span>
        <span className="num">{event.builder_count} linked builders</span>
        {event.institution && <span>{event.institution}</span>}
      </div>
    </Link>
  );
}

export default async function EventsPage() {
  const events = await fetchEventsOverview();
  const groups = (Object.keys(KIND_LABELS) as Event["kind"][])
    .map((kind) => ({
      kind,
      events: events.filter((event) => event.kind === kind),
    }))
    .filter((group) => group.events.length > 0);

  return (
    <div>
      <PageHead
        eyebrow="Discover"
        title="Events"
        description="Public hackathons, accelerator demo days, and lab or robotics showcases where promising student builders surface."
        actions={
          <Link href="/leaderboard?source=devpost" className="btn">
            View hackathon builders →
          </Link>
        }
      />

      {events.length === 0 ? (
        <EmptyState
          title="No events are visible yet."
          hint="Apply migration 012, then run the scraper to sync the event catalog and link public results."
        />
      ) : (
        <div className="flex flex-col" style={{ gap: "24px" }}>
          <Panel title="Event directory" meta={`${events.length} tracked events`}>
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

          {groups.map((group) => (
            <Panel
              key={group.kind}
              title={KIND_LABELS[group.kind]}
              meta={`${group.events.length} events`}
            >
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {group.events.map((event) => (
                  <EventCard key={event.id} event={event} />
                ))}
              </div>
            </Panel>
          ))}
        </div>
      )}
    </div>
  );
}

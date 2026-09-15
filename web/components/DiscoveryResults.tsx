import Link from "next/link";
import {
  Builder,
  Event,
  Lab,
  Paper,
} from "@/lib/supabase";
import { DiscoveryResults as DiscoveryResultData } from "@/lib/queries";
import { EmptyState, Panel, TagBadges } from "@/components/ui";

function SectionMeta({ count, href }: { count: number; href: string }) {
  return (
    <div className="flex items-center gap-3">
      <span className="num" style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}>
        {count} matches
      </span>
      <Link href={href} className="eyebrow" style={{ color: "var(--sepia)" }}>
        View all →
      </Link>
    </div>
  );
}

function PersonCard({ builder }: { builder: Builder }) {
  const evidence = [
    builder.degree_level,
    builder.university,
    builder.research_topics?.slice(0, 2).join(" · "),
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <Link
      href={`/builders/${builder.id}`}
      className="row-link"
      style={{
        display: "block",
        border: "1px solid var(--line-soft)",
        borderRadius: "8px",
        padding: "14px 16px",
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <div style={{ minWidth: 0 }}>
          <p style={{ fontSize: "15px" }}>
            {builder.name || builder.github_username || "Unknown builder"}
          </p>
          {evidence && (
            <p
              style={{
                marginTop: "5px",
                fontSize: "11.5px",
                lineHeight: 1.45,
                color: "var(--sepia-2)",
              }}
            >
              {evidence}
            </p>
          )}
        </div>
        <span className="num" style={{ color: "var(--guild)", fontSize: "16px" }}>
          {builder.builder_score.toFixed(1)}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-2" style={{ marginTop: "10px" }}>
        <TagBadges tags={builder.tags || []} />
        {builder.company_formation_score > 0 && (
          <span className="badge" style={{ color: "var(--guild)" }}>
            {builder.company_formation_score.toFixed(0)} formation signal
            {builder.formation_company
              ? ` · ${builder.formation_company}`
              : ""}
          </span>
        )}
        {builder.paper_count > 0 && (
          <span className="badge">
            {builder.paper_count} papers · {builder.total_citations.toLocaleString()} citations
          </span>
        )}
        {builder.needs_reverification && (
          <span className="badge" style={{ color: "var(--drf)" }}>
            Needs re-verification
          </span>
        )}
      </div>
    </Link>
  );
}

function PaperCard({ paper }: { paper: Paper }) {
  const authorNames = (paper.authors || [])
    .slice(0, 2)
    .map((author) => author.name)
    .join(" · ");
  return (
    <a
      href={paper.doi ? `https://doi.org/${paper.doi}` : paper.s2_url || "#"}
      target="_blank"
      rel="noopener"
      className="row-link"
      style={{
        display: "block",
        border: "1px solid var(--line-soft)",
        borderRadius: "8px",
        padding: "14px 16px",
      }}
    >
      <p style={{ fontSize: "14px", lineHeight: 1.4 }}>{paper.title}</p>
      <p style={{ marginTop: "6px", fontSize: "11.5px", color: "var(--sepia-2)" }}>
        {[authorNames, paper.venue, paper.year].filter(Boolean).join(" · ")}
      </p>
      <p className="num" style={{ marginTop: "9px", fontSize: "11.5px", color: "var(--sepia)" }}>
        {paper.citation_count.toLocaleString()} citations
        {paper.is_open_access ? " · Open access" : ""}
      </p>
    </a>
  );
}

function LabCard({ lab }: { lab: Lab }) {
  return (
    <Link
      href={`/labs/${lab.slug}`}
      className="row-link"
      style={{
        display: "block",
        border: "1px solid var(--line-soft)",
        borderRadius: "8px",
        padding: "14px 16px",
      }}
    >
      <p style={{ fontSize: "14.5px" }}>{lab.name}</p>
      <p style={{ marginTop: "5px", fontSize: "11.5px", color: "var(--sepia-2)" }}>
        {lab.university} · {lab.member_count} members
      </p>
      {lab.focus_areas?.length > 0 && (
        <div className="flex flex-wrap gap-1" style={{ marginTop: "9px" }}>
          {lab.focus_areas.slice(0, 3).map((focus) => (
            <span key={focus} className="badge">
              {focus}
            </span>
          ))}
        </div>
      )}
    </Link>
  );
}

function EventCard({ event }: { event: Event }) {
  return (
    <Link
      href={`/events/${event.slug}`}
      className="row-link"
      style={{
        display: "block",
        border: "1px solid var(--line-soft)",
        borderRadius: "8px",
        padding: "14px 16px",
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <p style={{ fontSize: "14.5px" }}>{event.name}</p>
        <span className="badge">{event.kind.replace(/_/g, " ")}</span>
      </div>
      <p style={{ marginTop: "6px", fontSize: "11.5px", color: "var(--sepia-2)" }}>
        {[event.institution, event.location, event.event_date]
          .filter(Boolean)
          .join(" · ") || "Public event"}
      </p>
      <p className="num" style={{ marginTop: "9px", fontSize: "11.5px", color: "var(--sepia)" }}>
        {event.builder_count} linked builders · {event.result_count} results
      </p>
    </Link>
  );
}

export function DiscoveryResults({
  results,
}: {
  results: DiscoveryResultData;
}) {
  const sections = [
    {
      title: "People",
      count: results.builders.length,
      href: "/search",
      body:
        results.builders.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {results.builders.map((builder) => (
              <PersonCard key={builder.id} builder={builder} />
            ))}
          </div>
        ) : (
          <EmptyState title="No people matched this intent." hint="Try removing a constraint or broadening the topic." />
        ),
    },
    {
      title: "Papers",
      count: results.papers.length,
      href: "/papers",
      body:
        results.papers.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {results.papers.map((paper) => (
              <PaperCard key={paper.id} paper={paper} />
            ))}
          </div>
        ) : (
          <EmptyState title="No papers matched this intent." />
        ),
    },
    {
      title: "Labs",
      count: results.labs.length,
      href: "/labs",
      body:
        results.labs.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {results.labs.map((lab) => (
              <LabCard key={lab.id} lab={lab as Lab} />
            ))}
          </div>
        ) : (
          <EmptyState title="No matching labs found." />
        ),
    },
    {
      title: "Events",
      count: results.events.length,
      href: "/events",
      body:
        results.events.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {results.events.map((event) => (
              <EventCard key={event.id} event={event} />
            ))}
          </div>
        ) : (
          <EmptyState title="No matching events found." />
        ),
    },
  ];

  return (
    <div className="space-y-4">
      {sections.map((section) => (
        <Panel
          key={section.title}
          title={section.title}
          meta={<SectionMeta count={section.count} href={section.href} />}
        >
          {section.body}
        </Panel>
      ))}
    </div>
  );
}

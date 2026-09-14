"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import type { Event } from "@/lib/supabase";

const KINDS = [
  { value: "", label: "All kinds" },
  { value: "hackathon", label: "Hackathons" },
  { value: "demo_day", label: "Demo days" },
  { value: "showcase", label: "Showcases" },
];

const KIND_LABELS: Record<Event["kind"], string> = {
  hackathon: "Hackathon",
  demo_day: "Demo day",
  showcase: "Showcase",
};

const SORTS = [
  { value: "date", label: "Most recent" },
  { value: "builders", label: "Most linked builders" },
  { value: "projects", label: "Most results" },
  { value: "name", label: "Name A–Z" },
] as const;

type SortKey = (typeof SORTS)[number]["value"];

function formatEventDate(date: string | null): string {
  if (!date) return "";
  const parsed = new Date(date);
  if (Number.isNaN(parsed.getTime())) return "";
  return parsed.toLocaleDateString("en-US", {
    month: "short",
    year: "numeric",
  });
}

export function EventsExplorer({ events }: { events: Event[] }) {
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const [sort, setSort] = useState<SortKey>("date");

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const matched = events.filter((event) => {
      if (kind && event.kind !== kind) return false;
      if (!q) return true;
      const haystack = [
        event.name,
        event.organizer || "",
        event.institution || "",
        event.location || "",
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
    return matched.sort((a, b) => {
      if (sort === "builders") {
        return (
          b.builder_count - a.builder_count ||
          b.result_count - a.result_count ||
          a.name.localeCompare(b.name)
        );
      }
      if (sort === "projects") {
        return (
          b.result_count - a.result_count ||
          b.builder_count - a.builder_count ||
          a.name.localeCompare(b.name)
        );
      }
      if (sort === "name") {
        return a.name.localeCompare(b.name);
      }
      return (
        (b.event_date || "").localeCompare(a.event_date || "") ||
        a.name.localeCompare(b.name)
      );
    });
  }, [events, search, kind, sort]);

  const linkedBuilders = filtered.reduce(
    (sum, event) => sum + event.builder_count,
    0
  );

  return (
    <div className="flex flex-col" style={{ gap: "24px" }}>
      <section className="panel">
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            Event search
          </p>
          <span
            className="num"
            style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
          >
            {filtered.length} of {events.length} events ·{" "}
            {linkedBuilders.toLocaleString()} linked builders
          </span>
        </div>
        <div className="panel-body flex flex-col" style={{ gap: "12px" }}>
          <div className="grid grid-cols-1 md:grid-cols-12 gap-2">
            <div className="md:col-span-6">
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Event, organizer, institution, or location"
                className="field"
                aria-label="Search events"
              />
            </div>
            <div className="md:col-span-3">
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value as SortKey)}
                className="field"
                aria-label="Sort events"
              >
                {SORTS.map((s) => (
                  <option key={s.value} value={s.value}>
                    {s.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            {KINDS.map((k) => (
              <button
                key={k.value}
                type="button"
                onClick={() => setKind(k.value)}
                className={`chip ${kind === k.value ? "active" : ""}`}
                style={{ fontFamily: "inherit" }}
              >
                {k.label}
              </button>
            ))}
          </div>
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            Events
          </p>
          <span
            className="num"
            style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
          >
            {filtered.length} events
          </span>
        </div>
        <div className="panel-body">
          {filtered.length === 0 ? (
            <p style={{ fontSize: "13.5px", color: "var(--sepia-2)" }}>
              No events match these filters.
            </p>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {filtered.map((event) => (
                <Link
                  key={event.id}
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
                      <p style={{ fontSize: "16px", margin: 0 }}>
                        {event.name}
                      </p>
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
                      {event.source_platform === "devpost"
                        ? "Devpost"
                        : "Official"}
                    </span>
                  </div>
                  {event.description && (
                    <p
                      style={{
                        color: "var(--sepia)",
                        fontSize: "13px",
                        lineHeight: 1.5,
                        margin: "12px 0 0",
                        display: "-webkit-box",
                        WebkitLineClamp: 3,
                        WebkitBoxOrient: "vertical",
                        overflow: "hidden",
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
                    <span className="badge">{KIND_LABELS[event.kind]}</span>
                    {formatEventDate(event.event_date) && (
                      <span className="num">
                        {formatEventDate(event.event_date)}
                      </span>
                    )}
                    {event.location && <span>{event.location}</span>}
                    {event.institution && event.organizer && (
                      <span>{event.institution}</span>
                    )}
                    <span className="num">{event.result_count} results</span>
                    <span className="num">
                      {event.builder_count} linked builders
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

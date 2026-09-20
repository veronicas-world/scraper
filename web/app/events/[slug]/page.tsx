import Link from "next/link";
import { notFound } from "next/navigation";
import { EmptyState, PageHead, Panel } from "@/components/ui";
import {
  fetchEventBySlug,
  fetchEventResults,
} from "@/lib/queries";
import { normalizeExternalUrl } from "@/lib/urls";
import { EventResult } from "@/lib/supabase";

export const revalidate = 300;

const KIND_LABELS = {
  hackathon: "Hackathon",
  demo_day: "Demo Day",
  showcase: "Showcase",
} as const;

type TeamResult = {
  result_id: string;
  project_name: string;
  project_url: string | null;
  project_description: string | null;
  placement: string | null;
  prize: string | null;
  is_winner: boolean;
  source_url: string | null;
  builders: EventResult[];
};

function groupResults(results: EventResult[]): TeamResult[] {
  const grouped = new Map<string, TeamResult>();
  for (const result of results) {
    const existing = grouped.get(result.result_id);
    if (existing) {
      if (
        result.builder_id &&
        !existing.builders.some((builder) => builder.builder_id === result.builder_id)
      ) {
        existing.builders.push(result);
      }
      continue;
    }
    grouped.set(result.result_id, {
      result_id: result.result_id,
      project_name: result.project_name,
      project_url: result.project_url,
      project_description: result.project_description,
      placement: result.placement,
      prize: result.prize,
      is_winner: result.is_winner,
      source_url: result.source_url,
      builders: result.builder_id ? [result] : [],
    });
  }
  return Array.from(grouped.values());
}

function TeamResultCard({ result }: { result: TeamResult }) {
  return (
    <div
      style={{
        border: "1px solid var(--line)",
        borderRadius: "8px",
        background: "var(--bg-warm)",
        padding: "17px 18px",
      }}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          {result.project_url ? (
            <a
              href={result.project_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-link"
              style={{ fontSize: "17px" }}
            >
              {result.project_name}
            </a>
          ) : (
            <p style={{ fontSize: "17px", margin: 0 }}>{result.project_name}</p>
          )}
          {result.project_description && (
            <p
              style={{
                color: "var(--sepia)",
                fontSize: "13px",
                lineHeight: 1.55,
                margin: "8px 0 0",
              }}
            >
              {result.project_description.slice(0, 260)}
              {result.project_description.length > 260 ? "…" : ""}
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {result.is_winner && <span className="badge badge-guild">Winner</span>}
          {result.placement && <span className="badge">{result.placement}</span>}
        </div>
      </div>

      {result.prize && (
        <p
          style={{
            color: "var(--guild)",
            fontSize: "12px",
            margin: "11px 0 0",
          }}
        >
          {result.prize}
        </p>
      )}

      <div
        style={{
          borderTop: "1px solid var(--line-soft)",
          marginTop: "14px",
          paddingTop: "12px",
        }}
      >
        <p className="eyebrow">Team</p>
        {result.builders.length === 0 ? (
          <p style={{ color: "var(--sepia-2)", fontSize: "12px", margin: "7px 0 0" }}>
            No builder profile linked yet.
          </p>
        ) : (
          <div className="flex flex-col" style={{ gap: "8px", marginTop: "8px" }}>
            {result.builders.map((builder) => (
              <div
                key={`${result.result_id}-${builder.builder_id}`}
                className="flex flex-wrap items-center justify-between gap-3"
              >
                <div>
                  {builder.builder_id ? (
                    <Link
                      href={`/builders/${builder.builder_id}`}
                      className="inline-link"
                      style={{ fontSize: "14px" }}
                    >
                      {builder.builder_name || builder.github_username || "View builder"}
                    </Link>
                  ) : (
                    <span style={{ fontSize: "14px" }}>
                      {builder.builder_name || "Unnamed builder"}
                    </span>
                  )}
                  {builder.university && (
                    <span
                      style={{
                        color: "var(--sepia-2)",
                        fontSize: "11.5px",
                        marginLeft: "8px",
                      }}
                    >
                      {builder.university}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  {builder.builder_score !== null && (
                    <span className="num" style={{ color: "var(--ink)", fontSize: "14px" }}>
                      {builder.builder_score.toFixed(1)}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export default async function EventDetailPage({
  params,
}: {
  params: { slug: string };
}) {
  const event = await fetchEventBySlug(params.slug);
  if (!event) notFound();

  const results = await fetchEventResults(event.slug);
  const groupedResults = groupResults(results);

  return (
    <div>
      <Link
        href="/events"
        className="eyebrow"
        style={{ color: "var(--sepia)" }}
      >
        ← Events
      </Link>
      <PageHead
        eyebrow={`${KIND_LABELS[event.kind]} · ${event.institution || event.organizer || "Public event"}`}
        title={event.name}
        description={event.description || undefined}
        actions={
          <div className="flex flex-wrap gap-2">
            {normalizeExternalUrl(event.website_url) && (
              <a
                href={normalizeExternalUrl(event.website_url)!}
                target="_blank"
                rel="noopener noreferrer"
                className="btn"
              >
                Event website →
              </a>
            )}
            {normalizeExternalUrl(event.results_url) &&
              event.results_url !== event.website_url && (
              <a
                href={normalizeExternalUrl(event.results_url)!}
                target="_blank"
                rel="noopener noreferrer"
                className="btn"
              >
                Public results →
              </a>
            )}
          </div>
        }
      />

      <div className="flex flex-col" style={{ gap: "24px" }}>
        <Panel title="Event signal" meta={`${groupedResults.length} tracked results`}>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {[
              ["Results", groupedResults.length],
              ["Winners", groupedResults.filter((result) => result.is_winner).length],
              ["Linked builders", new Set(results.map((result) => result.builder_id).filter(Boolean)).size],
              ["Source", event.source_platform === "devpost" ? "Devpost" : "Official"],
            ].map(([label, value]) => (
              <div key={String(label)} className="metric">
                <p className="metric-value" style={{ fontSize: "25px" }}>
                  {value}
                </p>
                <p className="label-mono metric-label" style={{ color: "var(--sepia)" }}>
                  {label}
                </p>
              </div>
            ))}
          </div>
        </Panel>

        {groupedResults.length === 0 ? (
          <Panel title="Results and teams">
            <EmptyState
              title="No structured results linked yet."
              hint="Use the public results link above to review the event. Results will appear here once the source exposes named teams or they are manually curated."
            />
          </Panel>
        ) : (
          <Panel title="Top teams and results" meta={`${groupedResults.length} projects`}>
            <div className="flex flex-col" style={{ gap: "12px" }}>
              {groupedResults.map((result) => (
                <TeamResultCard key={result.result_id} result={result} />
              ))}
            </div>
          </Panel>
        )}
      </div>
    </div>
  );
}

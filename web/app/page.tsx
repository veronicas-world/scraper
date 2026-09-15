import Link from "next/link";
import { DiscoveryResults } from "@/components/DiscoveryResults";
import { PageHead } from "@/components/ui";
import {
  discoveryQueryString,
  discoveryTurns,
  fetchDiscoveryResults,
  parseDiscoveryTurns,
} from "@/lib/queries";

export const dynamic = "force-dynamic";

const SUGGESTED_QUERIES = [
  "top AI/ML engineers PhDs working in reinforcement learning",
  "robotics builders with recent papers",
  "biotech researchers at Stanford",
  "top computer vision students with GitHub activity",
  "labs and papers in protein design",
  "recent hackathons with strong builder teams",
];

const REFINEMENTS = [
  "Only PhDs",
  "At MIT",
  "With recent papers",
  "Sort by research",
];

function ConversationTurns({ turns }: { turns: string[] }) {
  return (
    <div className="space-y-2" style={{ marginBottom: "18px" }}>
      {turns.map((turn, index) => (
        <div
          key={`${turn}-${index}`}
          style={{
            marginLeft: "auto",
            maxWidth: "760px",
            padding: "10px 14px",
            border: "1px solid var(--line)",
            borderRadius: "8px",
            background: "var(--bg-warm)",
          }}
        >
          <p className="label-mono" style={{ fontSize: "9.5px", color: "var(--sepia-2)" }}>
            Query {index + 1}
          </p>
          <p style={{ marginTop: "4px", fontSize: "14px" }}>{turn}</p>
        </div>
      ))}
    </div>
  );
}

function QueryForm({ turns }: { turns: string[] }) {
  return (
    <form
      action="/"
      method="GET"
      className="panel"
      style={{ padding: "8px", marginTop: "18px" }}
    >
      {turns.map((turn, index) => (
        <input key={`${turn}-${index}`} type="hidden" name="q" value={turn} />
      ))}
      <div className="flex flex-wrap gap-2">
        <input
          type="text"
          name="q"
          className="field"
          placeholder={
            turns.length
              ? "Refine this search, e.g. only PhDs at MIT"
              : "Ask about people, papers, labs, or events"
          }
          aria-label="Discovery query"
          style={{ flex: "1 1 420px" }}
        />
        <button type="submit" className="btn btn-primary">
          {turns.length ? "Refine search" : "Discover"}
        </button>
      </div>
    </form>
  );
}

export default async function DiscoveryPage({
  searchParams,
}: {
  searchParams: { q?: string | string[] };
}) {
  const turns = discoveryTurns(searchParams.q);
  const state = parseDiscoveryTurns(turns);
  const results = state.turns.length
    ? await fetchDiscoveryResults(state.filters, state.terms)
    : null;

  return (
    <div style={{ maxWidth: "1040px", margin: "0 auto" }}>
      <div style={{ maxWidth: "820px", margin: "0 auto" }}>
        <PageHead
          eyebrow="Discover"
          title="Find the people and research behind the next build."
          description="Ask a recruiting or research question. Refine the results with follow-ups, using the public-data graph already indexed here."
          actions={
            <Link href="/dashboard" className="btn">
              Open dashboard
            </Link>
          }
        />

        <QueryForm turns={state.turns} />

        {!results ? (
          <div style={{ marginTop: "22px" }}>
            <p className="label-mono" style={{ fontSize: "10.5px" }}>
              Try a search
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2" style={{ marginTop: "10px" }}>
              {SUGGESTED_QUERIES.map((query) => (
                <Link
                  key={query}
                  href={discoveryQueryString([query])}
                  className="row-link"
                  style={{
                    display: "block",
                    padding: "13px 15px",
                    border: "1px solid var(--line-soft)",
                    borderRadius: "8px",
                    fontSize: "13.5px",
                    lineHeight: 1.4,
                  }}
                >
                  {query}
                </Link>
              ))}
            </div>
            <p
              style={{
                marginTop: "16px",
                fontSize: "11.5px",
                color: "var(--sepia-2)",
              }}
            >
              Deterministic search across indexed builders, papers, labs, and events. No chatbot or external model API required.
            </p>
          </div>
        ) : (
          <div style={{ marginTop: "22px" }}>
            <ConversationTurns turns={state.turns} />
            <div className="flex flex-wrap items-center justify-between gap-3" style={{ marginBottom: "12px" }}>
              <div>
                <p className="label-mono" style={{ fontSize: "10.5px" }}>
                  Discovery results
                </p>
                <p style={{ marginTop: "4px", fontSize: "12px", color: "var(--sepia-2)" }}>
                  Refine the current search to narrow the answer.
                </p>
              </div>
              <Link href="/" className="eyebrow" style={{ color: "var(--sepia)" }}>
                Clear conversation
              </Link>
            </div>
            <DiscoveryResults results={results} />
            <div style={{ marginTop: "18px" }}>
              <p className="label-mono" style={{ fontSize: "10.5px" }}>
                Suggested refinements
              </p>
              <div className="flex flex-wrap gap-2" style={{ marginTop: "9px" }}>
                {REFINEMENTS.map((refinement) => (
                  <Link
                    key={refinement}
                    href={discoveryQueryString([...state.turns, refinement])}
                    className="chip"
                  >
                    {refinement}
                  </Link>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

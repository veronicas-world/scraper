import { Suspense } from "react";
import { FormationBoard, BoardSource } from "@/components/FormationBoard";
import { MetricCell, UnavailableState } from "@/components/ui";
import {
  fetchFormationBoard,
  fetchLabRollup,
  fetchOutreachStats,
  fetchSourceHealth,
  SOURCE_LABELS,
  STALE_AFTER_HOURS,
} from "@/lib/queries";

export const dynamic = "force-dynamic";

// The four sources the design calls out on the landing.
const LANDING_SOURCES = ["arxiv", "github", "devpost", "semantic_scholar"];

function healthStatus(
  health: {
    lastStatus: string;
    hoursSinceSuccess: number | null;
  }
): BoardSource {
  const hours =
    health.hoursSinceSuccess == null
      ? "never"
      : health.hoursSinceSuccess < 1
        ? "just ran"
        : `${Math.round(health.hoursSinceSuccess)}h`;
  if (health.lastStatus === "success") {
    // A successful run that is older than a nightly cycle means a run was
    // missed; calling that "OK" would hide a stalled collector.
    const stale =
      health.hoursSinceSuccess == null ||
      health.hoursSinceSuccess > STALE_AFTER_HOURS;
    return {
      label: "",
      status: `${stale ? "STALE" : "OK"} · ${hours}`,
      tone: stale ? "warn" : "pos",
    };
  }
  if (health.lastStatus === "partial") {
    return { label: "", status: `SLOW · ${hours}`, tone: "warn" };
  }
  if (health.lastStatus === "skipped") {
    return { label: "", status: `SKIPPED · ${hours}`, tone: "warn" };
  }
  return { label: "", status: `DOWN · ${hours}`, tone: "neg" };
}

function LandingSkeleton() {
  return (
    <>
      <div className="metrics-band">
        {Array.from({ length: 5 }).map((_, index) => (
          <div key={index} className="metric-cell">
            <div style={{ width: 64, height: 30, background: "var(--bg-field)" }} />
            <div
              style={{
                width: 96,
                height: 9,
                background: "var(--bg-field)",
                marginTop: 10,
              }}
            />
            <div
              style={{
                width: 72,
                height: 11,
                background: "var(--bg-field)",
                marginTop: 8,
              }}
            />
          </div>
        ))}
      </div>
      <div className="board-grid">
        <div className="board-card">
          <div className="board-head">
            <div style={{ width: 220, height: 9, background: "var(--bg-field)" }} />
          </div>
          <div className="board-columns" style={{ background: "transparent" }}>
            <div style={{ width: 320, height: 9, background: "var(--bg-field)" }} />
          </div>
          {Array.from({ length: 7 }).map((_, index) => (
            <div key={index} className="skeleton-row" />
          ))}
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          {Array.from({ length: 3 }).map((_, index) => (
            <div
              key={index}
              className="board-card"
              style={{ padding: 18, height: 150, background: "var(--bg-field)", border: "none" }}
            />
          ))}
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="board-card" style={{ padding: 18, height: 250, background: "var(--bg-field)", border: "none" }} />
          <div className="board-card" style={{ padding: 18, height: 180, background: "var(--bg-field)", border: "none" }} />
        </div>
      </div>
    </>
  );
}

async function LandingContent() {
  const [board, labRollup, outreach, health] = await Promise.all([
    fetchFormationBoard(),
    fetchLabRollup(),
    fetchOutreachStats(),
    fetchSourceHealth(),
  ]);

  const sources: BoardSource[] = LANDING_SOURCES.map((key) => {
    const row = (health || []).find((item) => item.source === key);
    if (!row) {
      return {
        label: SOURCE_LABELS[key] || key,
        status: "—",
        tone: "neg",
      } as BoardSource;
    }
    return {
      ...healthStatus(row),
      label: SOURCE_LABELS[key] || key,
    };
  });

  if (!board) {
    return (
      <>
        <div className="metrics-band">
          <MetricCell value="—" label="FORMING NOW" lead note="Coverage unavailable" />
          <MetricCell value="—" label="INCORPORATED" note="Coverage unavailable" />
          <MetricCell value="—" label="HIRING" note="Coverage unavailable" />
          <MetricCell
            value={labRollup ? labRollup.spinouts : "—"}
            label="LAB SPINOUTS"
            note={labRollup ? `Across ${labRollup.labs} labs` : undefined}
          />
          <MetricCell
            value={outreach ? outreach.total : "—"}
            label="IN OUTREACH"
            note={outreach ? `${outreach.awaiting} awaiting reply` : undefined}
          />
        </div>
        <div className="board-grid">
          <div className="board-card">
            <UnavailableState label="The formation board" />
          </div>
          <div className="board-card" style={{ padding: 18 }}>
            <UnavailableState label="Formation context" />
          </div>
          <div className="board-card" style={{ padding: 18 }}>
            <UnavailableState label="Builder detail" />
          </div>
        </div>
      </>
    );
  }

  return (
    <>
      <div className="metrics-band">
        <MetricCell
          value={board.formingNow.toLocaleString()}
          label="FORMING NOW"
          note={`${board.totalSignals.toLocaleString()} formation signals on file`}
          lead
        />
        <MetricCell
          value={board.incorporated.toLocaleString()}
          label="INCORPORATED"
          note="Company affiliation found"
        />
        <MetricCell
          value={board.hiring.toLocaleString()}
          label="HIRING"
          note={
            board.hiring === 0
              ? "No hiring signal collected yet"
              : "Hiring language found"
          }
        />
        <MetricCell
          value={labRollup ? labRollup.spinouts : "—"}
          label="LAB SPINOUTS"
          note={labRollup ? `Across ${labRollup.labs} labs` : "Coverage unavailable"}
        />
        <MetricCell
          value={outreach ? outreach.total : "—"}
          label="IN OUTREACH"
          note={outreach ? `${outreach.awaiting} awaiting reply` : "Coverage unavailable"}
        />
      </div>

      <FormationBoard
        rows={board.rows}
        formingNow={board.formingNow}
        signalTypes={board.signalTypes}
        origins={board.origins}
        withoutSchool={board.withoutSchool}
        sources={sources}
        seeAllHref="/formation"
      />
    </>
  );
}

export default function LandingPage() {
  return (
    <div className="landing">
      <Suspense fallback={<LandingSkeleton />}>
        <LandingContent />
      </Suspense>
    </div>
  );
}

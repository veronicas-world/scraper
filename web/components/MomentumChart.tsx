"use client";

import { BuilderSnapshot } from "@/lib/supabase";

const width = 520;
const height = 150;
const padding = 12;

export function MomentumChart({ snapshots }: { snapshots: BuilderSnapshot[] }) {
  if (snapshots.length < 2) {
    return (
      <div
        className="text-sepia"
        style={{
          border: "1px solid var(--line-soft)",
          padding: "18px",
          fontSize: "13px",
          lineHeight: 1.5,
        }}
      >
        Momentum will appear after the next scrape. The platform stores each
        score and GitHub snapshot so changes become visible over time.
      </div>
    );
  }

  const scores = snapshots.map((snapshot) => snapshot.builder_score);
  const min = Math.max(0, Math.floor(Math.min(...scores) - 5));
  const max = Math.min(100, Math.ceil(Math.max(...scores) + 5));
  const range = Math.max(max - min, 1);
  const points = scores
    .map((score, index) => {
      const x = padding + (index / (scores.length - 1)) * (width - padding * 2);
      const y = height - padding - ((score - min) / range) * (height - padding * 2);
      return `${x},${y}`;
    })
    .join(" ");
  const latest = snapshots[snapshots.length - 1];
  const previous = snapshots[snapshots.length - 2];
  const delta = latest.builder_score - previous.builder_score;

  return (
    <div>
      <div className="flex items-end justify-between mb-3">
        <div>
          <p className="label-mono text-sepia" style={{ fontSize: "10px" }}>
            Score momentum
          </p>
          <p className="text-ink" style={{ fontSize: "24px", marginTop: "4px" }}>
            {delta >= 0 ? "+" : ""}
            {delta.toFixed(1)}{" "}
            <span className="text-sepia" style={{ fontSize: "13px" }}>
              since last snapshot
            </span>
          </p>
        </div>
        <p className="text-sepia-2" style={{ fontSize: "11px" }}>
          {snapshots.length} snapshots
        </p>
      </div>
      <div style={{ overflowX: "auto" }}>
        <svg
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label="Builder score momentum"
          style={{ width: "100%", minWidth: "360px", height: "150px" }}
        >
          <line x1={padding} x2={width - padding} y1={height - padding} y2={height - padding} stroke="var(--line)" />
          <polyline fill="none" stroke="var(--ink)" strokeWidth="2.5" points={points} />
          {scores.map((score, index) => {
            const [x, y] = points.split(" ")[index].split(",");
            return <circle key={`${x}-${y}`} cx={x} cy={y} r="3.5" fill="var(--ink)" />;
          })}
        </svg>
      </div>
      <div className="flex justify-between text-sepia-2" style={{ fontSize: "10px" }}>
        <span>{new Date(snapshots[0].snapshot_at).toLocaleDateString()}</span>
        <span>{new Date(latest.snapshot_at).toLocaleDateString()}</span>
      </div>
    </div>
  );
}

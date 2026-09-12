import { EmptyState } from "@/components/ui";

interface ScoreBreakdownProps {
  scores: Record<string, number>;
  details: Record<string, Record<string, unknown>>;
}

const COMPONENT_LABELS: Record<string, string> = {
  github_activity: "GitHub Activity",
  project_quality: "Project Quality",
  hackathon_performance: "Hackathon Performance",
  tech_stack_relevance: "Tech Stack",
  student_verification: "Student Verification",
  online_presence: "Online Presence",
  network_signals: "Network Signals",
};

export function ScoreBreakdown({ scores, details }: ScoreBreakdownProps) {
  const entries = Object.entries(scores || {});

  if (entries.length === 0) {
    return (
      <EmptyState
        title="No component scores stored."
        hint="Re-run the scraper to persist scoring detail."
      />
    );
  }

  return (
    <div className="space-y-4">
      {entries.map(([component, score]) => (
        <div key={component}>
          <div className="flex items-baseline justify-between gap-3">
            <span className="eyebrow" style={{ color: "var(--sepia)" }}>
              {COMPONENT_LABELS[component] || component.replace(/_/g, " ")}
            </span>
            <span className="num" style={{ fontSize: "13.5px" }}>
              {score.toFixed(1)}
            </span>
          </div>
          <div className="bar-track" style={{ marginTop: "6px" }}>
            <div
              className="bar-fill"
              style={{ width: `${Math.min(Math.max(score, 0), 100)}%` }}
            />
          </div>
          {details?.[component] && (
            <div
              className="flex flex-wrap gap-3"
              style={{
                marginTop: "6px",
                fontSize: "11px",
                color: "var(--sepia-2)",
              }}
            >
              {Object.entries(details[component]).map(([key, value]) => (
                <span key={key}>
                  {key.replace(/_/g, " ")}: {String(value)}
                </span>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

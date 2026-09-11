"use client";

interface ScoreBreakdownProps {
  scores: Record<string, number>;
  details: Record<string, any>;
}

const componentLabels: Record<string, string> = {
  github_activity: "GitHub Activity",
  project_quality: "Project Quality",
  hackathon_performance: "Hackathon Performance",
  tech_stack_relevance: "Tech Stack",
  student_verification: "Student Verification",
  online_presence: "Online Presence",
  network_signals: "Network Signals",
};

export function ScoreBreakdown({ scores, details }: ScoreBreakdownProps) {
  return (
    <div className="space-y-4">
      {Object.entries(scores).map(([component, score]) => (
        <div key={component}>
          <div className="flex justify-between mb-1">
            <span className="label-mono text-sepia" style={{ fontSize: "10.5px" }}>
              {componentLabels[component] || component}
            </span>
            <span className="text-ink" style={{ fontSize: "14px", fontWeight: 400 }}>
              {score.toFixed(1)}
            </span>
          </div>
          <div
            style={{
              height: "3px",
              background: "var(--line)",
              borderRadius: "100px",
              overflow: "hidden",
            }}
          >
            <div
              style={{
                height: "100%",
                background: "var(--ink)",
                borderRadius: "100px",
                transition: "width 0.6s ease",
                width: `${Math.min(score, 100)}%`,
              }}
            />
          </div>
          {details[component] && (
            <div className="text-sepia-2" style={{ marginTop: "4px", fontSize: "11px" }}>
              {Object.entries(details[component]).map(([k, v]) => (
                <span key={k} style={{ marginRight: "16px" }}>
                  {k}: {String(v)}
                </span>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

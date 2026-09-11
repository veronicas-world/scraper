export function Stats({ stats }: { stats: {
  total: number; guild: number; investment: number; verified: number;
  topUniversities: { name: string; count: number }[];
} }) {
  const cards = [
    { label: "Total Builders", value: stats.total },
    { label: "Guild Candidates", value: stats.guild },
    { label: "Investment Candidates", value: stats.investment },
    { label: "Verified Students", value: stats.verified },
  ];

  return (
    <div className="space-y-6">
      <div
        className="grid grid-cols-2 md:grid-cols-4"
        style={{ borderBottom: "1px solid var(--line)" }}
      >
        {cards.map((card, i) => (
          <div
            key={card.label}
            style={{
              borderTop: "1px solid var(--line)",
              padding: "24px 0",
              paddingLeft: i > 0 ? "28px" : "0",
            }}
          >
            <p className="text-ink" style={{ fontSize: "32px", fontWeight: 300, lineHeight: 1, margin: 0 }}>
              {card.value.toLocaleString()}
            </p>
            <p className="label-mono text-sepia" style={{ marginTop: "10px" }}>
              {card.label}
            </p>
          </div>
        ))}
      </div>

      {stats.topUniversities.length > 0 && (
        <div>
          <p className="label-mono text-sepia" style={{ marginBottom: "14px" }}>
            Top Universities
          </p>
          <div className="flex flex-wrap gap-2">
            {stats.topUniversities.map((uni) => (
              <a
                key={uni.name}
                href={`/?university=${encodeURIComponent(uni.name)}`}
                className="text-ink-2 hover:text-ink transition-colors"
                style={{
                  border: "1px solid var(--line)",
                  borderRadius: "100px",
                  padding: "6px 14px",
                  fontSize: "13px",
                  fontWeight: 300,
                  transition: "all 0.22s",
                }}
              >
                {uni.name} ({uni.count.toLocaleString()})
              </a>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

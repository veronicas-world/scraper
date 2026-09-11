import { supabase, Builder, BuilderSnapshot, Project, Outreach } from "@/lib/supabase";
import { ScoreBreakdown } from "@/components/ScoreBreakdown";
import { OutreachForm } from "@/components/OutreachForm";
import { MomentumChart } from "@/components/MomentumChart";
import Link from "next/link";

export const revalidate = 60;

export default async function BuilderProfilePage({
  params,
}: {
  params: { id: string };
}) {
  let builder: Builder | null = null;
  let projects: Project[] = [];
  let outreach: Outreach[] = [];
  let snapshots: BuilderSnapshot[] = [];

  try {
    const { data: builderData } = await supabase
      .from("builders")
      .select("*")
      .eq("id", params.id)
      .single();
    builder = builderData as Builder;

    if (builder) {
      const { data: projData } = await supabase
        .from("projects")
        .select("*")
        .eq("builder_id", params.id)
        .order("stars", { ascending: false });
      projects = (projData || []) as Project[];

      const { data: outreachData } = await supabase
        .from("outreach")
        .select("*")
        .eq("builder_id", params.id)
        .order("created_at", { ascending: false });
      outreach = (outreachData || []) as Outreach[];

      const { data: snapshotData } = await supabase
        .from("builder_snapshots")
        .select("*")
        .eq("builder_id", params.id)
        .order("snapshot_at", { ascending: true })
        .limit(30);
      snapshots = (snapshotData || []) as BuilderSnapshot[];
    }
  } catch (e) {
    console.error("Failed to fetch builder:", e);
  }

  if (!builder) {
    return (
      <div className="text-center" style={{ padding: "80px 0" }}>
        <p className="text-sepia" style={{ fontSize: "18px" }}>Builder not found.</p>
        <Link href="/" className="label-mono text-sepia hover:text-ink" style={{ fontSize: "12px", marginTop: "12px", display: "inline-block" }}>
          ← Back to leaderboard
        </Link>
      </div>
    );
  }

  const sectionLabel = (num: string, name: string) => (
    <div className="label-mono text-sepia" style={{ fontSize: "11px", letterSpacing: "0.18em" }}>
      <span className="text-sepia-3">{num}</span>
      <span className="text-ink" style={{ marginLeft: "8px" }}>{name}</span>
    </div>
  );

  return (
    <div className="space-y-8" style={{ maxWidth: "880px", margin: "0 auto" }}>
      <Link href="/" className="label-mono text-sepia hover:text-ink transition-colors" style={{ fontSize: "11px" }}>
        ← Back
      </Link>

      {/* Header */}
      <div style={{ borderTop: "1px solid var(--line)", paddingTop: "40px" }}>
        <div className="flex items-start justify-between">
          <div style={{ flex: 1 }}>
            <h1 className="text-ink" style={{ fontSize: "36px", fontWeight: 300, lineHeight: 1.1, margin: 0 }}>
              {builder.name || builder.github_username || "Unknown Builder"}
            </h1>
            {builder.bio && (
              <p className="text-ink-2" style={{ fontSize: "17px", fontWeight: 300, lineHeight: 1.62, marginTop: "16px", maxWidth: "560px" }}>
                {builder.bio}
              </p>
            )}
            <div className="flex flex-wrap gap-5 mt-4" style={{ fontSize: "13px", color: "var(--sepia)" }}>
              {builder.university && <span>{builder.university}</span>}
              {builder.github_username && (
                <a href={`https://github.com/${builder.github_username}`} target="_blank" rel="noopener" className="inline-link">
                  GitHub
                </a>
              )}
              {builder.twitter_handle && (
                <a href={`https://twitter.com/${builder.twitter_handle}`} target="_blank" rel="noopener" className="inline-link">
                  Twitter
                </a>
              )}
              {builder.website_url && (
                <a href={builder.website_url} target="_blank" rel="noopener" className="inline-link">Website</a>
              )}
              {builder.email && (
                <a href={`mailto:${builder.email}`} className="inline-link">{builder.email}</a>
              )}
            </div>
          </div>
          <div style={{ textAlign: "right" }}>
            <p className="text-ink" style={{ fontSize: "42px", fontWeight: 300, lineHeight: 1, margin: 0 }}>
              {builder.builder_score.toFixed(1)}
            </p>
            <p className="label-mono text-sepia" style={{ marginTop: "6px" }}>Score</p>
            <div className="flex gap-1 mt-3 justify-end">
              {builder.tags.map((tag) => (
                <span key={tag} className="label-mono" style={{
                  border: "1px solid var(--line)", borderRadius: "100px", padding: "3px 10px", fontSize: "9.5px", color: "var(--sepia)",
                }}>
                  {tag === "guild_candidate" ? "Guild" : tag === "investment_candidate" ? "Invest" : tag}
                </span>
              ))}
            </div>
          </div>
        </div>

        {/* Stats row */}
        <div className="flex flex-wrap gap-6 mt-6 pt-6" style={{ borderTop: "1px solid var(--line-soft)", fontSize: "13px", color: "var(--sepia)" }}>
          {builder.github_followers > 0 && <span>{builder.github_followers.toLocaleString()} followers</span>}
          {builder.github_total_repos > 0 && <span>{builder.github_total_repos} repos</span>}
          {builder.github_total_commits > 0 && <span>{builder.github_total_commits} commits</span>}
          <span>Student: {Math.round(builder.student_confidence * 100)}% confidence</span>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-10">
        {/* Highlights */}
        <div className="md:col-span-2">
          {sectionLabel("01", "Highlights")}
          <div
            className="grid grid-cols-1 md:grid-cols-3 gap-6"
            style={{ borderTop: "1px solid var(--line)", marginTop: "16px", paddingTop: "20px" }}
          >
            <div>
              <p className="label-mono text-sepia" style={{ fontSize: "10px" }}>Profile status</p>
              <p className="text-ink" style={{ fontSize: "16px", marginTop: "8px" }}>
                {builder.student_status === "verified" ? "Verified student" : "Student signal under review"}
              </p>
              <p className="text-sepia" style={{ fontSize: "12px", marginTop: "4px" }}>
                {Math.round(builder.student_confidence * 100)}% confidence
                {builder.university ? ` · ${builder.university}` : ""}
              </p>
            </div>
            <div className="md:col-span-2">
              <div className="flex flex-wrap gap-2">
                {(builder.highlights || []).map((highlight) => (
                  <span
                    key={highlight}
                    className="label-mono"
                    style={{
                      border: "1px solid var(--line)",
                      borderRadius: "100px",
                      padding: "7px 12px",
                      fontSize: "9.5px",
                      color: "var(--sepia)",
                    }}
                  >
                    {highlight}
                  </span>
                ))}
              </div>
              {(builder.student_signals || []).length > 0 && (
                <p className="text-sepia-2" style={{ fontSize: "11px", lineHeight: 1.5, marginTop: "14px" }}>
                  Evidence: {builder.student_signals.join(" · ")}
                </p>
              )}
            </div>
          </div>
        </div>

        {/* Projects */}
        <div>
          {sectionLabel("02", "Projects")}
          <div style={{ borderTop: "1px solid var(--line)", marginTop: "16px" }}>
            {projects.length === 0 ? (
              <p className="text-sepia-2" style={{ fontSize: "14px", padding: "20px 0" }}>No projects found.</p>
            ) : (
              projects.map((project) => (
                <div key={project.id} className="row-link" style={{ borderBottom: "1px solid var(--line-soft)", padding: "18px 0" }}>
                  <a
                    href={project.url || project.repo_url || "#"}
                    target="_blank"
                    rel="noopener"
                    className="text-ink hover:text-ink"
                    style={{ fontSize: "15px", fontWeight: 400, borderBottom: "1px solid transparent" }}
                  >
                    {project.name}
                  </a>
                  {project.description && (
                    <p className="text-sepia" style={{ fontSize: "13px", fontWeight: 300, lineHeight: 1.5, marginTop: "6px" }}>
                      {project.description.slice(0, 140)}
                      {project.description.length > 140 ? "…" : ""}
                    </p>
                  )}
                  <div className="flex flex-wrap gap-3 mt-2" style={{ fontSize: "11px", color: "var(--sepia-2)" }}>
                    {project.is_winner && <span style={{ color: "var(--ink)" }}>★ Winner</span>}
                    {project.hackathon_name && <span>{project.hackathon_name}</span>}
                    {project.stars > 0 && <span>{project.stars} stars</span>}
                    {project.forks > 0 && <span>{project.forks} forks</span>}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Score + Outreach */}
        <div className="space-y-8">
          <div>
            {sectionLabel("03", "Score Breakdown")}
            <div style={{ borderTop: "1px solid var(--line)", marginTop: "16px", paddingTop: "20px" }}>
              <ScoreBreakdown
                scores={builder.component_scores || {}}
                details={builder.component_details || {}}
              />
            </div>
          </div>

          <div>
            {sectionLabel("04", "Outreach")}
            <div style={{ borderTop: "1px solid var(--line)", marginTop: "16px", paddingTop: "20px" }}>
              {outreach.length > 0 && (
                <div className="space-y-2 mb-5">
                  {outreach.map((o) => (
                    <div key={o.id} style={{ border: "1px solid var(--line-soft)", borderRadius: "4px", padding: "10px 14px" }}>
                      <div className="flex justify-between" style={{ fontSize: "12px" }}>
                        <span className="text-ink-2 label-mono" style={{ fontSize: "10px" }}>{o.status}</span>
                        <span className="text-sepia-2 label-mono" style={{ fontSize: "10px" }}>{o.context}</span>
                      </div>
                      {o.notes && <p className="text-sepia" style={{ fontSize: "13px", marginTop: "6px", fontWeight: 300 }}>{o.notes}</p>}
                    </div>
                  ))}
                </div>
              )}
              <OutreachForm builderId={builder.id} />
            </div>
          </div>
        </div>

        {/* Momentum */}
        <div className="md:col-span-2">
          {sectionLabel("05", "Momentum")}
          <div style={{ borderTop: "1px solid var(--line)", marginTop: "16px", paddingTop: "20px" }}>
            <MomentumChart snapshots={snapshots} />
          </div>
        </div>
      </div>
    </div>
  );
}

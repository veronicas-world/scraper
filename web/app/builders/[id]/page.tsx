import Link from "next/link";
import {
  supabase,
  Builder,
  BuilderSnapshot,
  Grant,
  Outreach,
  Patent,
  Project,
} from "@/lib/supabase";
import {
  fetchBuilderGrants,
  fetchBuilderFormationSignals,
  fetchBuilderPatents,
  formatMoney,
  grantSourceLabel,
  sectorLabel,
} from "@/lib/queries";
import { normalizeExternalUrl } from "@/lib/urls";
import { ScoreBreakdown } from "@/components/ScoreBreakdown";
import { OutreachForm } from "@/components/OutreachForm";
import { EditBuilderForm } from "@/components/EditBuilderForm";
import { MomentumChart } from "@/components/MomentumChart";
import { EmptyState, Panel, TagBadges } from "@/components/ui";

export const dynamic = "force-dynamic";

export default async function BuilderProfilePage({
  params,
}: {
  params: { id: string };
}) {
  let builder: Builder | null = null;
  let projects: Project[] = [];
  let outreach: Outreach[] = [];
  let snapshots: BuilderSnapshot[] = [];
  let grants: Grant[] = [];
  let patents: Patent[] = [];
  let formationSignals: Awaited<
    ReturnType<typeof fetchBuilderFormationSignals>
  > = [];

  try {
    const { data: builderData } = await supabase
      .from("builders")
      .select("*")
      .eq("id", params.id)
      .single();
    builder = builderData as Builder;

    if (builder) {
      const [projRes, outreachRes, snapRes, signalRows] = await Promise.all([
        supabase
          .from("projects")
          .select("*")
          .eq("builder_id", params.id)
          .order("stars", { ascending: false }),
        supabase
          .from("outreach")
          .select("*")
          .eq("builder_id", params.id)
          .order("created_at", { ascending: false }),
        supabase
          .from("builder_snapshots")
          .select("*")
          .eq("builder_id", params.id)
          .order("snapshot_at", { ascending: true })
          .limit(30),
        fetchBuilderFormationSignals(params.id),
      ]);
      projects = (projRes.data || []) as Project[];
      outreach = (outreachRes.data || []) as Outreach[];
      snapshots = (snapRes.data || []) as BuilderSnapshot[];
      formationSignals = signalRows;

      if (builder.grant_count > 0) {
        grants = await fetchBuilderGrants(builder.name, builder.university);
      }
      if (builder.patent_count > 0) {
        patents = await fetchBuilderPatents(builder.name, builder.university);
      }
    }
  } catch (e) {
    console.error("Failed to fetch builder:", e);
  }

  if (!builder) {
    return (
      <div className="panel">
        <EmptyState
          title="Builder not found."
        hint="This profile is not available at this URL. It may have moved or the link may be stale."
        />
        <div style={{ textAlign: "center", paddingBottom: "32px" }}>
          <Link href="/leaderboard" className="btn">
            Back to leaderboard
          </Link>
        </div>
      </div>
    );
  }

  const stats = [
    builder.github_followers > 0
      ? `${builder.github_followers.toLocaleString()} followers`
      : null,
    builder.github_total_repos > 0 ? `${builder.github_total_repos} repos` : null,
    builder.github_total_commits > 0
      ? `${builder.github_total_commits.toLocaleString()} commits`
      : null,
    builder.github_total_prs > 0 ? `${builder.github_total_prs} PRs` : null,
    builder.grant_count > 0
      ? `${builder.grant_count} grant${builder.grant_count !== 1 ? "s" : ""} · ${formatMoney(builder.funding_total)}`
      : null,
    builder.patent_count > 0
      ? `${builder.patent_count} patent${builder.patent_count !== 1 ? "s" : ""}`
      : null,
    builder.company_formation_score > 0
      ? `${builder.company_formation_score.toFixed(0)} formation signal score`
      : null,
    `${Math.round(builder.student_confidence * 100)}% student confidence`,
  ].filter(Boolean) as string[];

  const freshnessLabel = builder.needs_reverification
    ? "Needs re-verification"
    : builder.graduation_flag === "current_student"
      ? "Current student signal"
      : builder.graduation_flag === "possibly_graduated"
        ? "Possibly graduated"
        : "Position unclassified";
  const freshnessColor = builder.needs_reverification
    ? "var(--drf)"
    : builder.graduation_flag === "current_student"
      ? "var(--guild)"
      : "var(--sepia)";
  const formatCheckedAt = (value: string | null) =>
    value ? new Date(value).toLocaleDateString() : "Not checked yet";

  return (
    <div>
      <Link
        href="/leaderboard"
        className="eyebrow"
        style={{ color: "var(--sepia)" }}
      >
        ← Leaderboard
      </Link>

      <div className="page-head" style={{ marginTop: "14px" }}>
        <div className="flex flex-wrap items-start justify-between gap-6">
          <div style={{ maxWidth: "640px" }}>
            <h1 className="display" style={{ fontSize: "clamp(26px, 3.4vw, 38px)" }}>
              {builder.name || builder.github_username || "Unknown Builder"}
            </h1>
            {builder.bio && (
              <p className="lede" style={{ marginTop: "14px" }}>
                {builder.bio}
              </p>
            )}
            <div
              className="flex flex-wrap gap-4"
              style={{ marginTop: "16px", fontSize: "13px", color: "var(--sepia)" }}
            >
              {builder.university && <span>{builder.university}</span>}
              {builder.location && <span>{builder.location}</span>}
              {builder.sector && (
                <Link
                  href={`/sectors?sector=${builder.sector}`}
                  className="inline-link"
                >
                  {sectorLabel(builder.sector)} sector
                </Link>
              )}
              {builder.github_username && (
                <a
                  href={`https://github.com/${builder.github_username}`}
                  target="_blank"
                  rel="noopener"
                  className="inline-link"
                >
                  GitHub
                </a>
              )}
              {builder.twitter_handle && (
                <a
                  href={`https://twitter.com/${builder.twitter_handle}`}
                  target="_blank"
                  rel="noopener"
                  className="inline-link"
                >
                  Twitter
                </a>
              )}
              {normalizeExternalUrl(builder.linkedin_url) && (
                <a
                  href={normalizeExternalUrl(builder.linkedin_url)!}
                  target="_blank"
                  rel="noopener"
                  className="inline-link"
                >
                  LinkedIn
                </a>
              )}
              {normalizeExternalUrl(builder.website_url) && (
                <a
                  href={normalizeExternalUrl(builder.website_url)!}
                  target="_blank"
                  rel="noopener"
                  className="inline-link"
                >
                  Website
                </a>
              )}
              {builder.email && (
                <a href={`mailto:${builder.email}`} className="inline-link">
                  {builder.email}
                </a>
              )}
            </div>
          </div>

          <div style={{ textAlign: "right" }}>
            <p className="metric-value" style={{ fontSize: "40px" }}>
              {builder.builder_score.toFixed(1)}
            </p>
            <p className="label-mono" style={{ color: "var(--sepia)", marginTop: "6px" }}>
              Builder score
            </p>
            <div className="flex justify-end" style={{ marginTop: "10px" }}>
              <TagBadges tags={builder.tags || []} />
              {builder.is_protected && (
                <span className="badge" style={{ marginLeft: "6px" }}>
                  Protected prospect
                </span>
              )}
            </div>
          </div>
        </div>

        <div
          className="flex flex-wrap gap-5"
          style={{
            marginTop: "20px",
            paddingTop: "16px",
            borderTop: "1px solid var(--line-soft)",
            fontSize: "13px",
            color: "var(--sepia)",
          }}
        >
          {stats.map((stat) => (
            <span key={stat} className="num">
              {stat}
            </span>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 space-y-4">
          <Panel
            title="Highlights"
            meta={
              builder.student_status === "verified"
                ? "Verified student"
                : "Student signal under review"
            }
          >
            {(builder.highlights || []).length === 0 ? (
              <EmptyState title="No highlights generated yet." />
            ) : (
              <div className="flex flex-wrap gap-2">
                {builder.highlights.map((highlight) => (
                  <span key={highlight} className="badge">
                    {highlight}
                  </span>
                ))}
              </div>
            )}
            {(builder.student_signals || []).length > 0 && (
              <p
                style={{
                  fontSize: "11.5px",
                  lineHeight: 1.55,
                  color: "var(--sepia-2)",
                  marginTop: "14px",
                }}
              >
                Evidence: {builder.student_signals.join(" · ")}
              </p>
            )}
          </Panel>

          <Panel
            title="Company formation evidence"
            meta={
              builder.formation_signal_count > 0
                ? `${builder.formation_signal_count} public signals`
                : "No public signals yet"
            }
          >
            {formationSignals.length === 0 ? (
              <EmptyState
                title="No company-formation evidence recorded."
                hint="Signals appear when public profiles, projects, grants, patents, or teams indicate company-building activity."
              />
            ) : (
              <div className="space-y-3">
                {formationSignals.slice(0, 12).map((signal) => (
                  <div
                    key={signal.id}
                    style={{
                      borderBottom: "1px solid var(--line-soft)",
                      paddingBottom: "10px",
                    }}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <p style={{ fontSize: "13px" }}>
                        {signal.evidence}
                      </p>
                      <span className="badge">
                        {Math.round(signal.confidence * 100)}%
                      </span>
                    </div>
                    <p
                      className="label-mono"
                      style={{
                        marginTop: "5px",
                        fontSize: "9px",
                        color: "var(--sepia-2)",
                      }}
                    >
                      {signal.signal_type.replace(/_/g, " ")} · observed{" "}
                      {new Date(signal.observed_at).toLocaleDateString()}
                      {normalizeExternalUrl(signal.source_url) ? (
                        <>
                          {" · "}
                          <a
                            href={normalizeExternalUrl(signal.source_url)!}
                            target="_blank"
                            rel="noopener"
                            className="inline-link"
                          >
                            source
                          </a>
                        </>
                      ) : null}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </Panel>

          <Panel title="Position & freshness" meta={freshnessLabel}>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <p className="label-mono" style={{ fontSize: "10px" }}>
                  Current public organization
                </p>
                <p style={{ marginTop: "7px", color: "var(--ink-2)" }}>
                  {builder.current_organization || "No current organization recorded"}
                </p>
                {builder.current_organization_type && (
                  <p style={{ marginTop: "4px", fontSize: "12px", color: "var(--sepia-2)" }}>
                    {builder.current_organization_type} · {builder.current_organization_source}
                  </p>
                )}
              </div>
              <div>
                <p className="label-mono" style={{ fontSize: "10px" }}>
                  Evidence status
                </p>
                <p style={{ marginTop: "7px", color: freshnessColor }}>
                  {freshnessLabel}
                </p>
                <p style={{ marginTop: "4px", fontSize: "12px", color: "var(--sepia-2)" }}>
                  Last reverified: {formatCheckedAt(builder.last_reverified_at)}
                </p>
              </div>
            </div>
            {builder.graduation_evidence && (
              <p
                style={{
                  marginTop: "14px",
                  fontSize: "12px",
                  lineHeight: 1.55,
                  color: "var(--sepia-2)",
                }}
              >
                Evidence: {builder.graduation_evidence}
              </p>
            )}
            <p
              style={{
                marginTop: "12px",
                fontSize: "11.5px",
                lineHeight: 1.5,
                color: "var(--sepia-3)",
              }}
            >
              GitHub checked {formatCheckedAt(builder.last_github_checked_at)} ·
              OpenAlex checked {formatCheckedAt(builder.last_openalex_checked_at)}
            </p>
          </Panel>

          <Panel title="Projects" meta={`${projects.length} tracked`} flush>
            {projects.length === 0 ? (
              <EmptyState title="No projects found for this builder." />
            ) : (
              <div>
                {projects.map((project, idx) => (
                  <div
                    key={project.id}
                    style={{
                      padding: "16px 18px",
                      borderBottom:
                        idx === projects.length - 1
                          ? "none"
                          : "1px solid var(--line-soft)",
                    }}
                  >
                    <a
                      href={project.url || project.repo_url || "#"}
                      target="_blank"
                      rel="noopener"
                      className="inline-link"
                      style={{ fontSize: "14.5px" }}
                    >
                      {project.name}
                    </a>
                    {project.description && (
                      <p
                        style={{
                          fontSize: "13px",
                          lineHeight: 1.55,
                          color: "var(--sepia)",
                          marginTop: "6px",
                        }}
                      >
                        {project.description.slice(0, 180)}
                        {project.description.length > 180 ? "…" : ""}
                      </p>
                    )}
                    <div
                      className="flex flex-wrap gap-3"
                      style={{
                        marginTop: "8px",
                        fontSize: "11.5px",
                        color: "var(--sepia-2)",
                      }}
                    >
                      {project.is_winner && (
                        <span style={{ color: "var(--guild)" }}>★ Winner</span>
                      )}
                      {project.hackathon_name && (
                        <span>{project.hackathon_name}</span>
                      )}
                      {project.stars > 0 && <span>{project.stars} stars</span>}
                      {project.forks > 0 && <span>{project.forks} forks</span>}
                      {(project.tech_stack || []).slice(0, 4).map((tech) => (
                        <span key={tech}>{tech}</span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Panel>

          {(grants.length > 0 || patents.length > 0) && (
            <Panel
              title="Commercialization"
              meta={`${formatMoney(builder.funding_total)} tracked funding`}
              flush
            >
              <div>
                {grants.map((grant, idx) => (
                  <div
                    key={grant.id}
                    style={{
                      padding: "14px 18px",
                      borderBottom:
                        idx === grants.length - 1 && patents.length === 0
                          ? "none"
                          : "1px solid var(--line-soft)",
                    }}
                  >
                    <div className="flex items-baseline justify-between gap-3">
                      <a
                        href={grant.url || "#"}
                        target="_blank"
                        rel="noopener"
                        className="inline-link"
                        style={{ fontSize: "14px" }}
                      >
                        {grant.title}
                      </a>
                      <span
                        className="num"
                        style={{ fontSize: "13px", flexShrink: 0 }}
                      >
                        {formatMoney(grant.award_amount)}
                      </span>
                    </div>
                    <div
                      className="flex flex-wrap gap-2"
                      style={{
                        marginTop: "6px",
                        fontSize: "11.5px",
                        color: "var(--sepia-2)",
                      }}
                    >
                      <span className="badge">
                        {grantSourceLabel(grant.source)}
                      </span>
                      {grant.fiscal_year && <span>FY{grant.fiscal_year}</span>}
                      {grant.organization && <span>{grant.organization}</span>}
                    </div>
                  </div>
                ))}
                {patents.map((patent, idx) => (
                  <div
                    key={patent.id}
                    style={{
                      padding: "14px 18px",
                      borderBottom:
                        idx === patents.length - 1
                          ? "none"
                          : "1px solid var(--line-soft)",
                    }}
                  >
                    <a
                      href={patent.url || "#"}
                      target="_blank"
                      rel="noopener"
                      className="inline-link"
                      style={{ fontSize: "14px" }}
                    >
                      {patent.title}
                    </a>
                    <div
                      className="flex flex-wrap gap-2"
                      style={{
                        marginTop: "6px",
                        fontSize: "11.5px",
                        color: "var(--sepia-2)",
                      }}
                    >
                      <span className="badge">Patent</span>
                      <span>US {patent.patent_number}</span>
                      {patent.patent_date && <span>{patent.patent_date}</span>}
                      {patent.assignee && <span>{patent.assignee}</span>}
                    </div>
                  </div>
                ))}
              </div>
            </Panel>
          )}

          <Panel title="Momentum" meta={`${snapshots.length} snapshots`}>
            <MomentumChart snapshots={snapshots} />
          </Panel>

          {builder.notes && (
            <Panel title="Notes">
              <p style={{ fontSize: "14px", lineHeight: 1.6, color: "var(--ink-3)", whiteSpace: "pre-wrap" }}>
                {builder.notes}
              </p>
            </Panel>
          )}
        </div>

        <div className="space-y-4">
          <Panel title="Score breakdown">
            <ScoreBreakdown
              scores={builder.component_scores || {}}
              details={builder.component_details || {}}
            />
          </Panel>

          <Panel title="Outreach" meta={`${outreach.length} logged`}>
            {outreach.length > 0 && (
              <div className="space-y-2" style={{ marginBottom: "18px" }}>
                {outreach.map((record) => (
                  <div
                    key={record.id}
                    style={{
                      border: "1px solid var(--line-soft)",
                      borderRadius: "6px",
                      padding: "10px 13px",
                      background: "var(--bg)",
                    }}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={
                          record.context === "guild"
                            ? "badge badge-guild"
                            : record.context === "drf"
                              ? "badge badge-drf"
                              : "badge"
                        }
                      >
                        {record.context || "—"}
                      </span>
                      <span className="badge">
                        {(record.status || "").replace(/_/g, " ")}
                      </span>
                    </div>
                    {record.notes && (
                      <p
                        style={{
                          fontSize: "13px",
                          marginTop: "8px",
                          lineHeight: 1.5,
                          color: "var(--ink-3)",
                        }}
                      >
                        {record.notes}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            )}
            <OutreachForm builderId={builder.id} />
          </Panel>

          <Panel title="Edit Profile">
            <EditBuilderForm
              builderId={builder.id}
              initial={{
                name: builder.name || "",
                university: builder.university || "",
                location: builder.location || "",
                bio: builder.bio || "",
                github_username: builder.github_username || "",
                linkedin_url: builder.linkedin_url || "",
                twitter_handle: builder.twitter_handle || "",
                website_url: builder.website_url || "",
                email: builder.email || "",
                is_protected: builder.is_protected,
                notes: builder.notes || "",
              }}
            />
          </Panel>
        </div>
      </div>
    </div>
  );
}

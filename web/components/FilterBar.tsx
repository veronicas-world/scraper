import Link from "next/link";
import { BuilderFilters, SECTOR_LABELS } from "@/lib/queries";

export function FilterBar({
  action,
  filters,
  matches,
}: {
  action: string;
  filters: BuilderFilters;
  matches: number;
}) {
  const hasFilters = Boolean(
    filters.tag ||
      filters.university ||
      filters.topic ||
      filters.degree_level ||
      filters.min_papers ||
      filters.min_citations ||
      filters.recent_papers ||
      filters.min_grants ||
      filters.min_patents ||
      filters.min_formation_score ||
      filters.min_score ||
      filters.sector ||
      filters.search ||
      filters.source ||
      filters.student_status ||
      filters.freshness ||
      filters.sort
  );

  return (
    <section className="panel" style={{ marginBottom: "16px" }}>
      <div className="panel-head">
        <p className="label-mono" style={{ fontSize: "10.5px" }}>
          Filters
        </p>
        <span className="num" style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}>
          {matches.toLocaleString()} matches
        </span>
      </div>
      <div className="panel-body">
        <form
          action={action}
          method="GET"
          className="grid grid-cols-1 md:grid-cols-12 gap-2"
        >
          {filters.tag && (
            <input type="hidden" name="tag" value={filters.tag} />
          )}
          <div className="md:col-span-4">
            <input
              type="text"
              name="search"
              defaultValue={filters.search || ""}
              placeholder="Name, university, or GitHub"
              className="field"
              aria-label="Search term"
            />
          </div>
          <div className="md:col-span-2">
            <input
              type="text"
              name="university"
              defaultValue={filters.university || ""}
              placeholder="University"
              className="field"
              aria-label="University"
            />
          </div>
          <div className="md:col-span-2">
            <input
              type="text"
              name="topic"
              defaultValue={filters.topic || ""}
              placeholder="Research topic"
              className="field"
              aria-label="Research topic"
            />
          </div>
          <div className="md:col-span-2">
            <select
              name="student_status"
              defaultValue={filters.student_status || ""}
              className="field"
              aria-label="Student status"
            >
              <option value="">All students</option>
              <option value="verified">Verified</option>
              <option value="unverified">Unverified</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="freshness"
              defaultValue={filters.freshness || ""}
              className="field"
              aria-label="Freshness status"
            >
              <option value="">Any freshness</option>
              <option value="needs_review">Needs re-verification</option>
              <option value="current_student">Current student signal</option>
              <option value="possibly_graduated">Possibly graduated</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="degree_level"
              defaultValue={filters.degree_level || ""}
              className="field"
              aria-label="Degree level"
            >
              <option value="">Any degree</option>
              <option value="undergraduate">Undergraduate</option>
              <option value="masters">Master&apos;s</option>
              <option value="phd">PhD</option>
              <option value="postdoc">Postdoc</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="source"
              defaultValue={filters.source || ""}
              className="field"
              aria-label="Source platform"
            >
              <option value="">All sources</option>
              <option value="github">GitHub</option>
              <option value="arxiv">arXiv</option>
              <option value="semantic_scholar">Semantic Scholar</option>
              <option value="openalex">OpenAlex</option>
              <option value="nih_reporter">NIH RePORTER</option>
              <option value="nsf_awards">NSF Awards</option>
              <option value="devpost">Devpost</option>
              <option value="manual_prospect">Prospecting</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="min_grants"
              defaultValue={filters.min_grants || ""}
              className="field"
              aria-label="Grant funding"
            >
              <option value="">Any funding</option>
              <option value="1">Has grants</option>
              <option value="3">3+ grants</option>
              <option value="5">5+ grants</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="min_formation_score"
              defaultValue={filters.min_formation_score || ""}
              className="field"
              aria-label="Company formation signal"
            >
              <option value="">Any company signal</option>
              <option value="20">Potential founder</option>
              <option value="40">Strong founder signal</option>
              <option value="60">Multiple formation signals</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="min_score"
              defaultValue={filters.min_score || ""}
              className="field"
              aria-label="Minimum score"
            >
              <option value="">Any score</option>
              <option value="20">Score 20+</option>
              <option value="30">Score 30+</option>
              <option value="40">Score 40+</option>
              <option value="50">Score 50+</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="min_papers"
              defaultValue={filters.min_papers || ""}
              className="field"
              aria-label="Minimum papers"
            >
              <option value="">Any paper count</option>
              <option value="1">1+ papers</option>
              <option value="3">3+ papers</option>
              <option value="5">5+ papers</option>
              <option value="10">10+ papers</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="recent_papers"
              defaultValue={filters.recent_papers || ""}
              className="field"
              aria-label="Recent papers"
            >
              <option value="">Any paper recency</option>
              <option value="true">Recent papers</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="sector"
              defaultValue={filters.sector || ""}
              className="field"
              aria-label="Sector"
            >
              <option value="">Any sector</option>
              {Object.entries(SECTOR_LABELS).map(([slug, label]) => (
                <option key={slug} value={slug}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="sort"
              defaultValue={filters.sort || ""}
              className="field"
              aria-label="Sort order"
            >
              <option value="">Sort by score</option>
              <option value="updated">Recently updated</option>
              <option value="followers">GitHub followers</option>
              <option value="repos">GitHub repos</option>
              <option value="commits">GitHub commits</option>
              <option value="research">Research impact</option>
              <option value="funding">Total funding</option>
              <option value="grants">Grant count</option>
              <option value="formation">Company formation signals</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <button type="submit" className="btn btn-primary w-full">
              Apply
            </button>
          </div>
          {hasFilters && (
            <div className="md:col-span-2">
              <Link href={action} className="btn w-full">
                Clear
              </Link>
            </div>
          )}
        </form>
      </div>
    </section>
  );
}

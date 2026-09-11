import { supabase, Builder } from "@/lib/supabase";
import { BuilderTable } from "@/components/BuilderTable";
import { Stats } from "@/components/Stats";
import { clsx } from "clsx";

export const revalidate = 60;
export const dynamic = "force-dynamic";

const PAGE_SIZE = 50;

export default async function DashboardPage({
  searchParams,
}: {
  searchParams: {
    tag?: string;
    university?: string;
    min_score?: string;
    search?: string;
    page?: string;
    source?: string;
    student_status?: string;
    sort?: string;
  };
}) {
  let builders: Builder[] = [];
  let stats = {
    total: 0,
    guild: 0,
    investment: 0,
    verified: 0,
    topUniversities: [] as { name: string; count: number }[],
  };

  const page = parseInt(searchParams.page || "1", 10);
  const offset = (page - 1) * PAGE_SIZE;
  let filteredCount = stats.total;

  try {
    const { count: totalCount } = await supabase
      .from("builders")
      .select("*", { count: "exact", head: true });
    stats.total = totalCount || 0;

    const { count: guildCount } = await supabase
      .from("builders")
      .select("*", { count: "exact", head: true })
      .contains("tags", ["guild_candidate"]);
    stats.guild = guildCount || 0;

    const { count: investCount } = await supabase
      .from("builders")
      .select("*", { count: "exact", head: true })
      .contains("tags", ["investment_candidate"]);
    stats.investment = investCount || 0;

    const { count: verifiedCount } = await supabase
      .from("builders")
      .select("*", { count: "exact", head: true })
      .eq("student_status", "verified");
    stats.verified = verifiedCount || 0;

    // Top universities — use RPC function for accurate counts across all records
    const { data: uniData } = await supabase.rpc("get_top_universities", { limit_count: 10 });
    if (uniData) {
      stats.topUniversities = uniData.map((row: any) => ({
        name: row.university,
        count: Number(row.count),
      }));
    }

    let query = supabase
      .from("builders")
      .select("*", { count: "exact" })
      .range(offset, offset + PAGE_SIZE - 1);

    const sortField =
      searchParams.sort === "followers"
        ? "github_followers"
        : searchParams.sort === "repos"
          ? "github_total_repos"
          : searchParams.sort === "updated"
            ? "updated_at"
            : "builder_score";
    query = query.order(sortField, { ascending: false });

    if (searchParams.tag) {
      query = query.contains("tags", [searchParams.tag]);
    }
    if (searchParams.min_score) {
      query = query.gte("builder_score", parseFloat(searchParams.min_score));
    }
    if (searchParams.university) {
      query = query.ilike("university", `%${searchParams.university}%`);
    }
    if (searchParams.search) {
      query = query.or(
        `name.ilike.%${searchParams.search}%,github_username.ilike.%${searchParams.search}%,university.ilike.%${searchParams.search}%`
      );
    }
    if (searchParams.source) {
      query = query.contains("source_platforms", [searchParams.source]);
    }
    if (searchParams.student_status) {
      query = query.eq("student_status", searchParams.student_status);
    }

    const { data, error, count } = await query;
    if (error) throw error;
    filteredCount = count || 0;
    builders = (data || []) as Builder[];
  } catch (e) {
    console.error("Failed to fetch builders:", e);
  }

  const buildUrl = (newPage: number) => {
    const params = new URLSearchParams();
    if (searchParams.tag) params.set("tag", searchParams.tag);
    if (searchParams.university) params.set("university", searchParams.university);
    if (searchParams.min_score) params.set("min_score", searchParams.min_score);
    if (searchParams.search) params.set("search", searchParams.search);
    if (searchParams.source) params.set("source", searchParams.source);
    if (searchParams.student_status) params.set("student_status", searchParams.student_status);
    if (searchParams.sort) params.set("sort", searchParams.sort);
    if (newPage > 1) params.set("page", String(newPage));
    const qs = params.toString();
    return qs ? `/?${qs}` : "/";
  };

  const hasFilters = searchParams.tag || searchParams.university || searchParams.min_score || searchParams.search || searchParams.source || searchParams.student_status || searchParams.sort;
  const totalPages = Math.ceil(filteredCount / PAGE_SIZE);

  return (
    <div className="space-y-10">
      {/* Header */}
      <div style={{ borderBottom: "1px solid var(--line)", paddingBottom: "40px" }}>
        <p className="label-mono text-sepia" style={{ marginBottom: "12px" }}>
          Discovery Platform
        </p>
        <h1
          className="text-ink"
          style={{
            fontWeight: 300,
            fontSize: "clamp(30px, 4.6vw, 52px)",
            lineHeight: 1.05,
            letterSpacing: "-0.02em",
            margin: 0,
          }}
        >
          Builder Leaderboard
        </h1>
        <p className="text-sepia" style={{ fontSize: "17px", fontWeight: 300, lineHeight: 1.62, marginTop: "16px", maxWidth: "680px" }}>
          {stats.total.toLocaleString()} builders discovered across arXiv, GitHub, and prospecting data.
          Tracking top student researchers for Guild recruiting and Dorm Room Fund investment scouting.
        </p>
      </div>

      <Stats stats={stats} />

      {/* Saved-search style segments */}
      <div className="flex flex-wrap gap-2">
        {[
          { label: "All", href: "/", active: !searchParams.tag && !searchParams.source },
          { label: "Guild", href: "/?tag=guild_candidate", active: searchParams.tag === "guild_candidate" },
          { label: "Investment", href: "/?tag=investment_candidate", active: searchParams.tag === "investment_candidate" },
          { label: "Both", href: "/?tag=both", active: searchParams.tag === "both" },
          { label: "GitHub", href: "/?source=github", active: searchParams.source === "github" },
          { label: "arXiv", href: "/?source=arxiv", active: searchParams.source === "arxiv" },
        ].map((chip) => (
          <a
            key={chip.label}
            href={chip.href}
            className={clsx("label-mono transition-all")}
            style={{
              cursor: "pointer",
              border: "1px solid rgba(21,17,13,0.22)",
              borderRadius: "100px",
              padding: "7px 16px",
              fontSize: "11px",
              letterSpacing: "0.1em",
              textTransform: "uppercase",
              color: chip.active ? "var(--bg)" : "var(--sepia)",
              background: chip.active ? "var(--ink)" : "transparent",
              borderColor: chip.active ? "var(--ink)" : "rgba(21,17,13,0.22)",
            }}
          >
            {chip.label}
          </a>
        ))}
      </div>

      {/* Search and facets */}
      <div style={{ borderTop: "1px solid var(--line)", borderBottom: "1px solid var(--line)", padding: "18px 0" }}>
        <div className="flex items-center justify-between mb-3">
          <p className="label-mono text-sepia" style={{ fontSize: "10px" }}>Find a builder</p>
          <span className="text-sepia-2" style={{ fontSize: "12px" }}>
            {filteredCount.toLocaleString()} matches
          </span>
        </div>
        <form className="grid grid-cols-1 md:grid-cols-12 gap-2" action="/" method="GET">
          {searchParams.tag && <input type="hidden" name="tag" value={searchParams.tag} />}
          <input
            type="text"
            name="search"
            defaultValue={searchParams.search || ""}
            placeholder="Search by name, university, or GitHub username"
            className="md:col-span-6 bg-bg-secondary text-ink"
            style={{
              fontSize: "15px",
              fontWeight: 300,
              borderRadius: "4px",
              padding: "10px 16px",
              border: "1px solid var(--line)",
              outline: "none",
              fontFamily: '"Times New Roman", Times, serif',
            }}
          />
          <select name="student_status" defaultValue={searchParams.student_status || ""} className="md:col-span-2 text-ink" style={{ border: "1px solid var(--line)", borderRadius: "4px", padding: "10px 12px", background: "var(--bg-warm)", fontFamily: '"Times New Roman", Times, serif' }}>
            <option value="">All students</option>
            <option value="verified">Verified</option>
            <option value="unverified">Unverified</option>
          </select>
          <select name="source" defaultValue={searchParams.source || ""} className="md:col-span-2 text-ink" style={{ border: "1px solid var(--line)", borderRadius: "4px", padding: "10px 12px", background: "var(--bg-warm)", fontFamily: '"Times New Roman", Times, serif' }}>
            <option value="">All sources</option>
            <option value="github">GitHub</option>
            <option value="arxiv">arXiv</option>
            <option value="semantic_scholar">Semantic Scholar</option>
            <option value="manual_prospect">Prospecting</option>
          </select>
          <select name="sort" defaultValue={searchParams.sort || ""} className="md:col-span-2 text-ink" style={{ border: "1px solid var(--line)", borderRadius: "4px", padding: "10px 12px", background: "var(--bg-warm)", fontFamily: '"Times New Roman", Times, serif' }}>
            <option value="">Sort: score</option>
            <option value="updated">Recently updated</option>
            <option value="followers">GitHub followers</option>
            <option value="repos">GitHub repos</option>
          </select>
          <button
            type="submit"
            className="md:col-span-2 label-mono text-bg"
            style={{ background: "var(--ink)", border: "none", borderRadius: "4px", padding: "10px 20px", cursor: "pointer" }}
          >
            Search
          </button>
          {hasFilters && (
            <a
              href="/"
              className="md:col-span-2 label-mono text-sepia"
              style={{ border: "1px solid var(--line)", borderRadius: "4px", padding: "10px 16px", textAlign: "center" }}
            >
              Clear filters
            </a>
          )}
        </form>
      </div>

      <BuilderTable builders={builders} />

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between" style={{ borderTop: "1px solid var(--line)", paddingTop: "24px" }}>
          <p className="text-sepia" style={{ fontSize: "13px", fontWeight: 300 }}>
            Page {page} of {totalPages.toLocaleString()}
          </p>
          <div className="flex gap-3">
            {page > 1 && (
              <a
                href={buildUrl(page - 1)}
                className="label-mono text-sepia hover:text-ink transition-colors"
                style={{ border: "1px solid var(--line)", borderRadius: "100px", padding: "7px 16px" }}
              >
                ← Prev
              </a>
            )}
            {page < totalPages && (
              <a
                href={buildUrl(page + 1)}
                className="label-mono text-sepia hover:text-ink transition-colors"
                style={{ border: "1px solid var(--line)", borderRadius: "100px", padding: "7px 16px" }}
              >
                Next →
              </a>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

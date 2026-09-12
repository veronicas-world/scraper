import { unstable_cache } from "next/cache";
import {
  supabase,
  Builder,
  Event,
  EventResult,
  Lab,
  LabMember,
  LabSpinout,
  Paper,
} from "./supabase";

export interface BuilderFilters {
  tag?: string;
  university?: string;
  min_score?: string;
  search?: string;
  source?: string;
  student_status?: string;
  sort?: string;
  page?: string;
}

export const SORT_FIELDS: Record<string, string> = {
  score: "builder_score",
  updated: "updated_at",
  followers: "github_followers",
  repos: "github_total_repos",
  commits: "github_total_commits",
};

export const SOURCE_LABELS: Record<string, string> = {
  github: "GitHub",
  arxiv: "arXiv",
  semantic_scholar: "Semantic Scholar",
  devpost: "Devpost",
  manual_prospect: "Prospecting",
};

// Aggregate RPCs scan the whole 40k-row builders table, so they are cached
// server-side; without this a cold request can exceed the Supabase timeout.
const AGGREGATE_TTL = 300;

/* ---------------------------------- rows --------------------------------- */

export async function fetchBuilders(
  filters: BuilderFilters,
  pageSize = 50
): Promise<{ builders: Builder[]; count: number; page: number }> {
  const page = Math.max(1, parseInt(filters.page || "1", 10) || 1);
  const offset = (page - 1) * pageSize;

  let query = supabase
    .from("builders")
    .select("*", { count: "exact" })
    .range(offset, offset + pageSize - 1)
    .order(SORT_FIELDS[filters.sort || "score"] || "builder_score", {
      ascending: false,
    });

  if (filters.tag === "both") {
    query = query.contains("tags", ["guild_candidate", "investment_candidate"]);
  } else if (filters.tag) {
    query = query.contains("tags", [filters.tag]);
  }
  if (filters.min_score) {
    query = query.gte("builder_score", parseFloat(filters.min_score));
  }
  if (filters.university) {
    query = query.ilike("university", `%${filters.university}%`);
  }
  if (filters.search) {
    query = query.or(
      `name.ilike.%${filters.search}%,github_username.ilike.%${filters.search}%,university.ilike.%${filters.search}%`
    );
  }
  if (filters.source) {
    query = query.contains("source_platforms", [filters.source]);
  }
  if (filters.student_status) {
    query = query.eq("student_status", filters.student_status);
  }

  try {
    const { data, error, count } = await query;
    if (error) throw error;
    return { builders: (data || []) as Builder[], count: count || 0, page };
  } catch (e) {
    console.error("Failed to fetch builders:", e);
    return { builders: [], count: 0, page };
  }
}

export const fetchTopBuilders = unstable_cache(
  async (tag: string | null, limit = 6): Promise<Builder[]> => {
    try {
      let query = supabase
        .from("builders")
        .select("*")
        .order("builder_score", { ascending: false })
        .limit(limit);
      if (tag) query = query.contains("tags", [tag]);
      const { data, error } = await query;
      if (error) throw error;
      return (data || []) as Builder[];
    } catch (e) {
      console.error("Failed to fetch top builders:", e);
      return [];
    }
  },
  ["top-builders"],
  { revalidate: AGGREGATE_TTL }
);

/* -------------------------------- overview ------------------------------- */

export interface Overview {
  total: number;
  guild: number;
  investment: number;
  both: number;
  verified: number;
  highScore: number;
}

const EMPTY_OVERVIEW: Overview = {
  total: 0,
  guild: 0,
  investment: 0,
  both: 0,
  verified: 0,
  highScore: 0,
};

// One RPC instead of six exact-count queries: counting 40k+ rows per filter
// separately exceeded the Supabase statement timeout.
export const fetchOverview = unstable_cache(
  async (): Promise<Overview> => {
    try {
      const { data, error } = await supabase.rpc("get_overview");
      if (error) throw error;
      const row = (data || [])[0];
      if (!row) return EMPTY_OVERVIEW;
      return {
        total: Number(row.total),
        guild: Number(row.guild),
        investment: Number(row.investment),
        both: Number(row.both_programs),
        verified: Number(row.verified),
        highScore: Number(row.high_score),
      };
    } catch (e) {
      console.error("Failed to fetch overview:", e);
      return EMPTY_OVERVIEW;
    }
  },
  ["overview"],
  { revalidate: AGGREGATE_TTL }
);

/* --------------------------------- schools ------------------------------- */

export interface SchoolStat {
  university: string;
  builders: number;
  avg_score: number;
  top_score: number;
  guild: number;
  investment: number;
  verified: number;
}

export const fetchSchoolStats = unstable_cache(
  async (limit = 40): Promise<SchoolStat[]> => {
    try {
      const { data, error } = await supabase.rpc("get_school_stats", {
        limit_count: limit,
      });
      if (error) throw error;
      return (data || []).map((row: Record<string, unknown>) => ({
        university: String(row.university),
        builders: Number(row.builders),
        avg_score: Number(row.avg_score),
        top_score: Number(row.top_score),
        guild: Number(row.guild),
        investment: Number(row.investment),
        verified: Number(row.verified),
      }));
    } catch (e) {
      console.error("Failed to fetch school stats:", e);
      return [];
    }
  },
  ["school-stats"],
  { revalidate: AGGREGATE_TTL }
);

/* ------------------------------ distributions ---------------------------- */

export interface ScoreBucket {
  bucket: string;
  low: number;
  builders: number;
}

export const fetchScoreDistribution = unstable_cache(
  async (): Promise<ScoreBucket[]> => {
    try {
      const { data, error } = await supabase.rpc("get_score_distribution");
      if (error) throw error;
      return (data || []).map((row: Record<string, unknown>) => ({
        bucket: String(row.bucket),
        low: Number(row.low),
        builders: Number(row.builders),
      }));
    } catch (e) {
      console.error("Failed to fetch score distribution:", e);
      return [];
    }
  },
  ["score-distribution"],
  { revalidate: AGGREGATE_TTL }
);

export interface SourceCount {
  platform: string;
  builders: number;
}

export const fetchSourceCounts = unstable_cache(
  async (): Promise<SourceCount[]> => {
    try {
      const { data, error } = await supabase.rpc("get_source_counts");
      if (error) throw error;
      return (data || []).map((row: Record<string, unknown>) => ({
        platform: String(row.platform),
        builders: Number(row.builders),
      }));
    } catch (e) {
      console.error("Failed to fetch source counts:", e);
      return [];
    }
  },
  ["source-counts"],
  { revalidate: AGGREGATE_TTL }
);

/* -------------------------------- outreach ------------------------------- */

export interface FunnelRow {
  context: string;
  status: string;
  records: number;
}

export const fetchOutreachFunnel = unstable_cache(
  async (): Promise<FunnelRow[]> => {
    try {
      const { data, error } = await supabase.rpc("get_outreach_funnel");
      if (error) throw error;
      return (data || []).map((row: Record<string, unknown>) => ({
        context: String(row.context),
        status: String(row.status),
        records: Number(row.records),
      }));
    } catch (e) {
      console.error("Failed to fetch outreach funnel:", e);
      return [];
    }
  },
  ["outreach-funnel"],
  { revalidate: 60 }
);

/* --------------------------------- labs ---------------------------------- */

export interface LabOverview {
  id: string;
  name: string;
  slug: string;
  university: string;
  description: string | null;
  website_url: string | null;
  focus_areas: string[];
  member_count: number;
  spinout_count: number;
}

export const fetchLabsOverview = unstable_cache(
  async (): Promise<LabOverview[]> => {
    try {
      const { data, error } = await supabase.rpc("get_labs_overview");
      if (error) throw error;
      return (data || []).map((row: Record<string, unknown>) => ({
        id: String(row.id),
        name: String(row.name),
        slug: String(row.slug),
        university: String(row.university),
        description: (row.description as string) || null,
        website_url: (row.website_url as string) || null,
        focus_areas: (row.focus_areas as string[]) || [],
        member_count: Number(row.member_count),
        spinout_count: Number(row.spinout_count),
      }));
    } catch (e) {
      console.error("Failed to fetch labs overview:", e);
      return [];
    }
  },
  ["labs-overview"],
  { revalidate: AGGREGATE_TTL }
);

export async function fetchLabBySlug(
  slug: string
): Promise<Lab | null> {
  try {
    const { data, error } = await supabase
      .from("labs")
      .select("*")
      .eq("slug", slug)
      .single();
    if (error) throw error;
    return data as Lab;
  } catch (e) {
    console.error("Failed to fetch lab:", e);
    return null;
  }
}

export async function fetchLabMembers(
  labId: string
): Promise<LabMember[]> {
  try {
    const { data, error } = await supabase
      .from("lab_members")
      .select("*")
      .eq("lab_id", labId)
      .order("is_current", { ascending: false })
      .order("name");
    if (error) throw error;
    return (data || []) as LabMember[];
  } catch (e) {
    console.error("Failed to fetch lab members:", e);
    return [];
  }
}

export async function fetchLabSpinouts(
  labId: string
): Promise<LabSpinout[]> {
  try {
    const { data, error } = await supabase
      .from("lab_spinouts")
      .select("*")
      .eq("lab_id", labId)
      .order("year_founded", { ascending: false });
    if (error) throw error;
    return (data || []) as LabSpinout[];
  } catch (e) {
    console.error("Failed to fetch lab spinouts:", e);
    return [];
  }
}

/* --------------------------------- LinkedIn ------------------------------ */

export async function fetchLinkedInBuilders(
  filters: BuilderFilters,
  pageSize = 50
): Promise<{ builders: Builder[]; count: number; page: number }> {
  const page = Math.max(1, parseInt(filters.page || "1", 10) || 1);
  const offset = (page - 1) * pageSize;

  let query = supabase
    .from("builders")
    .select("*", { count: "exact" })
    .not("linkedin_url", "is", null)
    .range(offset, offset + pageSize - 1)
    .order(SORT_FIELDS[filters.sort || "score"] || "builder_score", {
      ascending: false,
    });

  if (filters.tag === "both") {
    query = query.contains("tags", ["guild_candidate", "investment_candidate"]);
  } else if (filters.tag) {
    query = query.contains("tags", [filters.tag]);
  }
  if (filters.university) {
    query = query.ilike("university", `%${filters.university}%`);
  }
  if (filters.student_status) {
    query = query.eq("student_status", filters.student_status);
  }

  try {
    const { data, error, count } = await query;
    if (error) throw error;
    return { builders: (data || []) as Builder[], count: count || 0, page };
  } catch (e) {
    console.error("Failed to fetch LinkedIn builders:", e);
    return { builders: [], count: 0, page };
  }
}

export async function fetchMissingLinkedInBuilders(
  limit = 20
): Promise<Builder[]> {
  try {
    const { data, error } = await supabase
      .from("builders")
      .select("*")
      .or("linkedin_url.is.null")
      .order("builder_score", { ascending: false })
      .limit(limit);
    if (error) throw error;
    return (data || []) as Builder[];
  } catch (e) {
    console.error("Failed to fetch missing-LinkedIn builders:", e);
    return [];
  }
}

export const fetchLinkedInStats = unstable_cache(
  async (): Promise<{
    total: number;
    withLinkedIn: number;
    verifiedWithLinkedIn: number;
  }> => {
    try {
      const [totalRes, liRes, verifiedLiRes] = await Promise.all([
        supabase.from("builders").select("id", { count: "exact", head: true }),
        supabase
          .from("builders")
          .select("id", { count: "exact", head: true })
          .not("linkedin_url", "is", null),
        supabase
          .from("builders")
          .select("id", { count: "exact", head: true })
          .not("linkedin_url", "is", null)
          .eq("student_status", "verified"),
      ]);
      return {
        total: totalRes.count || 0,
        withLinkedIn: liRes.count || 0,
        verifiedWithLinkedIn: verifiedLiRes.count || 0,
      };
    } catch (e) {
      console.error("Failed to fetch LinkedIn stats:", e);
      return { total: 0, withLinkedIn: 0, verifiedWithLinkedIn: 0 };
    }
  },
  ["linkedin-stats"],
  { revalidate: AGGREGATE_TTL }
);

/* --------------------------------- papers -------------------------------- */

export const fetchTopPapers = unstable_cache(
  async (limit = 50, minYear = 2020): Promise<Paper[]> => {
    try {
      const { data, error } = await supabase.rpc("get_top_papers", {
        limit_count: limit,
        min_year: minYear,
      });
      if (error) throw error;
      return (data || []) as Paper[];
    } catch (e) {
      console.error("Failed to fetch top papers:", e);
      return [];
    }
  },
  ["top-papers"],
  { revalidate: AGGREGATE_TTL }
);

export interface PaperFieldStat {
  field: string;
  paper_count: number;
  avg_importance: number;
}

export const fetchPaperFieldStats = unstable_cache(
  async (): Promise<PaperFieldStat[]> => {
    try {
      const { data, error } = await supabase.rpc("get_paper_field_stats");
      if (error) throw error;
      return (data || []).map((row: Record<string, unknown>) => ({
        field: String(row.field),
        paper_count: Number(row.paper_count),
        avg_importance: Number(row.avg_importance),
      }));
    } catch (e) {
      console.error("Failed to fetch paper field stats:", e);
      return [];
    }
  },
  ["paper-field-stats"],
  { revalidate: AGGREGATE_TTL }
);

/* --------------------------------- events -------------------------------- */

export const fetchEventsOverview = unstable_cache(
  async (): Promise<Event[]> => {
    try {
      const { data, error } = await supabase.rpc("get_events_overview");
      if (error) throw error;
      return (data || []) as Event[];
    } catch (e) {
      console.error("Failed to fetch events overview:", e);
      return [];
    }
  },
  ["events-overview"],
  { revalidate: AGGREGATE_TTL }
);

export async function fetchEventBySlug(slug: string): Promise<Event | null> {
  try {
    const { data, error } = await supabase
      .from("events")
      .select("*")
      .eq("slug", slug)
      .single();
    if (error) throw error;
    return data as Event;
  } catch (e) {
    console.error("Failed to fetch event:", e);
    return null;
  }
}

export async function fetchEventResults(slug: string): Promise<EventResult[]> {
  try {
    const { data, error } = await supabase.rpc("get_event_results", {
      event_slug: slug,
    });
    if (error) throw error;
    return (data || []) as EventResult[];
  } catch (e) {
    console.error("Failed to fetch event results:", e);
    return [];
  }
}

/* --------------------------------- helpers ------------------------------- */

export function buildQueryString(
  filters: BuilderFilters,
  overrides: Partial<BuilderFilters> = {}
): string {
  const merged = { ...filters, ...overrides };
  const params = new URLSearchParams();
  (Object.keys(merged) as (keyof BuilderFilters)[]).forEach((key) => {
    const value = merged[key];
    if (value && !(key === "page" && value === "1")) {
      params.set(key, String(value));
    }
  });
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

import { unstable_cache } from "next/cache";
import {
  supabase,
  Builder,
  CompanyFormationSignal,
  Event,
  EventResult,
  Grant,
  Lab,
  LabMember,
  LabSpinout,
  Paper,
  Patent,
} from "./supabase";

// A type alias (not an interface) so it satisfies the generic record types in
// buildQueryString and Pagination via TypeScript's implicit index signature.
export type BuilderFilters = {
  tag?: string;
  university?: string;
  topic?: string;
  topics?: string;
  degree_level?: string;
  min_papers?: string;
  min_citations?: string;
  min_commits?: string;
  recent_papers?: string;
  min_grants?: string;
  min_patents?: string;
  min_formation_score?: string;
  min_score?: string;
  search?: string;
  source?: string;
  student_status?: string;
  freshness?: string;
  sort?: string;
  page?: string;
}

export const SORT_FIELDS: Record<string, string> = {
  score: "builder_score",
  updated: "updated_at",
  followers: "github_followers",
  repos: "github_total_repos",
  commits: "github_total_commits",
  research: "research_impact_score",
  funding: "funding_total",
  grants: "grant_count",
  formation: "company_formation_score",
};

const TOPIC_ALIASES: Record<string, string> = {
  robotics: "robotics",
  robotic: "robotics",
  "computer vision": "computer-vision",
  "computer-vision": "computer-vision",
  "machine vision": "computer-vision",
  biotech: "biotech",
  biotechnology: "biotech",
  genomics: "biotech",
  "drug discovery": "biotech",
  bioinformatics: "computational-biology",
  "computational biology": "computational-biology",
  "systems biology": "computational-biology",
  "protein design": "protein-design",
  "protein folding": "protein-design",
  "protein structure prediction": "protein-design",
  alphafold: "protein-design",
  "single-cell": "single-cell-omics",
  "single cell": "single-cell-omics",
  "single-cell-omics": "single-cell-omics",
  "spatial transcriptomics": "spatial-omics",
  "spatial omics": "spatial-omics",
  crispr: "gene-editing",
  "gene editing": "gene-editing",
  "rna therapeutics": "rna-therapeutics",
  mrna: "rna-therapeutics",
  "synthetic biology": "synthetic-biology",
  synbio: "synthetic-biology",
  diagnostics: "diagnostics",
  "lab automation": "lab-automation",
  "laboratory automation": "lab-automation",
  neurotech: "neurotech",
  "brain-computer interface": "neurotech",
  "deep learning": "deep-learning",
  "machine learning": "machine-learning",
  ml: "machine-learning",
  nlp: "natural-language-processing",
  "natural language processing": "natural-language-processing",
  "reinforcement learning": "reinforcement-learning",
  "artificial intelligence": "artificial-intelligence",
  ai: "artificial-intelligence",
  llm: "large-language-models",
  llms: "large-language-models",
  "large language models": "large-language-models",
  hci: "human-computer-interaction",
  "human-computer interaction": "human-computer-interaction",
  security: "security",
  cybersecurity: "security",
  "data science": "data-science",
};

// The broad biotech lane spans every biotech modality. Kept in sync with
// BIOTECH_FAMILY in scrapers/research_topics.py.
export const BIOTECH_FAMILY: string[] = [
  "biotech",
  "protein-design",
  "single-cell-omics",
  "spatial-omics",
  "gene-editing",
  "rna-therapeutics",
  "synthetic-biology",
  "diagnostics",
  "lab-automation",
  "neurotech",
  "computational-biology",
];

export function normalizeResearchTopic(value?: string): string | undefined {
  if (!value) return undefined;
  const normalized = value.trim().toLowerCase();
  return TOPIC_ALIASES[normalized] || normalized.replace(/[^a-z0-9]+/g, "-");
}

export interface SearchIntent {
  filters: BuilderFilters;
  terms: string[];
}

export function parseSearchIntent(
  filters: BuilderFilters
): SearchIntent {
  const raw = (filters.search || "").trim();
  if (!raw) return { filters, terms: [] };

  const text = raw.toLowerCase();
  const next: BuilderFilters = { ...filters };
  const terms: string[] = [];

  const topicPatterns: Array<[string, string]> = [
    ["ai/ml", "machine-learning"],
    ["ai ml", "machine-learning"],
    ["computer vision", "computer-vision"],
    ["machine vision", "computer-vision"],
    ["reinforcement learning", "reinforcement-learning"],
    ["natural language processing", "natural-language-processing"],
    ["large language models", "large-language-models"],
    ["deep learning", "deep-learning"],
    ["machine learning", "machine-learning"],
    ["artificial intelligence", "artificial-intelligence"],
    // Biotech modalities before the broad biotech umbrella
    ["protein design", "protein-design"],
    ["protein folding", "protein-design"],
    ["single-cell", "single-cell-omics"],
    ["single cell", "single-cell-omics"],
    ["spatial transcriptomics", "spatial-omics"],
    ["spatial omics", "spatial-omics"],
    ["gene editing", "gene-editing"],
    ["crispr", "gene-editing"],
    ["rna therapeutics", "rna-therapeutics"],
    ["synthetic biology", "synthetic-biology"],
    ["lab automation", "lab-automation"],
    ["laboratory automation", "lab-automation"],
    ["neurotech", "neurotech"],
    ["brain-computer interface", "neurotech"],
    ["bioinformatics", "computational-biology"],
    ["computational biology", "computational-biology"],
    ["diagnostics", "diagnostics"],
    ["biotechnology", "biotech"],
    ["biotech", "biotech"],
    ["robotics", "robotics"],
    ["nlp", "natural-language-processing"],
    ["hci", "human-computer-interaction"],
    ["security", "security"],
  ];
  for (const [phrase, topic] of topicPatterns) {
    if (text.includes(phrase)) {
      next.topic ||= topic;
      break;
    }
  }

  const universityAliases: Array<[string, string]> = [
    ["stanford", "Stanford University"],
    ["mit", "Massachusetts Institute of Technology"],
    ["massachusetts institute of technology", "Massachusetts Institute of Technology"],
    ["harvard", "Harvard University"],
    ["berkeley", "University of California, Berkeley"],
    ["carnegie mellon", "Carnegie Mellon University"],
    ["cmu", "Carnegie Mellon University"],
    ["princeton", "Princeton University"],
    ["cornell", "Cornell University"],
    ["yale", "Yale University"],
    ["columbia", "Columbia University"],
    ["university of toronto", "University of Toronto"],
    ["waterloo", "University of Waterloo"],
  ];
  for (const [phrase, university] of universityAliases) {
    if (text.includes(phrase)) {
      next.university ||= university;
      break;
    }
  }

  if (/\b(ph\.?d\.?s?|doctoral|doctorate)\b/.test(text)) {
    next.degree_level ||= "phd";
  } else if (/\b(master'?s?|m\.?s\.?|graduate)\b/.test(text)) {
    next.degree_level ||= "masters";
  } else if (/\b(undergrad(?:uate)?|bachelor'?s?|college student)\b/.test(text)) {
    next.degree_level ||= "undergraduate";
  } else if (/\b(postdoc|post-doc|postdoctoral)\b/.test(text)) {
    next.degree_level ||= "postdoc";
  }

  if (/\b(recent|recently|latest|new|last year|past year)\b/.test(text)) {
    next.recent_papers ||= "true";
    next.min_papers ||= "1";
  } else if (/\b(papers?|researchers?|research|authored)\b/.test(text)) {
    next.min_papers ||= "1";
  }

  if (/\b(github|git hub)\b/.test(text)) {
    next.source ||= "github";
  }
  if (
    /\b(github|git hub).{0,20}\b(activity|active|contributions?|commits?)\b/.test(
      text
    ) ||
    /\b(activity|active|contributions?|commits?).{0,20}\b(github|git hub)\b/.test(
      text
    )
  ) {
    next.min_commits ||= "1";
  }

  // Commercialization intent: grants, patents, funding, I-Corps, SBIR
  if (/\b(patents?|inventors?)\b/.test(text)) {
    next.min_patents ||= "1";
  }
  if (
    /\b(founder|founders|co-?founder|startup|startups|entrepreneur|building a company|company builder|product launch|commercialization|spin-?out|spin-?off|venture)\b/.test(
      text
    )
  ) {
    next.min_formation_score ||= "20";
  }
  if (
    /\b(sbir|sttr|i-?corps|grants?|funded|funding|nih|nsf|commercialization|spin-?outs?|spinoffs?)\b/.test(
      text
    )
  ) {
    next.min_grants ||= "1";
  }
  if (/\b(funding|funded|richest|money)\b/.test(text)) {
    next.sort ||= "funding";
  }

  if (/\b(top|leading|best|highest|strongest)\b/.test(text)) {
    next.sort ||= "research";
  }

  // Keep unparsed text available for name or institution searches, but avoid
  // sending common intent words through the broad ilike search.
  const stopwords = new Set([
    "top", "leading", "best", "highest", "strongest", "recent", "recently",
    "latest", "new", "last", "year", "past", "paper", "papers", "authored",
    "author", "research", "researcher", "researchers", "students", "student",
    "engineer", "engineers", "working", "in", "at", "with", "who", "have",
    "has", "the", "and", "of",
    "phd", "phds", "doctoral", "doctorate", "only", "undergrad", "undergraduate", "bachelor",
    "masters", "master", "graduate", "postdoc", "postdoctoral", "undergrads",
    "grant", "grants", "funding", "funded", "sbir", "sttr", "patent",
    "patents", "inventor", "inventors", "icorps", "spinout", "spinouts",
    "commercialization", "nih", "nsf", "richest",
    "github", "git", "activity", "active", "contribution", "contributions",
    "commit", "commits", "code", "coding", "lab", "labs", "paper", "papers",
    "people", "person", "builder", "builders", "team", "teams", "event",
    "events", "hackathon", "hackathons",
    "founder", "founders", "cofounder", "startup", "startups",
    "entrepreneur", "entrepreneurs", "building", "company", "companies",
    "product", "launch", "launches", "commercialization", "spinout",
    "spinouts", "spinoff", "spinoffs", "venture",
    "with",
  ]);
  let residualText = text;
  for (const [phrase] of topicPatterns) {
    residualText = residualText.replaceAll(phrase, " ");
  }
  for (const [phrase] of universityAliases) {
    residualText = residualText.replaceAll(phrase, " ");
  }
  for (const word of residualText.replace(/[^a-z0-9-]+/g, " ").split(/\s+/)) {
    if (word && !stopwords.has(word) && !topicPatterns.some(([phrase]) => phrase === word)) {
      terms.push(word);
    }
  }
  if (terms.length === 0) {
    delete next.search;
  } else {
    next.search = terms.join(" ");
  }

  return { filters: next, terms };
}

export interface DiscoverySearchState {
  turns: string[];
  filters: BuilderFilters;
  terms: string[];
  topics: string[];
}

function discoveryTopicList(text: string): string[] {
  const topicPatterns: Array<[string, string]> = [
    ["ai/ml", "machine-learning"],
    ["ai ml", "machine-learning"],
    ["computer vision", "computer-vision"],
    ["machine vision", "computer-vision"],
    ["reinforcement learning", "reinforcement-learning"],
    ["natural language processing", "natural-language-processing"],
    ["large language models", "large-language-models"],
    ["deep learning", "deep-learning"],
    ["machine learning", "machine-learning"],
    ["artificial intelligence", "artificial-intelligence"],
    ["protein design", "protein-design"],
    ["protein folding", "protein-design"],
    ["single-cell", "single-cell-omics"],
    ["single cell", "single-cell-omics"],
    ["spatial transcriptomics", "spatial-omics"],
    ["spatial omics", "spatial-omics"],
    ["gene editing", "gene-editing"],
    ["crispr", "gene-editing"],
    ["rna therapeutics", "rna-therapeutics"],
    ["synthetic biology", "synthetic-biology"],
    ["lab automation", "lab-automation"],
    ["laboratory automation", "lab-automation"],
    ["neurotech", "neurotech"],
    ["brain-computer interface", "neurotech"],
    ["bioinformatics", "computational-biology"],
    ["computational biology", "computational-biology"],
    ["diagnostics", "diagnostics"],
    ["biotechnology", "biotech"],
    ["biotech", "biotech"],
    ["robotics", "robotics"],
    ["nlp", "natural-language-processing"],
    ["hci", "human-computer-interaction"],
    ["security", "security"],
  ];
  return Array.from(
    new Set(
      topicPatterns
        .filter(([phrase]) => text.includes(phrase))
        .map(([, topic]) => topic)
    )
  );
}

export function discoveryTurns(
  value: string | string[] | undefined
): string[] {
  const values = Array.isArray(value) ? value : value ? [value] : [];
  return values
    .map((turn) => turn.trim())
    .filter(Boolean)
    .slice(-8);
}

export function discoveryQueryString(turns: string[]): string {
  const params = new URLSearchParams();
  for (const turn of turns) {
    if (turn.trim()) params.append("q", turn.trim());
  }
  const query = params.toString();
  return query ? `?${query}` : "";
}

export function parseDiscoveryTurns(turns: string[]): DiscoverySearchState {
  let filters: BuilderFilters = {};
  const normalizedTurns: string[] = [];
  const topics = new Set<string>();

  for (const turn of turns) {
    const raw = turn.trim();
    if (!raw) continue;
    if (/^(clear|reset)( filters| search)?$/i.test(raw)) {
      filters = {};
      normalizedTurns.length = 0;
      topics.clear();
      continue;
    }

    const parsed = parseSearchIntent({ search: raw }).filters;
    filters = { ...filters, ...parsed };
    discoveryTopicList(raw.toLowerCase()).forEach((topic) => topics.add(topic));
    normalizedTurns.push(raw);
  }

  const topicList = Array.from(topics);
  if (topicList.length > 0) {
    filters = { ...filters, topics: topicList.join(",") };
  }

  return {
    turns: normalizedTurns,
    filters,
    terms: filters.search
      ? filters.search.split(/\s+/).filter(Boolean)
      : [],
    topics: topicList,
  };
}

export const SOURCE_LABELS: Record<string, string> = {
  github: "GitHub",
  arxiv: "arXiv",
  semantic_scholar: "Semantic Scholar",
  devpost: "Devpost",
  lab_rosters: "Lab rosters",
  openalex: "OpenAlex",
  preprints: "bioRxiv / medRxiv",
  nih_reporter: "NIH RePORTER",
  nsf_awards: "NSF Awards",
  uspto_odp: "USPTO ODP",
  patentsview: "PatentsView (legacy)",
  sbir: "SBIR / STTR",
  reverify: "Freshness reverify",
  manual_prospect: "Prospecting",
  builders: "Builders (storage)",
  papers: "Papers (storage)",
  grants: "Grants (storage)",
  patents: "Patents (storage)",
  lab_members: "Lab members (storage)",
};

// Aggregate RPCs scan the whole 40k-row builders table, so they are cached
// server-side; without this a cold request can exceed the Supabase timeout.
const AGGREGATE_TTL = 300;

// Cached fetchers throw on failure instead of returning empty fallbacks.
// unstable_cache would otherwise persist the empty result for the whole
// TTL, and a build would bake "0 builders" into the static pages — exactly
// what happened when a build landed during the lab-roster ingest. A failed
// build keeps the previous deployment promoted, and a failed revalidation
// keeps serving the last good page; both beat silently wrong zeros.

// The pages are force-dynamic, so a cached fetcher that throws at request
// time used to take the whole page down with the generic Next.js
// server-error screen. Exported wrappers therefore catch that throw and
// degrade to null; pages render an honest "temporarily unavailable" panel
// for null sections. The cached inner function still throws, so failures
// are never cached and the next request retries against the database.
export function withNullFallback<Args extends unknown[], T>(
  cached: (...args: Args) => Promise<T>
): (...args: Args) => Promise<T | null> {
  return async (...args: Args) => {
    try {
      return await cached(...args);
    } catch {
      return null;
    }
  };
}

/* ---------------------------------- rows --------------------------------- */

// Columns used by list views (BuilderTable, discovery cards, shortlists).
// Selecting the full row drags the component_scores/component_details JSONB
// and notes along for every row on every page load, which dominated response
// size on the hot list pages.
export const BUILDER_LIST_COLUMNS =
  "id, name, github_username, university, location, degree_level, " +
  "research_topics, paper_count, total_citations, grant_count, patent_count, " +
  "funding_total, company_formation_score, formation_company, builder_score, " +
  "tags, highlights, needs_reverification, graduation_flag, github_followers, " +
  "github_total_repos, github_total_commits, student_status, source_platforms, " +
  "linkedin_url, updated_at";

// unstable_cache keys include the arguments, but object key order depends on
// how the caller assembled searchParams. Sort keys so identical filter sets
// share one cache entry.
function stableCacheKey(value: Record<string, unknown>): string {
  return JSON.stringify(
    Object.keys(value)
      .sort()
      .map((key) => [key, value[key]])
  );
}

// Row pages are cached briefly per filter combo: the data refreshes nightly,
// so 60s of staleness is invisible, and repeat visits to the default
// leaderboard/search views stop hitting the database at all. The cached inner
// call throws on failure (empty results are never cached); the exported
// wrapper keeps the historical "return empty on error" behavior.
const fetchBuildersCached = unstable_cache(
  async (
    filtersKey: string,
    pageSize: number
  ): Promise<{ builders: Builder[]; count: number; page: number }> => {
    const effectiveFilters = JSON.parse(filtersKey) as BuilderFilters;
    const page = Math.max(1, parseInt(effectiveFilters.page || "1", 10) || 1);
    const offset = (page - 1) * pageSize;

  // An exact count over the full builders table requires scanning every row
  // and exceeds the API statement timeout, which used to surface as "0
  // builders" on the unfiltered leaderboard. The planner's estimate is
  // instant and close enough for a total; narrowed queries stay exact.
  const hasNarrowingFilters = Boolean(
    effectiveFilters.tag ||
      effectiveFilters.min_score ||
      effectiveFilters.university ||
      effectiveFilters.topic ||
      effectiveFilters.topics ||
      effectiveFilters.degree_level ||
      effectiveFilters.min_papers ||
      effectiveFilters.min_commits ||
      effectiveFilters.min_citations ||
      effectiveFilters.recent_papers === "true" ||
      effectiveFilters.min_grants ||
      effectiveFilters.min_patents ||
      effectiveFilters.min_formation_score ||
      effectiveFilters.search ||
      effectiveFilters.source ||
      effectiveFilters.student_status ||
      effectiveFilters.freshness
  );

  let query = supabase
    .from("builders")
    .select(BUILDER_LIST_COLUMNS, {
      count: hasNarrowingFilters ? "exact" : "planned",
    })
    .range(offset, offset + pageSize - 1)
    .order(SORT_FIELDS[effectiveFilters.sort || "score"] || "builder_score", {
      ascending: false,
    });

  if (effectiveFilters.tag === "both") {
    query = query.contains("tags", ["guild_candidate", "investment_candidate"]);
  } else if (effectiveFilters.tag) {
    query = query.contains("tags", [effectiveFilters.tag]);
  }
  if (effectiveFilters.min_score) {
    query = query.gte("builder_score", parseFloat(effectiveFilters.min_score));
  }
  if (effectiveFilters.university) {
    query = query.ilike("university", `%${effectiveFilters.university}%`);
  }
  if (effectiveFilters.topic) {
    const topic = normalizeResearchTopic(effectiveFilters.topic);
    if (topic === "biotech") {
      // Broad biotech searches should match every biotech modality.
      query = query.overlaps("research_topics", BIOTECH_FAMILY);
    } else if (topic) {
      query = query.contains("research_topics", [topic]);
    }
  }
  if (effectiveFilters.topics) {
    const topics = effectiveFilters.topics
      .split(",")
      .map((topic) => normalizeResearchTopic(topic))
      .filter((topic): topic is string => Boolean(topic));
    if (topics.includes("biotech")) {
      query = query.overlaps(
        "research_topics",
        Array.from(new Set(BIOTECH_FAMILY.concat(topics)))
      );
    } else if (topics.length > 0) {
      query = query.overlaps("research_topics", topics);
    }
  }
  if (effectiveFilters.degree_level) {
    query = query.eq("degree_level", effectiveFilters.degree_level);
  }
  if (effectiveFilters.min_papers) {
    query = query.gte("paper_count", parseInt(effectiveFilters.min_papers, 10));
  }
  if (effectiveFilters.min_commits) {
    query = query.gte(
      "github_total_commits",
      parseInt(effectiveFilters.min_commits, 10)
    );
  }
  if (effectiveFilters.min_citations) {
    query = query.gte(
      "total_citations",
      parseInt(effectiveFilters.min_citations, 10)
    );
  }
  if (effectiveFilters.recent_papers === "true") {
    query = query.gte("recent_paper_count", 1);
  }
  if (effectiveFilters.min_grants) {
    query = query.gte("grant_count", parseInt(effectiveFilters.min_grants, 10));
  }
  if (effectiveFilters.min_patents) {
    query = query.gte(
      "patent_count",
      parseInt(effectiveFilters.min_patents, 10)
    );
  }
  if (effectiveFilters.min_formation_score) {
    query = query.gte(
      "company_formation_score",
      parseFloat(effectiveFilters.min_formation_score)
    );
  }
  if (effectiveFilters.search) {
    query = query.or(
      `name.ilike.%${effectiveFilters.search}%,github_username.ilike.%${effectiveFilters.search}%,university.ilike.%${effectiveFilters.search}%`
    );
  }
  if (effectiveFilters.source) {
    query = query.contains("source_platforms", [effectiveFilters.source]);
  }
  if (effectiveFilters.student_status) {
    query = query.eq("student_status", effectiveFilters.student_status);
  }
  if (effectiveFilters.freshness === "needs_review") {
    query = query.eq("needs_reverification", true);
  } else if (effectiveFilters.freshness === "current_student") {
    query = query.eq("graduation_flag", "current_student");
  } else if (effectiveFilters.freshness === "possibly_graduated") {
    query = query.eq("graduation_flag", "possibly_graduated");
  }

  try {
    const { data, error, count } = await query;
    if (error) throw error;
    return {
      builders: (data || []) as unknown as Builder[],
      count: count || 0,
      page,
    };
  } catch (e) {
    console.error("Failed to fetch builders:", e);
    throw e;
  }
  },
  ["builders"],
  { revalidate: 60 }
);

// Historical page behavior on a failed read is an empty result set, so the
// wrapper catches and returns it; the cached inner call above throws, which
// keeps failures out of the cache.
export async function fetchBuilders(
  filters: BuilderFilters,
  pageSize = 50
): Promise<{ builders: Builder[]; count: number; page: number }> {
  const effectiveFilters = parseSearchIntent(filters).filters;
  const page = Math.max(1, parseInt(effectiveFilters.page || "1", 10) || 1);
  try {
    return await fetchBuildersCached(
      stableCacheKey(effectiveFilters),
      pageSize
    );
  } catch {
    return { builders: [], count: 0, page };
  }
}

const fetchTopBuildersCached = unstable_cache(
  async (tag: string | null, limit = 6): Promise<Builder[]> => {
    try {
      let query = supabase
        .from("builders")
        .select(BUILDER_LIST_COLUMNS)
        .order("builder_score", { ascending: false })
        .limit(limit);
      if (tag) query = query.contains("tags", [tag]);
      const { data, error } = await query;
      if (error) throw error;
      return (data || []) as unknown as Builder[];
    } catch (e) {
      console.error("Failed to fetch top builders:", e);
      throw e;
    }
  },
  ["top-builders"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchTopBuilders = withNullFallback(fetchTopBuildersCached);

/* -------------------------------- overview ------------------------------- */

export interface Overview {
  total: number;
  guild: number;
  investment: number;
  both: number;
  verified: number;
  highScore: number;
}

// One RPC instead of six exact-count queries: counting 40k+ rows per filter
// separately exceeded the Supabase statement timeout.
const fetchOverviewCached = unstable_cache(
  async (): Promise<Overview> => {
    try {
      const { data, error } = await supabase.rpc("get_overview");
      if (error) throw error;
      const row = (data || [])[0];
      if (!row) throw new Error("get_overview returned no rows");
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
      throw e;
    }
  },
  ["overview"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchOverview = withNullFallback(fetchOverviewCached);

export interface FreshnessOverview {
  needsReverification: number;
  possiblyGraduated: number;
  currentStudents: number;
  openalexChecked: number;
  githubChecked: number;
}

const fetchFreshnessOverviewCached = unstable_cache(
  async (): Promise<FreshnessOverview> => {
    try {
      const { data, error } = await supabase.rpc("get_freshness_overview");
      if (error) throw error;
      const row = (data || [])[0];
      if (!row) throw new Error("get_freshness_overview returned no rows");
      return {
        needsReverification: Number(row.needs_reverification),
        possiblyGraduated: Number(row.possibly_graduated),
        currentStudents: Number(row.current_students),
        openalexChecked: Number(row.openalex_checked),
        githubChecked: Number(row.github_checked),
      };
    } catch (e) {
      console.error("Failed to fetch freshness overview:", e);
      throw e;
    }
  },
  ["freshness-overview"],
  { revalidate: 300 }
);

export const fetchFreshnessOverview = withNullFallback(
  fetchFreshnessOverviewCached
);

export interface FormationOverview {
  buildersWithSignals: number;
  totalSignals: number;
}

export const fetchFormationOverview = unstable_cache(
  async (): Promise<FormationOverview | null> => {
    try {
      const { data, error } = await supabase.rpc("get_formation_overview");
      if (error) throw error;
      const row = (data || [])[0];
      if (!row) throw new Error("get_formation_overview returned no rows");
      return {
        buildersWithSignals: Number(row.builders_with_signals),
        totalSignals: Number(row.total_signals),
      };
    } catch (e) {
      // Returning zeros here would be cached and rendered as "no coverage"
      // beside a populated ranking, so report the gap instead. Throwing is
      // not an option either: this runs during dashboard prerendering.
      console.warn("Formation overview unavailable:", e);
      return null;
    }
  },
  ["formation-overview"],
  { revalidate: 60 }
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

export function schoolSlug(university: string): string {
  return university
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

const fetchSchoolStatsCached = unstable_cache(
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
      throw e;
    }
  },
  ["school-stats"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchSchoolStats = withNullFallback(fetchSchoolStatsCached);

export async function fetchSchoolBuilders(
  university: string,
  page = 1,
  pageSize = 25
): Promise<{ builders: Builder[]; count: number; page: number }> {
  const safePage = Math.max(1, page);
  const offset = (safePage - 1) * pageSize;
  try {
    const { data, error, count } = await supabase
      .from("builders")
      .select(BUILDER_LIST_COLUMNS, { count: "exact" })
      .eq("university", university)
      .order("builder_score", { ascending: false })
      .range(offset, offset + pageSize - 1);
    if (error) throw error;
    return {
      builders: (data || []) as unknown as Builder[],
      count: count || 0,
      page: safePage,
    };
  } catch (e) {
    console.error("Failed to fetch school builders:", e);
    return { builders: [], count: 0, page: safePage };
  }
}

export interface StudentGroup {
  id: string;
  university: string;
  group_name: string;
  contact_email: string | null;
  description: string | null;
  group_type: string;
}

export async function fetchStudentGroups(
  university: string
): Promise<StudentGroup[]> {
  try {
    const { data, error } = await supabase
      .from("student_groups")
      .select("*")
      .ilike("university", `%${university}%`)
      .order("group_name")
      .limit(200);
    if (error) throw error;
    return (data || []) as StudentGroup[];
  } catch (e) {
    console.error("Failed to fetch school groups:", e);
    return [];
  }
}

/* ------------------------------ distributions ---------------------------- */

export interface ScoreBucket {
  bucket: string;
  low: number;
  builders: number;
}

const fetchScoreDistributionCached = unstable_cache(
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
      throw e;
    }
  },
  ["score-distribution"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchScoreDistribution = withNullFallback(
  fetchScoreDistributionCached
);

export interface SourceCount {
  platform: string;
  builders: number;
}

const fetchSourceCountsCached = unstable_cache(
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
      throw e;
    }
  },
  ["source-counts"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchSourceCounts = withNullFallback(fetchSourceCountsCached);

export interface SourceHealth {
  source: string;
  lastStatus: string;
  lastRunAt: string | null;
  recordsFound: number;
  recordsWritten: number;
  recordsFailed: number;
  errorMessage: string | null;
  hoursSinceSuccess: number | null;
}

// Short TTL: the health panel should reflect the latest nightly run quickly.
const fetchSourceHealthCached = unstable_cache(
  async (): Promise<SourceHealth[]> => {
    try {
      const { data, error } = await supabase.rpc("get_source_health");
      if (error) throw error;
      return (data || []).map((row: Record<string, unknown>) => ({
        source: String(row.source),
        lastStatus: String(row.last_status),
        lastRunAt: row.last_run_at ? String(row.last_run_at) : null,
        recordsFound: Number(row.records_found),
        recordsWritten: Number(row.records_written),
        recordsFailed: Number(row.records_failed),
        errorMessage: row.error_message ? String(row.error_message) : null,
        hoursSinceSuccess:
          row.hours_since_success != null
            ? Number(row.hours_since_success)
            : null,
      }));
    } catch (e) {
      console.error("Failed to fetch source health:", e);
      throw e;
    }
  },
  ["source-health"],
  { revalidate: 60 }
);

export const fetchSourceHealth = withNullFallback(fetchSourceHealthCached);

/* -------------------------------- outreach ------------------------------- */

export interface FunnelRow {
  context: string;
  status: string;
  records: number;
}

const fetchOutreachFunnelCached = unstable_cache(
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
      throw e;
    }
  },
  ["outreach-funnel"],
  { revalidate: 60 }
);

export const fetchOutreachFunnel = withNullFallback(fetchOutreachFunnelCached);

/* ---------------------------- commercialization -------------------------- */

const GRANT_SOURCE_LABELS: Record<string, string> = {
  nih_reporter: "NIH",
  nsf: "NSF",
  sbir: "SBIR/STTR",
};

export function grantSourceLabel(source: string): string {
  return GRANT_SOURCE_LABELS[source] || source;
}

export function formatMoney(amount: number | null | undefined): string {
  if (!amount) return "—";
  if (amount >= 1_000_000) return `$${(amount / 1_000_000).toFixed(1)}M`;
  if (amount >= 1_000) return `$${Math.round(amount / 1_000)}K`;
  return `$${Math.round(amount)}`;
}

// Name+org matching mirrors how the collectors aggregate PI signals.
export async function fetchBuilderGrants(
  name: string | null,
  university: string | null
): Promise<Grant[]> {
  if (!name) return [];
  try {
    const { data, error } = await supabase.rpc("get_builder_grants", {
      p_name: name,
      p_org: university,
      limit_count: 20,
    });
    if (error) throw error;
    return (data || []) as Grant[];
  } catch (e) {
    console.error("Failed to fetch builder grants:", e);
    return [];
  }
}

export async function fetchBuilderPatents(
  name: string | null,
  university: string | null
): Promise<Patent[]> {
  if (!name) return [];
  try {
    const { data, error } = await supabase.rpc("get_builder_patents", {
      p_name: name,
      p_assignee: university,
      limit_count: 20,
    });
    if (error) throw error;
    return (data || []) as Patent[];
  } catch (e) {
    console.error("Failed to fetch builder patents:", e);
    return [];
  }
}

export async function fetchBuilderFormationSignals(
  builderId: string
): Promise<CompanyFormationSignal[]> {
  try {
    const { data, error } = await supabase
      .from("company_formation_signals")
      .select("*")
      .eq("builder_id", builderId)
      .order("confidence", { ascending: false })
      .order("observed_at", { ascending: false });
    if (error) throw error;
    return (data || []) as CompanyFormationSignal[];
  } catch (e) {
    console.error("Failed to fetch company formation signals:", e);
    return [];
  }
}

export const FORMATION_SIGNAL_TYPES = [
  "founder_language",
  "company_affiliation",
  "public_project",
  "shipping_activity",
  "hackathon_win",
  "team_formation",
  "accelerator_participation",
  "hiring_signal",
  "grant_award",
  "patent",
] as const;

// Cached per signal type: the ranking RPC plus the per-builder signal fetch
// re-ran on every /formation visit.
const fetchFormationLeadersCached = unstable_cache(
  async (
    signalType: string | null,
    limit: number
  ): Promise<Array<{ builder: Builder; signals: CompanyFormationSignal[] }>> => {
  try {
    const isKnownType =
      !!signalType &&
      FORMATION_SIGNAL_TYPES.includes(
        signalType as (typeof FORMATION_SIGNAL_TYPES)[number]
      );

    // Rank in SQL: a signal type can cover thousands of builders, which is far
    // more ids than a PostgREST filter list can carry in a request URL.
    const { data: builderData, error: builderError } = await supabase.rpc(
      "get_formation_leaders",
      {
        p_signal_type: isKnownType ? signalType : null,
        limit_count: limit,
      }
    );
    if (builderError) throw builderError;

    const builders = (builderData || []) as Builder[];
    if (builders.length === 0) return [];

    const { data: signalData, error: signalError } = await supabase
      .from("company_formation_signals")
      .select("*")
      .in(
        "builder_id",
        builders.map((builder) => builder.id)
      )
      .order("confidence", { ascending: false })
      .order("observed_at", { ascending: false });
    if (signalError) throw signalError;

    const byBuilder = new Map<string, CompanyFormationSignal[]>();
    for (const signal of (signalData || []) as CompanyFormationSignal[]) {
      const current = byBuilder.get(signal.builder_id) || [];
      current.push(signal);
      byBuilder.set(signal.builder_id, current);
    }
    return builders.map((builder) => ({
      builder,
      signals: byBuilder.get(builder.id) || [],
    }));
  } catch (e) {
    console.error("Failed to fetch formation leaders:", e);
    throw e;
  }
  },
  ["formation-leaders"],
  { revalidate: 120 }
);

export async function fetchFormationLeaders(
  signalType?: string,
  limit = 40
): Promise<Array<{ builder: Builder; signals: CompanyFormationSignal[] }>> {
  try {
    return await fetchFormationLeadersCached(signalType ?? null, limit);
  } catch {
    return [];
  }
}

const fetchFormationSignalCountsCached = unstable_cache(
  async (): Promise<
    Array<{ signal_type: string; signals: number; builders: number }>
  > => {
  try {
    const { data, error } = await supabase.rpc("get_formation_signal_counts");
    if (error) throw error;
    return (data || []).map((row: Record<string, unknown>) => ({
      signal_type: String(row.signal_type),
      signals: Number(row.signals),
      builders: Number(row.builders),
    }));
  } catch (e) {
    console.error("Failed to fetch formation signal counts:", e);
    throw e;
  }
  },
  ["formation-signal-counts"],
  { revalidate: 120 }
);

export async function fetchFormationSignalCounts(): Promise<
  Array<{ signal_type: string; signals: number; builders: number }>
> {
  try {
    return await fetchFormationSignalCountsCached();
  } catch {
    return [];
  }
}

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

const fetchLabsOverviewCached = unstable_cache(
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
      throw e;
    }
  },
  ["labs-overview"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchLabsOverview = withNullFallback(fetchLabsOverviewCached);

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

// Cached per filter combo like fetchBuilders: the LinkedIn view is one of the
// hot list pages and its coverage counts used to re-run on every visit.
const fetchLinkedInBuildersCached = unstable_cache(
  async (
    filtersKey: string,
    pageSize: number
  ): Promise<{ builders: Builder[]; count: number; page: number }> => {
    const filters = JSON.parse(filtersKey) as BuilderFilters;
    const page = Math.max(1, parseInt(filters.page || "1", 10) || 1);
    const offset = (page - 1) * pageSize;

  let query = supabase
    .from("builders")
    .select(BUILDER_LIST_COLUMNS, { count: "exact" })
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
    return {
      builders: (data || []) as unknown as Builder[],
      count: count || 0,
      page,
    };
  } catch (e) {
    console.error("Failed to fetch LinkedIn builders:", e);
    throw e;
  }
  },
  ["linkedin-builders"],
  { revalidate: 60 }
);

export async function fetchLinkedInBuilders(
  filters: BuilderFilters,
  pageSize = 50
): Promise<{ builders: Builder[]; count: number; page: number }> {
  const page = Math.max(1, parseInt(filters.page || "1", 10) || 1);
  try {
    return await fetchLinkedInBuildersCached(stableCacheKey(filters), pageSize);
  } catch {
    return { builders: [], count: 0, page };
  }
}

export async function fetchMissingLinkedInBuilders(
  limit = 20
): Promise<Builder[]> {
  try {
    const { data, error } = await supabase
      .from("builders")
      .select(BUILDER_LIST_COLUMNS)
      .or("linkedin_url.is.null")
      .order("builder_score", { ascending: false })
      .limit(limit);
    if (error) throw error;
    return (data || []) as unknown as Builder[];
  } catch (e) {
    console.error("Failed to fetch missing-LinkedIn builders:", e);
    return [];
  }
}

const fetchLinkedInStatsCached = unstable_cache(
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
      for (const res of [totalRes, liRes, verifiedLiRes]) {
        if (res.error) throw res.error;
      }
      return {
        total: totalRes.count || 0,
        withLinkedIn: liRes.count || 0,
        verifiedWithLinkedIn: verifiedLiRes.count || 0,
      };
    } catch (e) {
      console.error("Failed to fetch LinkedIn stats:", e);
      throw e;
    }
  },
  ["linkedin-stats"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchLinkedInStats = withNullFallback(fetchLinkedInStatsCached);

/* --------------------------------- papers -------------------------------- */

// A type alias (not an interface) so it satisfies the generic record types in
// buildQueryString and Pagination via TypeScript's implicit index signature.
export type PaperFilters = {
  search?: string;
  field?: string;
  venue_type?: string;
  min_year?: string;
  min_citations?: string;
  sort?: string;
  page?: string;
}

export const PAPER_SORTS: Record<string, string> = {
  citations: "Most cited",
  importance: "Importance score",
  year: "Newest",
};

// fields_of_study mixes S2 domains (title case), curated topic slugs, and
// raw OpenAlex topic strings (1,222 distinct values and counting). Offer the
// curated set — every real domain plus topics with meaningful coverage —
// instead of the full long tail.
export const PAPER_FIELD_OPTIONS: Array<{
  value: string;
  label: string;
  group: "Domain" | "Topic";
}> = [
  { value: "Computer Science", label: "Computer Science", group: "Domain" },
  { value: "Medicine", label: "Medicine", group: "Domain" },
  { value: "Mathematics", label: "Mathematics", group: "Domain" },
  { value: "Engineering", label: "Engineering", group: "Domain" },
  { value: "Biology", label: "Biology", group: "Domain" },
  { value: "Psychology", label: "Psychology", group: "Domain" },
  { value: "Physics", label: "Physics", group: "Domain" },
  { value: "Sociology", label: "Sociology", group: "Domain" },
  { value: "Economics", label: "Economics", group: "Domain" },
  { value: "Business", label: "Business", group: "Domain" },
  { value: "Materials Science", label: "Materials Science", group: "Domain" },
  { value: "Political Science", label: "Political Science", group: "Domain" },
  { value: "Chemistry", label: "Chemistry", group: "Domain" },
  {
    value: "Environmental Science",
    label: "Environmental Science",
    group: "Domain",
  },
  { value: "Geography", label: "Geography", group: "Domain" },
  { value: "biotech", label: "Biotech", group: "Topic" },
  {
    value: "computational-biology",
    label: "Computational biology",
    group: "Topic",
  },
  { value: "protein-design", label: "Protein design", group: "Topic" },
  { value: "robotics", label: "Robotics", group: "Topic" },
  { value: "gene-editing", label: "Gene editing", group: "Topic" },
  { value: "rna-therapeutics", label: "RNA therapeutics", group: "Topic" },
  {
    value: "large-language-models",
    label: "Large language models",
    group: "Topic",
  },
  { value: "computer-vision", label: "Computer vision", group: "Topic" },
  {
    value: "reinforcement-learning",
    label: "Reinforcement learning",
    group: "Topic",
  },
  {
    value: "artificial-intelligence",
    label: "Artificial intelligence",
    group: "Topic",
  },
  { value: "machine-learning", label: "Machine learning", group: "Topic" },
  { value: "topic-modeling", label: "Topic modeling", group: "Topic" },
  { value: "systems", label: "Systems", group: "Topic" },
  { value: "synthetic-biology", label: "Synthetic biology", group: "Topic" },
  { value: "single-cell-omics", label: "Single-cell omics", group: "Topic" },
  { value: "neuroscience", label: "Neuroscience", group: "Topic" },
  {
    value: "natural-language-processing",
    label: "Natural language processing",
    group: "Topic",
  },
  { value: "security", label: "Security", group: "Topic" },
];

// Uncached by design: filter combinations and page windows are per-request,
// like fetchBuilders. The RPC rows each carry the windowed match total.
// Cached briefly per filter combo: the papers leaderboard and the discovery
// landing page re-ran the windowed search RPC on every visit.
const fetchPapersCached = unstable_cache(
  async (
    filtersKey: string,
    pageSize: number
  ): Promise<{ papers: Paper[]; count: number; page: number }> => {
    const filters = JSON.parse(filtersKey) as PaperFilters;
    const page = Math.max(1, parseInt(filters.page || "1", 10) || 1);
    try {
    const { data, error } = await supabase.rpc("search_papers", {
      p_search: filters.search?.trim() || null,
      p_field: filters.field || null,
      p_venue_type: filters.venue_type || null,
      p_min_year: filters.min_year ? parseInt(filters.min_year, 10) : null,
      p_min_citations: filters.min_citations
        ? parseInt(filters.min_citations, 10)
        : null,
      p_sort:
        filters.sort && PAPER_SORTS[filters.sort] ? filters.sort : "citations",
      p_limit_count: pageSize,
      p_offset_count: (page - 1) * pageSize,
    });
    if (error) throw error;
    const rows = (data || []) as Array<Paper & { total: number }>;
    const count = rows.length > 0 ? Number(rows[0].total) : 0;
    return { papers: rows, count, page };
  } catch (e) {
    console.error("Failed to fetch papers:", e);
    throw e;
  }
  },
  ["papers"],
  { revalidate: 60 }
);

export async function fetchPapers(
  filters: PaperFilters,
  pageSize = 25
): Promise<{ papers: Paper[]; count: number; page: number }> {
  const page = Math.max(1, parseInt(filters.page || "1", 10) || 1);
  try {
    return await fetchPapersCached(stableCacheKey(filters), pageSize);
  } catch {
    return { papers: [], count: 0, page };
  }
}

export interface DiscoveryResults {
  builders: Builder[];
  papers: Paper[];
  labs: LabOverview[];
  events: Event[];
}

function discoveryTextMatches(
  value: string,
  filters: BuilderFilters,
  terms: string[]
): boolean {
  const text = value.toLowerCase();
  if (
    filters.university &&
    !text.includes(filters.university.toLowerCase())
  ) {
    return false;
  }
  if (terms.length > 0 && !terms.some((term) => text.includes(term))) {
    return false;
  }
  return true;
}

function normalizeDiscoveryText(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
}

function discoveryTopicKeywords(topic: string): string[] {
  const normalized = normalizeDiscoveryText(topic);
  const related: Record<string, string[]> = {
    "computer vision": [
      "computer vision",
      "vision",
      "visual",
      "image processing",
      "image analysis",
      "deep learning",
      "machine learning",
      "ai ml",
      "artificial intelligence",
    ],
    "machine learning": [
      "machine learning",
      "ml",
      "ai ml",
      "deep learning",
      "artificial intelligence",
      "computer vision",
      "robotics",
    ],
    "deep learning": [
      "deep learning",
      "machine learning",
      "ml",
      "ai ml",
      "artificial intelligence",
      "computer vision",
    ],
    "artificial intelligence": [
      "artificial intelligence",
      "ai ml",
      "machine learning",
      "deep learning",
      "computer vision",
      "robotics",
    ],
    robotics: [
      "robotics",
      "robot",
      "autonomous",
      "reinforcement learning",
      "machine learning",
      "ai ml",
      "computer vision",
    ],
    "reinforcement learning": [
      "reinforcement learning",
      "robotics",
      "robot",
      "control",
      "machine learning",
      "deep learning",
      "ai ml",
    ],
    "large language models": [
      "large language models",
      "llm",
      "natural language processing",
      "machine learning",
      "artificial intelligence",
    ],
    "natural language processing": [
      "natural language processing",
      "nlp",
      "large language models",
      "llm",
      "machine learning",
      "artificial intelligence",
    ],
    "protein design": [
      "protein design",
      "protein",
      "computational biology",
      "synthetic biology",
      "biotech",
      "biology",
    ],
    "computational biology": [
      "computational biology",
      "bioinformatics",
      "biology",
      "genomics",
      "biotech",
    ],
    biotech: [
      "biotech",
      "biotechnology",
      "biology",
      "genomics",
      "bioinformatics",
      "protein",
      "medical",
      "health",
    ],
  };
  return Array.from(new Set([normalized, ...(related[normalized] || [])]));
}

function discoveryTopicMatches(value: string, topics: string[]): boolean {
  if (topics.length === 0) return true;
  const searchable = normalizeDiscoveryText(value);
  return topics.some((topic) =>
    discoveryTopicKeywords(topic).some((keyword) =>
      searchable.includes(normalizeDiscoveryText(keyword))
    )
  );
}

// Cached per conversation state: the landing page re-ran this multi-RPC fan
// out on every visit. Inner fetchers degrade to null/empty on failure, so
// the sections below do too instead of taking the page down.
const fetchDiscoveryResultsCached = unstable_cache(
  async (
    filtersKey: string,
    termsKey: string
  ): Promise<DiscoveryResults> => {
    const filters = JSON.parse(filtersKey) as BuilderFilters;
    const terms = JSON.parse(termsKey) as string[];
  const topicFilters = filters.topics
    ? filters.topics.split(",").filter(Boolean)
    : filters.topic
      ? [filters.topic]
      : [];
  const paperFilters = (topic?: string): PaperFilters => ({
    search: topic ? undefined : filters.search,
    field: topic,
    min_year:
      filters.recent_papers === "true"
        ? String(new Date().getFullYear() - 2)
        : undefined,
    sort: filters.sort === "research" ? "importance" : "citations",
  });

  const [{ builders }, paperSets, allLabs, allEvents] = await Promise.all([
    fetchBuilders({ ...filters, page: "1" }, 8),
    topicFilters.length > 0
      ? Promise.all(topicFilters.map((topic) => fetchPapers(paperFilters(topic), 4)))
      : Promise.all([fetchPapers(paperFilters(), 6)]),
    fetchLabsOverview(),
    fetchEventsOverview(),
  ]);

  const labs = (allLabs ?? [])
    .filter((lab) => {
      const searchable = [
        lab.name,
        lab.university,
        lab.description || "",
        ...(lab.focus_areas || []),
      ]
        .join(" ")
        .toLowerCase();
      return (
        discoveryTopicMatches(searchable, topicFilters) &&
        discoveryTextMatches(searchable, filters, terms)
      );
    })
    .slice(0, 6);

  const events = (allEvents ?? [])
    .filter((event) => {
      const searchable = [
        event.name,
        event.kind,
        event.organizer || "",
        event.institution || "",
        event.description || "",
        event.location || "",
      ]
        .join(" ")
        .toLowerCase();
      const topicMatch = discoveryTopicMatches(searchable, topicFilters);
      return topicMatch && discoveryTextMatches(searchable, filters, terms);
    })
    .slice(0, 6);

  return {
    builders,
    papers: Array.from(
      new Map(
        paperSets
          .flatMap((paperSet) => paperSet.papers)
          .map((paper) => [paper.id, paper])
      ).values()
    ).slice(0, 8),
    labs,
    events,
  };
  },
  ["discovery-results"],
  { revalidate: 60 }
);

export async function fetchDiscoveryResults(
  filters: BuilderFilters,
  terms: string[]
): Promise<DiscoveryResults> {
  try {
    return await fetchDiscoveryResultsCached(
      stableCacheKey(filters),
      JSON.stringify(terms)
    );
  } catch {
    return { builders: [], papers: [], labs: [], events: [] };
  }
}

const fetchTopPapersCached = unstable_cache(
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
      throw e;
    }
  },
  ["top-papers"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchTopPapers = withNullFallback(fetchTopPapersCached);

export interface PaperFieldStat {
  field: string;
  paper_count: number;
  avg_importance: number;
}

const fetchPaperFieldStatsCached = unstable_cache(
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
      throw e;
    }
  },
  ["paper-field-stats"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchPaperFieldStats = withNullFallback(
  fetchPaperFieldStatsCached
);

/* --------------------------------- events -------------------------------- */

const fetchEventsOverviewCached = unstable_cache(
  async (): Promise<Event[]> => {
    try {
      const { data, error } = await supabase.rpc("get_events_overview");
      if (error) throw error;
      return (data || []) as Event[];
    } catch (e) {
      console.error("Failed to fetch events overview:", e);
      throw e;
    }
  },
  ["events-overview"],
  { revalidate: AGGREGATE_TTL }
);

export const fetchEventsOverview = withNullFallback(fetchEventsOverviewCached);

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
  filters: Record<string, string | undefined>,
  overrides: Partial<Record<string, string | undefined>> = {}
): string {
  const merged = { ...filters, ...overrides };
  const params = new URLSearchParams();
  Object.keys(merged).forEach((key) => {
    const value = merged[key];
    if (value && !(key === "page" && value === "1")) {
      params.set(key, String(value));
    }
  });
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

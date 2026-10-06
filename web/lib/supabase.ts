import { createClient } from "@supabase/supabase-js";

const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL || "";
const supabaseKey = process.env.NEXT_PUBLIC_SUPABASE_KEY || "";

if (!supabaseUrl || !supabaseKey) {
  console.warn(
    "Missing NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_KEY. Set them in .env.local"
  );
}

export const supabase = createClient(supabaseUrl, supabaseKey);

// Types matching the database schema
export interface Builder {
  id: string;
  name: string | null;
  github_username: string | null;
  email: string | null;
  twitter_handle: string | null;
  linkedin_url: string | null;
  bio: string | null;
  location: string | null;
  university: string | null;
  degree_level: string | null;
  research_topics: string[];
  paper_count: number;
  total_citations: number;
  research_h_index: number;
  latest_paper_year: number | null;
  recent_paper_count: number;
  research_impact_score: number;
  grant_count: number;
  patent_count: number;
  funding_total: number;
  formation_signal_count: number;
  company_formation_score: number;
  formation_company: string | null;
  formation_role: string | null;
  sector: string | null;
  sector_source: string | null;
  student_status: string;
  student_confidence: number;
  student_signals: string[];
  highlights: string[];
  builder_score: number;
  component_scores: Record<string, number>;
  component_details: Record<string, Record<string, unknown>>;
  tags: string[];
  github_followers: number;
  github_following: number;
  github_total_repos: number;
  github_total_commits: number;
  github_total_prs: number;
  source_platforms: string[];
  website_url: string | null;
  is_protected: boolean;
  notes: string | null;
  openalex_author_id: string | null;
  last_reverified_at: string | null;
  last_student_evidence_at: string | null;
  last_openalex_checked_at: string | null;
  last_github_checked_at: string | null;
  needs_reverification: boolean;
  graduation_flag: "current_student" | "possibly_graduated" | "unknown";
  graduation_evidence: string | null;
  current_organization: string | null;
  current_organization_type: string | null;
  current_organization_source: string | null;
  current_organization_seen_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface BuilderSnapshot {
  id: string;
  builder_id: string;
  builder_score: number;
  component_scores: Record<string, number>;
  component_details: Record<string, Record<string, unknown>>;
  tags: string[];
  student_confidence: number;
  student_signals: string[];
  github_followers: number;
  github_total_repos: number;
  github_total_commits: number;
  github_total_prs: number;
  commits_last_90d: number;
  total_stars: number;
  total_forks: number;
  source_platforms: string[];
  snapshot_at: string;
}

export interface Project {
  id: string;
  builder_id: string;
  name: string;
  description: string | null;
  url: string | null;
  repo_url: string | null;
  tech_stack: string[];
  is_winner: boolean;
  prize: string | null;
  hackathon_name: string | null;
  stars: number;
  forks: number;
  project_score: number;
  created_at: string;
}

export interface Outreach {
  id: string;
  builder_id: string;
  status: string;
  context: string | null;
  notes: string | null;
  contacted_by: string | null;
  contacted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Lab {
  id: string;
  name: string;
  slug: string;
  university: string;
  department: string | null;
  description: string | null;
  website_url: string | null;
  focus_areas: string[];
  s2_affiliations: string[];
  member_count: number;
  spinout_count: number;
}

export interface LabMember {
  id: string;
  lab_id: string;
  builder_id: string | null;
  name: string;
  role: string | null;
  start_year: number | null;
  end_year: number | null;
  is_current: boolean;
  s2_author_id: string | null;
  openalex_author_id: string | null;
  source: string;
}

export interface LabSpinout {
  id: string;
  lab_id: string;
  name: string;
  description: string | null;
  year_founded: number | null;
  founders: string[];
  yc_batch: string | null;
  funding_stage: string | null;
  website_url: string | null;
}

export interface Paper {
  id: string;
  s2_paper_id: string | null;
  title: string;
  year: number | null;
  venue: string | null;
  venue_type: string | null;
  citation_count: number;
  influential_citation_count: number;
  reference_count: number;
  authors: { name: string; s2_author_id: string | null }[];
  fields_of_study: string[];
  importance_score: number;
  is_open_access: boolean;
  s2_url: string | null;
  doi: string | null;
}

export interface Grant {
  id: string;
  source: string;
  title: string;
  organization: string | null;
  award_amount: number | null;
  fiscal_year: number | null;
  url: string | null;
  topics: string[];
}

export interface Patent {
  id: string;
  patent_number: string;
  title: string;
  assignee: string | null;
  patent_date: string | null;
  url: string | null;
}

export interface CompanyFormationSignal {
  id: string;
  builder_id: string;
  signal_type: string;
  company_name: string | null;
  role: string | null;
  evidence: string;
  source_url: string | null;
  observed_at: string;
  confidence: number;
  metadata: Record<string, unknown>;
}

export interface Event {
  id: string;
  slug: string;
  name: string;
  kind: "hackathon" | "demo_day" | "showcase";
  organizer: string | null;
  institution: string | null;
  description: string | null;
  event_date: string | null;
  location: string | null;
  website_url: string | null;
  results_url: string | null;
  source_platform: string;
  result_count: number;
  builder_count: number;
}

export interface EventResult {
  result_id: string;
  event_id: string;
  project_name: string;
  project_url: string | null;
  project_description: string | null;
  placement: string | null;
  prize: string | null;
  is_winner: boolean;
  source_url: string | null;
  builder_id: string | null;
  builder_name: string | null;
  github_username: string | null;
  builder_score: number | null;
  university: string | null;
  student_confidence: number | null;
}

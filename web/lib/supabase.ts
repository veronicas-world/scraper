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

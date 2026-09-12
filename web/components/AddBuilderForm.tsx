"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";

export function AddBuilderForm() {
  const router = useRouter();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({
    name: "",
    university: "",
    location: "",
    bio: "",
    github_username: "",
    linkedin_url: "",
    twitter_handle: "",
    website_url: "",
    email: "",
    notes: "",
  });

  const update = (field: string, value: string) =>
    setForm((prev) => ({ ...prev, [field]: value }));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const { data, error: insertError } = await supabase
        .from("builders")
        .insert({
          name: form.name || null,
          university: form.university || null,
          location: form.location || null,
          bio: form.bio || null,
          github_username: form.github_username || null,
          linkedin_url: form.linkedin_url || null,
          twitter_handle: form.twitter_handle || null,
          website_url: form.website_url || null,
          email: form.email || null,
          notes: form.notes || null,
          student_status: "verified",
          student_confidence: 1.0,
          student_signals: ["manual_entry"],
          tags: [],
          source_platforms: ["manual_prospect"],
          builder_score: 0,
          component_scores: {},
          component_details: {},
          highlights: [],
        })
        .select("id")
        .single();

      if (insertError) throw insertError;
      if (data?.id) {
        router.push(`/builders/${data.id}`);
      }
    } catch (e) {
      console.error("Failed to add builder:", e);
      setError("Could not save. A builder with this GitHub username or email may already exist.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          Name *
        </label>
        <input
          type="text"
          required
          value={form.name}
          onChange={(e) => update("name", e.target.value)}
          placeholder="Full name"
          className="field"
        />
      </div>

      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          University
        </label>
        <input
          type="text"
          value={form.university}
          onChange={(e) => update("university", e.target.value)}
          placeholder="e.g. MIT, Stanford, UC Berkeley"
          className="field"
        />
      </div>

      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          Location
        </label>
        <input
          type="text"
          value={form.location}
          onChange={(e) => update("location", e.target.value)}
          placeholder="City, State"
          className="field"
        />
      </div>

      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          Bio
        </label>
        <textarea
          value={form.bio}
          onChange={(e) => update("bio", e.target.value)}
          placeholder="Short bio or description"
          rows={3}
          className="field"
          style={{ resize: "none" }}
        />
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
            GitHub
          </label>
          <input
            type="text"
            value={form.github_username}
            onChange={(e) => update("github_username", e.target.value)}
            placeholder="username"
            className="field"
          />
        </div>
        <div>
          <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
            Twitter
          </label>
          <input
            type="text"
            value={form.twitter_handle}
            onChange={(e) => update("twitter_handle", e.target.value)}
            placeholder="handle"
            className="field"
          />
        </div>
      </div>

      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          LinkedIn URL
        </label>
        <input
          type="text"
          value={form.linkedin_url}
          onChange={(e) => update("linkedin_url", e.target.value)}
          placeholder="https://www.linkedin.com/in/username"
          className="field"
        />
      </div>

      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          Website
        </label>
        <input
          type="text"
          value={form.website_url}
          onChange={(e) => update("website_url", e.target.value)}
          placeholder="https://"
          className="field"
        />
      </div>

      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          Email
        </label>
        <input
          type="email"
          value={form.email}
          onChange={(e) => update("email", e.target.value)}
          placeholder="email@example.com"
          className="field"
        />
      </div>

      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          Notes
        </label>
        <textarea
          value={form.notes}
          onChange={(e) => update("notes", e.target.value)}
          placeholder="How did you find them? Why are they interesting?"
          rows={4}
          className="field"
          style={{ resize: "none" }}
        />
      </div>

      {error && (
        <p style={{ fontSize: "12px", color: "var(--guild)" }}>{error}</p>
      )}

      <button
        type="submit"
        disabled={saving}
        className="btn btn-primary"
        style={{ width: "100%", opacity: saving ? 0.55 : 1 }}
      >
        {saving ? "Adding…" : "Add builder"}
      </button>
    </form>
  );
}

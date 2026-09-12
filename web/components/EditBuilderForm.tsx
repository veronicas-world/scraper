"use client";

import { useState } from "react";
import { supabase } from "@/lib/supabase";

interface EditableFields {
  name: string;
  university: string;
  location: string;
  bio: string;
  github_username: string;
  linkedin_url: string;
  twitter_handle: string;
  website_url: string;
  email: string;
  is_protected: boolean;
  notes: string;
}

export function EditBuilderForm({
  builderId,
  initial,
}: {
  builderId: string;
  initial: EditableFields;
}) {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<EditableFields>(initial);

  const update = (field: keyof EditableFields, value: string) =>
    setForm((prev) => ({ ...prev, [field]: value }));

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      const { error: updateError } = await supabase
        .from("builders")
        .update({
          name: form.name || null,
          university: form.university || null,
          location: form.location || null,
          bio: form.bio || null,
          github_username: form.github_username || null,
          linkedin_url: form.linkedin_url || null,
          twitter_handle: form.twitter_handle || null,
          website_url: form.website_url || null,
          email: form.email || null,
          is_protected: form.is_protected,
          notes: form.notes || null,
          updated_at: new Date().toISOString(),
        })
        .eq("id", builderId);
      if (updateError) throw updateError;
      setSaved(true);
      setEditing(false);
      setTimeout(() => setSaved(false), 3000);
    } catch (e) {
      console.error("Failed to update builder:", e);
      setError("Could not save. Please try again.");
    } finally {
      setSaving(false);
    }
  };

  const handleCancel = () => {
    setForm(initial);
    setEditing(false);
    setError(null);
  };

  if (!editing) {
    return (
      <div>
        <button
          onClick={() => setEditing(true)}
          className="btn"
          style={{ width: "100%", fontSize: "13px" }}
        >
          Edit profile
        </button>
        {saved && (
          <p
            style={{
              fontSize: "12px",
              color: "var(--drf)",
              marginTop: "8px",
              textAlign: "center",
            }}
          >
            Profile updated
          </p>
        )}
      </div>
    );
  }

  return (
    <form onSubmit={handleSave} className="space-y-3">
      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          Name
        </label>
        <input
          type="text"
          value={form.name}
          onChange={(e) => update("name", e.target.value)}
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
          placeholder="Manual notes about this builder…"
          rows={4}
          className="field"
          style={{ resize: "none" }}
        />
      </div>

      <label
        className="flex items-start gap-2"
        style={{ color: "var(--sepia)", fontSize: "13px", lineHeight: 1.45 }}
      >
        <input
          type="checkbox"
          checked={form.is_protected}
          onChange={(e) =>
            setForm((prev) => ({ ...prev, is_protected: e.target.checked }))
          }
          style={{ marginTop: "3px" }}
        />
        <span>
          Protect this prospect from database deletion.
          <small style={{ color: "var(--sepia-2)", display: "block" }}>
            Use for manually reviewed profiles you do not want cleanup jobs to remove.
          </small>
        </span>
      </label>

      {error && (
        <p style={{ fontSize: "12px", color: "var(--guild)" }}>{error}</p>
      )}

      <div className="flex gap-2">
        <button
          type="submit"
          disabled={saving}
          className="btn btn-primary"
          style={{ flex: 1, opacity: saving ? 0.55 : 1 }}
        >
          {saving ? "Saving…" : "Save changes"}
        </button>
        <button
          type="button"
          onClick={handleCancel}
          className="btn"
          style={{ flex: 1 }}
        >
          Cancel
        </button>
      </div>
    </form>
  );
}

"use client";

import { useState } from "react";
import { supabase } from "@/lib/supabase";

export function OutreachForm({ builderId }: { builderId: string }) {
  const [status, setStatus] = useState("contacted");
  const [context, setContext] = useState("guild");
  const [notes, setNotes] = useState("");
  const [contactedBy, setContactedBy] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      const { error: insertError } = await supabase.from("outreach").insert({
        builder_id: builderId,
        status,
        context,
        notes,
        contacted_by: contactedBy,
        contacted_at: new Date().toISOString(),
      });
      if (insertError) throw insertError;
      setSaved(true);
      setNotes("");
      setTimeout(() => setSaved(false), 3000);
    } catch (e) {
      console.error("Failed to save outreach:", e);
      setError("Could not save. Check your connection and try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
            Status
          </label>
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="field"
          >
            <option value="not_contacted">Not contacted</option>
            <option value="contacted">Contacted</option>
            <option value="responded">Responded</option>
            <option value="meeting_scheduled">Meeting scheduled</option>
            <option value="passed">Passed</option>
            <option value="accepted">Accepted</option>
          </select>
        </div>
        <div>
          <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
            Program
          </label>
          <select
            value={context}
            onChange={(e) => setContext(e.target.value)}
            className="field"
          >
            <option value="guild">Guild</option>
            <option value="drf">DRF</option>
            <option value="both">Both</option>
          </select>
        </div>
      </div>
      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          Your name
        </label>
        <input
          type="text"
          value={contactedBy}
          onChange={(e) => setContactedBy(e.target.value)}
          placeholder="Who is reaching out?"
          className="field"
        />
      </div>
      <div>
        <label className="eyebrow" style={{ display: "block", marginBottom: "5px" }}>
          Notes
        </label>
        <textarea
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="Conversation notes, next steps…"
          rows={3}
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
        {saving ? "Saving…" : saved ? "Saved" : "Log outreach"}
      </button>
    </form>
  );
}

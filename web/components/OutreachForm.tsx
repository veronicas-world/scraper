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

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSaved(false);
    try {
      await supabase.from("outreach").insert({
        builder_id: builderId, status, context, notes,
        contacted_by: contactedBy,
        contacted_at: new Date().toISOString(),
      });
      setSaved(true);
      setNotes("");
      setTimeout(() => setSaved(false), 3000);
    } catch (e) {
      console.error("Failed to save outreach:", e);
    } finally {
      setSaving(false);
    }
  };

  const inputStyle = {
    background: "var(--bg-primary)",
    color: "var(--ink)",
    fontSize: "15px",
    fontWeight: 300,
    borderRadius: "4px",
    padding: "8px 12px",
    border: "1px solid var(--line)",
    outline: "none",
    fontFamily: '"Times New Roman", Times, serif',
    width: "100%",
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="label-mono text-sepia block mb-1" style={{ fontSize: "10px" }}>Status</label>
          <select value={status} onChange={(e) => setStatus(e.target.value)} style={inputStyle}>
            <option value="not_contacted">Not Contacted</option>
            <option value="contacted">Contacted</option>
            <option value="responded">Responded</option>
            <option value="meeting_scheduled">Meeting Scheduled</option>
            <option value="passed">Passed</option>
            <option value="accepted">Accepted</option>
          </select>
        </div>
        <div>
          <label className="label-mono text-sepia block mb-1" style={{ fontSize: "10px" }}>Context</label>
          <select value={context} onChange={(e) => setContext(e.target.value)} style={inputStyle}>
            <option value="guild">Guild</option>
            <option value="drf">DRF</option>
            <option value="both">Both</option>
          </select>
        </div>
      </div>
      <div>
        <label className="label-mono text-sepia block mb-1" style={{ fontSize: "10px" }}>Your Name</label>
        <input type="text" value={contactedBy} onChange={(e) => setContactedBy(e.target.value)} placeholder="Who's reaching out?" style={inputStyle} />
      </div>
      <div>
        <label className="label-mono text-sepia block mb-1" style={{ fontSize: "10px" }}>Notes</label>
        <textarea value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Conversation notes, next steps..." rows={3} style={{ ...inputStyle, resize: "none" }} />
      </div>
      <button
        type="submit"
        disabled={saving}
        className="label-mono text-bg"
        style={{
          background: "var(--ink)",
          border: "none",
          borderRadius: "4px",
          padding: "10px 20px",
          cursor: "pointer",
          width: "100%",
          opacity: saving ? 0.5 : 1,
          transition: "opacity 0.2s",
        }}
      >
        {saving ? "Saving…" : saved ? "Saved" : "Log Outreach"}
      </button>
    </form>
  );
}

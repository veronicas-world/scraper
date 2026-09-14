"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import type { LabOverview } from "@/lib/queries";

const SORTS = [
  { value: "members", label: "Most members" },
  { value: "spinouts", label: "Most spinouts" },
  { value: "university", label: "University A–Z" },
  { value: "name", label: "Name A–Z" },
] as const;

type SortKey = (typeof SORTS)[number]["value"];

export function LabsExplorer({ labs }: { labs: LabOverview[] }) {
  const [search, setSearch] = useState("");
  const [university, setUniversity] = useState("");
  const [area, setArea] = useState("");
  const [sort, setSort] = useState<SortKey>("members");

  const universities = useMemo(
    () => Array.from(new Set(labs.map((lab) => lab.university))).sort(),
    [labs]
  );

  const areas = useMemo(() => {
    const counts = new Map<string, number>();
    for (const lab of labs) {
      for (const focus of lab.focus_areas) {
        counts.set(focus, (counts.get(focus) || 0) + 1);
      }
    }
    return Array.from(counts.keys()).sort((a, b) => {
      const byCount = (counts.get(b) || 0) - (counts.get(a) || 0);
      return byCount !== 0 ? byCount : a.localeCompare(b);
    });
  }, [labs]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const matched = labs.filter((lab) => {
      if (university && lab.university !== university) return false;
      if (area && !lab.focus_areas.includes(area)) return false;
      if (!q) return true;
      const haystack = [lab.name, lab.university, ...lab.focus_areas]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
    return matched.sort((a, b) => {
      if (sort === "members") {
        return b.member_count - a.member_count || a.name.localeCompare(b.name);
      }
      if (sort === "spinouts") {
        return (
          b.spinout_count - a.spinout_count ||
          b.member_count - a.member_count ||
          a.name.localeCompare(b.name)
        );
      }
      if (sort === "university") {
        return (
          a.university.localeCompare(b.university) ||
          b.member_count - a.member_count ||
          a.name.localeCompare(b.name)
        );
      }
      return a.name.localeCompare(b.name);
    });
  }, [labs, search, university, area, sort]);

  const memberTotal = filtered.reduce((sum, lab) => sum + lab.member_count, 0);
  const spinoutTotal = filtered.reduce(
    (sum, lab) => sum + lab.spinout_count,
    0
  );

  return (
    <div className="flex flex-col" style={{ gap: "24px" }}>
      <section className="panel">
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            Lab search
          </p>
          <span
            className="num"
            style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
          >
            {filtered.length} of {labs.length} labs
          </span>
        </div>
        <div className="panel-body">
          <div className="grid grid-cols-1 md:grid-cols-12 gap-2">
            <div className="md:col-span-4">
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Lab, university, or focus area"
                className="field"
                aria-label="Search labs"
              />
            </div>
            <div className="md:col-span-3">
              <select
                value={university}
                onChange={(e) => setUniversity(e.target.value)}
                className="field"
                aria-label="University"
              >
                <option value="">All universities</option>
                {universities.map((u) => (
                  <option key={u} value={u}>
                    {u}
                  </option>
                ))}
              </select>
            </div>
            <div className="md:col-span-3">
              <select
                value={area}
                onChange={(e) => setArea(e.target.value)}
                className="field"
                aria-label="Focus area"
              >
                <option value="">All focus areas</option>
                {areas.map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </select>
            </div>
            <div className="md:col-span-2">
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value as SortKey)}
                className="field"
                aria-label="Sort labs"
              >
                {SORTS.map((s) => (
                  <option key={s.value} value={s.value}>
                    {s.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <p className="label-mono" style={{ fontSize: "10.5px" }}>
            Labs
          </p>
          <span
            className="num"
            style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
          >
            {memberTotal.toLocaleString()} members · {spinoutTotal} spinouts
          </span>
        </div>
        <div className="panel-body">
          {filtered.length === 0 ? (
            <p style={{ fontSize: "13.5px", color: "var(--sepia-2)" }}>
              No labs match these filters.
            </p>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {filtered.map((lab) => (
                <Link
                  key={lab.id}
                  href={`/labs/${lab.slug}`}
                  className="lab-card"
                >
                  <div
                    className="flex items-start justify-between"
                    style={{ gap: "12px" }}
                  >
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <p
                        style={{
                          fontSize: "16px",
                          fontWeight: 500,
                          color: "var(--ink)",
                        }}
                      >
                        {lab.name}
                      </p>
                      {lab.description && (
                        <p
                          style={{
                            fontSize: "13px",
                            marginTop: "6px",
                            color: "var(--sepia-2)",
                            lineHeight: 1.5,
                            display: "-webkit-box",
                            WebkitLineClamp: 3,
                            WebkitBoxOrient: "vertical",
                            overflow: "hidden",
                          }}
                        >
                          {lab.description}
                        </p>
                      )}
                    </div>
                  </div>

                  <div
                    className="flex flex-wrap gap-1"
                    style={{ marginTop: "10px" }}
                  >
                    {lab.focus_areas.slice(0, 4).map((focus) => (
                      <span key={focus} className="badge">
                        {focus}
                      </span>
                    ))}
                  </div>

                  <div
                    className="flex items-center flex-wrap"
                    style={{
                      gap: "16px",
                      marginTop: "12px",
                      fontSize: "12px",
                      color: "var(--sepia)",
                    }}
                  >
                    <span className="num">{lab.university}</span>
                    {lab.spinout_count > 0 && (
                      <span className="num">
                        {lab.spinout_count} spinout
                        {lab.spinout_count > 1 ? "s" : ""}
                      </span>
                    )}
                    {lab.member_count > 0 && (
                      <span className="num">
                        {lab.member_count} member
                        {lab.member_count > 1 ? "s" : ""}
                      </span>
                    )}
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

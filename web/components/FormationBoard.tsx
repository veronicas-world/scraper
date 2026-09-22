"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { clsx } from "clsx";
import type { FormationBoardRow } from "@/lib/queries";
import { FORMATION_STAGE_LABELS } from "@/lib/formation";
import {
  FilterPill,
  LabelledBar,
  SectionHead,
  StageBar,
} from "@/components/ui";
import { supabase } from "@/lib/supabase";
type BoardFilter = "ALL" | "NAMED" | "TEAM" | "EARLY";
const WATCHLIST_VISITOR_KEY = "eureka:watchlist-visitor";

export interface BoardSource {
  label: string;
  status: string;
  tone: "pos" | "warn" | "neg";
}

export interface FormationBoardProps {
  rows: FormationBoardRow[];
  /** Builders carrying a company-building signal, across the whole index. */
  formingNow: number;
  /** Research grant evidence, deliberately separate from company formation. */
  researchFundedBuilders: number;
  researchFundingSignals: number;
  signalTypes: Array<{ label: string; count: number }>;
  origins: Array<{ label: string; count: number }>;
  /** Shortlist builders with no school on file. */
  withoutSchool: number;
  sources: BoardSource[];
  seeAllHref: string;
}

// A flat 30 days is not good news, so zero stays neutral rather than green.
function deltaString(
  delta: number | null,
  onDark = false
): { text: string; color: string } {
  const muted = onDark ? "var(--ink-on-navy-2)" : "var(--ink-dim)";
  if (delta == null) return { text: "—", color: muted };
  if (delta === 0) return { text: "0.0", color: muted };
  return {
    text: `${delta > 0 ? "+" : ""}${delta.toFixed(1)}`,
    color:
      delta > 0 ? (onDark ? "var(--pos-on-navy)" : "var(--pos)") : "var(--neg)",
  };
}

function builderLine(row: FormationBoardRow): string {
  const parts = [
    row.builder.university,
    row.builder.degree_level,
    row.builder.github_username ? `@${row.builder.github_username}` : null,
  ].filter(Boolean);
  return parts.length > 0 ? parts.join(" · ") : "Unaffiliated";
}

/* ------------------------------ score breakdown --------------------------- */

// The four components the design specifies, mapped onto the scores actually
// persisted. Every component is stored on a 0-100 scale, so that is the
// denominator shown; rescaling them to a shared /25 would invent precision.
// Company formation fills lilac, the rest periwinkle — the formation
// component reads as the one that matters.
function ScoreParts({ row }: { row: FormationBoardRow }) {
  const clamp = (value: unknown) =>
    Math.round(Math.min(Math.max(Number(value) || 0, 0), 100));
  const components = row.builder.component_scores || {};
  const parts = [
    {
      label: "Research output",
      value: clamp(row.builder.research_impact_score),
      fill: "periwinkle" as const,
    },
    {
      label: "Code",
      value: clamp(components.github_activity),
      fill: "periwinkle" as const,
    },
    {
      label: "Peer recognition",
      value: clamp(components.network_signals),
      fill: "periwinkle" as const,
    },
    {
      label: "Company formation",
      value: clamp(row.builder.company_formation_score),
      fill: "lilac" as const,
    },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 11 }}>
      {parts.map((part) => (
        <LabelledBar
          key={part.label}
          label={part.label}
          value={part.value}
          max={100}
          valueLabel={`${part.value} / 100`}
          fill={part.fill}
        />
      ))}
    </div>
  );
}

/* ------------------------------ dossier column ---------------------------- */

function Dossier({
  row,
  saved,
  onSave,
}: {
  row: FormationBoardRow | undefined;
  saved: boolean;
  onSave: () => void;
}) {
  if (!row) {
    // Keep the detail column mounted but blank rather than collapsing grid.
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="dossier">
          <p className="label-mono" style={{ letterSpacing: "0.2em", color: "var(--ink-on-navy-2)" }}>
            SELECTED
          </p>
          <p style={{ margin: "14px 0 0", fontSize: "13px", color: "var(--ink-on-navy-2)" }}>
            Pick a builder from the list.
          </p>
        </div>
        <div className="board-card" style={{ padding: "18px 20px" }}>
          <SectionHead>FORMATION EVIDENCE</SectionHead>
        </div>
        <div className="board-card" style={{ padding: "18px 20px" }}>
          <SectionHead>BUILDER SCORE BREAKDOWN</SectionHead>
        </div>
      </div>
    );
  }

  const { builder } = row;
  const delta = deltaString(row.delta, true);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="dossier">
        <div className="flex items-center justify-between">
          <p className="label-mono" style={{ letterSpacing: "0.2em", color: "var(--ink-on-navy-2)" }}>
            SELECTED
          </p>
          <span
            className="num"
            style={{
              fontSize: "8.5px",
              fontWeight: 500,
              letterSpacing: "0.1em",
              padding: "4px 8px",
              borderRadius: "var(--r-tag)",
              background: "rgba(255,255,255,.12)",
              color: "#e4e1ee",
            }}
          >
            {FORMATION_STAGE_LABELS[row.stage]}
          </span>
        </div>
        <h2
          style={{
            margin: "11px 0 0",
            fontSize: 25,
            lineHeight: 1.05,
            fontWeight: 500,
            letterSpacing: "-0.03em",
          }}
        >
          <Link href={`/builders/${builder.id}`} className="dossier-name-link">
            {builder.name || builder.github_username || "Unknown builder"}
          </Link>
        </h2>
        <p
          style={{
            margin: "7px 0 0",
            fontSize: "12.5px",
            lineHeight: 1.45,
            color: "var(--ink-on-navy-3)",
          }}
        >
          {builderLine(row)}
        </p>
        <div className="flex items-end" style={{ gap: 22, marginTop: 18 }}>
          <div>
            <p
              className="num"
              style={{
                margin: 0,
                fontSize: 36,
                fontWeight: 500,
                letterSpacing: "-0.03em",
                lineHeight: 1,
              }}
            >
              {row.score.toFixed(1)}
            </p>
            <p
              className="label-mono"
              style={{ margin: "5px 0 0", fontSize: "8.5px", letterSpacing: "0.16em", color: "var(--ink-on-navy-2)" }}
            >
              SCORE
            </p>
          </div>
          <div>
            <p
              className="num"
              style={{
                margin: 0,
                fontSize: 18,
                fontWeight: 500,
                lineHeight: 1,
                color: delta.color,
              }}
            >
              {delta.text}
            </p>
            <p
              className="label-mono"
              style={{ margin: "5px 0 0", fontSize: "8.5px", letterSpacing: "0.16em", color: "var(--ink-on-navy-2)" }}
            >
              30 DAYS
            </p>
          </div>
        </div>
        <div className="flex" style={{ gap: 7, marginTop: 18 }}>
          <button
            type="button"
            className="dossier-btn"
            onClick={onSave}
            aria-label={
              saved
                ? "Remove builder from this browser's watchlist"
                : "Save builder to this browser's watchlist"
            }
          >
            {saved ? "SAVED" : "SAVE"}
          </button>
          <Link
            href={`/builders/${builder.id}`}
            className="dossier-btn dossier-btn-primary"
          >
            OPEN PROFILE →
          </Link>
        </div>
      </div>

      <div className="board-card" style={{ padding: "18px 20px" }}>
        <SectionHead style={{ marginBottom: 14 }}>FORMATION EVIDENCE</SectionHead>
        {row.evidence.length === 0 ? (
          <p style={{ margin: 0, fontSize: "12.5px", color: "var(--ink-muted)" }}>
            No company, domain, or team signal found.
          </p>
        ) : (
          row.evidence.map((item, index) => (
            <div
              key={index}
              style={{
                display: "flex",
                gap: 10,
                alignItems: "flex-start",
                padding: "9px 0",
                borderBottom:
                  index === row.evidence.length - 1
                    ? "none"
                    : "1px solid var(--line-soft)",
              }}
            >
              <span
                style={{
                  flex: "none",
                  width: 7,
                  height: 7,
                  borderRadius: "50%",
                  marginTop: 4,
                  background:
                    item.hardness === "hard"
                      ? "var(--lilac)"
                      : item.hardness === "soft"
                        ? "var(--periwinkle)"
                        : "#c9ccda",
                }}
              />
              <div style={{ flex: 1, minWidth: 0 }}>
                {item.sourceUrl ? (
                  <a
                    href={item.sourceUrl}
                    target="_blank"
                    rel="noopener"
                    style={{ fontSize: "12.5px", lineHeight: 1.4, color: "var(--ink-body)" }}
                    className="evidence-link"
                  >
                    {item.text}
                  </a>
                ) : (
                  <p style={{ margin: 0, fontSize: "12.5px", lineHeight: 1.4, color: "var(--ink-body)" }}>
                    {item.text}
                  </p>
                )}
                <p
                  className="num"
                  style={{ margin: "3px 0 0", fontSize: 9, color: "var(--ink-dim)" }}
                >
                  {item.meta}
                </p>
              </div>
            </div>
          ))
        )}
      </div>

      <div className="board-card" style={{ padding: "18px 20px" }}>
        <SectionHead style={{ marginBottom: 13 }}>BUILDER SCORE BREAKDOWN</SectionHead>
        <ScoreParts row={row} />
      </div>
    </div>
  );
}

/* --------------------------------- the board ------------------------------ */

export function FormationBoard({
  rows,
  formingNow,
  researchFundedBuilders,
  researchFundingSignals,
  signalTypes,
  origins,
  withoutSchool,
  sources,
  seeAllHref,
}: FormationBoardProps) {
  const [filter, setFilter] = useState<BoardFilter>("ALL");
  const [selected, setSelected] = useState(0);
  const [savedIds, setSavedIds] = useState<Set<string>>(new Set());
  const [watchlistVisitor, setWatchlistVisitor] = useState<string | null>(null);

  useEffect(() => {
    let visitorId = window.localStorage.getItem(WATCHLIST_VISITOR_KEY);
    if (!visitorId) {
      visitorId =
        typeof crypto.randomUUID === "function"
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      window.localStorage.setItem(WATCHLIST_VISITOR_KEY, visitorId);
    }
    setWatchlistVisitor(visitorId);

    let cancelled = false;
    void supabase
      .from("builder_watchlist")
      .select("builder_id")
      .eq("visitor_id", visitorId)
      .then(({ data, error }) => {
        if (cancelled) return;
        if (error) {
          console.error("Failed to load watchlist:", error);
          return;
        }
        setSavedIds(new Set((data || []).map((row) => String(row.builder_id))));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const filtered = rows.filter((row) => {
    if (filter === "ALL") return true;
    if (filter === "NAMED") return row.stage === "COMPANY_NAMED";
    if (filter === "TEAM") return row.stage === "TEAM_FORMING";
    return row.stage === "EARLY_SIGNALS";
  });

  // Clamping in render so a filter change can never point past the end.
  const safeSelected = Math.min(selected, Math.max(0, filtered.length - 1));
  const current = filtered[safeSelected];
  const maxOrigin = Math.max(1, ...origins.map((origin) => origin.count));
  const stagesPresent = new Set(rows.map((row) => row.stage));

  const setFilterAndReset = (next: BoardFilter) => {
    setFilter(next);
    setSelected(0);
  };

  const toggleSaved = async (builderId: string) => {
    if (!watchlistVisitor) return;
    const wasSaved = savedIds.has(builderId);
    const next = new Set(savedIds);
    if (wasSaved) next.delete(builderId);
    else next.add(builderId);
    setSavedIds(next);

    const result = wasSaved
      ? await supabase
          .from("builder_watchlist")
          .delete()
          .eq("visitor_id", watchlistVisitor)
          .eq("builder_id", builderId)
      : await supabase
          .from("builder_watchlist")
          .insert({ visitor_id: watchlistVisitor, builder_id: builderId });
    if (result.error) {
      console.error("Failed to update watchlist:", result.error);
      setSavedIds(savedIds);
    }
  };

  const pill = (key: BoardFilter, label: string) => (
    <FilterPill
      key={key}
      label={label}
      active={filter === key}
      onClick={() => setFilterAndReset(key)}
    />
  );

  return (
    <div className="board-grid">
      {/* Column 1 — Starting something */}
      <div className="board-card">
        <div className="board-head">
          <SectionHead>
            {filtered.length === 0
              ? "0 RESULTS"
              : `STARTING SOMETHING · TOP ${rows.length} WITH COMPANY SIGNALS`}
          </SectionHead>
          <div className="flex" style={{ gap: 6 }}>
            {pill("ALL", `ALL ${rows.length}`)}
            {/* A filter that can only ever return zero rows is noise, so each
                stage pill appears only when the shortlist contains it. */}
            {stagesPresent.has("COMPANY_NAMED") && pill("NAMED", "COMPANY NAMED")}
            {stagesPresent.has("TEAM_FORMING") && pill("TEAM", "TEAM FORMING")}
            {stagesPresent.has("EARLY_SIGNALS") && pill("EARLY", "EARLY SIGNALS")}
          </div>
        </div>
        <div className="board-columns">
          <span style={{ width: 16 }} />
          <span style={{ width: 126 }}>STAGE</span>
          <span style={{ flex: 1 }}>BUILDER</span>
          <span style={{ width: 190 }}>COMPANY / SIGNAL</span>
          <span style={{ width: 54, textAlign: "right" }}>SCORE</span>
        </div>
        {filtered.length === 0 ? (
          <p
            style={{
              margin: 0,
              padding: "22px 16px",
              fontSize: "12.5px",
              color: "var(--ink-muted)",
            }}
          >
            No builders match. Try removing a filter.
          </p>
        ) : (
          <div className="board-rows">
          {filtered.map((row, index) => {
            const delta = deltaString(row.delta);
            const isAdvancedStage = row.stage !== "EARLY_SIGNALS";
            return (
              // A row both selects (fills the dossier) and carries a real link
              // on the name, so a click on the person still opens their
              // profile the way every other table in the app does.
              <div
                key={row.builder.id}
                role="button"
                tabIndex={0}
                aria-pressed={index === safeSelected}
                className={clsx("board-row", index === safeSelected && "selected")}
                onClick={() => setSelected(index)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    setSelected(index);
                  }
                }}
              >
                <span
                  className="num"
                  style={{ width: 16, flex: "none", fontSize: 10, color: "var(--ink-dim)", textAlign: "left" }}
                >
                  {index + 1}
                </span>
                <span
                  style={{
                    width: 126,
                    flex: "none",
                    display: "flex",
                    alignItems: "center",
                    gap: 6,
                  }}
                >
                  <StageBar stage={row.stage} />
                  <span
                    className="num"
                    style={{
                      fontSize: "8.5px",
                      fontWeight: 500,
                      letterSpacing: "0.06em",
                      color: isAdvancedStage ? "var(--tag-guild-fg)" : "var(--ink-dim)",
                    }}
                  >
                    {FORMATION_STAGE_LABELS[row.stage]}
                  </span>
                </span>
                <div style={{ flex: 1, minWidth: 0, textAlign: "left" }}>
                  <p
                    style={{
                      margin: 0,
                      fontSize: 14,
                      lineHeight: 1.15,
                      fontWeight: 500,
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    <Link
                      href={`/builders/${row.builder.id}`}
                      className="row-name-link"
                      onClick={(event) => event.stopPropagation()}
                    >
                      {row.builder.name || row.builder.github_username || "Unknown"}
                    </Link>
                  </p>
                  <p
                    style={{
                      margin: "3px 0 0",
                      fontSize: 11,
                      lineHeight: 1.2,
                      color: "var(--ink-muted)",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {builderLine(row)}
                  </p>
                </div>
                <div style={{ width: 190, flex: "none", textAlign: "left" }}>
                  <p
                    style={{
                      margin: 0,
                      fontSize: 12,
                      lineHeight: 1.3,
                      color: "var(--ink-body)",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {row.builder.formation_company || "No company named"}
                  </p>
                  <p
                    className="num"
                    style={{ margin: "3px 0 0", fontSize: 9, color: "var(--ink-dim)" }}
                  >
                    {row.strongestSignalLabel} · {row.strongestSignalWhen}
                  </p>
                </div>
                <div style={{ width: 54, flex: "none", textAlign: "right" }}>
                  <p className="num" style={{ margin: 0, fontSize: 15, lineHeight: 1 }}>
                    {row.score.toFixed(1)}
                  </p>
                  <p className="num" style={{ margin: "4px 0 0", fontSize: "9.5px", color: delta.color }}>
                    {delta.text}
                  </p>
                </div>
              </div>
            );
          })}
          </div>
        )}
        <div className="board-foot">
          <Link href={seeAllHref}>
            SEE ALL {formingNow.toLocaleString()} WITH A COMPANY SIGNAL →
          </Link>
        </div>
      </div>

      {/* Column 2 — context */}
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="board-card" style={{ padding: "18px 20px" }}>
          <SectionHead style={{ marginBottom: 13 }}>
            COMPANY SIGNALS · BUILDERS
          </SectionHead>
          {signalTypes.length === 0 ? (
            <p style={{ margin: 0, fontSize: "12.5px", color: "var(--ink-muted)" }}>
              No formation signals on file.
            </p>
          ) : (
            signalTypes.map((signal, index) => (
              <div
                key={signal.label}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  padding: "7px 0",
                  borderBottom:
                    index === signalTypes.length - 1
                      ? "none"
                      : "1px solid var(--line-soft)",
                }}
              >
                <span style={{ fontSize: "12.5px", color: "var(--ink-body)" }}>
                  {signal.label}
                </span>
                <span className="num" style={{ fontSize: 11, color: "var(--ink)" }}>
                  {signal.count.toLocaleString()}
                </span>
              </div>
            ))
          )}
          {researchFundedBuilders > 0 && (
            <p
              style={{
                margin: "13px 0 0",
                paddingTop: 12,
                borderTop: "1px solid var(--line-soft)",
                fontSize: "11.5px",
                lineHeight: 1.4,
                color: "var(--ink-dim)",
              }}
            >
              Research funding is tracked separately:{" "}
              {researchFundedBuilders.toLocaleString()} builders ·{" "}
              {researchFundingSignals.toLocaleString()} awards.
            </p>
          )}
        </div>

        <div className="board-card" style={{ padding: "18px 20px" }}>
          <SectionHead style={{ marginBottom: 13 }}>
            WHERE THEY COME FROM
          </SectionHead>
          {origins.length === 0 ? (
            <p style={{ margin: 0, fontSize: "12.5px", color: "var(--ink-muted)" }}>
              No school on file for this shortlist.
            </p>
          ) : (
            origins.map((origin, index) => (
              <div
                key={origin.label}
                style={{ marginBottom: index === origins.length - 1 ? 0 : 10 }}
              >
                <div className="flex justify-between">
                  <span style={{ fontSize: "12.5px", color: "var(--ink-body)" }}>
                    {origin.label}
                  </span>
                  <span className="num" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                    {origin.count}
                  </span>
                </div>
                <div
                  style={{
                    height: 5,
                    borderRadius: 100,
                    background: "#e9eaf0",
                    marginTop: 6,
                  }}
                >
                  <div
                    style={{
                      height: "100%",
                      borderRadius: 100,
                      background: index < 2 ? "var(--lilac)" : "var(--periwinkle)",
                      width: `${Math.round((origin.count / maxOrigin) * 100)}%`,
                    }}
                  />
                </div>
              </div>
            ))
          )}
          {withoutSchool > 0 && (
            <p
              style={{
                margin: "13px 0 0",
                fontSize: "11.5px",
                lineHeight: 1.4,
                color: "var(--ink-dim)",
              }}
            >
              {withoutSchool} of {rows.length} have no school on file.
            </p>
          )}
        </div>

        <div className="board-card" style={{ padding: "18px 20px" }}>
          <SectionHead style={{ marginBottom: 11 }}>SOURCES</SectionHead>
          {sources.map((source) => (
            <div key={source.label} className="status-row">
              <span style={{ fontSize: 12, color: "var(--ink-body)" }}>
                {source.label}
              </span>
              <span
                className="num"
                style={{
                  fontSize: 10,
                  fontWeight: 500,
                  color:
                    source.tone === "pos"
                      ? "var(--pos)"
                      : source.tone === "warn"
                        ? "var(--warn)"
                        : "var(--neg)",
                }}
              >
                {source.status}
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* Column 3 — the selected builder */}
      <Dossier
        row={current}
        saved={current ? savedIds.has(current.builder.id) : false}
        onSave={() => {
          if (!current) return;
          void toggleSaved(current.builder.id);
        }}
      />
    </div>
  );
}

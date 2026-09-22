import Link from "next/link";
import { clsx } from "clsx";
import type { ReactNode } from "react";
import type { FormationStage } from "@/lib/formation";
import { FORMATION_STAGE_LABELS } from "@/lib/formation";

/* ---------------------------------- head --------------------------------- */

export function SectionHead({
  children,
  className,
  style,
}: {
  children: ReactNode;
  className?: string;
  style?: React.CSSProperties;
}) {
  return (
    <p
      className={clsx("label-mono", className)}
      style={{ fontSize: "9px", letterSpacing: "0.18em", ...style }}
    >
      {children}
    </p>
  );
}

export function PageHead({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="page-head">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div style={{ maxWidth: "720px" }}>
          <p className="eyebrow">{eyebrow}</p>
          <h1 className="display" style={{ fontSize: "30px", marginTop: "12px" }}>
            {title}
          </h1>
          {description && (
            <p className="lede" style={{ marginTop: "10px", maxWidth: "620px" }}>
              {description}
            </p>
          )}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  );
}

/* --------------------------------- panels -------------------------------- */

export function Panel({
  title,
  meta,
  href,
  flush,
  children,
}: {
  title: string;
  meta?: ReactNode;
  href?: string;
  flush?: boolean;
  children: ReactNode;
}) {
  return (
    <section className="panel">
      <div className="panel-head">
        <p className="label-mono" style={{ fontSize: "9px", letterSpacing: "0.18em" }}>
          {title}
        </p>
        {href ? (
          <Link
            href={href}
            className="label-mono"
            style={{ fontSize: "9px", letterSpacing: "0.12em", color: "var(--periwinkle-dark)" }}
          >
            View all →
          </Link>
        ) : (
          meta && (
            <span style={{ fontSize: "11.5px", color: "var(--ink-dim)" }}>
              {meta}
            </span>
          )
        )}
      </div>
      <div className={flush ? "panel-body-flush" : "panel-body"}>
        {children}
      </div>
    </section>
  );
}

/* ------------------------------ metric cells ----------------------------- */

// Metric band cell: mono number, tracked mono label, dim note.
export function MetricCell({
  value,
  label,
  note,
  lead,
}: {
  value: string | number;
  label: string;
  note?: string;
  lead?: boolean;
}) {
  return (
    <div className={clsx("metric-cell", lead && "metric-cell-lead")}>
      <p className="metric-value">
        {typeof value === "number" ? value.toLocaleString() : value}
      </p>
      <p className="label-mono metric-label" style={{ fontSize: "9px", letterSpacing: "0.18em" }}>
        {label}
      </p>
      {note && <p className="metric-sub">{note}</p>}
    </div>
  );
}

export function MetricTile({
  label,
  value,
  sub,
  href,
}: {
  label: string;
  value: string | number;
  sub?: string;
  href?: string;
}) {
  const body = (
    <>
      <p className="metric-value">
        {typeof value === "number" ? value.toLocaleString() : value}
      </p>
      <p className="label-mono metric-label" style={{ fontSize: "9px", letterSpacing: "0.18em" }}>
        {label}
      </p>
      {sub && <p className="metric-sub">{sub}</p>}
    </>
  );

  if (href) {
    return (
      <Link href={href} className="metric">
        {body}
      </Link>
    );
  }
  return <div className="metric">{body}</div>;
}

/* ---------------------------------- pills -------------------------------- */

// Filter pill as a link (kept for server-rendered filter rows).
export function ChipRow({
  chips,
}: {
  chips: { label: string; href: string; active: boolean }[];
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {chips.map((chip) => (
        <Link
          key={chip.label + chip.href}
          href={chip.href}
          className={clsx("chip", chip.active && "active")}
        >
          {chip.label}
        </Link>
      ))}
    </div>
  );
}

// Filter pill as a button (local state on the landing board).
export function FilterPill({
  label,
  active,
  onClick,
  title,
}: {
  label: string;
  active?: boolean;
  onClick: () => void;
  title?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      className={clsx("chip", active && "active")}
    >
      {label}
    </button>
  );
}

export function TagPill({
  children,
  tone,
}: {
  children: ReactNode;
  tone?: "guild" | "drf";
}) {
  return (
    <span
      className={clsx("badge", tone === "guild" && "badge-guild", tone === "drf" && "badge-drf")}
    >
      {children}
    </span>
  );
}

export function TagBadges({ tags }: { tags: string[] }) {
  return (
    <div className="flex flex-wrap gap-1">
      {tags.map((tag) => {
        if (tag === "guild_candidate") {
          return (
            <span key={tag} className="badge badge-guild">
              Guild
            </span>
          );
        }
        if (tag === "investment_candidate") {
          return (
            <span key={tag} className="badge badge-drf">
              DRF
            </span>
          );
        }
        return (
          <span key={tag} className="badge">
            {tag.replace(/_/g, " ")}
          </span>
        );
      })}
    </div>
  );
}

/* ----------------------------------- bars -------------------------------- */

// Labelled bar: "18 / 25" right-aligned in mono over a 5px track.
export function LabelledBar({
  label,
  value,
  max,
  valueLabel,
  fill = "periwinkle",
}: {
  label: string;
  value: number;
  max: number;
  valueLabel?: string;
  fill?: "periwinkle" | "lilac";
}) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  return (
    <div>
      <div className="flex items-baseline justify-between" style={{ gap: 12 }}>
        <span style={{ fontSize: "12.5px", color: "var(--ink-body)" }}>
          {label}
        </span>
        <span className="num" style={{ fontSize: "11px", color: "var(--ink-muted)" }}>
          {valueLabel ?? value.toLocaleString()}
        </span>
      </div>
      <div className="bar-track" style={{ marginTop: 6 }}>
        <div
          className={clsx("bar-fill", fill === "lilac" && "bar-fill-guild")}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

// Row-shaped bar used by dashboards (value on the right, bar below).
export function BarRow({
  label,
  value,
  max,
  suffix,
  variant,
}: {
  label: string;
  value: number;
  max: number;
  suffix?: string;
  variant?: "guild" | "drf";
}) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  return (
    <div>
      <div className="flex items-baseline justify-between" style={{ gap: 12 }}>
        <span style={{ fontSize: "12.5px", color: "var(--ink-body)" }}>
          {label}
        </span>
        <span className="num" style={{ fontSize: "11px", color: "var(--ink-muted)" }}>
          {value.toLocaleString()}
          {suffix}
        </span>
      </div>
      <div className="bar-track" style={{ marginTop: 6 }}>
        <div
          className={clsx(
            "bar-fill",
            variant === "guild" && "bar-fill-guild",
            variant === "drf" && "bar-fill-drf"
          )}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

/* --------------------------------- stage bar ----------------------------- */

// Three 11x4 segments fill left to right by stage; the word rides alongside.
export function StageBar({ stage }: { stage: FormationStage }) {
  const lit =
    stage === "EARLY_SIGNALS" ? 1 : stage === "TEAM_FORMING" ? 2 : 3;
  return (
    <span
      className="stage-segs"
      aria-label={`Stage: ${FORMATION_STAGE_LABELS[stage].toLowerCase()}`}
    >
      {[1, 2, 3].map((index) => (
        <span key={index} className={clsx("stage-seg", index <= lit && "lit")} />
      ))}
    </span>
  );
}

/* ------------------------------- status rows ----------------------------- */

export function StatusRow({
  label,
  status,
  tone,
}: {
  label: string;
  status: string;
  tone: "pos" | "warn" | "neg";
}) {
  const color =
    tone === "pos" ? "var(--pos)" : tone === "warn" ? "var(--warn)" : "var(--neg)";
  return (
    <div className="status-row">
      <span style={{ fontSize: "12px", color: "var(--ink-body)" }}>{label}</span>
      <span
        className="num"
        style={{ fontSize: "10px", fontWeight: 500, color }}
      >
        {status}
      </span>
    </div>
  );
}

/* ---------------------------------- states ------------------------------- */

export function EmptyState({
  title,
  hint,
}: {
  title: string;
  hint?: string;
}) {
  return (
    <div className="empty">
      <p style={{ fontSize: "14.5px", margin: 0 }}>{title}</p>
      {hint && (
        <p style={{ fontSize: "12.5px", marginTop: "8px", color: "var(--ink-dim)" }}>
          {hint}
        </p>
      )}
    </div>
  );
}

// Rendered when a background data read fails transiently (statement timeout,
// API hiccup). Distinct from EmptyState on purpose: the data exists, the read
// just failed, and saying "no data" would be a lie.
export function UnavailableState({ label }: { label?: string }) {
  return (
    <EmptyState
      title={`${label || "This data"} is temporarily unavailable.`}
      hint="A background read timed out. Refresh in a moment — the next visit retries."
    />
  );
}

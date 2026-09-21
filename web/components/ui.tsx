import Link from "next/link";
import { clsx } from "clsx";
import type { ReactNode } from "react";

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
          <h1
            className="display"
            style={{ fontSize: "clamp(28px, 3.6vw, 42px)", marginTop: "10px" }}
          >
            {title}
          </h1>
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  );
}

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
        <p className="label-mono" style={{ fontSize: "10.5px" }}>
          {title}
        </p>
        {href ? (
          <Link
            href={href}
            className="eyebrow"
            style={{ color: "var(--sepia)" }}
          >
            View all →
          </Link>
        ) : (
          meta && (
            <span style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}>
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
      <p className="label-mono metric-label" style={{ color: "var(--sepia)" }}>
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
        <span style={{ fontSize: "13.5px", color: "var(--ink-2)" }}>
          {label}
        </span>
        <span
          className="num"
          style={{ fontSize: "13px", color: "var(--sepia)" }}
        >
          {value.toLocaleString()}
          {suffix}
        </span>
      </div>
      <div className="bar-track" style={{ marginTop: "6px" }}>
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

export function EmptyState({
  title,
  hint,
}: {
  title: string;
  hint?: string;
}) {
  return (
    <div className="empty">
      <p style={{ fontSize: "17px", margin: 0 }}>{title}</p>
      {hint && (
        <p
          style={{ fontSize: "13.5px", marginTop: "8px", color: "var(--sepia-2)" }}
        >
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

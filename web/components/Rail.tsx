"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { clsx } from "clsx";
import { Wordmark } from "@/components/Mark";

/* Five sections replace the fourteen flat links. Every absorbed page keeps
   its route — they become tabs or filters one level down, and all of them
   stay reachable from ⌘K. */

export interface NavBadges {
  founders: number | null;
  companies: number | null;
  schools: number | null;
  research: number | null;
  health: number | null;
}

export interface NavSection {
  label: string;
  desc: string;
  href: string;
  routes: string[];
  badge: string;
}

function formatBadge(value: number | null): string {
  if (value == null) return "—";
  if (value >= 1000) {
    const k = value / 1000;
    return `${k % 1 === 0 ? k : k.toFixed(1)}k`;
  }
  return String(value);
}

export function navSections(badges: NavBadges): NavSection[] {
  return [
    {
      label: "Founders",
      desc: "Builders, search, saved list",
      href: "/",
      routes: ["/", "/search", "/add", "/leaderboard", "/builders"],
      badge: formatBadge(badges.founders),
    },
    {
      label: "Companies",
      desc: "Formation signals and sectors",
      href: "/formation",
      routes: ["/formation", "/sectors"],
      badge: formatBadge(badges.companies),
    },
    {
      label: "Schools",
      desc: "Universities, labs, events",
      href: "/schools",
      routes: ["/schools", "/labs", "/events"],
      badge: formatBadge(badges.schools),
    },
    {
      label: "Research",
      desc: "Papers, patents, grants",
      href: "/papers",
      routes: ["/papers"],
      badge: formatBadge(badges.research),
    },
    {
      label: "Data health",
      desc: "Coverage and collector status",
      href: "/dashboard",
      routes: ["/dashboard"],
      badge: formatBadge(badges.health),
    },
  ];
}

export function sectionIsActive(
  pathname: string,
  section: NavSection
): boolean {
  if (section.href === "/") return pathname === "/";
  return section.routes.some(
    (route) => route === "/" || pathname.startsWith(route)
  );
}

export function Rail({
  badges,
  updated,
}: {
  badges: NavBadges;
  updated: string;
}) {
  const pathname = usePathname();

  // The landing carries its own nav in the navy header.
  if (pathname === "/") return null;

  const sections = navSections(badges);

  return (
    <nav className="rail" aria-label="Sections">
      <div className="rail-brand">
        <Link href="/" style={{ display: "block" }} aria-label="Eureka home">
          <Wordmark size={22} />
        </Link>
      </div>

      <div className="rail-group" style={{ marginBottom: 0 }}>
        <p className="eyebrow rail-group-label">Sections</p>
        {sections.map((section) => {
          const active = sectionIsActive(pathname, section);
          return (
            <Link
              key={section.label}
              href={section.href}
              className={clsx("rail-link", active && "active")}
            >
              <span className="rail-dot" />
              <span style={{ flex: 1, minWidth: 0 }}>
                <p className="rail-label">{section.label}</p>
                <p className="rail-desc">{section.desc}</p>
              </span>
              <span className="rail-count">{section.badge}</span>
            </Link>
          );
        })}
      </div>

      <div className="rail-foot">
        Weekly collectors: arXiv, GitHub, Devpost, Semantic Scholar, and lab
        rosters. {updated.charAt(0) + updated.slice(1).toLowerCase()}.
      </div>
    </nav>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { clsx } from "clsx";

const groups: {
  label: string;
  items: { href: string; label: string; hint?: string }[];
}[] = [
  {
    label: "Overview",
    items: [
      { href: "/", label: "Discover" },
      { href: "/dashboard", label: "Dashboard" },
    ],
  },
  {
    label: "Discover",
    items: [
      { href: "/search", label: "Search" },
      { href: "/leaderboard", label: "Scoring Leaderboard" },
      { href: "/formation", label: "Company Formation" },
      { href: "/schools", label: "Schools" },
      { href: "/labs", label: "Labs" },
      { href: "/papers", label: "Papers" },
      { href: "/events", label: "Events" },
      { href: "/linkedin", label: "LinkedIn" },
      { href: "/groups", label: "Student Groups" },
      { href: "/methodology", label: "Methodology" },
    ],
  },
  {
    label: "Pipeline",
    items: [
      { href: "/pipeline", label: "Guild vs DRF" },
      { href: "/outreach", label: "Outreach" },
    ],
  },
];

export function Rail() {
  const pathname = usePathname();

  return (
    <nav className="rail">
      <div className="rail-brand">
        <Link href="/" style={{ display: "block" }}>
          <span
            className="label-mono"
            style={{ fontSize: "12.5px", letterSpacing: "0.16em" }}
          >
            Student Builders
          </span>
          <span
            className="eyebrow"
            style={{ display: "block", marginTop: "5px" }}
          >
            Discovery Platform
          </span>
        </Link>
      </div>

      {groups.map((group) => (
        <div key={group.label} className="rail-group">
          <p className="eyebrow rail-group-label">{group.label}</p>
          {group.items.map((item) => {
            const active =
              item.href === "/"
                ? pathname === "/"
                : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={clsx("rail-link", active && "active")}
              >
                <span>{item.label}</span>
              </Link>
            );
          })}
        </div>
      ))}

      <div className="rail-foot">
        Refreshed nightly at 06:00 UTC from arXiv, GitHub, Devpost, Semantic
        Scholar, and lab rosters.
      </div>
    </nav>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { clsx } from "clsx";
import { Wordmark } from "@/components/Mark";
import {
  NavBadges,
  navSections,
  sectionIsActive,
} from "@/components/Rail";
import { openPalette } from "@/components/CommandPalette";

// Navy header from the landing design: wordmark, five section links, the
// index/updated strip, and the search field — the second thing on the page,
// never a hidden icon.
export function TopBar({
  indexed,
  updated,
  badges,
}: {
  indexed: number | null;
  updated: string;
  badges: NavBadges;
}) {
  const pathname = usePathname();
  const sections = navSections(badges);

  return (
    <header className="topbar">
      <div className="topbar-inner">
        <div className="topbar-row" style={{ marginBottom: 20 }}>
          <Link href="/" aria-label="Eureka home" style={{ flex: "none" }}>
            <Wordmark size={24} onDark />
          </Link>
          <nav className="topbar-nav" aria-label="Sections">
            {sections.map((section) => (
              <Link
                key={section.label}
                href={section.href}
                className={clsx(
                  "topbar-nav-item",
                  sectionIsActive(pathname, section) && "active"
                )}
              >
                {section.label}
              </Link>
            ))}
          </nav>
          <span className="topbar-index">
            {indexed != null ? `${indexed.toLocaleString()} INDEXED · ` : ""}
            {updated}
          </span>
        </div>

        <button
          type="button"
          className="search-field"
          onClick={() => openPalette()}
          aria-label="Open search"
        >
          <span className="search-glyph" />
          <span
            style={{
              flex: 1,
              textAlign: "left",
              fontFamily: "var(--font-sans)",
              fontSize: 15,
              lineHeight: 1.2,
              color: "var(--ink-on-navy-2)",
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
          >
            Name, school, GitHub, field, or a full question
          </span>
          <span className="search-kbd">⌘K</span>
        </button>
      </div>
    </header>
  );
}

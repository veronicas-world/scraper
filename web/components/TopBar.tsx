"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

// Entity pages have their own contextual search and filters, so the
// builder-person search is out of place there.
const ENTITY_SEARCH_ROUTES = ["/papers", "/labs", "/events", "/schools"];

export function TopBar() {
  const pathname = usePathname();
  const hideBuilderSearch =
    pathname === "/" ||
    ENTITY_SEARCH_ROUTES.some((route) => pathname.startsWith(route));

  return (
    <div className="topbar">
      <div className="topbar-inner">
        {!hideBuilderSearch && (
          <form
            action="/search"
            method="GET"
            style={{ flex: "1 1 auto", maxWidth: "520px" }}
          >
            <input
              type="text"
              name="search"
              placeholder="Search builders by name, university, or GitHub"
              className="field"
              aria-label="Search builders"
            />
          </form>
        )}

        <div className="flex items-center gap-3">
          <Link href="/dashboard" className="btn">
            Dashboard
          </Link>
          <Link href="/add" className="btn">
            Add Builder
          </Link>
          <Link href="/leaderboard" className="btn">
            Leaderboard
          </Link>
          <Link href="/pipeline" className="btn btn-primary">
            Pipeline
          </Link>
        </div>
      </div>
    </div>
  );
}

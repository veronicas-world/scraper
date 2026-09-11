"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { clsx } from "clsx";

const navItems = [
  { href: "/", label: "Leaderboard" },
  { href: "/groups", label: "Student Groups" },
  { href: "/outreach", label: "Outreach" },
];

export function Sidebar() {
  const pathname = usePathname();

  return (
    <nav
      className="sticky top-0 z-30 w-full border-b border-line backdrop-blur-[3px]"
      style={{ background: "linear-gradient(#f7f4ecf2, #f7f4ecb3)" }}
    >
      <div
        className="flex items-center justify-between"
        style={{ maxWidth: "1180px", margin: "0 auto", padding: "17px 40px" }}
      >
        <Link
          href="/"
          className="label-mono text-ink"
          style={{ letterSpacing: "0.16em", fontSize: "12.5px" }}
        >
          Student Builders
        </Link>

        <div className="flex gap-8">
          {navItems.map((item) => {
            const isActive = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={clsx(
                  "label-mono transition-colors",
                  isActive ? "text-ink" : "text-ink-2 hover:text-ink"
                )}
                style={{ fontSize: "11.5px", letterSpacing: "0.13em" }}
              >
                {item.label}
              </Link>
            );
          })}
        </div>
      </div>
    </nav>
  );
}

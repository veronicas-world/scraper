"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

// The landing is a distinct full-width search screen (design 3a); every other
// page keeps the standard .page gutters.
export function PageShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return <main className={pathname === "/" ? "" : "page"}>{children}</main>;
}

"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";

// The palette is the primary way to reach pages folded into the five nav
// sections. Every absorbed route stays reachable from here.
export const PALETTE_DESTINATIONS: {
  label: string;
  hint: string;
  section: string;
  href: string;
}[] = [
  { label: "Founders", hint: "Formation-first landing", section: "Founders", href: "/" },
  { label: "Builder search", hint: "Filters, saved views", section: "Founders", href: "/search" },
  { label: "Data health", hint: "Coverage and collector status", section: "Data health", href: "/dashboard" },
  { label: "Scoring leaderboard", hint: "All builders ranked", section: "Founders", href: "/leaderboard" },
  { label: "Company formation", hint: "Company signals ranked", section: "Companies", href: "/formation" },
  { label: "Sectors", hint: "Where builders cluster by sector", section: "Companies", href: "/sectors" },
  { label: "Schools", hint: "University rollups", section: "Schools", href: "/schools" },
  { label: "Labs", hint: "Lab rosters and spinouts", section: "Schools", href: "/labs" },
  { label: "Events", hint: "Hackathons and demo days", section: "Schools", href: "/events" },
  { label: "Papers", hint: "Indexed research", section: "Research", href: "/papers" },
  { label: "Add builder", hint: "Manual entry", section: "Founders", href: "/add" },
  { label: "Methodology", hint: "How scores are built", section: "Reference", href: "/methodology" },
];

export function openPalette(query?: string) {
  window.dispatchEvent(
    new CustomEvent("eureka:palette", { detail: { query: query || "" } })
  );
}

export function CommandPalette() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen((wasOpen) => !wasOpen);
      }
      if (event.key === "Escape") {
        setOpen(false);
      }
    };
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ query?: string }>).detail;
      setQuery(detail?.query || "");
      setActiveIndex(0);
      setOpen(true);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("eureka:palette", onOpen);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("eureka:palette", onOpen);
    };
  }, []);

  useEffect(() => {
    if (open) {
      // Focus after mount so the input is keyboard-ready.
      requestAnimationFrame(() => inputRef.current?.focus());
    } else {
      setQuery("");
      setActiveIndex(0);
    }
  }, [open]);

  const results = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    const matches = normalized
      ? PALETTE_DESTINATIONS.filter((destination) =>
          `${destination.label} ${destination.hint} ${destination.section}`
            .toLowerCase()
            .includes(normalized)
        )
      : PALETTE_DESTINATIONS;
    const items = matches.map((destination) => ({
      kind: "destination" as const,
      ...destination,
    }));
    if (normalized) {
      items.push({
        kind: "destination" as const,
        label: `Search builders for “${query.trim()}”`,
        hint: "Name, school, GitHub, field",
        section: "Search",
        href: `/search?search=${encodeURIComponent(query.trim())}`,
      });
    }
    return items;
  }, [query]);

  useEffect(() => {
    setActiveIndex((index) => Math.min(index, Math.max(0, results.length - 1)));
  }, [results.length]);

  const go = useCallback(
    (href: string) => {
      setOpen(false);
      router.push(href);
    },
    [router]
  );

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((index) => Math.min(index + 1, results.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      const result = results[activeIndex];
      if (result) go(result.href);
    }
  };

  useEffect(() => {
    const active = listRef.current?.querySelector('[data-active="true"]');
    active?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  if (!open) return null;

  return (
    <div
      className="palette-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) setOpen(false);
      }}
    >
      <div className="palette" role="dialog" aria-label="Command palette">
        <div className="palette-input-row">
          <span className="search-glyph" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
            onKeyDown={onKeyDown}
            placeholder="Go to a page, or search builders"
            aria-label="Command palette input"
          />
          <span className="search-kbd">esc</span>
        </div>
        <div className="palette-list" ref={listRef}>
          {results.length === 0 ? (
            <p
              style={{
                padding: "26px 14px",
                margin: 0,
                fontSize: "12.5px",
                color: "var(--ink-muted)",
                textAlign: "center",
              }}
            >
              No page matches. Press ↵ to search builders instead.
            </p>
          ) : (
            results.map((result, index) => (
              <button
                key={result.href + result.label}
                type="button"
                className="palette-row"
                data-active={index === activeIndex}
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => go(result.href)}
              >
                <span>
                  <span className="palette-row-label">{result.label}</span>
                  <p className="palette-row-hint">{result.hint}</p>
                </span>
                <span className="palette-row-badge">{result.section}</span>
              </button>
            ))
          )}
        </div>
        <div className="palette-foot">
          <span>↑↓ navigate</span>
          <span>↵ open</span>
          <span>esc close</span>
          <span style={{ marginLeft: "auto" }}>⌘K</span>
        </div>
      </div>
    </div>
  );
}

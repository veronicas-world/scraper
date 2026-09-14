import Link from "next/link";
import {
  PAPER_FIELD_OPTIONS,
  PAPER_SORTS,
  type PaperFilters,
} from "@/lib/queries";

const VENUE_TYPES = [
  { value: "journal", label: "Journal" },
  { value: "conference", label: "Conference" },
  { value: "preprint", label: "Preprint" },
  { value: "repository", label: "Repository" },
  { value: "book series", label: "Book series" },
];

const MIN_CITATIONS = [
  { value: "1", label: "1+ citations" },
  { value: "10", label: "10+ citations" },
  { value: "50", label: "50+ citations" },
  { value: "100", label: "100+ citations" },
  { value: "500", label: "500+ citations" },
  { value: "1000", label: "1,000+ citations" },
];

const CURRENT_YEAR = new Date().getFullYear();
const YEARS = Array.from(
  { length: CURRENT_YEAR - 2020 + 1 },
  (_, i) => CURRENT_YEAR - i
);

export function PaperFilterBar({
  filters,
  matches,
}: {
  filters: PaperFilters;
  matches: number;
}) {
  const hasFilters = Boolean(
    filters.search ||
      filters.field ||
      filters.venue_type ||
      filters.min_year ||
      filters.min_citations ||
      (filters.sort && filters.sort !== "citations")
  );

  return (
    <section className="panel" style={{ marginBottom: "16px" }}>
      <div className="panel-head">
        <p className="label-mono" style={{ fontSize: "10.5px" }}>
          Paper search
        </p>
        <span
          className="num"
          style={{ fontSize: "11.5px", color: "var(--sepia-2)" }}
        >
          {matches.toLocaleString()} matches
        </span>
      </div>
      <div className="panel-body">
        <form
          action="/papers"
          method="GET"
          className="grid grid-cols-1 md:grid-cols-12 gap-2"
        >
          <div className="md:col-span-4">
            <input
              type="text"
              name="search"
              defaultValue={filters.search || ""}
              placeholder="Title or author name"
              className="field"
              aria-label="Search papers"
            />
          </div>
          <div className="md:col-span-3">
            <select
              name="field"
              defaultValue={filters.field || ""}
              className="field"
              aria-label="Field of study"
            >
              <option value="">All fields</option>
              {(["Domain", "Topic"] as const).map((group) => (
                <optgroup
                  key={group}
                  label={group === "Domain" ? "Domains" : "Topics"}
                >
                  {PAPER_FIELD_OPTIONS.filter((o) => o.group === group).map(
                    (o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    )
                  )}
                </optgroup>
              ))}
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="venue_type"
              defaultValue={filters.venue_type || ""}
              className="field"
              aria-label="Venue type"
            >
              <option value="">All venues</option>
              {VENUE_TYPES.map((v) => (
                <option key={v.value} value={v.value}>
                  {v.label}
                </option>
              ))}
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="min_year"
              defaultValue={filters.min_year || ""}
              className="field"
              aria-label="From year"
            >
              <option value="">Any year</option>
              {YEARS.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="min_citations"
              defaultValue={filters.min_citations || ""}
              className="field"
              aria-label="Minimum citations"
            >
              <option value="">Any citations</option>
              {MIN_CITATIONS.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <div className="md:col-span-2">
            <select
              name="sort"
              defaultValue={filters.sort || "citations"}
              className="field"
              aria-label="Sort order"
            >
              {Object.entries(PAPER_SORTS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="md:col-span-2">
            <button type="submit" className="btn btn-primary w-full">
              Apply
            </button>
          </div>
          {hasFilters && (
            <div className="md:col-span-2">
              <Link href="/papers" className="btn w-full">
                Clear
              </Link>
            </div>
          )}
        </form>
      </div>
    </section>
  );
}

import Link from "next/link";
import { buildQueryString } from "@/lib/queries";

export function Pagination({
  basePath,
  filters,
  page,
  totalPages,
}: {
  basePath: string;
  filters: Record<string, string | undefined>;
  page: number;
  totalPages: number;
}) {
  if (totalPages <= 1) return null;

  const href = (target: number) =>
    `${basePath}${buildQueryString(filters, { page: String(target) })}`;

  return (
    <div
      className="flex items-center justify-between"
      style={{ marginTop: "20px" }}
    >
      <p className="num" style={{ fontSize: "13px", color: "var(--sepia)" }}>
        Page {page.toLocaleString()} of {totalPages.toLocaleString()}
      </p>
      <div className="flex gap-2">
        {page > 1 && (
          <Link href={href(page - 1)} className="btn">
            ← Prev
          </Link>
        )}
        {page < totalPages && (
          <Link href={href(page + 1)} className="btn">
            Next →
          </Link>
        )}
      </div>
    </div>
  );
}

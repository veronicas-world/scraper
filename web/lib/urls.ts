// Public profiles often store bare domains ("gabegrand.com"). Rendered
// as-is, the browser resolves them relative to the current page and the
// link lands on a bogus in-app route like /builders/gabegrand.com, which
// then reports "builder not found". Always emit an absolute URL.
export function normalizeExternalUrl(
  url: string | null | undefined
): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (!trimmed) return null;
  if (/^[a-z][a-z0-9+.-]*:/i.test(trimmed)) return trimmed;
  return `https://${trimmed}`;
}

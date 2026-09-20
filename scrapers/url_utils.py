"""URL normalization helpers.

Public profiles (GitHub's ``websiteUrl`` especially) often store bare domains
like ``gabegrand.com``. If such a value is persisted as-is, every dashboard
link to it resolves relative to the current page (``/builders/gabegrand.com``)
instead of leaving the app, so normalize once at write time.
"""

from __future__ import annotations

import re

_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def normalize_url(value: str | None) -> str | None:
    """Return an absolute http(s) URL, or None when the value is unusable."""
    if not value:
        return None
    url = str(value).strip()
    if not url:
        return None
    if _SCHEME_RE.match(url):
        return url
    return f"https://{url}"

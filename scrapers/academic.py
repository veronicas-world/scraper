"""Shared academic-organization matching backed by the universities catalog.

GitHub's free-text company field is where student builders usually state
their affiliation, and they write it as ``MIT``, ``UCSD``, or ``Stanford``
rather than a full institution name. A keyword regex over "university",
"college", etc. misses those, which both manufactured bogus company-formation
signals and mis-flagged enrolled students as possibly graduated. Matching
against the catalog's names and aliases catches the short forms.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).parent / "config"

GENERIC_ACADEMIC_RE = re.compile(
    r"\b(university|college|institute|school|laboratory|lab|research|"
    r"academy|consortium)\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _catalog_entries() -> tuple[frozenset[str], tuple[str, ...]]:
    """Return (exact-match values, full official names) from the catalog."""
    path = CONFIG_DIR / "universities.yaml"
    exact: set[str] = set()
    full_names: list[str] = []
    try:
        with open(path) as f:
            data = yaml.safe_load(f) or {}
    except OSError:
        return frozenset(), ()
    for uni in data.get("universities", []):
        name = str(uni.get("name") or "").strip()
        if name:
            exact.add(name.lower())
            full_names.append(name.lower())
        for alias in uni.get("aliases") or []:
            alias = str(alias).strip()
            if alias:
                exact.add(alias.lower())
    return frozenset(exact), tuple(full_names)


def is_academic_organization(value: str | None) -> bool:
    """Whether a free-text organization is a known school, not a company.

    Aliases only match the whole value (``MIT``, ``UCSD``); substring
    matching would misclassify companies like Texas Instruments whose
    names merely contain an alias.
    """
    if not value:
        return False
    text = str(value).strip().lstrip("@").strip().lower()
    if not text:
        return False
    if GENERIC_ACADEMIC_RE.search(text):
        return True
    exact, full_names = _catalog_entries()
    if text in exact:
        return True
    for name in full_names:
        if re.search(rf"\b{re.escape(name)}\b", text):
            return True
    return False

"""Current-position classification shared by live and stored evidence.

The reverify collector classifies a builder from fresh GitHub API data, and
the freshness backfill applies the exact same rules to bios and organization
fields already stored in the database, so both paths must agree. The pure
classifier lives here to keep them in lockstep.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from scrapers.academic import is_academic_organization

STUDENT_MARKERS = re.compile(
    r"\b(student|undergrad(?:uate)?|ph\.?d|doctoral|doctorate|"
    r"master'?s?|graduate|postdoc|candidate|class of|studying)\b",
    re.IGNORECASE,
)

# A stated class year is the cheapest graduation evidence available: "class of
# 2023" in 2026 means the person almost certainly left school, while "class of
# 2028" is positive proof of current enrollment. The bare "class of" keyword
# alone cannot tell those apart, so year-aware logic supersedes it.
GRAD_YEAR_RE = re.compile(
    r"\b(?:class of|graduating|graduates?|graduation)\s*['’]?(20\d{2})\b",
    re.IGNORECASE,
)


def _graduation_year(bio: str) -> int | None:
    match = GRAD_YEAR_RE.search(bio)
    return int(match.group(1)) if match else None


def classify_position(
    *,
    bio: str | None,
    company: str | None,
    checked_at: datetime,
) -> dict[str, Any]:
    """Classify a builder's current position from public profile text.

    Returns graduation_flag, human-readable evidence, and the organization
    type. Pure function: no I/O, safe to run over stored rows.
    """
    bio = (bio or "").strip()
    company = (company or "").strip() or None
    grad_year = _graduation_year(bio)
    # Exclude the class-of phrase itself before testing for other student
    # markers; otherwise "class of 2023" would read as a current student.
    other_markers = STUDENT_MARKERS.search(GRAD_YEAR_RE.sub(" ", bio))

    evidence_parts: list[str] = []
    if grad_year and grad_year <= checked_at.year - 1 and not other_markers:
        graduation_flag = "possibly_graduated"
        evidence_parts.append(
            f"GitHub bio references class of {grad_year}, which has passed"
        )
    elif grad_year and grad_year >= checked_at.year:
        graduation_flag = "current_student"
        evidence_parts.append(f"GitHub bio states class of {grad_year}")
    elif STUDENT_MARKERS.search(bio):
        graduation_flag = "current_student"
        evidence_parts.append("GitHub bio contains a student marker")
    elif company and is_academic_organization(company):
        graduation_flag = "current_student"
        evidence_parts.append(f"GitHub organization: {company}")
    elif company:
        graduation_flag = "possibly_graduated"
        evidence_parts.append(f"GitHub company: {company}")
    else:
        graduation_flag = "unknown"
        evidence_parts.append("GitHub profile has no current company")

    organization_type = None
    if company:
        organization_type = (
            "academic" if is_academic_organization(company) else "company"
        )

    return {
        "graduation_flag": graduation_flag,
        "graduation_evidence": "; ".join(evidence_parts),
        "organization_type": organization_type,
        "has_student_marker": bool(
            grad_year and grad_year >= checked_at.year
        )
        or bool(STUDENT_MARKERS.search(bio)),
    }

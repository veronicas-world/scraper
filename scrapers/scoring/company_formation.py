"""Explainable company-formation signals from public builder evidence."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

from scrapers.enrichment.github_enricher import GitHubEnrichment
from scrapers.identity.identity_merger import UnifiedBuilder

FOUNDER_ROLE_RE = re.compile(
    r"\b(co[\s-]?founder|founder|ceo|cto|coo|cpo|"
    r"chief executive|chief technology|chief operating|chief product)\b",
    re.IGNORECASE,
)
FORMATION_LANGUAGE_RE = re.compile(
    r"\b(building|built|launched|launching|shipping|startup|"
    r"entrepreneur|company|product|founder|co[\s-]?founder|"
    r"ceo|cto|incubator|accelerator)\b",
    re.IGNORECASE,
)
ACADEMIC_OR_GENERIC_COMPANY_RE = re.compile(
    r"\b(university|college|institute|school|laboratory|lab|"
    r"research|student|self[- ]employed|freelance|independent|none|n/?a)\b",
    re.IGNORECASE,
)

SIGNAL_WEIGHTS = {
    "founder_language": 35.0,
    "company_affiliation": 25.0,
    "accelerator_participation": 22.0,
    "public_project": 18.0,
    "research_translation": 18.0,
    "patent": 16.0,
    "grant_award": 16.0,
    "hackathon_win": 14.0,
    "team_formation": 10.0,
    "shipping_activity": 8.0,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_company(value: str | None) -> str | None:
    if not value:
        return None
    company = value.strip().lstrip("@").strip()
    if not company or ACADEMIC_OR_GENERIC_COMPANY_RE.search(company):
        return None
    return company


def _role(value: str | None) -> str | None:
    if not value:
        return None
    match = FOUNDER_ROLE_RE.search(value)
    return match.group(1).lower().replace("-", " ") if match else None


def _fingerprint(
    signal_type: str,
    company_name: str | None,
    role: str | None,
    source_url: str | None,
    evidence: str,
) -> str:
    payload = json.dumps(
        [signal_type, company_name, role, source_url, evidence],
        separators=(",", ":"),
        sort_keys=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:40]


def _signal(
    signal_type: str,
    evidence: str,
    source_url: str | None,
    confidence: float,
    *,
    company_name: str | None = None,
    role: str | None = None,
    observed_at: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "signal_type": signal_type,
        "company_name": company_name,
        "role": role,
        "evidence": evidence[:1000],
        "source_url": source_url,
        "observed_at": observed_at or _now(),
        "confidence": max(0.0, min(float(confidence), 1.0)),
        "metadata": metadata or {},
        "fingerprint": _fingerprint(
            signal_type, company_name, role, source_url, evidence[:1000]
        ),
    }


def github_profile_signals(
    *,
    username: str | None,
    bio: str | None,
    company: str | None,
    website_url: str | None,
    observed_at: str | None = None,
) -> list[dict[str, Any]]:
    """Extract company evidence from a public GitHub profile."""
    if not username:
        return []

    source_url = f"https://github.com/{username}"
    company_name = _clean_company(company)
    role = _role(bio)
    signals: list[dict[str, Any]] = []

    if role:
        evidence = f"GitHub bio identifies the person as {role}"
        if company_name:
            evidence += f" at {company_name}"
        signals.append(
            _signal(
                "founder_language",
                evidence,
                source_url,
                0.9,
                company_name=company_name,
                role=role,
                observed_at=observed_at,
            )
        )
    elif company_name:
        signals.append(
            _signal(
                "company_affiliation",
                f"GitHub profile lists current company: {company_name}",
                source_url,
                0.65,
                company_name=company_name,
                observed_at=observed_at,
            )
        )

    if bio and FORMATION_LANGUAGE_RE.search(bio) and not role:
        signals.append(
            _signal(
                "founder_language",
                "GitHub bio contains public company-building or product language",
                source_url,
                0.55,
                company_name=company_name,
                observed_at=observed_at,
            )
        )

    if website_url and company_name:
        signals.append(
            _signal(
                "public_project",
                f"GitHub profile links a public website for {company_name}",
                website_url,
                0.55,
                company_name=company_name,
                role=role,
                observed_at=observed_at,
            )
        )

    return signals


def extract_company_formation_signals(
    builder: UnifiedBuilder,
    enrichment: GitHubEnrichment | None = None,
) -> list[dict[str, Any]]:
    """Extract deduplicated, source-linked signals from a merged builder."""
    signals: list[dict[str, Any]] = []

    for record in builder.raw_records:
        extra = record.extra or {}
        if record.source_platform == "github":
            signals.extend(
                github_profile_signals(
                    username=builder.github_username,
                    bio=record.bio or builder.bio,
                    company=extra.get("company"),
                    website_url=extra.get("website_url") or builder.website_url,
                    observed_at=record.scraped_at.isoformat(),
                )
            )

        grant_count = int(extra.get("grant_count", 0) or 0)
        if grant_count:
            signals.append(
                _signal(
                    "grant_award",
                    f"Public grant record lists {grant_count} award(s)",
                    record.source_url,
                    0.75,
                    company_name=None,
                    observed_at=record.scraped_at.isoformat(),
                    metadata={"grant_count": grant_count},
                )
            )

        patent_count = int(extra.get("patent_count", 0) or 0)
        if patent_count:
            signals.append(
                _signal(
                    "patent",
                    f"Public patent record lists {patent_count} patent(s)",
                    record.source_url,
                    0.75,
                    observed_at=record.scraped_at.isoformat(),
                    metadata={"patent_count": patent_count},
                )
            )

        team_members = extra.get("team_members") or []
        if len(team_members) > 1:
            signals.append(
                _signal(
                    "team_formation",
                    f"Public project shows a team of {len(team_members)} contributors",
                    record.source_url,
                    0.5,
                    company_name=None,
                    observed_at=record.scraped_at.isoformat(),
                    metadata={"team_size": len(team_members)},
                )
            )

    for project in builder.projects:
        source_event = project.get("source_event") or ""
        project_name = project.get("name") or "public project"
        source_url = project.get("url")
        if project.get("is_winner"):
            signals.append(
                _signal(
                    "hackathon_win",
                    f"Won or placed in public hackathon project: {project_name}",
                    source_url,
                    0.7,
                    observed_at=_now(),
                    metadata={"event": source_event},
                )
            )
        if source_event and re.search(
            r"\b(accelerator|accelerator|demo day|incubator|techstars|yc)\b",
            source_event,
            re.IGNORECASE,
        ):
            signals.append(
                _signal(
                    "accelerator_participation",
                    f"Public project is associated with {source_event}",
                    source_url,
                    0.65,
                    observed_at=_now(),
                    metadata={"event": source_event},
                )
            )
        if project.get("source_platform") == "devpost" and source_url:
            signals.append(
                _signal(
                    "public_project",
                    f"Publicly shipped project: {project_name}",
                    source_url,
                    0.45,
                    observed_at=_now(),
                    metadata={"source_platform": "devpost"},
                )
            )

    if (
        builder.github_username
        and builder.github_total_repos >= 3
        and builder.github_total_commits >= 50
    ):
        signals.append(
            _signal(
                "shipping_activity",
                "GitHub profile shows sustained public shipping activity",
                f"https://github.com/{builder.github_username}",
                0.4,
                observed_at=_now(),
                metadata={
                    "total_repos": builder.github_total_repos,
                    "total_commits": builder.github_total_commits,
                },
            )
        )

    deduped: dict[str, dict[str, Any]] = {}
    for signal in signals:
        deduped[signal["fingerprint"]] = signal
    return list(deduped.values())

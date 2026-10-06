"""Explainable company-formation signals from public builder evidence."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

from scrapers.academic import is_academic_organization
from scrapers.enrichment.github_enricher import GitHubEnrichment
from scrapers.identity.identity_merger import UnifiedBuilder
from scrapers.url_utils import normalize_url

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
# Values that are not organizations at all; academic institutions are caught
# separately by the universities catalog so short forms like "MIT" count.
NOT_A_COMPANY_RE = re.compile(
    r"\b(student|self[- ]employed|freelance|independent|none|n/?a)\b",
    re.IGNORECASE,
)
ACCELERATOR_EVENT_RE = re.compile(
    r"\b(accelerator|demo day|incubator|techstars|yc)\b",
    re.IGNORECASE,
)
# Named accelerator batches in a bio ("YC W24", "Techstars '23") are among the
# strongest public formation signals a student profile can carry.
ACCELERATOR_BIO_RE = re.compile(
    r"\b(?:y\s?combinator|yc)\s*[fsw]['’]?\s?\d{2}\b|"
    r"\b(?:techstars|antler|entrepreneur first|south park commons|"
    r"on deck|z fellows|1517|neo|pear)\b",
    re.IGNORECASE,
)
HIRING_RE = re.compile(
    r"\b(?:we'?re|we are|i'?m|i am)\s+hiring\b",
    re.IGNORECASE,
)

# A profile with several repositories and sustained commit volume is shipping
# in public, which is weak on its own but corroborates other evidence.
SHIPPING_MIN_REPOS = 3
SHIPPING_MIN_COMMITS = 50

# Public affiliation registries type organizations. Only a company type is
# evidence of company formation; education, healthcare, government, and
# facility types are not.
COMPANY_ORGANIZATION_TYPES = {"company"}

SIGNAL_WEIGHTS = {
    "founder_language": 35.0,
    "company_affiliation": 25.0,
    "accelerator_participation": 22.0,
    "public_project": 18.0,
    "research_translation": 18.0,
    "patent": 16.0,
    "grant_award": 16.0,
    "hackathon_win": 14.0,
    "olympiad_medal": 14.0,
    "hiring_signal": 12.0,
    "team_formation": 10.0,
    "shipping_activity": 8.0,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_company(value: str | None) -> str | None:
    if not value:
        return None
    company = value.strip().lstrip("@").strip()
    if (
        not company
        or NOT_A_COMPANY_RE.search(company)
        # A school in the company field is enrollment evidence, not company
        # formation; the catalog catches short forms like "MIT" or "UCSD".
        or is_academic_organization(company)
    ):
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
    website_url = normalize_url(website_url)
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

    if bio:
        accelerator = ACCELERATOR_BIO_RE.search(bio)
        if accelerator:
            signals.append(
                _signal(
                    "accelerator_participation",
                    f"GitHub bio references accelerator: {accelerator.group(0).strip()}",
                    source_url,
                    0.8,
                    company_name=company_name,
                    observed_at=observed_at,
                )
            )
        if HIRING_RE.search(bio):
            signals.append(
                _signal(
                    "hiring_signal",
                    "GitHub bio says the person is hiring",
                    source_url,
                    0.5,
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


def organization_affiliation_signals(
    *,
    organization: str | None,
    organization_type: str | None,
    source: str,
    source_url: str | None = None,
    observed_at: str | None = None,
    confidence: float = 0.6,
) -> list[dict[str, Any]]:
    """Extract company evidence from a typed public affiliation record."""
    if (organization_type or "").strip().lower() not in COMPANY_ORGANIZATION_TYPES:
        return []

    company_name = _clean_company(organization)
    if not company_name:
        return []

    return [
        _signal(
            "company_affiliation",
            f"{source} lists a company affiliation: {company_name}",
            source_url,
            confidence,
            company_name=company_name,
            observed_at=observed_at,
            metadata={"organization_type": organization_type, "source": source},
        )
    ]


def grant_award_signal(
    *,
    grant_count: int,
    source_url: str | None,
    observed_at: str | None = None,
) -> list[dict[str, Any]]:
    """Public funding evidence for research that already reached award stage."""
    if grant_count <= 0:
        return []
    return [
        _signal(
            "grant_award",
            f"Public grant record lists {grant_count} award(s)",
            source_url,
            0.75,
            company_name=None,
            observed_at=observed_at,
            metadata={"grant_count": grant_count},
        )
    ]


def patent_signal(
    *,
    patent_count: int,
    source_url: str | None,
    observed_at: str | None = None,
) -> list[dict[str, Any]]:
    """Public patent evidence for protected, commercializable invention."""
    if patent_count <= 0:
        return []
    return [
        _signal(
            "patent",
            f"Public patent record lists {patent_count} patent(s)",
            source_url,
            0.75,
            observed_at=observed_at,
            metadata={"patent_count": patent_count},
        )
    ]


def team_formation_signal(
    *,
    team_size: int,
    source_url: str | None,
    observed_at: str | None = None,
) -> list[dict[str, Any]]:
    """Evidence that the person builds with a team rather than alone."""
    if team_size <= 1:
        return []
    return [
        _signal(
            "team_formation",
            f"Public project shows a team of {team_size} contributors",
            source_url,
            0.5,
            company_name=None,
            observed_at=observed_at,
            metadata={"team_size": team_size},
        )
    ]


def shipping_activity_signal(
    *,
    username: str | None,
    total_repos: int,
    total_commits: int,
    observed_at: str | None = None,
) -> list[dict[str, Any]]:
    """Sustained public shipping volume on a GitHub profile."""
    if not username:
        return []
    if total_repos < SHIPPING_MIN_REPOS or total_commits < SHIPPING_MIN_COMMITS:
        return []
    return [
        _signal(
            "shipping_activity",
            "GitHub profile shows sustained public shipping activity",
            f"https://github.com/{username}",
            0.4,
            observed_at=observed_at,
            metadata={
                "total_repos": total_repos,
                "total_commits": total_commits,
            },
        )
    ]


def project_signals(
    *,
    project_name: str | None,
    source_url: str | None,
    event_name: str | None = None,
    is_winner: bool = False,
    is_public_submission: bool = False,
    platform: str | None = None,
    observed_at: str | None = None,
) -> list[dict[str, Any]]:
    """Evidence carried by a single public project record."""
    signals: list[dict[str, Any]] = []
    name = project_name or "public project"
    event = event_name or ""

    if is_winner:
        signals.append(
            _signal(
                "hackathon_win",
                f"Won or placed in public hackathon project: {name}",
                source_url,
                0.7,
                observed_at=observed_at,
                metadata={"event": event},
            )
        )
    if event and ACCELERATOR_EVENT_RE.search(event):
        signals.append(
            _signal(
                "accelerator_participation",
                f"Public project is associated with {event}",
                source_url,
                0.65,
                observed_at=observed_at,
                metadata={"event": event},
            )
        )
    if is_public_submission and source_url:
        metadata: dict[str, Any] = {}
        if platform:
            metadata["source_platform"] = platform
        elif event:
            metadata["event"] = event
        signals.append(
            _signal(
                "public_project",
                f"Publicly shipped project: {name}",
                source_url,
                0.45,
                observed_at=observed_at,
                metadata=metadata,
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

        observed_at = record.scraped_at.isoformat()
        signals.extend(
            grant_award_signal(
                grant_count=int(extra.get("grant_count", 0) or 0),
                source_url=record.source_url,
                observed_at=observed_at,
            )
        )
        signals.extend(
            patent_signal(
                patent_count=int(extra.get("patent_count", 0) or 0),
                source_url=record.source_url,
                observed_at=observed_at,
            )
        )
        signals.extend(
            team_formation_signal(
                team_size=len(extra.get("team_members") or []),
                source_url=record.source_url,
                observed_at=observed_at,
            )
        )

    for project in builder.projects:
        is_devpost = project.get("source_platform") == "devpost"
        signals.extend(
            project_signals(
                project_name=project.get("name"),
                source_url=project.get("url"),
                event_name=project.get("source_event"),
                is_winner=bool(project.get("is_winner")),
                is_public_submission=is_devpost,
                platform="devpost" if is_devpost else None,
            )
        )

    signals.extend(
        shipping_activity_signal(
            username=builder.github_username,
            total_repos=builder.github_total_repos,
            total_commits=builder.github_total_commits,
        )
    )

    return finalize_signals(signals)


def finalize_signals(signals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse duplicate evidence before it is stored.

    Two extractors can record the same underlying fact with different
    wording — a GitHub company field surfaces as both a profile signal and a
    typed organization affiliation — so identical (type, company) pairs keep
    only their most confident record. Exact fingerprint duplicates collapse
    as before.
    """
    by_fingerprint: dict[str, dict[str, Any]] = {}
    for signal in signals:
        by_fingerprint[signal["fingerprint"]] = signal

    by_fact: dict[tuple[str, str], dict[str, Any]] = {}
    rest: list[dict[str, Any]] = []
    for signal in by_fingerprint.values():
        company = (signal.get("company_name") or "").strip().lower()
        if signal.get("signal_type") == "company_affiliation" and company:
            key = (signal["signal_type"], company)
            current = by_fact.get(key)
            if current is None or signal["confidence"] > current["confidence"]:
                by_fact[key] = signal
        else:
            rest.append(signal)
    return rest + list(by_fact.values())

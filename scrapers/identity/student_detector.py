"""Student identity detection layer.

Analyzes raw records to determine if a person is likely a student
and which university they're affiliated with.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from scrapers.collectors.base import RawRecord

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).parent.parent / "config"


@dataclass
class StudentVerification:
    """Result of student identity detection."""

    is_student: bool
    confidence: float  # 0.0 to 1.0
    university: str | None = None
    degree_level: str | None = None
    signals: list[str] = None

    def __post_init__(self):
        if self.signals is None:
            self.signals = []


class StudentDetector:
    """Detect student status from raw records using multiple signals."""

    def __init__(self):
        self.universities = self._load_universities()
        self.bio_keywords = self.universities.get("student_bio_keywords", [])
        self.generic_edu_domains = self.universities.get("generic_edu_domains", [])
        self.uni_list = self.universities.get("universities", [])
        self._build_lookup_indexes()

    def _load_universities(self) -> dict[str, Any]:
        path = CONFIG_DIR / "universities.yaml"
        with open(path) as f:
            return yaml.safe_load(f)

    def _build_lookup_indexes(self):
        """Build fast lookup indexes for university matching."""
        self.uni_by_alias: dict[str, dict] = {}
        self.uni_by_city: dict[str, dict] = {}
        self.uni_by_email_domain: dict[str, dict] = {}

        for uni in self.uni_list:
            name = uni["name"].lower()
            self.uni_by_alias[name] = uni
            for alias in uni.get("aliases", []):
                self.uni_by_alias[alias.lower()] = uni
            for city in uni.get("cities", []):
                self.uni_by_city[city.lower()] = uni
            for domain in uni.get("email_domains", []):
                self.uni_by_email_domain[domain.lower()] = uni

    def detect(self, record: RawRecord) -> StudentVerification:
        """Analyze a raw record and return student verification result."""
        signals: list[str] = []
        university: str | None = None
        degree_level = self._extract_degree_level(record.bio or "")
        confidence = 0.0

        # Signal 1: Bio keyword matching
        bio = (record.bio or "").lower()
        if bio:
            for keyword in self.bio_keywords:
                if keyword in bio:
                    signals.append(f"bio_keyword:{keyword}")
                    confidence += 0.35  # Explicit "student at" in bio is a strong signal
                    break  # One bio match is enough for this signal

            # Try to extract university from bio
            university = self._extract_university_from_text(bio)

        # Signal 2: .edu email domain
        email = (record.email or "").lower()
        if email:
            uni_from_email = self._check_email_domain(email)
            if uni_from_email:
                signals.append(f"edu_email:{email.split('@')[-1]}")
                confidence += 0.40  # .edu email from a known university is near-definitive
                if not university:
                    university = uni_from_email["name"]
            elif any(domain in email for domain in self.generic_edu_domains):
                signals.append(f"generic_edu_email")
                confidence += 0.25  # Generic .edu is strong but we can't confirm the school

        # Signal 3: Location proximity to university
        location = (record.location or "").lower()
        if location:
            uni_from_location = self._check_location(location)
            if uni_from_location:
                signals.append(f"location_near:{uni_from_location['name']}")
                confidence += 0.15
                if not university:
                    university = uni_from_location["name"]

        # Signal 4: University explicitly stated in record
        if record.university:
            uni_from_record = self._match_university_name(record.university)
            if uni_from_record:
                signals.append(f"university_stated:{uni_from_record['name']}")
                confidence += 0.35  # University explicitly stated is a strong signal
                university = uni_from_record["name"]

        # Signal 5: GitHub-specific signals from extra data
        extra = record.extra or {}
        company = (extra.get("company") or "").lower()
        if company:
            uni_from_company = self._match_university_name(company)
            if uni_from_company:
                signals.append(f"company_is_university:{uni_from_company['name']}")
                confidence += 0.25  # Company field matching a university is a decent signal
                if not university:
                    university = uni_from_company["name"]

        # Cap confidence at 1.0
        confidence = min(confidence, 1.0)
        is_student = confidence >= 0.3  # Threshold for "likely student"

        return StudentVerification(
            is_student=is_student,
            confidence=confidence,
            university=university,
            degree_level=degree_level,
            signals=signals,
        )

    def _extract_degree_level(self, text: str) -> str | None:
        """Normalize degree language found in a public profile or collector bio."""
        text_lower = text.lower()
        if re.search(r"\b(postdoc|post-doc|postdoctoral)\b", text_lower):
            return "postdoc"
        if re.search(r"\b(ph\.?d\.?|doctoral|doctorate)\b", text_lower):
            return "phd"
        if re.search(r"\b(master'?s?|m\.?s\.?|graduate student)\b", text_lower):
            return "masters"
        if re.search(r"\b(undergrad(?:uate)?|bachelor'?s?|college student)\b", text_lower):
            return "undergraduate"
        return None

    def _extract_university_from_text(self, text: str) -> str | None:
        """Try to find a university name in free text (e.g. bio)."""
        # Check for "student at X" or "studying at X" patterns
        patterns = [
            r"student at (.+?)(?:\.|,|;|\||$)",
            r"studying at (.+?)(?:\.|,|;|\||$)",
            r"phd (?:candidate|student) at (.+?)(?:\.|,|;|\||$)",
            r"masters? (?:student|candidate) at (.+?)(?:\.|,|;|\||$)",
            r"undergrad(?:uate)? at (.+?)(?:\.|,|;|\||$)",
            r"class of (\d{4})",
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                extracted = match.group(1).strip() if match.lastindex else None
                if extracted:
                    uni = self._match_university_name(extracted)
                    if uni:
                        return uni["name"]
                    # Try matching individual words from the extracted text
                    # (e.g. "mit csail" → "mit" → MIT)
                    uni = self._match_from_words(extracted)
                    if uni:
                        return uni["name"]
                    # Don't return raw bio text — it's often a lab name or
                    # fragment that looks messy in the dashboard.
                    return None

        # Check for university aliases directly in the text using word boundaries
        for alias, uni in self.uni_by_alias.items():
            if len(alias) <= 3:
                # Use word-boundary matching for short aliases to avoid
                # false positives (e.g. "cal" matching "calculation")
                if re.search(r"\b" + re.escape(alias) + r"\b", text):
                    return uni["name"]
            elif alias in text:
                return uni["name"]

        return None

    def _match_university_name(self, text: str) -> dict | None:
        """Match a text string against known university names and aliases."""
        text_lower = text.lower().strip()
        # Strip leading @ (e.g. "@yaleuniversity" → "yaleuniversity")
        text_lower = text_lower.lstrip("@")

        # Direct alias match
        if text_lower in self.uni_by_alias:
            return self.uni_by_alias[text_lower]

        # Partial match for longer aliases (substring containment)
        for alias, uni in self.uni_by_alias.items():
            if len(alias) > 4 and (alias in text_lower or text_lower in alias):
                return uni

        # Word-boundary match for short aliases (MIT, CMU, UW, Cal, etc.)
        for alias, uni in self.uni_by_alias.items():
            if len(alias) <= 4 and len(alias) >= 2:
                if re.search(r"\b" + re.escape(alias) + r"\b", text_lower):
                    return uni

        return None

    def _match_from_words(self, text: str) -> dict | None:
        """Try to match individual words from extracted text against universities."""
        words = text.split()
        # Try each word, longest first (longer words are more specific)
        for word in sorted(words, key=len, reverse=True):
            uni = self._match_university_name(word)
            if uni:
                return uni
        return None

    def _check_email_domain(self, email: str) -> dict | None:
        """Check if an email's domain matches a known university."""
        if "@" not in email:
            return None
        domain = email.split("@")[-1].lower()
        if domain in self.uni_by_email_domain:
            return self.uni_by_email_domain[domain]
        return None

    def _check_location(self, location: str) -> dict | None:
        """Check if a location string matches a known university city."""
        location_lower = location.lower().strip()
        for city, uni in self.uni_by_city.items():
            if city in location_lower:
                return uni
        return None

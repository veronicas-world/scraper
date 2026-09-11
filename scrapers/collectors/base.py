"""Base collector interface for all data source scrapers."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class RawRecord:
    """A standardized raw record from any source collector.

    Collectors populate the fields they can. The identity and enrichment
    layers fill in the rest.
    """

    # Identity
    name: str | None = None
    github_username: str | None = None
    email: str | None = None
    twitter_handle: str | None = None
    linkedin_url: str | None = None

    # Student indicators
    bio: str | None = None
    location: str | None = None
    university: str | None = None

    # Project info
    project_name: str | None = None
    project_url: str | None = None
    project_description: str | None = None
    repo_url: str | None = None
    tech_stack: list[str] = field(default_factory=list)
    project_winner: bool = False
    project_prize: str | None = None

    # Source metadata
    source_platform: str = ""
    source_url: str = ""
    source_event: str | None = None
    scraped_at: datetime = field(default_factory=datetime.now)

    # Extra fields that don't fit the standard schema
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = {
            "name": self.name,
            "github_username": self.github_username,
            "email": self.email,
            "twitter_handle": self.twitter_handle,
            "linkedin_url": self.linkedin_url,
            "bio": self.bio,
            "location": self.location,
            "university": self.university,
            "project_name": self.project_name,
            "project_url": self.project_url,
            "project_description": self.project_description,
            "repo_url": self.repo_url,
            "tech_stack": self.tech_stack,
            "project_winner": self.project_winner,
            "project_prize": self.project_prize,
            "source_platform": self.source_platform,
            "source_url": self.source_url,
            "source_event": self.source_event,
            "scraped_at": self.scraped_at.isoformat(),
            "extra": self.extra,
        }
        return d


class BaseCollector(ABC):
    """Base class for all source collectors.

    Subclasses implement ``collect()`` to return a list of ``RawRecord`` objects.
    Configuration is loaded from the YAML config passed at init.
    """

    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.logger = logging.getLogger(self.__class__.__name__)

    @abstractmethod
    async def collect(self) -> list[RawRecord]:
        """Run the collector and return raw records."""
        ...

    @property
    @abstractmethod
    def platform_name(self) -> str:
        """Name of the platform this collector scrapes (e.g. 'devpost')."""
        ...

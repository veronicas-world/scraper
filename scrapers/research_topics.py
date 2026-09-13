"""Normalize research and technical topic signals across collectors."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any


TOPIC_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("computer-vision", ("computer vision", "computer-vision", "visual recognition", "image understanding", "cs.cv")),
    ("robotics", ("robotics", "robotic", "cs.ro", "autonomous systems")),
    ("biotech", ("biotechnology", "biotech", "bioinformatics", "computational biology", "biomedical", "genomics", "drug discovery")),
    ("machine-learning", ("machine learning", "machine-learning", "ml", "stat.ml")),
    ("deep-learning", ("deep learning", "deep-learning")),
    ("natural-language-processing", ("natural language processing", "nlp", "language technologies", "cs.cl")),
    ("reinforcement-learning", ("reinforcement learning", "reinforcement-learning")),
    ("artificial-intelligence", ("artificial intelligence", "ai", "cs.ai")),
    ("large-language-models", ("large language models", "large-language-models", "llm", "llms", "foundation models")),
    ("human-computer-interaction", ("human-computer interaction", "human-computer-interaction", "hci")),
    ("systems", ("distributed systems", "systems", "cloud computing", "cs.dc", "cs.os")),
    ("security", ("cybersecurity", "cyber security", "security", "cs.cr")),
    ("data-science", ("data science", "data-science")),
    ("speech", ("speech recognition", "speech")),
    ("multimodal", ("multimodal", "multimodal learning")),
)

GENERIC_TOPICS = {
    "computer-science",
    "computer-science-and-engineering",
    "python",
    "javascript",
    "typescript",
    "java",
    "c++",
    "c",
    "rust",
    "go",
    "swift",
    "kotlin",
    "html",
    "css",
}


def canonicalize_topic(value: Any) -> str | None:
    """Return a stable topic slug, or None for empty/generic values."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text:
        return None

    for canonical, aliases in TOPIC_ALIASES:
        for alias in aliases:
            if len(alias) <= 3:
                if re.search(rf"\b{re.escape(alias)}\b", text):
                    return canonical
            elif alias in text:
                return canonical

    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if not slug or slug in GENERIC_TOPICS:
        return None
    return slug


def canonicalize_topics(values: Iterable[Any]) -> list[str]:
    """Normalize and deduplicate a collection of topic values."""
    topics = {
        topic
        for value in values
        if (topic := canonicalize_topic(value)) is not None
    }
    return sorted(topics)


def compute_research_impact(
    paper_count: int,
    total_citations: int,
    h_index: int,
    recent_paper_count: int,
) -> float:
    """Calculate a transparent 0-100 research-impact signal."""
    raw = (
        min(paper_count, 25) * 2.0
        + min(total_citations, 1000) / 25.0
        + min(h_index, 30) * 1.5
        + min(recent_paper_count, 8) * 5.0
    )
    return round(min(raw, 100.0), 1)

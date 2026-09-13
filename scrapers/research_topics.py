"""Normalize research and technical topic signals across collectors."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any


TOPIC_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("computer-vision", ("computer vision", "computer-vision", "visual recognition", "image understanding", "cs.cv")),
    ("robotics", ("robotics", "robotic", "cs.ro", "autonomous systems")),
    # Biotech modalities first: specific signals should win over the broad
    # "biotech" umbrella when both appear in the same text.
    ("protein-design", ("protein design", "protein-design", "protein folding", "protein structure prediction", "alphafold", "de novo protein", "protein engineering")),
    ("single-cell-omics", ("single-cell", "single cell", "scrna-seq", "single-cell rna", "single-nucleus")),
    ("spatial-omics", ("spatial transcriptomics", "spatial omics", "spatial-omics", "spatial biology", "spatial proteomics")),
    ("gene-editing", ("gene editing", "gene-editing", "crispr", "base editing", "prime editing", "genome editing")),
    ("rna-therapeutics", ("rna therapeutics", "rna-therapeutics", "mrna vaccine", "rna delivery", "sirna", "antisense oligonucleotide", "rna interference")),
    ("synthetic-biology", ("synthetic biology", "synthetic-biology", "synbio", "metabolic engineering", "biofoundry", "cell-free synthesis")),
    ("diagnostics", ("molecular diagnostics", "point-of-care diagnostic", "liquid biopsy", "diagnostic assay", "clinical diagnostics")),
    ("lab-automation", ("lab automation", "laboratory automation", "lab-automation", "self-driving lab", "autonomous experimentation", "cloud laboratory", "automated liquid handling")),
    ("neurotech", ("neurotechnology", "neurotech", "brain-computer interface", "brain-machine interface", "neural interface")),
    ("neuroscience", ("neuroscience",)),
    ("computational-biology", ("computational biology", "computational-biology", "bioinformatics", "systems biology", "biological foundation model")),
    ("biotech", ("biotechnology", "biotech", "biomedical", "genomics", "genomic medicine", "genetics", "drug discovery", "life sciences", "molecular biology", "cell biology", "immunology", "microbiology", "bioengineering")),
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

# Topics that make up the broad biotech lane. Kept in sync with the web
# app's BIOTECH_FAMILY in web/lib/queries.ts.
BIOTECH_FAMILY: frozenset[str] = frozenset({
    "biotech",
    "protein-design",
    "single-cell-omics",
    "spatial-omics",
    "gene-editing",
    "rna-therapeutics",
    "synthetic-biology",
    "diagnostics",
    "lab-automation",
    "neurotech",
    "computational-biology",
})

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


# Every canonical topic that has curated aliases. Free-text sources with
# noisy vocabularies (NIH thesaurus terms, award/patent titles) should use
# known_only=True so unmatched text does not slugify into junk topics.
KNOWN_TOPICS: frozenset[str] = frozenset(
    canonical for canonical, _ in TOPIC_ALIASES
)


def canonicalize_topics(
    values: Iterable[Any], known_only: bool = False
) -> list[str]:
    """Normalize and deduplicate a collection of topic values.

    With known_only=True, only curated canonical topics are kept; raw
    text that matches no alias is dropped instead of slugified.
    """
    topics = set()
    for value in values:
        topic = canonicalize_topic(value)
        if topic is None:
            continue
        if known_only and topic not in KNOWN_TOPICS:
            continue
        topics.add(topic)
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

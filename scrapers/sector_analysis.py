"""Classify company-formation activity into sectors and rank the results.

Reads every builder the formation rollup scored (> 0), classifies what the
person is building from stored public evidence — formation company names,
GitHub bios, project descriptions, research topics — and reports which
sectors concentrate the strongest formation signal. Distinct formation
companies are classified on their own terms as well, so a dashboard can
join company_formation_signals to company_sectors cheaply.

The classifier is transparent keyword rules over a fixed sector taxonomy,
plus a documented manual override table for high-signal people whose
sector is not visible in stored evidence (checked by hand against their
public GitHub org or website). Re-running is idempotent.

Usage:
    python -m scrapers.sector_analysis             # classify + write reports
    python -m scrapers.sector_analysis --write     # also persist to Supabase
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

from scrapers.academic import is_academic_organization
from scrapers.scoring.company_formation import FOUNDER_ROLE_RE
from scrapers.storage.supabase_client import SupabaseStorage

load_dotenv()

logger = logging.getLogger(__name__)

OUTPUTS_DIR = Path("outputs")

# ---------------------------------------------------------------------------
# Taxonomy
# ---------------------------------------------------------------------------

SECTOR_LABELS: dict[str, str] = {
    "ai-ml": "AI & ML",
    "devtools-infra": "Dev tools & infra",
    "biotech-health": "Biotech & health",
    "climate-energy": "Climate & energy",
    "robotics-hardware": "Robotics & hardware",
    "fintech": "Fintech",
    "consumer-social": "Consumer & social",
    "edtech": "Education",
    "gaming": "Gaming",
    "space-defense": "Space & defense",
    "security": "Security",
    "data-analytics": "Data & analytics",
    "e-commerce": "E-commerce",
    "ar-vr-simulation": "Simulation, AR & VR",
    "unknown": "Unclassified",
}

# Verticals first: a builder with "AI for drug discovery" evidence should
# land in biotech, not AI. The generic horizontals come last so they only
# win when nothing vertical matched.
SECTOR_PRIORITY: tuple[str, ...] = (
    "biotech-health",
    "climate-energy",
    "space-defense",
    "fintech",
    "security",
    "ar-vr-simulation",
    "robotics-hardware",
    "edtech",
    "gaming",
    "e-commerce",
    "consumer-social",
    "data-analytics",
    "ai-ml",
    "devtools-infra",
)

# Matching conventions inside keyword lists:
#   plain  = substring ("robot" also hits "robotics")
#   @word  = whole-word ("@excel" avoids "excellent", "@ide" avoids "idea")
#   @@ai   = suffix-friendly short token ("CodebuffAI" yes, "maintain" no)
SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "biotech-health": (
        "biotech", "biomedical", "biology", "bioengineering", "genomics",
        "genetic", "gene editing", "gene-editing", "crispr", "protein",
        "therapeutic", "pharma", "medical", "healthcare", "health tech",
        "clinic", "diagnos", "disease", "cancer", "oncolog", "vaccine",
        "immun", "drug discovery", "drug development", "@dna", "@rna",
        "mrna", "sepsis", "mental health", "psychiat", "therapy",
        "patient", "hospital", "telehealth", "telemedicine", "bioinformat",
        "microbiome", "cell biology", "molecular biology",
        "synthetic biology", "life sciences", "life science", "longevity",
        "aging research", "fertility", "dental", "nutrition", "organoid",
        "@organs", "organ transplant", "virus", "pathogen", "enzyme",
        "metabol", "clinical trial", "antibody", "medical imaging",
        "radiolog", "surgery", "epidemiolog", "genomic medicine",
        "lab automation", "lab-automation", "self-driving lab",
        "autonomous experimentation", "bci", "brain-computer interface",
        "neural interface", "neurotech", "health monitor", "biomanufacturing",
    ),
    "climate-energy": (
        "climate", "carbon", "emission", "renewable", "solar",
        "wind turbine", "wind energy", "battery", "batteries",
        "energy storage", "clean energy", "green energy", "renewable energy",
        "sustainability", "sustainable", "smart grid", "power grid",
        "electric grid", "@fusion", "nuclear", "hydrogen", "recycling",
        "circular economy", "waste management", "decarbon", "net zero",
        "net-zero", "environment", "esg", "geothermal", "hydroelectric",
        "energy efficiency", "ev charging", "charging station",
        "electric vehicle", "lithium-ion", "solar panel", "carbon capture",
        "carbon offset", "biofuel", "wind farm", "climate tech", "cleantech",
        "clean tech", "turbine", "energy monitor", "renewables",
    ),
    "space-defense": (
        "aerospace", "aeronautic", "spacecraft", "satellite", "orbit",
        "launch vehicle", "rocket", "hypersonic", "missile", "defense tech",
        "defense", "military", "aviation", "aircraft", "counter-drone",
        "radar", "space exploration", "space station", "lunar",
        "mars rover", "space debris", "asteroid", "space tech", "orbital",
        "starlink", "spacex", "blue origin", "nasa", "national security",
        "air force", "navy", "@gps", "navigation system", "avionics",
    ),
    "fintech": (
        "fintech", "bank", "payment", "lending", "credit score",
        "credit card", "credit", "insurance", "trading", "stock market",
        "stock trading", "investing", "investment", "hedge fund",
        "venture capital", "private equity", "crypto", "bitcoin", "ethereum",
        "blockchain", "defi", "web3", "@nft", "wallet", "financial",
        "finance", "accounting", "bookkeeping", "payroll", "treasury",
        "loan", "mortgage", "@tax", "taxes", "tax filing", "tax prep",
        "invoice", "brokerage", "neobank", "equity", "stock option",
        "401k", "budgeting app", "money management", "wealth management",
        "asset management", "monetary", "currency", "forex",
        "crypto exchange", "stock exchange", "credit union", "banking",
        "robo-advisor", "robo advisor",
    ),
    "security": (
        "cybersecurity", "cyber security", "security", "infosec", "privacy",
        "encryption", "cryptography", "authentication", "authorization",
        "identity verification", "zero trust", "vulnerability", "exploit",
        "pentest", "penetration testing", "malware", "ransomware",
        "phishing", "fraud detection", "fraud prevention",
        "threat detection", "threat intelligence", "osint", "@cve",
        "password", "firewall", "intrusion detection", "security audit",
        "appsec", "devsecops", "2fa", "@mfa", "honeypot", "red team",
        "supply chain security", "cloud security", "endpoint protection",
    ),
    "ar-vr-simulation": (
        "simulation", "simulator", "simulating", "virtual reality",
        "augmented reality", "mixed reality", "metaverse", "digital twin",
        "spatial computing", "webxr", "hololens", "oculus", "vision pro",
        "vr headset", "vr app", "ar app", "3d world", "virtual world",
        "virtual environment", "immersive", "immersion", "physics engine",
        "training simulation", "flight simulator", "driving simulator",
        "photogrammetry", "3d reconstruction", "scene reconstruction",
        "neural rendering", "real-time rendering", "@vr", "@xr",
    ),
    "robotics-hardware": (
        "robot", "drone", "autonomous", "autonomy", "self-driving",
        "hardware", "embedded system", "embedded software", "firmware",
        "microcontroller", "sensor", "actuator", "pcb", "circuit design",
        "arduino", "raspberry pi", "mechatronic", "3d print",
        "additive manufacturing", "manufacturing", "factory automation",
        "industrial automation", "automation", "lidar", "quadcopter",
        "rover", "uav", "wearable device", "wearables", "iot device",
        "smart device", "connected device", "chip design", "semiconductor",
        "silicon photonics", "fpga", "signal processing", "control system",
    ),
    "edtech": (
        "education", "edtech", "ed-tech", "e-learning", "elearning",
        "learning platform", "learning tool", "tutor", "tutoring",
        "course platform", "online course", "classroom", "curriculum",
        "homework", "flashcard", "exam prep", "test prep", "k-12",
        "language learning", "literacy", "college application",
        "college counseling", "admissions", "textbook", "upskilling",
        "stem education", "coding education", "coding bootcamp",
        "study tool", "study app", "study help", "studying", "@quiz",
        "learning management", "@lms", "school platform", "teacher tool",
        "student productivity", "sat prep", "act prep",
    ),
    "gaming": (
        "game", "gaming", "esports", "e-sports", "gameplay", "multiplayer",
        "unity3d", "unity game", "unreal engine", "roblox", "minecraft",
        "steam", "itch.io", "godot", "roguelike", "tycoon", "game jam",
        "game engine", "game dev", "game development", "indie game",
        "board game", "chess", "puzzle game", "speedrun", "speedcubing",
        "@rpg", "fps game", "platformer", "metroidvania", "visual novel",
        "game studio", "cloud gaming", "game server",
    ),
    "e-commerce": (
        "e-commerce", "ecommerce", "e commerce", "shopping", "online store",
        "storefront", "marketplace", "retail", "d2c", "dropship", "merch",
        "checkout", "shopify", "point of sale", "pos system",
        "product listing", "price tracking", "resale", "thrift",
        "inventory management", "amazon seller", "shopping cart", "commerce",
        "fba", "print on demand", "luxury goods", "apparel",
    ),
    "consumer-social": (
        "social network", "social media", "social app", "social platform",
        "creator economy", "creator tool", "content creation",
        "community platform", "dating", "matchmaking", "friendship app",
        "music", "spotify", "streaming", "entertainment", "media platform",
        "newsletter", "podcast", "photo sharing", "video edit",
        "lifestyle app", "travel app", "trip planning", "food delivery",
        "restaurant", "recipe", "fitness app", "workout", "fashion",
        "beauty", "cosmetic", "event planning", "hotel booking", "tourism",
        "housing rental", "roommate matching", "campus app", "audiobook",
        "storytelling", "social club", "meetup", "friend finder", "gen z",
        "tiktok", "instagram", "youtube", "content creator", "influencer",
        "collab", "vlog", "@meme",
    ),
    "data-analytics": (
        "analytics", "data platform", "data pipeline", "data warehouse",
        "business intelligence", "dashboard", "data visualization",
        "visualization", "spreadsheet", "@excel", "big data",
        "data engineering", "etl", "data extraction", "web scraping",
        "scraper", "scraping", "reporting tool", "metrics platform",
        "data lake", "data catalog", "@chart", "graph visualization",
        "tableau", "looker", "a/b testing", "experimentation platform",
        "cohort analysis", "funnel analytics", "product analytics",
        "market research", "survey tool", "polling", "census data",
        "geospatial analysis", "mapping tool", "@gis",
    ),
    "ai-ml": (
        "machine learning", "machine-learning", "deep learning",
        "neural network", "neural net", "chatbot", "copilot",
        "generative ai", "genai", "generative", "inference",
        "fine-tuning", "fine tuning", "training data", "language model",
        "computer vision", "artificial intelligence",
        "recommendation system", "intelligent", "transformer",
        "diffusion model", "stable diffusion", "speech recognition",
        "voice assistant", "transcription", "text-to-speech",
        "text to speech", "@tts", "@asr", "ai agent", "agent framework",
        "autonomous agent", "rag pipeline", "vector database", "embedding",
        "prompt", "summarization", "sentiment analysis", "classification model",
        "prediction model", "forecasting", "reinforcement learning",
        "natural language", "nlp model", "chatgpt", "openai", "anthropic",
        "hugging face", "midjourney", "image generation", "video generation",
        "audio generation", "content moderation", "semantic search",
        "search engine", "data labeling", "annotation platform",
        "model training", "ml model", "machine intelligence", "@ml",
        "@llm", "@gpt", "@nlp", "@agi", "@@ai",
    ),
    "devtools-infra": (
        "developer tool", "devtool", "developer experience", "devops",
        "infrastructure", "cloud platform", "cloud computing", "kubernetes",
        "docker", "container orchestration", "continuous integration",
        "deployment", "serverless", "hosting", "observability",
        "site reliability", "@sre", "@sdk",
        "cli", "command line", "compiler", "programming language",
        "code editor", "@ide", "terminal", "shell", "version control",
        "code review", "static analysis", "code search",
        "workflow automation", "no-code", "low-code", "web framework",
        "typescript", "@react",
        "b2b software", "internal tool", "platform engineering", "terraform",
        "linux", "dev environment", "documentation generator",
        "testing framework", "saas platform", "chrome extension",
        "browser extension", "webhook", "api gateway", "graphql", "rest api",
        "microservice", "load balancer", "proxy", "@cdn", "distributed system",
        "concurrency", "database tool", "sql editor", "redis", "postgres",
        "mongodb", "developer productivity", "@saas", "@sql",
    ),
}

# Existing normalized research topics roll up into sectors. Topics that map
# to nothing (human-computer-interaction, generic language slugs) still get
# scanned against SECTOR_KEYWORDS below at research weight.
RESEARCH_TOPIC_SECTORS: dict[str, str] = {
    "computer-vision": "ai-ml",
    "machine-learning": "ai-ml",
    "deep-learning": "ai-ml",
    "natural-language-processing": "ai-ml",
    "reinforcement-learning": "ai-ml",
    "artificial-intelligence": "ai-ml",
    "large-language-models": "ai-ml",
    "speech": "ai-ml",
    "multimodal": "ai-ml",
    "robotics": "robotics-hardware",
    "protein-design": "biotech-health",
    "single-cell-omics": "biotech-health",
    "spatial-omics": "biotech-health",
    "gene-editing": "biotech-health",
    "rna-therapeutics": "biotech-health",
    "synthetic-biology": "biotech-health",
    "diagnostics": "biotech-health",
    "lab-automation": "biotech-health",
    "neurotech": "biotech-health",
    "neuroscience": "biotech-health",
    "computational-biology": "biotech-health",
    "biotech": "biotech-health",
    "data-science": "data-analytics",
    "systems": "devtools-infra",
    "security": "security",
}

# Hand-checked sector assignments for high-signal people whose sector is
# not visible in stored evidence. Keys are "github:<username>" (per builder)
# or "company:<normalized company>" (per formation company). Every entry
# carries the public basis for the call so the table stays auditable.
#
# Reviewed 2026-10-06 against public GitHub profiles and company pages:
# founders/companies verified first-hand; employer affiliations classified
# by what the employer builds (the report keeps founders and employees
# distinct). People with no verifiable company and no distinctive
# building profile were deliberately left unclassified.
MANUAL_SECTOR_OVERRIDES: dict[str, tuple[str, str]] = {
    # Builders
    "github:roshie548": (
        "ai-ml",
        "Co-founder/CTO at Apten (YC S24), omni-channel AI agents; "
        "ministack local-AWS emulator",
    ),
    "github:smsunarto": (
        "fintech",
        "Founder/CEO of Argus Labs, Web3 gaming chain infrastructure "
        "(World Engine L2); ex-Trail of Bits blockchain security",
    ),
    "github:maximsmol": (
        "biotech-health",
        "Latch Bio (epigenetic medicines) ML engineer; bioinformatics repos",
    ),
    "github:vvoruganti": (
        "ai-ml",
        "Plastic Labs - Honcho, AI-native memory for stateful agents",
    ),
    "github:matthew29tang": (
        "ai-ml",
        "Google Cloud AI software engineer; Ray distributed-AI contributor",
    ),
    "github:lazyplatypus": (
        "robotics-hardware",
        "natcar autonomous-vehicle competition builds",
    ),
    "github:nilsirl": (
        "biotech-health",
        "Neuralink (brain-computer interfaces) affiliation",
    ),
    "github:thatrobotdev": (
        "ai-ml",
        "open-webui AI interface contributor, altML project; P2PHackClub "
        "is a club, not a company",
    ),
    "github:zachb1807": (
        "robotics-hardware",
        "Founder/CEO @zachnology while in high school; FRC robotics "
        "(2026-robot, PhoenixPIDTuningWidget)",
    ),
    "github:cartercote": (
        "ai-ml",
        "phiadev - AI career-path and LinkedIn agents; AI/HCI at Stanford "
        "and Georgia Tech",
    ),
    "github:roycearoc": (
        "ai-ml",
        "building pleom.com; Fetch.ai AI-agent docs contributor",
    ),
    "github:noahsaso": (
        "ai-ml",
        "pi-mono AI agent toolkit (coding agent CLI, LLM API); @ficushq",
    ),
    "github:eliottpark": (
        "biotech-health",
        "BioGlyph computational-biology repos: protein sampling, ANARCII "
        "antigen-receptor LM",
    ),
    "github:andaero": (
        "ar-vr-simulation",
        "The Simulation Company - atomistic simulation (torch-sim), "
        "materials-discovery LM (PLaID); ex-iudexai (acquired by xAI)",
    ),
    "github:abcsup": (
        "security",
        "Security engineer and reverse engineer: Linux exploit dev env, "
        "rkflash-rs",
    ),
    "github:zoraizmohammad": (
        "devtools-infra",
        "Amazon Kiro (agentic IDE) affiliation",
    ),
    "github:mingkuany": (
        "fintech",
        "Talos (institutional crypto trading infrastructure) affiliation",
    ),
    "github:arnavgrg": (
        "ai-ml",
        "Predibase (LLM fine-tuning platform) affiliation",
    ),
    "github:sophiasharif": (
        "data-analytics",
        "Palantir (data analytics platform) affiliation",
    ),
    "github:alezander9": (
        "ai-ml",
        "Browser Use - open-source browser agents for LLMs",
    ),
    "github:sarahshi": (
        "ai-ml",
        "mineralML - machine learning for mineral classification; "
        "Berkeley PhD",
    ),
    "github:yuxiangalvin": (
        "fintech",
        "DeepLOB limit-order-book ML implementation; Northwestern "
        "data-science student",
    ),
    "github:yufansong": (
        "ai-ml",
        "ByteDance ML researcher; Carnegie Mellon publications",
    ),
    "github:chen-jialin": (
        "robotics-hardware",
        "USTC physics PhD - photonic integrated chips",
    ),
    "github:bevingtona": (
        "climate-energy",
        "BC government researcher: hydrology, cryosphere, remote sensing",
    ),
    # Companies (apply to every builder affiliated with them)
    "company:apten": (
        "ai-ml",
        "YC S24; omni-channel AI agents for lead engagement",
    ),
    "company:arguslabs": (
        "fintech",
        "Web3 gaming chain infrastructure (World Engine); $10M round led "
        "by Haun Ventures",
    ),
    "company:plasticlabs": (
        "ai-ml",
        "Honcho - AI-native memory for agents; $5.4M pre-seed",
    ),
    "company:latchbio": (
        "biotech-health",
        "Latch Bio - epigenetic medicines",
    ),
    "company:neuralinkcorp": (
        "biotech-health",
        "Neuralink - brain-computer interfaces",
    ),
    "company:metr": (
        "ai-ml",
        "METR - AI model evaluation and threat research",
    ),
    "company:predibase": (
        "ai-ml",
        "LLM fine-tuning platform",
    ),
    "company:palantirtechnologies": (
        "data-analytics",
        "Palantir - data analytics platform",
    ),
    "company:talos": (
        "fintech",
        "Institutional crypto trading technology",
    ),
    "company:browseruse": (
        "ai-ml",
        "Open-source browser agents for LLMs",
    ),
    "company:amazonkiro": (
        "devtools-infra",
        "Agentic IDE",
    ),
    "company:bytedance": (
        "ai-ml",
        "AI content platform",
    ),
    "company:thesimulationcompany": (
        "ar-vr-simulation",
        "Atomistic simulation company",
    ),
    "company:bioglyph": (
        "biotech-health",
        "Computational-biology tooling",
    ),
    "company:zachnologycom": (
        "robotics-hardware",
        "Teen-run FRC robotics venture",
    ),
}

LANE_WEIGHTS = {"company": 3.0, "bio": 2.0, "research": 2.0, "projects": 1.0}
# A single company-name hit (weight 3) qualifies; weaker lanes need two or
# more corroborating hits so lone project keywords do not decide.
CLASSIFY_THRESHOLD = 3.0
# Research topics are cheap to accumulate; cap their influence per sector.
MAX_RESEARCH_HITS = 3
# Long project lists can stack the same sector; cap them too.
MAX_PROJECT_HITS = 5

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# GitHub affiliation fields carry school and lab affiliations far more often
# than real companies ("mit @JuliaLabs", "UC Berkeley Physics",
# "Université de Caen"). The academic catalog catches canonical names;
# this net catches the tagged, suffixed, and transliterated variants.
ACADEMIC_HINT_RE = re.compile(
    r"\b(univers\w*|institut\w*|college|school|campus|academy|csail"
    r"|eecs|department|dept\b|laboratory|research group|research lab"
    r"|caltech|georgia tech|eth zurich|epfl|inria|mila\b|stanford"
    r"|berkeley|columbia|cornell|cmu\b|mit\b)\b",
    re.IGNORECASE,
)
JUNK_COMPANY_RE = re.compile(
    r"\b(cs|ece|cse|msc|phd|undergrad(uate)?|student|self[- ]employed"
    r"|freelance|independent|unemployed|retired|none|n/?a|open to"
    r"|high school|gap year)\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Matching helpers
# ---------------------------------------------------------------------------


@lru_cache(maxsize=None)
def _term_pattern(term: str) -> re.Pattern[str]:
    if term.startswith("@@"):
        # Suffix-friendly token: "ai" must match "CodebuffAI" or "OpenAI"
        # but not "maintain" or "email".
        return re.compile(re.escape(term[2:]) + r"(?![a-z])", re.IGNORECASE)
    if term.startswith("@"):
        # Whole word: "@excel" avoids "excellent", "@ide" avoids "idea".
        return re.compile(
            rf"(?<![a-z0-9]){re.escape(term[1:])}(?![a-z0-9])", re.IGNORECASE
        )
    return re.compile(re.escape(term), re.IGNORECASE)


def count_hits(text: str, terms: tuple[str, ...]) -> int:
    """Number of distinct taxonomy terms present in text."""
    if not text:
        return 0
    lowered = text.lower()
    return sum(1 for term in terms if _term_pattern(term).search(lowered))


def clean_company_name(raw: str | None) -> str | None:
    """Normalize a formation-company string, dropping obvious non-companies."""
    if not raw:
        return None
    name = raw.strip().lstrip("@").strip()
    if not name:
        return None
    # A remaining "@" marks an affiliation list ("IIITS @Path-Check"), a
    # handle, or a life-stage transition ("Southeast -> Tsinghua") — not a
    # company name.
    if "@" in name or EMAIL_RE.search(name) or "->" in name:
        return None
    if JUNK_COMPANY_RE.search(name):
        return None
    if ACADEMIC_HINT_RE.search(name):
        return None
    if is_academic_organization(name):
        return None
    return re.sub(r"\s+", " ", name)


def company_key(name: str | None) -> str | None:
    """Stable lookup key for a company name."""
    cleaned = clean_company_name(name)
    if not cleaned:
        return None
    return re.sub(r"[^a-z0-9]+", "", cleaned.lower())


# ---------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------


@dataclass
class BuilderRecord:
    id: str
    name: str
    github_username: str | None
    bio: str | None
    university: str | None
    formation_score: float
    builder_score: float
    formation_company: str | None
    formation_role: str | None
    current_organization: str | None
    current_organization_type: str | None
    research_topics: list[str]
    projects: list[dict] = field(default_factory=list)
    signals: list[dict] = field(default_factory=list)

    # Filled by classification
    sector: str | None = None
    sector_source: str | None = None
    sector_score: float = 0.0
    is_founder: bool = False
    headline: str = ""


def load_dataset(storage: SupabaseStorage, limit: int | None = None) -> list[BuilderRecord]:
    records: list[BuilderRecord] = []
    for page in storage.iter_builders_for_sector_analysis():
        ids = [row["id"] for row in page if row.get("id")]
        projects = storage.get_project_texts_for_builders(ids)
        signals = storage.get_formation_signals_for_builders(ids)
        for row in page:
            records.append(
                BuilderRecord(
                    id=row["id"],
                    name=row.get("name") or "",
                    github_username=row.get("github_username"),
                    bio=row.get("bio"),
                    university=row.get("university"),
                    formation_score=float(row.get("company_formation_score") or 0),
                    builder_score=float(row.get("builder_score") or 0),
                    formation_company=row.get("formation_company"),
                    formation_role=row.get("formation_role"),
                    current_organization=row.get("current_organization"),
                    current_organization_type=row.get("current_organization_type"),
                    research_topics=list(row.get("research_topics") or []),
                    projects=projects.get(row["id"], []),
                    signals=signals.get(row["id"], []),
                )
            )
        if limit is not None and len(records) >= limit:
            return records[:limit]
    return records


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def company_names_for(builder: BuilderRecord) -> list[str]:
    """Cleaned company strings the builder is publicly attached to."""
    names: list[str] = []
    for raw in [builder.formation_company, *(
        s.get("company_name") for s in builder.signals
    )]:
        cleaned = clean_company_name(raw)
        if cleaned and cleaned not in names:
            names.append(cleaned)
    if (
        builder.current_organization_type == "company"
        and builder.current_organization
    ):
        cleaned = clean_company_name(builder.current_organization)
        if cleaned and cleaned not in names:
            names.append(cleaned)
    return names


def project_text(builder: BuilderRecord) -> str:
    parts: list[str] = []
    for project in builder.projects:
        name = (project.get("name") or "").strip()
        description = (project.get("description") or "").strip()
        tech = " ".join(project.get("tech_stack") or [])
        parts.append(f"{name} {description} {tech}")
    return " ".join(parts)


def manual_override_for(builder: BuilderRecord) -> tuple[str, str] | None:
    if builder.github_username:
        hit = MANUAL_SECTOR_OVERRIDES.get(f"github:{builder.github_username.lower()}")
        if hit:
            return hit
    for name in company_names_for(builder):
        hit = MANUAL_SECTOR_OVERRIDES.get(f"company:{company_key(name)}")
        if hit:
            return hit
    return None


def has_classifiable_evidence(builder: BuilderRecord) -> bool:
    """Whether any evidence lane exists to classify from.

    Name-only builders (for example freshly imported olympiad medalists
    awaiting GitHub enrichment) keep a null sector instead of a guess.
    """
    return bool(
        builder.formation_score > 0
        or builder.research_topics
        or (builder.bio or "").strip()
        or builder.projects
    )


def classify_builder(builder: BuilderRecord) -> BuilderRecord:
    override = manual_override_for(builder)
    if override:
        builder.sector, builder.sector_source = override[0], "manual"
        builder.sector_score = float("inf")
        builder.headline = _headline(builder)
        builder.is_founder = _has_founder_signal(builder)
        return builder

    lanes: dict[str, str] = {
        "company": " ".join(company_names_for(builder)),
        "bio": builder.bio or "",
        "research": " ".join(builder.research_topics),
        "projects": project_text(builder),
    }

    scores: dict[str, float] = defaultdict(float)
    contributions: dict[str, dict[str, float]] = defaultdict(dict)

    for sector, terms in SECTOR_KEYWORDS.items():
        for lane, text in lanes.items():
            hits = count_hits(text, terms)
            if lane == "research":
                # Curated topic mappings count first, then raw topic slugs.
                mapped = sum(
                    1 for t in builder.research_topics
                    if RESEARCH_TOPIC_SECTORS.get(t) == sector
                )
                hits = min(hits + mapped, MAX_RESEARCH_HITS)
            elif lane == "projects":
                hits = min(hits, MAX_PROJECT_HITS)
            if hits:
                points = hits * LANE_WEIGHTS[lane]
                scores[sector] += points
                contributions[sector][lane] = points

    best: tuple[float, str] | None = None
    for sector in SECTOR_PRIORITY:
        score = scores.get(sector)
        if not score:
            continue
        if best is None or score > best[0]:
            best = (score, sector)

    if best and best[0] >= CLASSIFY_THRESHOLD:
        builder.sector = best[1]
        builder.sector_score = best[0]
        lane = max(
            contributions[best[1]],
            key=lambda lane: contributions[best[1]][lane],
        )
        builder.sector_source = {
            "company": "company-name",
            "bio": "bio",
            "research": "research",
            "projects": "projects",
        }[lane]

    builder.is_founder = _has_founder_signal(builder)
    builder.headline = _headline(builder)
    return builder


def _has_founder_signal(builder: BuilderRecord) -> bool:
    if builder.formation_role and FOUNDER_ROLE_RE.search(builder.formation_role):
        return True
    for signal in builder.signals:
        if signal.get("signal_type") == "founder_language":
            return True
        role = signal.get("role")
        if role and FOUNDER_ROLE_RE.search(role):
            return True
    return False


def _headline(builder: BuilderRecord) -> str:
    company = clean_company_name(builder.formation_company)
    if company and builder.is_founder:
        role = (builder.formation_role or "founder").strip()
        return f"{role} at {company}"
    if company:
        return f"at {company}"
    winners = [p for p in builder.projects if p.get("is_winner")]
    for project in winners or builder.projects:
        name = (project.get("name") or "").strip()
        if not name:
            continue
        event = (project.get("hackathon_name") or "").strip()
        return f"{name}" + (f" ({event})" if event else "")
    for signal in builder.signals:
        evidence = (signal.get("evidence") or "").strip()
        if evidence:
            return evidence
    bio = (builder.bio or "").strip()
    if bio:
        return bio[:90]
    return "formation activity signals only"


# ---------------------------------------------------------------------------
# Company classification
# ---------------------------------------------------------------------------


@dataclass
class CompanyRecord:
    company_name: str
    builders: list[BuilderRecord] = field(default_factory=list)
    sector: str | None = None
    source: str | None = None

    @property
    def top_builder(self) -> BuilderRecord | None:
        return max(self.builders, key=lambda b: b.formation_score, default=None)


def classify_companies(
    records: list[BuilderRecord],
) -> list[CompanyRecord]:
    by_key: dict[str, CompanyRecord] = {}
    for builder in records:
        for name in company_names_for(builder):
            key = company_key(name)
            if not key:
                continue
            entry = by_key.setdefault(key, CompanyRecord(company_name=name))
            if builder not in entry.builders:
                entry.builders.append(builder)

    companies: list[CompanyRecord] = []
    for key, entry in by_key.items():
        override = MANUAL_SECTOR_OVERRIDES.get(f"company:{key}")
        if override:
            entry.sector, entry.source = override[0], "manual"
            companies.append(entry)
            continue

        name_hits = {
            sector: count_hits(entry.company_name, terms)
            for sector, terms in SECTOR_KEYWORDS.items()
        }
        best_name: tuple[float, str] | None = None
        for sector in SECTOR_PRIORITY:
            hits = name_hits.get(sector)
            if not hits:
                continue
            if best_name is None or hits > best_name[0]:
                best_name = (float(hits), sector)

        if best_name and best_name[0] >= 1:
            entry.sector, entry.source = best_name[1], "name-keyword"
        else:
            votes: dict[str, float] = defaultdict(float)
            for builder in entry.builders:
                if builder.sector and builder.sector != "unknown":
                    votes[builder.sector] += builder.formation_score + 1.0
            if votes:
                ranked = sorted(votes.items(), key=lambda kv: kv[1], reverse=True)
                top, top_votes = ranked[0]
                runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
                if top_votes >= runner_up * 1.5:
                    entry.sector, entry.source = top, "builder-majority"
        companies.append(entry)
    return companies


# ---------------------------------------------------------------------------
# Ranking and reports
# ---------------------------------------------------------------------------


def sector_stats(
    records: list[BuilderRecord], companies: list[CompanyRecord]
) -> list[dict]:
    grouped: dict[str, list[BuilderRecord]] = defaultdict(list)
    for builder in records:
        grouped[builder.sector or "unknown"].append(builder)

    companies_by_sector: dict[str, int] = defaultdict(int)
    for company in companies:
        if company.sector:
            companies_by_sector[company.sector] += 1

    stats = []
    for sector, builders in grouped.items():
        scores = [b.formation_score for b in builders if b.formation_score > 0]
        formation_members = [b for b in builders if b.formation_score > 0]
        watch = sorted(
            (
                b
                for b in builders
                if b.formation_score == 0 and b.builder_score > 0
            ),
            key=lambda b: b.builder_score,
            reverse=True,
        )[:5]
        stats.append(
            {
                "sector": sector,
                "label": SECTOR_LABELS.get(sector, sector),
                "builders": len(builders),
                "with_formation": len(formation_members),
                "companies": companies_by_sector.get(sector, 0),
                "sum_formation": round(sum(scores), 1) if scores else 0.0,
                "mean_formation": round(statistics.mean(scores), 1)
                if scores
                else 0.0,
                "max_formation": round(max(scores), 1) if scores else 0.0,
                "founders": sum(1 for b in builders if b.is_founder),
                "top_builder_score": round(
                    max(b.builder_score for b in builders), 1
                ),
                "top": [
                    {
                        "name": b.name,
                        "github": b.github_username,
                        "company": clean_company_name(b.formation_company),
                        "formation_score": round(b.formation_score, 1),
                        "builder_score": round(b.builder_score, 1),
                        "founder": b.is_founder,
                        "headline": b.headline,
                    }
                    for b in sorted(
                        formation_members,
                        key=lambda b: (b.formation_score, b.builder_score),
                        reverse=True,
                    )[:8]
                ],
                "watch": [
                    {
                        "name": b.name,
                        "github": b.github_username,
                        "builder_score": round(b.builder_score, 1),
                        "headline": b.headline,
                    }
                    for b in watch
                ],
            }
        )
    return sorted(stats, key=lambda s: s["sum_formation"], reverse=True)


def write_outputs(
    records: list[BuilderRecord],
    companies: list[CompanyRecord],
    stats: list[dict],
    queue_size: int,
    scanned: int = 0,
) -> None:
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    run_date = date.today().isoformat()

    summary = {
        "run_date": run_date,
        "builders_scanned": scanned or len(records),
        "builders_classified": sum(1 for r in records if r.sector),
        "with_formation": sum(1 for r in records if r.formation_score > 0),
        "classified_without_formation": sum(
            1 for r in records if r.sector and r.formation_score == 0
        ),
        "companies": len(companies),
        "companies_classified": sum(1 for c in companies if c.sector),
        "sectors": stats,
    }
    (OUTPUTS_DIR / "sector_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    )

    with (OUTPUTS_DIR / "sector_companies.csv").open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "company_name", "sector", "source", "builder_count",
                "top_builder", "top_builder_formation_score",
            ]
        )
        for company in sorted(
            companies,
            key=lambda c: (c.top_builder.formation_score if c.top_builder else 0),
            reverse=True,
        ):
            writer.writerow(
                [
                    company.company_name,
                    company.sector or "unknown",
                    company.source or "",
                    len(company.builders),
                    company.top_builder.name if company.top_builder else "",
                    round(company.top_builder.formation_score, 1)
                    if company.top_builder
                    else "",
                ]
            )

    # Unknowns first (they need a human call), then weakly-classified
    # builders whose guess deserves a check; both ordered by signal.
    unknown_queue = sorted(
        (r for r in records if not r.sector),
        key=lambda r: r.formation_score,
        reverse=True,
    )
    weak_queue = sorted(
        (r for r in records if r.sector and r.sector_score < 5.0),
        key=lambda r: r.formation_score,
        reverse=True,
    )
    queue = (unknown_queue + weak_queue)[:queue_size]
    with (OUTPUTS_DIR / "sector_review_queue.csv").open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "formation_score", "name", "github", "formation_company",
                "guessed_sector", "sector_source", "sector_score",
                "bio_snippet", "top_projects",
            ]
        )
        for builder in queue:
            writer.writerow(
                [
                    round(builder.formation_score, 1),
                    builder.name,
                    builder.github_username or "",
                    builder.formation_company or "",
                    builder.sector or "unknown",
                    builder.sector_source or "",
                    round(builder.sector_score, 1) if builder.sector_score else "",
                    (builder.bio or "").strip().replace("\n", " ")[:200],
                    " | ".join(
                        (p.get("name") or "").strip()
                        for p in builder.projects[:5]
                        if p.get("name")
                    ),
                ]
            )

    write_report(summary, stats, queue)
    logger.info(
        "Wrote sector reports to %s (queue: %s builders to review)",
        OUTPUTS_DIR,
        len(queue),
    )


def write_report(
    summary: dict, stats: list[dict], queue: list[BuilderRecord]
) -> None:
    lines: list[str] = [
        "# Company-formation sectors",
        "",
        f"_Run {summary['run_date']} · {summary['builders_scanned']}"
        f" builders scanned · {summary['builders_classified']}"
        " classified · {summary['companies']}"
        " distinct formation companies · classifier: keyword taxonomy"
        " + manual overrides_",
        "",
        "## Sector ranking",
        "",
        "Ranked by total formation score. Builders counts everyone classified"
        " (including researchers and medalists without formation evidence);"
        " 'w/ formation' is the company-building subset. Founders counts"
        " builders with a founder signal (founder/CEO language or role), not"
        " just an employer affiliation.",
        "",
        "| # | Sector | Builders | w/ formation | Companies | Σ formation | mean | max | Founders |",
        "|--:|--------|---------:|-------------:|----------:|------------:|-----:|----:|---------:|",
    ]
    ranked = [s for s in stats if s["sector"] != "unknown"]
    for i, s in enumerate(ranked, start=1):
        lines.append(
            f"| {i} | {s['label']} | {s['builders']} | {s['with_formation']} "
            f"| {s['companies']} | {s['sum_formation']} | {s['mean_formation']} "
            f"| {s['max_formation']} | {s['founders']} |"
        )
    unknown = next((s for s in stats if s["sector"] == "unknown"), None)
    if unknown:
        lines.append(
            f"| — | Unclassified | {unknown['builders']} | "
            f"{unknown['with_formation']} | {unknown['companies']} "
            f"| {unknown['sum_formation']} | {unknown['mean_formation']} "
            f"| {unknown['max_formation']} | {unknown['founders']} |"
        )

    lines += ["", "## Sector detail", ""]
    for i, s in enumerate(ranked, start=1):
        lines += [
            f"### {i}. {s['label']} — Σ formation {s['sum_formation']}",
            "",
            f"{s['builders']} builders ({s['with_formation']} with formation"
            f" evidence) · {s['companies']} companies · {s['founders']} with"
            f" founder signals · best single builder score"
            f" {s['top_builder_score']}",
            "",
            "| Builder | GitHub | Company | Formation | Score | Founder | Evidence |",
            "|---------|--------|---------|-----------:|------:|---------|-----------|",
        ]
        for t in s["top"]:
            company = t["company"] or ""
            founder = "yes" if t["founder"] else ""
            lines.append(
                f"| {t['name']} | {t['github'] or ''} | {company} "
                f"| {t['formation_score']} | {t['builder_score']} "
                f"| {founder} | {t['headline']} |"
            )
        if s["watch"]:
            lines += [
                "",
                "Researchers & medalists to watch (no formation evidence yet):",
                "",
                "| Builder | GitHub | Score | Evidence |",
                "|---------|--------|------:|-----------|",
            ]
            for t in s["watch"]:
                lines.append(
                    f"| {t['name']} | {t['github'] or ''} "
                    f"| {t['builder_score']} | {t['headline']} |"
                )
        lines.append("")

    lines += [
        "## Unclassified — manual review queue",
        "",
        "High-signal builders whose sector is not visible in stored"
        " evidence. Full queue with bios and projects:"
        " `outputs/sector_review_queue.csv`.",
        "",
        "| Formation | Builder | GitHub | Company | Best evidence |",
        "|----------:|---------|--------|---------|----------------|",
    ]
    for b in queue[:15]:
        lines.append(
            f"| {round(b.formation_score, 1)} | {b.name} "
            f"| {b.github_username or ''} | {b.formation_company or ''} "
            f"| {b.headline} |"
        )
    lines.append("")

    (OUTPUTS_DIR / "sector_analysis.md").write_text("\n".join(lines))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def run(
    write: bool = False,
    queue_size: int = 40,
    limit: int | None = None,
) -> dict:
    storage = SupabaseStorage()
    if not storage.is_connected:
        logger.error("Supabase is not configured; set SUPABASE_URL and SUPABASE_KEY")
        return {"status": "skipped", "reason": "supabase not configured"}

    scanned = load_dataset(storage, limit)
    records = [
        classify_builder(record)
        for record in scanned
        if has_classifiable_evidence(record)
    ]
    companies = classify_companies(records)
    stats = sector_stats(records, companies)
    write_outputs(records, companies, stats, queue_size, scanned=len(scanned))

    persisted = {"builders": 0, "companies": 0}
    if write:
        builder_rows = [
            {
                "id": r.id,
                "sector": r.sector,
                "sector_source": r.sector_source,
            }
            for r in records
            if r.sector
        ]
        persisted["builders"] = storage.update_builder_sectors(builder_rows)
        company_rows = [
            {
                "company_name": c.company_name,
                "sector": c.sector,
                "source": c.source,
                "builder_count": len(c.builders),
            }
            for c in companies
            if c.sector
        ]
        persisted["companies"] = storage.upsert_company_sectors(company_rows)

    summary = {
        "status": "success",
        "builders_scanned": len(scanned),
        "builders_classified": sum(1 for r in records if r.sector),
        "with_formation": sum(1 for r in records if r.formation_score > 0),
        "classified_without_formation": sum(
            1 for r in records if r.sector and r.formation_score == 0
        ),
        "companies": len(companies),
        "companies_classified": sum(1 for c in companies if c.sector),
        "persisted": persisted if write else None,
        "top_sectors": [
            {
                "sector": s["label"],
                "builders": s["builders"],
                "with_formation": s["with_formation"],
                "sum_formation": s["sum_formation"],
                "founders": s["founders"],
            }
            for s in stats[:8]
        ],
    }
    logger.info("Sector analysis complete: %s", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Classify company formation into sectors and rank them"
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Persist sectors to builders and company_sectors in Supabase",
    )
    parser.add_argument(
        "--queue-size",
        type=int,
        default=40,
        help="Manual-review queue length written to outputs (default 40)",
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Maximum builders to process"
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    run(write=args.write, queue_size=args.queue_size, limit=args.limit)


if __name__ == "__main__":
    main()

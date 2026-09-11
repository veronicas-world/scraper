"""Cross-reference LinkedIn prospects with GitHub-scraped builders.

Matches the 413 manually prospected students (with LinkedIn URLs) against
the 1,238 GitHub-scraped builders by normalized name + university.
When a match is found, updates the GitHub builder to include the LinkedIn URL
and merges the manual prospect tags.

Usage:
    python -m scrapers.cross_reference
    python -m scrapers.cross_reference --dry-run  # Show matches without updating
"""

from __future__ import annotations

import argparse
import logging
import re
import unicodedata
from typing import Any

from dotenv import load_dotenv

from scrapers.storage.supabase_client import SupabaseStorage

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("cross-reference")


def normalize_name(name: str) -> str:
    """Normalize a name for matching: lowercase, remove accents, punctuation, grad years, majors."""
    # Take only the first line if there are newlines (name is on line 1, major on line 2)
    name = name.split("\n")[0].split("\r")[0]
    # Remove graduation year markers (any quote type followed by 2 digits)
    name = re.sub(r"[\u2018\u2019\u201a\u201b'`]\d{2}", "", name)
    # Also remove standalone 2-digit year-like patterns after a space at the end
    name = re.sub(r"\s\d{2}$", "", name)
    # Remove parenthetical content (majors like "(CS)", "(EECS)")
    name = re.sub(r"\([^)]*\)", "", name)
    # Remove the * strong-prospect marker
    name = name.replace("*", "")
    # Remove common major abbreviations that appear after the name without parens
    # e.g., "Kylie Marcisz EECS" -> "Kylie Marcisz"
    major_patterns = [
        r"\b(EECS|CS|DS|CE|EE|ME|AE|IE|BME|CS+DS|CS\+\w+|Econ\+\w+|Math|Physics|Biology|Chemistry|Statistics|Information Science|Computer Science|Electrical Engineering|Mechanical Engineering|Cognitive Science|CogSci|MCB|Bio|Econ|Phil|English|History|Sociology|Psychology|Neuroscience|MCB\+\w+)\b\.?",
    ]
    for pattern in major_patterns:
        name = re.sub(pattern, "", name, flags=re.IGNORECASE)
    # Remove "+" patterns like "CS + DS"
    name = re.sub(r"\+\s*\w+", "", name)
    # Remove extra whitespace
    name = " ".join(name.split())
    # Normalize unicode (accents -> base chars)
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    # Lowercase
    name = name.lower().strip()
    # Remove common suffixes/particles that vary
    name = re.sub(r"\b(jr|sr|ii|iii|iv)\b\.?", "", name)
    # Remove extra spaces again
    name = " ".join(name.split())
    return name


def normalize_university(uni: str) -> str:
    """Normalize university names for matching."""
    if not uni:
        return ""
    uni = uni.lower().strip()
    # Remove @ prefix (GitHub org-style references like "@mit")
    uni = uni.lstrip("@")
    # Remove everything after "/" (some bios have "cmu / building mlc / ...")
    uni = uni.split("/")[0].strip()
    # Remove everything after "|" (some bios have "@gatech | member @phpmyadmin")
    uni = uni.split("|")[0].strip()
    # Remove parenthetical content
    uni = re.sub(r"\([^)]*\)", "", uni).strip()
    # Handle lab names that map to universities
    lab_to_uni = {
        "uwplse": "university of washington",
        "uw nlp": "university of washington",
        "nsl@uw": "university of washington",
        "mit csail": "massachusetts institute of technology",
        "mit-ibm watson ai lab": "massachusetts institute of technology",
        "stanford nlp": "stanford university",
        "princeton nlp": "princeton university",
        "bair": "university of california berkeley",
        "bair berkeley": "university of california berkeley",
        "ml.berkeley": "university of california berkeley",
        "cmu lti": "carnegie mellon university",
        "cmu language technologies": "carnegie mellon university",
        "ethz": "eth zurich",
        "epfl": "epfl",
    }
    if uni in lab_to_uni:
        return lab_to_uni[uni]
    # Common abbreviations and aliases
    replacements = {
        "uc berkeley": "university of california berkeley",
        "berkeley": "university of california berkeley",
        "cmu": "carnegie mellon university",
        "carnegie mellon": "carnegie mellon university",
        "mit": "massachusetts institute of technology",
        "stanford": "stanford university",
        "umich": "university of michigan",
        "u michigan": "university of michigan",
        "uiuc": "university of illinois urbana-champaign",
        "illinois": "university of illinois urbana-champaign",
        "uw": "university of washington",
        "washington": "university of washington",
        "upenn": "university of pennsylvania",
        "penn": "university of pennsylvania",
        "ucla": "university of california los angeles",
        "ucsd": "university of california san diego",
        "usc": "university of southern california",
        "nyu": "new york university",
        "gt": "georgia institute of technology",
        "gatech": "georgia institute of technology",
        "georgia tech": "georgia institute of technology",
        "yaleuniversity": "yale university",
        "yale": "yale university",
        "harvard": "harvard university",
        "princeton": "princeton university",
        "cornell": "cornell university",
        "columbia": "columbia university",
        "duke": "duke university",
        "brown": "brown university",
        "caltech": "california institute of technology",
        "waterloo": "university of waterloo",
        "toronto": "university of toronto",
        "northwestern": "northwestern university",
        "northeastern": "northeastern university",
        "purdue": "purdue university",
        "chicago": "university of chicago",
        "maryland": "university of maryland",
        "jhu": "johns hopkins university",
        "johns hopkins": "johns hopkins university",
        "georgetown": "georgetown university",
        "texas": "university of texas at austin",
        "ut austin": "university of texas at austin",
    }
    if uni in replacements:
        return replacements[uni]
    # Partial matching for longer names
    for short, full in replacements.items():
        if short in uni and len(short) > 3:
            return full
    return uni


def name_similarity(name1: str, name2: str) -> float:
    """Calculate similarity between two normalized names (0.0 to 1.0)."""
    if name1 == name2:
        return 1.0

    # Check if one is a substring of the other (handles "sophia li" vs "sophia y li")
    if name1 in name2 or name2 in name1:
        return 0.9

    # Check if first and last names match (ignoring middle names)
    parts1 = name1.split()
    parts2 = name2.split()

    if len(parts1) >= 2 and len(parts2) >= 2:
        # Exact first + last name match (handles middle name differences)
        if parts1[0] == parts2[0] and parts1[-1] == parts2[-1]:
            return 0.90
        # First name exact match + last name match (different middle names)
        if parts1[0] == parts2[0] and parts1[-1] == parts2[-1] and len(parts1) != len(parts2):
            return 0.88
        # Nickname matching (e.g., "chris" vs "christian")
        nicknames = {
            "chris": {"christian", "christopher"},
            "christian": {"chris", "christopher"},
            "mike": {"michael"},
            "michael": {"mike"},
            "alex": {"alexander", "alexandra"},
            "alexander": {"alex"},
            "andy": {"andrew"},
            "andrew": {"andy"},
            "dan": {"daniel"},
            "daniel": {"dan"},
            "matt": {"matthew"},
            "matthew": {"matt"},
            "tom": {"thomas"},
            "thomas": {"tom"},
            "bob": {"robert"},
            "robert": {"bob", "rob"},
            "rob": {"robert"},
            "bill": {"william"},
            "william": {"bill", "will"},
            "will": {"william"},
            "joe": {"joseph"},
            "joseph": {"joe"},
            "jim": {"james"},
            "james": {"jim", "jamie"},
            "kat": {"katherine", "katie"},
            "katie": {"katherine"},
            "katherine": {"katie", "kat"},
        }
        first1 = parts1[0]
        first2 = parts2[0]
        if first1 in nicknames.get(first2, set()) and parts1[-1] == parts2[-1]:
            return 0.85
        # First name starts with same letter + last name match — LOWER confidence
        # Only accept if we also match university (checked by caller)
        if parts1[0][0] == parts2[0][0] and parts1[-1] == parts2[-1] and len(parts1[0]) > 2 and len(parts2[0]) > 2:
            return 0.78

    # Levenshtein-style similarity for short names
    if len(name1) <= 20 and len(name2) <= 20:
        # Simple character overlap ratio
        set1 = set(name1.replace(" ", ""))
        set2 = set(name2.replace(" ", ""))
        if set1 and set2:
            overlap = len(set1 & set2) / len(set1 | set2)
            if overlap > 0.8:
                return overlap * 0.7  # Lower confidence for character overlap only

    return 0.0


def cross_reference(storage: SupabaseStorage, dry_run: bool = False) -> None:
    """Find and merge matching LinkedIn prospects with GitHub builders."""
    if not storage.is_connected:
        logger.error("Supabase not connected")
        return

    # Fetch LinkedIn prospects
    logger.info("Fetching LinkedIn prospects...")
    linkedin_result = storage._client.table("builders").select(
        "id, name, university, linkedin_url, tags, bio"
    ).filter("linkedin_url", "not.is", "null").execute()
    linkedin_prospects = linkedin_result.data or []
    logger.info(f"  Found {len(linkedin_prospects)} LinkedIn prospects")

    # Fetch GitHub builders (have github_username but no linkedin_url)
    # Paginate since Supabase caps at 1000 rows per request
    logger.info("Fetching GitHub builders...")
    github_builders: list[dict] = []
    offset = 0
    while True:
        result = storage._client.table("builders").select(
            "id, name, university, github_username, tags, bio, builder_score"
        ).filter("github_username", "not.is", "null").filter(
            "linkedin_url", "is", "null"
        ).range(offset, offset + 999).execute()
        batch = result.data or []
        github_builders.extend(batch)
        if len(batch) < 1000:
            break
        offset += 1000
    logger.info(f"  Found {len(github_builders)} GitHub builders without LinkedIn")

    # Build indexes for matching
    # Index GitHub builders by (normalized_name, normalized_university)
    github_by_name: dict[str, list[dict]] = {}
    for gb in github_builders:
        norm_name = normalize_name(gb.get("name") or "")
        norm_uni = normalize_university(gb.get("university") or "")
        key = f"{norm_name}|{norm_uni}"
        if key not in github_by_name:
            github_by_name[key] = []
        github_by_name[key].append(gb)

    # Also index by normalized name only (for cross-university matching)
    github_by_name_only: dict[str, list[dict]] = {}
    for gb in github_builders:
        norm_name = normalize_name(gb.get("name") or "")
        if norm_name not in github_by_name_only:
            github_by_name_only[norm_name] = []
        github_by_name_only[norm_name].append(gb)

    # Match
    matches: list[tuple[dict, dict, float]] = []
    no_match: list[dict] = []

    for prospect in linkedin_prospects:
        p_name = normalize_name(prospect.get("name") or "")
        p_uni = normalize_university(prospect.get("university") or "")

        best_match = None
        best_score = 0.0

        # Try exact name + university match first
        key = f"{p_name}|{p_uni}"
        if key in github_by_name:
            candidates = github_by_name[key]
            if candidates:
                best_match = candidates[0]
                best_score = 1.0

        # Try name-only match with university verification
        if not best_match and p_name in github_by_name_only:
            for gb in github_by_name_only[p_name]:
                gb_uni = normalize_university(gb.get("university") or "")
                if gb_uni == p_uni:
                    best_match = gb
                    best_score = 0.95
                    break

        # Try fuzzy name matching within same university
        if not best_match and p_uni:
            for gb in github_builders:
                gb_uni = normalize_university(gb.get("university") or "")
                if gb_uni != p_uni:
                    continue
                gb_name = normalize_name(gb.get("name") or "")
                sim = name_similarity(p_name, gb_name)
                if sim > best_score and sim >= 0.75:
                    best_match = gb
                    best_score = sim

        if best_match and best_score >= 0.75:
            matches.append((prospect, best_match, best_score))
        else:
            no_match.append(prospect)

    logger.info(f"\n=== Cross-Reference Results ===")
    logger.info(f"  Matches found: {len(matches)}")
    logger.info(f"  No match: {len(no_match)}")
    logger.info(f"  Match rate: {len(matches)}/{len(linkedin_prospects)} = {len(matches)/max(len(linkedin_prospects),1)*100:.1f}%")

    # Print matches
    if matches:
        logger.info(f"\n=== Matched Builders ===")
        for prospect, github_builder, score in matches[:20]:
            p_name = prospect.get("name", "")
            gb_name = github_builder.get("name", "")
            uni = prospect.get("university", "")
            gh = github_builder.get("github_username", "")
            li = prospect.get("linkedin_url", "")
            logger.info(
                f"  [{score:.2f}] {p_name} <-> {gb_name} ({uni}) "
                f"| github:{gh} linkedin:{li[:40]}"
            )
        if len(matches) > 20:
            logger.info(f"  ... and {len(matches) - 20} more")

    # Print no-matches sample
    if no_match:
        logger.info(f"\n=== No Match (first 10) ===")
        for p in no_match[:10]:
            logger.info(f"  {p.get('name')} — {p.get('university')} — {p.get('linkedin_url', '')[:40]}")

    # Apply matches
    if not dry_run and matches:
        logger.info(f"\n=== Applying {len(matches)} matches ===")
        applied = 0
        for prospect, github_builder, score in matches:
            try:
                # Update the GitHub builder to add LinkedIn URL
                update_data: dict[str, Any] = {
                    "linkedin_url": prospect.get("linkedin_url"),
                }

                # Merge tags
                gb_tags = set(github_builder.get("tags") or [])
                p_tags = set(prospect.get("tags") or [])
                merged_tags = list(gb_tags | p_tags)
                update_data["tags"] = merged_tags

                # Use the longer bio if the prospect has notes
                p_bio = prospect.get("bio") or ""
                gb_bio = github_builder.get("bio") or ""
                if p_bio and len(p_bio) > len(gb_bio):
                    update_data["bio"] = p_bio

                # Update the GitHub builder record
                storage._client.table("builders").update(update_data).eq(
                    "id", github_builder["id"]
                ).execute()
                applied += 1
            except Exception as e:
                logger.warning(f"  Failed to update {github_builder.get('name')}: {e}")

        logger.info(f"  Updated {applied}/{len(matches)} GitHub builders with LinkedIn URLs")


def cross_reference_arxiv_github(storage: SupabaseStorage, dry_run: bool = False) -> None:
    """Cross-reference arXiv authors against GitHub builders by name + university.

    Many PhD students both publish papers AND have GitHub accounts.
    Matching them merges the two datasets, giving us builders with
    both publication history and code activity.
    """
    if not storage.is_connected:
        logger.error("Supabase not connected")
        return

    # Fetch arXiv authors without GitHub usernames
    logger.info("Fetching arXiv authors (without GitHub)...")
    arxiv_builders: list[dict] = []
    offset = 0
    while True:
        result = storage._client.table("builders").select(
            "id, name, university, tags, bio, builder_score, source_platforms"
        ).filter("source_platforms", "cs", '{"arxiv"}').filter(
            "github_username", "is", "null"
        ).range(offset, offset + 999).execute()
        batch = result.data or []
        arxiv_builders.extend(batch)
        if len(batch) < 1000:
            break
        offset += 1000
    logger.info(f"  Found {len(arxiv_builders)} arXiv authors without GitHub")

    # Fetch GitHub builders without arXiv
    logger.info("Fetching GitHub builders (without arXiv)...")
    github_builders: list[dict] = []
    offset = 0
    while True:
        result = storage._client.table("builders").select(
            "id, name, university, github_username, tags, bio, builder_score, "
            "source_platforms, github_followers, github_total_repos, github_total_commits"
        ).filter("github_username", "not.is", "null").range(offset, offset + 999).execute()
        batch = result.data or []
        # Filter out ones that already have arxiv in source_platforms
        github_builders.extend([b for b in batch if "arxiv" not in (b.get("source_platforms") or [])])
        if len(batch) < 1000:
            break
        offset += 1000
    logger.info(f"  Found {len(github_builders)} GitHub builders without arXiv")

    # Build index: GitHub builders by (normalized_name, normalized_university)
    github_by_key: dict[str, list[dict]] = {}
    github_by_name: dict[str, list[dict]] = {}
    for gb in github_builders:
        norm_name = normalize_name(gb.get("name") or "")
        norm_uni = normalize_university(gb.get("university") or "")
        key = f"{norm_name}|{norm_uni}"
        github_by_key.setdefault(key, []).append(gb)
        github_by_name.setdefault(norm_name, []).append(gb)

    # Also build university-grouped index for fuzzy matching
    github_by_uni: dict[str, list[dict]] = {}
    for gb in github_builders:
        norm_uni = normalize_university(gb.get("university") or "")
        if norm_uni:
            github_by_uni.setdefault(norm_uni, []).append(gb)

    # Match
    matches: list[tuple[dict, dict, float]] = []
    no_match: list[dict] = []

    for arxiv_author in arxiv_builders:
        a_name = normalize_name(arxiv_author.get("name") or "")
        a_uni = normalize_university(arxiv_author.get("university") or "")

        if not a_name or len(a_name) < 3:
            no_match.append(arxiv_author)
            continue

        best_match = None
        best_score = 0.0

        # Try exact name + university match
        key = f"{a_name}|{a_uni}"
        if key in github_by_key:
            candidates = github_by_key[key]
            if candidates:
                best_match = candidates[0]
                best_score = 1.0

        # Try name-only match, verify university
        if not best_match and a_name in github_by_name:
            for gb in github_by_name[a_name]:
                gb_uni = normalize_university(gb.get("university") or "")
                if gb_uni == a_uni and a_uni:
                    best_match = gb
                    best_score = 0.95
                    break
                # Name match with no university on one side — lower confidence
                if (not gb_uni or not a_uni) and a_name == normalize_name(gb.get("name") or ""):
                    if 0.85 > best_score:
                        best_match = gb
                        best_score = 0.85

        # Try fuzzy name matching within same university
        # Use 0.85 threshold — 0.78 creates false positives with common surnames
        # (Li, Liu, Zhang, etc.) especially at universities with many Chinese students
        if not best_match and a_uni and a_uni in github_by_uni:
            for gb in github_by_uni[a_uni]:
                gb_name = normalize_name(gb.get("name") or "")
                sim = name_similarity(a_name, gb_name)
                if sim > best_score and sim >= 0.85:
                    best_match = gb
                    best_score = sim

        if best_match and best_score >= 0.85:
            matches.append((arxiv_author, best_match, best_score))
        else:
            no_match.append(arxiv_author)

    logger.info(f"\n=== arXiv <-> GitHub Cross-Reference Results ===")
    logger.info(f"  Matches found: {len(matches)}")
    logger.info(f"  No match: {len(no_match)}")
    logger.info(f"  Match rate: {len(matches)}/{len(arxiv_builders)} = {len(matches)/max(len(arxiv_builders),1)*100:.1f}%")

    # Print matches
    if matches:
        logger.info(f"\n=== Matched Builders (first 25) ===")
        for arxiv_author, github_builder, score in matches[:25]:
            a_name = arxiv_author.get("name", "")
            gb_name = github_builder.get("name", "")
            uni = arxiv_author.get("university", "") or github_builder.get("university", "")
            gh = github_builder.get("github_username", "")
            logger.info(
                f"  [{score:.2f}] {a_name} <-> {gb_name} ({uni}) | github:{gh}"
            )
        if len(matches) > 25:
            logger.info(f"  ... and {len(matches) - 25} more")

    # Apply matches — merge arXiv data INTO the GitHub builder record,
    # then delete the duplicate arXiv author record.
    # (Can't update arXiv record with github_username due to UNIQUE constraint)
    if not dry_run and matches:
        logger.info(f"\n=== Applying {len(matches)} matches ===")
        applied = 0
        for arxiv_author, github_builder, score in matches:
            try:
                # Update the GitHub builder record with arXiv data
                update_data: dict[str, Any] = {}

                # Merge source_platforms — add 'arxiv'
                gb_sources = set(github_builder.get("source_platforms") or [])
                a_sources = set(arxiv_author.get("source_platforms") or [])
                merged_sources = list(gb_sources | a_sources)
                update_data["source_platforms"] = merged_sources

                # Merge tags
                gb_tags = set(github_builder.get("tags") or [])
                a_tags = set(arxiv_author.get("tags") or [])
                merged_tags = list(gb_tags | a_tags)
                update_data["tags"] = merged_tags

                # Use the higher builder_score
                a_score = arxiv_author.get("builder_score", 0)
                gb_score = github_builder.get("builder_score", 0)
                update_data["builder_score"] = max(a_score, gb_score)

                # Use the longer bio
                a_bio = arxiv_author.get("bio") or ""
                gb_bio = github_builder.get("bio") or ""
                if a_bio and len(a_bio) > len(gb_bio):
                    update_data["bio"] = a_bio

                # Update the GitHub builder record
                storage._client.table("builders").update(update_data).eq(
                    "id", github_builder["id"]
                ).execute()

                # Reassign any projects from the arXiv author to the GitHub builder
                storage._client.table("projects").update(
                    {"builder_id": github_builder["id"]}
                ).eq("builder_id", arxiv_author["id"]).execute()

                # Delete the duplicate arXiv author record
                storage._client.table("builders").delete().eq(
                    "id", arxiv_author["id"]
                ).execute()

                applied += 1
                logger.info(
                    f"  Merged: {arxiv_author.get('name')} -> "
                    f"github:{github_builder.get('github_username')} "
                    f"(score: {update_data['builder_score']})"
                )
            except Exception as e:
                logger.warning(f"  Failed to merge {arxiv_author.get('name')}: {e}")

        logger.info(f"  Merged {applied}/{len(matches)} arXiv authors with GitHub data")


def main():
    parser = argparse.ArgumentParser(description="Cross-reference builders across platforms")
    parser.add_argument("--dry-run", action="store_true", help="Show matches without updating database")
    parser.add_argument(
        "--mode",
        choices=["linkedin", "arxiv", "all"],
        default="all",
        help="Which cross-reference to run (default: all)",
    )
    args = parser.parse_args()

    storage = SupabaseStorage()

    if args.mode in ("linkedin", "all"):
        logger.info("=== Cross-Reference: LinkedIn Prospects <-> GitHub Builders ===")
        cross_reference(storage, dry_run=args.dry_run)

    if args.mode in ("arxiv", "all"):
        logger.info("\n=== Cross-Reference: arXiv Authors <-> GitHub Builders ===")
        cross_reference_arxiv_github(storage, dry_run=args.dry_run)


if __name__ == "__main__":
    main()

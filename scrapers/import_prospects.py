"""Import existing prospecting data from Word documents.

Parses the user's existing prospect files:
- 31 university docs with student prospect tables (Name, LinkedIn, Why)
- Student Group Contact List with club names and emails

Imports everything into Supabase:
- Student prospects -> builders table (with linkedin_url, university, notes)
- Student groups -> student_groups table

Usage:
    python -m scrapers.import_prospects /path/to/prospects/folder
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
from pathlib import Path

import docx
from dotenv import load_dotenv

from scrapers.storage.supabase_client import SupabaseStorage

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("import-prospects")


# Map filename prefixes to canonical university names
UNIVERSITY_NAME_MAP = {
    "MIT": "Massachusetts Institute of Technology",
    "Stanford": "Stanford University",
    "Berkeley": "University of California, Berkeley",
    "CMU": "Carnegie Mellon University",
    "Caltech": "California Institute of Technology",
    "Columbia": "Columbia University",
    "Cornell": "Cornell University",
    "Duke": "Duke University",
    "Georgetown": "Georgetown University",
    "Georgia Tech": "Georgia Institute of Technology",
    "Harvard": "Harvard University",
    "Johns Hopkins": "Johns Hopkins University",
    "Michigan": "University of Michigan",
    "NYU": "New York University",
    "Northeastern": "Northeastern University",
    "Northwestern": "Northwestern University",
    "Princeton": "Princeton University",
    "Purdue": "Purdue University",
    "UCLA": "University of Southern California",  # Will fix below
    "UCSD": "University of California, San Diego",
    "UChicago": "University of Chicago",
    "UIUC": "University of Illinois Urbana-Champaign",
    "UMD": "University of Maryland",
    "USC": "University of Southern California",
    "UT Austin": "University of Texas at Austin",
    "UW": "University of Washington",
    "University of Toronto": "University of Toronto",
    "Upenn": "University of Pennsylvania",
    "Waterloo": "University of Waterloo",
    "Yale": "Yale University",
    "Brown": "Brown University",
}

# Fix UCLA — it's NOT USC
UNIVERSITY_NAME_MAP["UCLA"] = "University of California, Los Angeles"
UNIVERSITY_NAME_MAP["USC"] = "University of Southern California"


def extract_university_from_filename(filename: str) -> str:
    """Extract the university short name from a filename like 'MIT Ambassador Prospects.docx'."""
    # Remove the common suffix
    name = filename.replace(" Ambassador Prospects.docx", "").replace(" Ambassador Prospects_.docx", "")
    name = name.replace(" Ambassador Prospects", "")
    return name.strip()


def normalize_linkedin_url(url: str) -> str:
    """Normalize a LinkedIn URL to full https:// format."""
    url = url.strip()
    if not url:
        return ""
    if not url.startswith("http"):
        url = "https://" + url
    if "linkedin.com/in/" not in url and "linkedin.com/in" in url:
        url = url.replace("linkedin.com/in", "linkedin.com/in/")
    return url


def extract_name_and_metadata(name_cell: str) -> dict:
    """Extract name, graduation year, major, and strong-prospect flag from a name cell."""
    text = name_cell.strip()
    is_strong = "*" in text
    
    # Remove the * marker
    clean = text.replace("*", "").strip()
    
    # Try to extract graduation year (e.g., '27, '28, '29)
    year_match = re.search(r"'(\d{2})", clean)
    grad_year = None
    if year_match:
        grad_year = "20" + year_match.group(1)
        clean = clean[:year_match.start()].strip() + clean[year_match.end():].strip()
    
    # Try to extract major (usually in parentheses, e.g., "(CS)", "(EECS)")
    major_match = re.search(r"\(([^)]+)\)", clean)
    major = None
    if major_match:
        major = major_match.group(1)
        clean = clean[:major_match.start()].strip()
    
    return {
        "name": clean.strip(),
        "grad_year": grad_year,
        "major": major,
        "is_strong": is_strong,
    }


def parse_prospect_docx(path: str, university_short: str) -> list[dict]:
    """Parse a single university prospect docx and return prospect records."""
    university = UNIVERSITY_NAME_MAP.get(university_short, university_short)
    doc = docx.Document(path)
    prospects = []

    for table in doc.tables:
        if len(table.rows) < 2 or len(table.columns) < 3:
            continue
        
        # Find where the data starts — some docs have an empty first row,
        # some have a header row, and some have no header at all
        start_row = 0
        for ri in range(min(3, len(table.rows))):
            cells = [cell.text.strip().lower() for cell in table.rows[ri].cells]
            # Check if this looks like a header row
            if "name" in cells[0] or "linkedin" in cells[1]:
                start_row = ri + 1
                break
            # Check if this looks like a data row (has content in cells 0 and 1)
            if cells[0] and cells[1] and "name" not in cells[0]:
                start_row = ri
                break
        
        for row in table.rows[start_row:]:
            name_cell = row.cells[0].text.strip()
            linkedin_cell = row.cells[1].text.strip()
            why_cell = row.cells[2].text.strip()

            if not name_cell or name_cell.lower() == "name":
                continue

            metadata = extract_name_and_metadata(name_cell)
            linkedin_url = normalize_linkedin_url(linkedin_cell)

            prospects.append({
                "name": metadata["name"],
                "linkedin_url": linkedin_url,
                "university": university,
                "university_short": university_short,
                "grad_year": metadata["grad_year"],
                "major": metadata["major"],
                "is_strong": metadata["is_strong"],
                "notes": why_cell,
                "source": "manual_prospect",
            })

    return prospects


def parse_campus_orgs(path: str) -> list[dict]:
    """Parse the Student Group Contact List docx into structured club records."""
    doc = docx.Document(path)
    groups = []
    current_uni = None

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue

        # Check if this is a university header (short text, no colon, no @)
        if len(text) < 50 and ":" not in text and "@" not in text:
            current_uni = text.strip()
            continue

        # Parse club entry: "Club Name (description): email@..."
        if current_uni and ":" in text:
            # Split on first colon
            parts = text.split(":", 1)
            if len(parts) == 2:
                club_name = parts[0].strip()
                contact_info = parts[1].strip()

                # Extract emails
                emails = re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", contact_info)

                # Clean up club name (remove parenthetical descriptions for the name field)
                # but keep them as description
                desc_match = re.search(r"\(([^)]+)\)", club_name)
                description = desc_match.group(1) if desc_match else None
                clean_name = re.sub(r"\s*\([^)]+\)", "", club_name).strip()

                # Determine group type
                group_type = "other"
                name_lower = club_name.lower()
                if "hack" in name_lower:
                    group_type = "hackathon"
                elif "ai" in name_lower or "ml" in name_lower or "machine learning" in name_lower:
                    group_type = "ai_ml"
                elif "entrepreneur" in name_lower or "venture" in name_lower or "startup" in name_lower:
                    group_type = "entrepreneurship"
                elif "robot" in name_lower:
                    group_type = "robotics"
                elif "blockchain" in name_lower or "web3" in name_lower:
                    group_type = "blockchain"
                elif "product" in name_lower:
                    group_type = "product"
                elif "software" in name_lower or "dev" in name_lower or "code" in name_lower:
                    group_type = "software_dev"
                elif "cs" in name_lower or "acm" in name_lower or "computing" in name_lower:
                    group_type = "cs_club"

                university = UNIVERSITY_NAME_MAP.get(current_uni, current_uni)

                groups.append({
                    "university": university,
                    "university_short": current_uni,
                    "group_name": clean_name,
                    "contact_email": ", ".join(emails) if emails else None,
                    "description": description,
                    "group_type": group_type,
                    "raw_text": text,
                })

    return groups


def import_prospects_to_supabase(prospects: list[dict], storage: SupabaseStorage) -> int:
    """Import prospect records into the builders table."""
    imported = 0
    for p in prospects:
        tags = ["manual_prospect"]
        if p["is_strong"]:
            tags.append("guild_candidate")

        # Build extra info
        extra_info = []
        if p["grad_year"]:
            extra_info.append(f"Class of {p['grad_year']}")
        if p["major"]:
            extra_info.append(f"Major: {p['major']}")
        if p["is_strong"]:
            extra_info.append("Strong prospect (*)")

        bio = p["notes"]
        if extra_info:
            bio = f"{' | '.join(extra_info)}\n{p['notes']}" if p["notes"] else " | ".join(extra_info)

        builder_data = {
            "name": p["name"],
            "linkedin_url": p["linkedin_url"] or None,
            "university": p["university"],
            "student_status": "verified",
            "student_confidence": 1.0,  # Manually verified by user
            "builder_score": 30.0 if p["is_strong"] else 20.0,  # Base score for manually prospected
            "tags": tags,
            "source_platforms": ["manual_prospect"],
            "bio": bio,
        }

        builder_id = storage.upsert_builder(builder_data)
        if builder_id:
            imported += 1
        else:
            logger.warning(f"Failed to import: {p['name']} ({p['university']})")

    return imported


def import_groups_to_supabase(groups: list[dict], storage: SupabaseStorage) -> int:
    """Import student group records into the student_groups table."""
    if not storage.is_connected:
        logger.warning("Supabase not connected, skipping group import")
        return 0

    imported = 0
    for g in groups:
        try:
            result = storage._client.table("student_groups").insert({
                "university": g["university"],
                "group_name": g["group_name"],
                "contact_email": g["contact_email"],
                "description": g["description"],
                "group_type": g["group_type"],
            }).execute()
            if result.data:
                imported += 1
        except Exception as e:
            # Likely a duplicate — skip
            pass

    return imported


def main():
    parser = argparse.ArgumentParser(description="Import existing prospecting data")
    parser.add_argument(
        "prospects_dir",
        help="Path to the folder containing the prospect .docx files",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse but don't import to Supabase",
    )
    args = parser.parse_args()

    prospects_dir = Path(args.prospects_dir)
    if not prospects_dir.exists():
        logger.error(f"Directory not found: {prospects_dir}")
        sys.exit(1)

    # Find all docx files
    docx_files = sorted([f for f in prospects_dir.iterdir() if f.suffix == ".docx"])
    logger.info(f"Found {len(docx_files)} .docx files in {prospects_dir}")

    all_prospects: list[dict] = []
    all_groups: list[dict] = []

    for docx_path in docx_files:
        filename = docx_path.name

        if "Student Group" in filename:
            logger.info(f"Parsing student groups: {filename}")
            groups = parse_campus_orgs(str(docx_path))
            all_groups.extend(groups)
            logger.info(f"  Found {len(groups)} student groups")
        else:
            uni_short = extract_university_from_filename(filename)
            logger.info(f"Parsing prospects: {filename} -> {uni_short}")
            prospects = parse_prospect_docx(str(docx_path), uni_short)
            all_prospects.extend(prospects)
            logger.info(f"  Found {len(prospects)} prospects ({sum(1 for p in prospects if p['is_strong'])} strong)")

    logger.info(f"\n=== Summary ===")
    logger.info(f"Total prospects: {len(all_prospects)}")
    logger.info(f"  Strong prospects (*): {sum(1 for p in all_prospects if p['is_strong'])}")
    logger.info(f"  Universities: {len(set(p['university'] for p in all_prospects))}")
    logger.info(f"Total student groups: {len(all_groups)}")
    logger.info(f"  Universities with groups: {len(set(g['university'] for g in all_groups))}")

    # Print sample
    logger.info(f"\n=== Sample prospects (first 5) ===")
    for p in all_prospects[:5]:
        strong = " *" if p["is_strong"] else ""
        logger.info(f"  {p['name']}{strong} — {p['university_short']} — {p['linkedin_url'][:40]}...")
        logger.info(f"    Notes: {p['notes'][:80]}...")

    logger.info(f"\n=== Sample groups (first 5) ===")
    for g in all_groups[:5]:
        logger.info(f"  {g['university_short']} — {g['group_name']} — {g['contact_email']}")

    if not args.dry_run:
        storage = SupabaseStorage()
        if storage.is_connected:
            logger.info("\n=== Importing to Supabase ===")
            
            # Import prospects
            imported_prospects = import_prospects_to_supabase(all_prospects, storage)
            logger.info(f"Imported {imported_prospects}/{len(all_prospects)} prospects")

            # Import student groups
            imported_groups = import_groups_to_supabase(all_groups, storage)
            logger.info(f"Imported {imported_groups}/{len(all_groups)} student groups")
        else:
            logger.warning("Supabase not connected — skipping import")
    else:
        logger.info("\nDry run — not importing to Supabase")


if __name__ == "__main__":
    main()

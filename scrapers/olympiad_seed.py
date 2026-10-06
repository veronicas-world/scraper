#!/usr/bin/env python3
"""Olympiad winner seed-list collector (prototype — reads public archives, writes files, never touches the DB).

Sources
-------
IMO     https://www.imo-official.org/results/individual/year/{year}/
IOI     https://stats.ioinformatics.org/results/{year}           (country = "Member" column)
IPhO    https://ipho-unofficial.org/timeline/{year}/individual
USACO   https://usaco.org/index.php?page=finalists{yy}           (camp + EGOI finalist rosters)
ICPC    https://cphof.org/standings/icpc/{year}                  (World Finals medalists)
USAMO   https://artofproblemsolving.com/wiki/index.php/USAMO_historical_results
USAPhO  https://www.aapt.org/physicsteam/{year}/team.cfm         (U.S. Physics Team roster)

Not collected: USAJMO — no winners archive exists on AoPS (only USAMO historical
results does); MAA only publishes PDFs. Flagged as a gap in the report.

Outputs (under outputs/)
-----------------------
olympiad_raw_results.json      one row per (person, competition, year, award)
olympiad_seeds.json            deduped person records, tiered, with optional DB matches
olympiad_seeds.csv             CSV view of the seed list
olympiad_collect_report.txt    run log with per-source/year counts and failures

Seed tiers
----------
A  US pipeline (Team USA / US-only competitions / US-affiliated rows)
B  international gold medalists (candidates who may land in the US later)
C  international silver/bronze/HM medalists

Usage
-----
python3 scrapers/olympiad_seed.py                          # full run, 2015..current year
python3 scrapers/olympiad_seed.py --years 2019 --probe     # single-year debug run
python3 scrapers/olympiad_seed.py --no-collect --builders tmp/builders_export.json
"""
import argparse
import csv
import datetime
import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

REPO = Path(__file__).resolve().parent.parent
OUT_DIR = REPO / "outputs"
TMP_DIR = REPO / "tmp"
DEFAULT_MIN_YEAR = 2015

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

SLEEP = 0.35
DEBUG_TABLES = False
LOG = []


def log(msg):
    LOG.append(msg)
    print(msg)


# ---------------------------------------------------------------- text helpers

def clean_ws(s):
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"\[\d+\]", "", s)  # strip [1]-style citations
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def cell_text(cell):
    return clean_ws(cell.get_text(" "))


def norm_name(s):
    s = unicodedata.normalize("NFKD", s)
    s = s.encode("ascii", "ignore").decode()
    s = s.lower()
    s = re.sub(r"[^a-z ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


US_ALIASES = {
    "usa", "u s a", "u s", "us", "united states", "united states of america", "america",
}


def is_us(country):
    k = re.sub(r"[^a-z ]", " ", country.lower())
    k = re.sub(r"\s+", " ", k).strip()
    return k in US_ALIASES


AWARD_RANK = {
    "perfect": 7, "winner": 6, "gold": 5, "silver": 4, "bronze": 3,
    "hm": 2, "finalist": 1, "team": 1, "participant": 0, "": 0,
}


def norm_award(raw):
    s = clean_ws(raw).lower()
    if not s:
        return ""
    short = {"g": "gold", "s": "silver", "b": "bronze", "hm": "hm",
             "1st": "gold", "2nd": "silver", "3rd": "bronze"}
    if s in short:
        return short[s]
    if "perfect" in s:
        return "perfect"
    if "winner" in s:
        return "winner"
    if re.search(r"\bgold", s):
        return "gold"
    if re.search(r"\bsilver", s):
        return "silver"
    if re.search(r"\bbronze", s):
        return "bronze"
    if "honorable" in s or "honourable" in s or re.search(r"\bhm\b", s):
        return "hm"
    if "finalist" in s:
        return "finalist"
    if "team" in s:
        return "team"
    if "participant" in s:
        return "participant"
    return ""


def row_result(competition, year, name, award_raw, country="", school="",
               division="", rank="", url=""):
    name = clean_ws(name)
    if not name:
        return None
    m = re.match(r"^([A-Za-z'\u2019\-]+),\s+([A-Za-z'\u2019.\- ]+)$", name)
    if m:  # flip "Last, First" -> "First Last"
        name = "%s %s" % (m.group(2).strip(), m.group(1).strip())
    return {
        "name": name,
        "competition": competition,
        "year": int(year),
        "award": norm_award(award_raw),
        "award_raw": clean_ws(award_raw),
        "country": clean_ws(country),
        "school": clean_ws(school),
        "division": clean_ws(division),
        "rank": clean_ws(str(rank)),
        "url": url,
    }


# ---------------------------------------------------------------- table helpers

def _row_cells(row, tags):
    """Cell texts of a <tr>, expanding colspan so indexes align with data rows."""
    out = []
    for cell in row.find_all(tags, recursive=False):
        try:
            span = max(1, int(cell.get("colspan", 1)))
        except (TypeError, ValueError):
            span = 1
        out.extend([cell_text(cell)] * span)
    return out


def parse_table(table):
    """Return (headers, body_rows). Header cells may be <th>; body rows are <td> rows."""
    headers = []
    for tr in table.find_all("tr"):
        ths = _row_cells(tr, ["th"])
        if ths:
            headers = ths
            break
        tds = _row_cells(tr, ["td"])
        if tds:
            headers = tds
            break
    body = []
    for tr in table.find_all("tr"):
        tds = _row_cells(tr, ["td"])
        if tds:
            body.append(tds)
    if body and headers and body[0] == headers:
        body = body[1:]
    return headers, body


def find_col(headers, keyword):
    for i, h in enumerate(headers):
        if keyword in h.lower():
            return i
    return None


def find_col_any(headers, options):
    for opt in options:
        i = find_col(headers, opt)
        if i is not None:
            return i
    return None


def probe_dump(tag, year, html):
    TMP_DIR.mkdir(exist_ok=True)
    path = TMP_DIR / ("probe_%s_%s.html" % (tag, year))
    path.write_text(html)
    log("    (saved %s for inspection)" % path)


def fetch(client, url):
    for attempt in (1, 2):
        try:
            r = client.get(url)
            r.raise_for_status()
            time.sleep(SLEEP)
            return r.text
        except httpx.HTTPStatusError:
            raise
        except httpx.TransportError:
            if attempt == 2:
                raise
            time.sleep(2)


# ---------------------------------------------------------------- collectors

def _scan_medal_table(rows, html, competition, year, url, name_keys, award_keys,
                      country_keys=None, rank_keys=None, default_award=""):
    """Emit rows from the first table that has name + award columns."""
    soup = BeautifulSoup(html, "lxml")
    emitted = 0
    for table in soup.find_all("table"):
        headers, body = parse_table(table)
        if DEBUG_TABLES:
            log("  [%s %s] table headers: %s" % (competition, year, headers[:10]))
        name_i = find_col_any(headers, name_keys)
        award_i = find_col_any(headers, award_keys)
        country_i = find_col_any(headers, country_keys or [])
        rank_i = find_col_any(headers, rank_keys or [])
        if name_i is None or award_i is None:
            continue
        for cells in body:
            if len(cells) <= name_i:
                continue
            name = cells[name_i]
            if not name or len(name.split()) < 2:
                continue  # sub-header rows ("Abs.", "Rel.") and empty cells
            if default_award:
                award_raw = default_award
            else:
                award_raw = cells[award_i] if award_i < len(cells) else ""
            r = row_result(
                competition, year, name, award_raw,
                country=cells[country_i] if country_i is not None and country_i < len(cells) else "",
                rank=cells[rank_i] if rank_i is not None and rank_i < len(cells) else "",
                url=url,
            )
            if r is None:
                continue
            if not r["award"] and not r["award_raw"]:
                r["award"] = "participant"
            rows.append(r)
            emitted += 1
        if emitted:
            break
    return emitted


def collect_imo(client, years):
    rows = []
    for y in years:
        url = "https://www.imo-official.org/results/individual/year/%d/" % y
        try:
            html = fetch(client, url)
        except Exception as e:
            log("IMO %d: FAILED %s: %s" % (y, type(e).__name__, e))
            continue
        got = _scan_medal_table(rows, html, "IMO", y, url,
                                name_keys=["contestant", "name"],
                                award_keys=["award"],
                                country_keys=["country"],
                                rank_keys=["rank"])
        if got:
            log("IMO %d: %d rows" % (y, got))
        else:
            log("IMO %d: no result table found" % y)
            probe_dump("imo", y, html)
    return rows


def collect_ioi(client, years):
    rows = []
    root = "https://stats.ioinformatics.org"
    for y in years:
        results_url = "%s/results/%d" % (root, y)
        html2 = None
        try:
            html2 = fetch(client, results_url)
        except Exception:
            # fall back: discover the results link from the year page (root-relative)
            try:
                year_html = fetch(client, "%s/olympiads/%d" % (root, y))
                soup = BeautifulSoup(year_html, "lxml")
                link = None
                for a in soup.find_all("a", href=True):
                    label = a.get_text(" ", strip=True).lower()
                    if "result" in label or "result" in a["href"].lower():
                        link = a["href"]
                        break
                if link:
                    results_url = str(httpx.URL(root + "/").join(link))
                    html2 = fetch(client, results_url)
            except Exception as e:
                log("IOI %d: FAILED %s: %s" % (y, type(e).__name__, e))
                continue
        if html2 is None:
            log("IOI %d: no results page found" % y)
            continue
        got = _scan_medal_table(rows, html2, "IOI", y, results_url,
                                name_keys=["contestant", "name"],
                                award_keys=["award", "medal"],
                                country_keys=["country", "member"],
                                rank_keys=["rank"])
        if got:
            log("IOI %d: %d rows (%s)" % (y, got, results_url))
        else:
            log("IOI %d: no results table at %s" % (y, results_url))
            probe_dump("ioi_results", y, html2)
    return rows


def collect_ipho(client, years):
    rows = []
    for y in years:
        url = "https://ipho-unofficial.org/timeline/%d/individual" % y
        try:
            html = fetch(client, url)
        except Exception as e:
            log("IPhO %d: FAILED %s: %s" % (y, type(e).__name__, e))
            continue
        got = _scan_medal_table(rows, html, "IPhO", y, url,
                                name_keys=["name", "contestant"],
                                award_keys=["award", "medal"],
                                country_keys=["country"],
                                rank_keys=["rank"])
        if got:
            log("IPhO %d: %d rows" % (y, got))
        else:
            log("IPhO %d: no result table found" % y)
            probe_dump("ipho", y, html)
    return rows


def collect_usaco(client, years):
    rows = []
    for y in years:
        yy = "%02d" % (y % 100)
        url = "https://usaco.org/index.php?page=finalists%s" % yy
        try:
            html = fetch(client, url)
        except Exception as e:
            log("USACO %d: FAILED %s: %s" % (y, type(e).__name__, e))
            continue
        soup = BeautifulSoup(html, "lxml")
        emitted = 0
        for table in soup.find_all("table"):
            headers, body = parse_table(table)
            if DEBUG_TABLES:
                log("  [USACO %d] table headers: %s" % (y, headers[:10]))
            name_i = find_col_any(headers, ["name"])
            grad_i = find_col_any(headers, ["grad"])
            school_i = find_col_any(headers, ["school"])
            state_i = find_col_any(headers, ["state"])
            if name_i is None or grad_i is None:
                continue
            division = "camp"
            for i, sib in enumerate(table.previous_siblings):
                if i >= 8:
                    break
                txt = clean_ws(sib.get_text(" ")) if getattr(sib, "get_text", None) else ""
                if not txt:
                    continue
                if len(txt) <= 80:  # nearest heading-ish text decides the division
                    if "egoi" in txt.lower():
                        division = "EGOI"
                    break
            table_rows = 0
            for cells in body:
                if len(cells) <= name_i:
                    continue
                name = cells[name_i]
                if not name or name.lower() == "name" or len(name.split()) < 2:
                    continue
                school = cells[school_i] if school_i is not None and school_i < len(cells) else ""
                state = cells[state_i] if state_i is not None and state_i < len(cells) else ""
                school_full = ", ".join(x for x in (school, state) if x)
                r = row_result("USACO", y, name, "Finalist", country="USA",
                               school=school_full, division=division, url=url)
                if r:
                    rows.append(r)
                    table_rows += 1
            if table_rows:
                log("USACO %d: %d rows (division=%s)" % (y, table_rows, division))
                emitted += table_rows
        if not emitted:
            log("USACO %d: no finalist tables found" % y)
            probe_dump("usaco", y, html)
    return rows


USAPHO_MEMBER_RE = re.compile(
    r"(?m)^([A-Z][A-Za-z'\u2019\- .]{2,50})\n"
    r"(?:(?:Freshman|Sophomore|Junior|Senior)\n)?"
    r"([A-Za-z0-9 ./&'\u2019\-()]{2,80})\n"
    r"([A-Za-z .'\-]+,\s*[A-Z]{2})\s*$")

USAPHO_MEMBER_ONE_LINE_RE = re.compile(
    r"(?m)^([A-Z][A-Za-z'\u2019\- .]{2,50})\n"
    r"(?:(?:Freshman|Sophomore|Junior|Senior)\n)?"
    r"([A-Za-z0-9 ./&'\u2019\-(),]{2,95},\s*[A-Za-z .'\-]+,\s*[A-Z]{2})\s*$")

# Old AAPT layout (2015-2019): Name / [Traveling Team] / City, ST / School / Teacher:
USAPHO_MEMBER_OLD_RE = re.compile(
    r"(?m)^([A-Z][A-Za-z'\u2019\- .]{2,50})\n"
    r"(?:Traveling Team\n)?"
    r"([A-Za-z .'\-]+,\s*[A-Z]{2})\n"
    r"([A-Za-z0-9 ./&'\u2019\-()]{2,80})\n"
    r"Teacher:")


def _usapho_page_text(html):
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text("\n")
    return "\n".join(ln.strip() for ln in text.split("\n") if ln.strip())


def _usapho_emit(rows, name, school, year, url, seen):
    if not name or name.lower() in seen or len(name.split()) < 2:
        return 0
    if re.search(r"\bteam\b|\bcoach|\bmeet\b", name, re.I):
        return 0  # heading/nav fragments like "Meet the Team"
    seen.add(name.lower())
    r = row_result("USAPhO", year, name, "U.S. Physics Team", country="USA",
                   school=school, url=url)
    if r:
        rows.append(r)
        return 1
    return 0


def _usapho_parse(rows, html, year, url):
    """Roster text comes in two layouts:
    old (2015-2019): Name / [Traveling Team] / City, ST / School / Teacher:
    new (2022+):     Name / [grade] / School / City, ST  (or School, City, ST)"""
    count = 0
    seen = set()
    page = _usapho_page_text(html)
    for m in USAPHO_MEMBER_OLD_RE.finditer(page):
        count += _usapho_emit(rows, clean_ws(m.group(1)),
                              ", ".join(x for x in (clean_ws(m.group(3)),
                                                    clean_ws(m.group(2))) if x),
                              year, url, seen)
    for m in USAPHO_MEMBER_RE.finditer(page):
        count += _usapho_emit(rows, clean_ws(m.group(1)),
                              ", ".join(x for x in (clean_ws(m.group(2)),
                                                    clean_ws(m.group(3))) if x),
                              year, url, seen)
    for m in USAPHO_MEMBER_ONE_LINE_RE.finditer(page):
        count += _usapho_emit(rows, clean_ws(m.group(1)), clean_ws(m.group(2)),
                              year, url, seen)
    return count


WAYBACK_CACHE = TMP_DIR / "wayback_cache"


def _usapho_cdx_captures(client, path, year):
    """All 200 text/html captures of an AAPT path during the given year, via CDX
    (results cached locally to stay polite with archive.org)."""
    WAYBACK_CACHE.mkdir(exist_ok=True)
    cache_path = WAYBACK_CACHE / ("cdx_%s__%d.json"
                                  % (re.sub(r"[^A-Za-z0-9]+", "_", path), year))
    if cache_path.exists():
        try:
            return json.loads(cache_path.read_text())
        except Exception:
            pass
    api = ("https://web.archive.org/cdx/search/cdx?url=aapt.org/%s"
           "&output=json&from=%d0101&to=%d1231"
           "&filter=statuscode:200&filter=mimetype:text/html" % (path, year, year))
    try:
        recs = client.get(api, timeout=20).json()
    except Exception:
        return []
    if not isinstance(recs, list) or len(recs) < 2:
        return []
    out = []
    for rec in recs[1:]:
        try:
            out.append((rec[1][:8], rec[2]))
        except (IndexError, TypeError):
            continue
    cache_path.write_text(json.dumps(out))
    return out


def _wayback_fetch_polite(client, snap_url, cache_key, tries=2):
    """Fetch a wayback id_ snapshot with local caching and bot-block backoff."""
    WAYBACK_CACHE.mkdir(exist_ok=True)
    cache_path = WAYBACK_CACHE / (cache_key + ".html")
    if cache_path.exists():
        cached = cache_path.read_text()
        if len(cached) > 1000 and "suspected abusive bot" not in cached:
            return cached
    for attempt in range(tries):
        try:
            html = client.get(snap_url).text
        except Exception:
            time.sleep(10)
            continue
        if "suspected abusive bot" in html or "has been blocked" in html:
            time.sleep(12 + 12 * attempt)
            continue
        if len(html) < 1000:
            time.sleep(3)
            continue
        cache_path.write_text(html)
        return html
    return None


def collect_usapho(client, years):
    """U.S. Physics Team rosters. AAPT keeps only the current season live, and the
    roster page name changed over the years, so past years fall back to Wayback
    snapshots of the known per-year page names (live-first for each candidate)."""
    rows = []
    for y in years:
        if y == 2020:
            log("USAPhO 2020: no roster page existed that year (COVID) - skipped")
            continue
        if y <= 2019:
            candidates = ["physicsteam/%d/team.cfm" % y]
        elif y == 2021:
            candidates = ["physicsteam/2021/2021_physics_team.cfm"]
        elif y == 2022:
            candidates = ["physicsteam/2022/Physics_team_members_2022.cfm"]
        elif y == 2023:
            candidates = ["physicsteam/2023/physics_team_2023.cfm"]
        elif y == 2024:
            candidates = ["physicsteam/2024/2024_physics_team.cfm"]
        else:  # 2025, 2026 use the standard team page
            candidates = ["physicsteam/%d/team.cfm" % y]
        live_url = "https://www.aapt.org/%s" % candidates[0]
        html = None
        try:
            html = fetch(client, live_url)
        except Exception as e:
            log("USAPhO %d: live page FAILED %s: %s" % (y, type(e).__name__, e))
        n = 0
        if html is not None:
            text = BeautifulSoup(html, "lxml").get_text(" ")
            if "File not found" in text or "Error Occurred" in text:
                log("USAPhO %d: live page is a CMS error" % y)
            else:
                n = _usapho_parse(rows, html, y, live_url)
        if n:
            log("USAPhO %d: %d team members (live)" % (y, n))
            if n < 10:
                probe_dump("usapho_partial", y, html)
            continue
        for path in candidates:
            captures = _usapho_cdx_captures(client, path, y)
            time.sleep(2)
            if not captures:
                continue
            late = [c for c in captures if c[0][4:6] >= "06"] or captures
            ts, orig = late[-1]
            snap_url = "https://web.archive.org/web/%sid_/%s" % (ts, orig)
            cache_key = re.sub(r"[^A-Za-z0-9]+", "_", path) + "__" + ts
            snap_html = _wayback_fetch_polite(client, snap_url, cache_key)
            if snap_html is None:
                continue
            n = _usapho_parse(rows, snap_html, y, snap_url)
            if n:
                log("USAPhO %d: %d team members (wayback %s, %s)" % (y, n, path, ts))
                if n < 10:
                    probe_dump("usapho_partial", y, snap_html)
                break
            time.sleep(3)
        if not n:
            log("USAPhO %d: roster not found (live or wayback)" % y)
    return rows


def _icpc_row_award(tr):
    parts = list(tr.get("class") or [])
    for c in tr.find_all(["td", "th"]):
        parts.extend(c.get("class") or [])
    class_text = " ".join(parts).lower()
    for medal in ("gold", "silver", "bronze"):
        if medal in class_text:
            return medal
    for img in tr.find_all("img"):
        m = norm_award(clean_ws(img.get("alt") or ""))
        if m in ("gold", "silver", "bronze"):
            return m
    text = tr.get_text(" ").lower()
    for medal in ("gold", "silver", "bronze"):
        if re.search(r"\b%s\b" % medal, text):
            return medal
    return ""


def _icpc_row_members(tr):
    href_keys = ("person", "profile", "people", "competitor", "member", "user")
    out = []
    for a in tr.find_all("a", href=True):
        href = a["href"].lower()
        text = cell_text(a)
        if not text or len(text) > 60:
            continue
        if any(k in href for k in href_keys):
            out.append(text)
    if not out:
        for a in tr.find_all("a", href=True):
            text = cell_text(a)
            if text and len(text) <= 40 and " " in text.strip():
                out.append(text)
    seen = set()
    res = []
    for t in out:
        if t not in seen:
            seen.add(t)
            res.append(t)
    return res


def collect_icpc(client, years):
    rows = []
    for y in years:
        url = "https://cphof.org/standings/icpc/%d" % y
        try:
            html = fetch(client, url)
        except Exception as e:
            log("ICPC %d: FAILED %s: %s" % (y, type(e).__name__, e))
            continue
        soup = BeautifulSoup(html, "lxml")
        emitted = 0
        for table in soup.find_all("table"):
            headers, body = parse_table(table)
            if DEBUG_TABLES:
                log("  [ICPC %d] table headers: %s" % (y, headers[:12]))
            uni_i = find_col_any(headers, ["university", "institution", "school"])
            if uni_i is None:
                uni_i = find_col(headers, "team")  # cphof team names are university names
            country_i = find_col_any(headers, ["country"])
            rank_i = find_col_any(headers, ["rank", "#"])
            trs = [tr for tr in table.find_all("tr") if tr.find_all("td")]
            for tr, cells in zip(trs, body):
                award = _icpc_row_award(tr)
                if not award:
                    continue
                members = _icpc_row_members(tr)
                if not members:
                    continue
                uni = cells[uni_i] if uni_i is not None and uni_i < len(cells) else ""
                country = cells[country_i] if country_i is not None and country_i < len(cells) else ""
                rank = cells[rank_i] if rank_i is not None and rank_i < len(cells) else ""
                for m in members:
                    r = row_result("ICPC", y, m, award, country=country,
                                   school=uni, rank=rank, url=url)
                    if r:
                        rows.append(r)
                        emitted += 1
            if emitted:
                break
        if emitted:
            log("ICPC %d: %d member rows" % (y, emitted))
        else:
            log("ICPC %d: no medal rows found" % y)
            probe_dump("icpc", y, html)
    return rows


AOPS_STOP_HEADING = re.compile(
    r"(see also|external link|reference|sources?|navigation|footnote)", re.I)


def split_name_school(t):
    m = re.match(r"^(.+?)\s+[\u2014\u2013]\s+(.+)$", t)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    m = re.match(r"^(.+?)\s*\(([^()]*)\)\s*$", t)
    if m and 0 < len(m.group(1)) <= 40:
        school = m.group(2).strip()
        if school.isdigit():
            school = ""
        return m.group(1).strip(), school
    return t, ""


def collect_aops(client, page_name, competition, min_year):
    """Parse the USAMO historical results layout: h2 award sections, each containing
    a list of year-labeled items whose nested list holds the names."""
    url = "https://artofproblemsolving.com/wiki/index.php/%s" % page_name
    try:
        html = fetch(client, url)
    except Exception as e:
        log("%s: FAILED %s: %s" % (competition, type(e).__name__, e))
        return []
    if "no text in this page" in html or "does not exist" in html:
        log("%s: page not found (%s)" % (competition, url))
        return []
    soup = BeautifulSoup(html, "lxml")
    rows = []
    for h2 in soup.find_all("h2"):
        heading = clean_ws(h2.get_text(" "))
        if AOPS_STOP_HEADING.search(heading):
            continue
        award = norm_award(heading)
        if not award:
            continue
        for sib in h2.find_next_siblings():
            if sib.name == "h2":
                break
            if sib.name != "ul":
                continue
            for li in sib.find_all("li", recursive=False):
                m = re.search(r"((?:19|20)\d{2})", clean_ws(li.get_text(" "))[:12])
                if not m:
                    continue
                year = int(m.group(1))
                if year < min_year:
                    continue
                nested = li.find("ul")
                if nested is None:
                    continue  # e.g. "2024: None"
                for name_li in nested.find_all("li"):
                    nm = clean_ws(name_li.get_text(" "))
                    if not nm or len(nm) > 60:
                        continue
                    name, school = split_name_school(nm)
                    r = row_result(competition, year, name, award,
                                   country="USA", school=school, url=url)
                    if r:
                        rows.append(r)
    if rows:
        yrs = sorted({r["year"] for r in rows})
        log("%s: %d rows, years %d-%d (%d years covered)"
            % (competition, len(rows), yrs[0], yrs[-1], len(yrs)))
    else:
        log("%s: no year sections parsed" % competition)
        probe_dump("aops_" + competition.lower(), 0, html)
    return rows


# ---------------------------------------------------------------- aggregation

US_ONLY = {"USACO", "USAMO", "USAPhO"}


def aggregate(raw_rows):
    people = {}
    for r in raw_rows:
        key = norm_name(r["name"])
        if not key:
            continue
        p = people.get(key)
        if p is None:
            p = people[key] = {
                "key": key, "display": Counter(), "results": {},
                "countries": set(), "schools": set(),
            }
        p["display"][r["name"]] += 1
        sig = (r["competition"], r["year"], r["award"] or r["award_raw"] or "participant")
        if sig not in p["results"]:
            p["results"][sig] = {
                "competition": r["competition"], "year": r["year"], "award": r["award"],
                "award_raw": r["award_raw"], "country": r["country"],
                "school": r["school"], "division": r["division"], "rank": r["rank"],
            }
        if r["country"]:
            p["countries"].add(r["country"])
        if r["school"]:
            p["schools"].add(r["school"])
    seeds = []
    for key, p in people.items():
        results = sorted(p["results"].values(), key=lambda r: (r["year"], r["competition"]))
        best_award = max(results, key=lambda r: AWARD_RANK.get(r["award"], 0))["award"]
        us = (any(is_us(c) for c in p["countries"])
              or any(r["competition"] in US_ONLY for r in results))
        if not us and AWARD_RANK.get(best_award, 0) <= 0:
            continue  # non-US, unmedaled: not a seed
        if us:
            tier = "A"
        elif AWARD_RANK.get(best_award, 0) >= AWARD_RANK["gold"]:
            tier = "B"
        else:
            tier = "C"
        seeds.append({
            "name": p["display"].most_common(1)[0][0],
            "key": key,
            "tier": tier,
            "us_affiliated": us,
            "best_award": best_award,
            "competitions": sorted({r["competition"] for r in results}),
            "years": sorted({r["year"] for r in results}),
            "countries": sorted(p["countries"]),
            "schools": sorted(p["schools"])[:8],
            "results": results,
            "db_match": None,
            "db_fuzzy": [],
        })
    seeds.sort(key=lambda s: (s["tier"], -AWARD_RANK.get(s["best_award"], 0), s["key"]))
    return seeds


def annotate_matches(seeds, builders_path):
    data = json.loads(builders_path.read_text())
    if isinstance(data, dict):
        data = data.get("rows") or data.get("data") or []
    by_key = {}
    for b in data:
        n = b.get("name") if isinstance(b, dict) else b
        k = norm_name(n or "")
        if k and k not in by_key:
            by_key[k] = n
    token_index = defaultdict(set)
    for k in by_key:
        for w in set(k.split()):
            if len(w) >= 4:
                token_index[w].add(k)
    exact = fuzzy = 0
    for s in seeds:
        if s["key"] in by_key:
            s["db_match"] = by_key[s["key"]]
            exact += 1
            continue
        if s["tier"] in ("A", "B"):
            cands = set()
            for w in set(s["key"].split()):
                if len(w) >= 4:
                    cands |= token_index.get(w, set())
            scored = []
            for c in sorted(cands):
                ratio = SequenceMatcher(None, s["key"], c).ratio()
                if ratio >= 0.88:
                    scored.append((ratio, by_key[c]))
            scored.sort(reverse=True)
            if scored:
                s["db_fuzzy"] = [n for _, n in scored[:3]]
                fuzzy += 1
    log("cross-match: %d exact, %d fuzzy (of %d seeds)" % (exact, fuzzy, len(seeds)))


# ---------------------------------------------------------------- output

def write_csv(seeds, path):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "tier", "best_award", "us", "competitions", "years",
                    "countries", "schools", "results", "db_match", "db_fuzzy"])
        for s in seeds:
            res = "; ".join(
                "%s %d %s" % (r["competition"], r["year"], (r["award"] or r["award_raw"] or "?"))
                for r in s["results"][:8])
            if len(s["results"]) > 8:
                res += "; +%d more" % (len(s["results"]) - 8)
            w.writerow([
                s["name"], s["tier"], s["best_award"],
                "yes" if s["us_affiliated"] else "no",
                "; ".join(s["competitions"]),
                ", ".join(str(y) for y in s["years"]),
                "; ".join(s["countries"]),
                " | ".join(s["schools"]),
                res,
                s["db_match"] or "",
                "; ".join(s["db_fuzzy"]),
            ])


def print_summary(raw_rows, seeds):
    log("")
    log("RAW RESULT ROWS: %d" % len(raw_rows))
    for comp, n in sorted(Counter(r["competition"] for r in raw_rows).items()):
        yrs = sorted({r["year"] for r in raw_rows if r["competition"] == comp})
        awards = Counter((r["award"] or "none") for r in raw_rows if r["competition"] == comp)
        span = "%d-%d (%d yrs)" % (yrs[0], yrs[-1], len(yrs)) if yrs else "none"
        log("  %-6s %5d rows, %s" % (comp, n, span))
        log("      awards: %s" % dict(awards))
    tiers = Counter(s["tier"] for s in seeds)
    log("SEEDS: %d  (A us-pipeline=%d, B intl-gold=%d, C intl-medal=%d)"
        % (len(seeds), tiers.get("A", 0), tiers.get("B", 0), tiers.get("C", 0)))
    log("already-in-db (exact name match): %d" % sum(1 for s in seeds if s["db_match"]))


def parse_years(spec):
    years = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-")
            years.extend(range(int(a), int(b) + 1))
        elif part:
            years.append(int(part))
    return sorted(set(years))


def main():
    global SLEEP, DEBUG_TABLES
    ap = argparse.ArgumentParser(description="Olympiad seed-list collector (prototype)")
    ap.add_argument("--years", default=None,
                    help="e.g. 2019 or 2015-2026 (default: 2015..current year)")
    ap.add_argument("--sources", default="all",
                    help="comma list of: imo,ioi,ipho,usaco,icpc,usamo,usapho")
    ap.add_argument("--builders", default=None,
                    help="path to JSON list of existing builder names (cross-matching)")
    ap.add_argument("--sleep", type=float, default=0.35)
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--out", default=str(OUT_DIR))
    ap.add_argument("--no-collect", action="store_true",
                    help="load raw results from --out instead of scraping")
    ap.add_argument("--probe", action="store_true",
                    help="log table headers for every page (debugging)")
    args = ap.parse_args()

    SLEEP = args.sleep
    DEBUG_TABLES = args.probe
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(exist_ok=True)

    today = datetime.date.today().year
    years = parse_years(args.years) if args.years else list(range(DEFAULT_MIN_YEAR, today + 1))
    sources = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
    if sources == ["all"]:
        sources = ["imo", "ioi", "ipho", "usaco", "icpc", "usamo", "usapho"]
    log("years: %s" % ("2015..%d (%d)" % (today, len(years)) if not args.years else str(years)))
    log("sources: %s" % ", ".join(sources))

    raw_path = out / "olympiad_raw_results.json"
    raw_rows = []
    if args.no_collect:
        raw_rows = json.loads(raw_path.read_text())
        log("loaded %d raw rows from %s" % (len(raw_rows), raw_path))
    else:
        client = httpx.Client(headers=HEADERS, timeout=args.timeout, follow_redirects=True)
        collectors = {
            "imo": lambda c: collect_imo(c, years),
            "ioi": lambda c: collect_ioi(c, years),
            "ipho": lambda c: collect_ipho(c, years),
            "usaco": lambda c: collect_usaco(c, years),
            "icpc": lambda c: collect_icpc(c, years),
            "usamo": lambda c: collect_aops(c, "USAMO_historical_results", "USAMO", min(years)),
            "usapho": lambda c: collect_usapho(c, years),
        }
        for s in sources:
            if s not in collectors:
                log("unknown source: %s" % s)
                continue
            t0 = time.time()
            log("=== %s ===" % s)
            try:
                raw_rows.extend(collectors[s](client))
            except Exception as e:
                log("%s: collector crashed: %s: %s" % (s, type(e).__name__, e))
            log("=== %s done in %.1fs ===" % (s, time.time() - t0))
        client.close()
        raw_path.write_text(json.dumps(raw_rows, indent=1, ensure_ascii=False))
        log("wrote %d raw rows to %s" % (len(raw_rows), raw_path))

    seeds = aggregate(raw_rows)
    if args.builders:
        annotate_matches(seeds, Path(args.builders))

    seeds_path = out / "olympiad_seeds.json"
    seeds_path.write_text(json.dumps(seeds, indent=1, ensure_ascii=False))
    csv_path = out / "olympiad_seeds.csv"
    write_csv(seeds, csv_path)
    print_summary(raw_rows, seeds)
    (out / "olympiad_collect_report.txt").write_text("\n".join(LOG) + "\n")
    log("wrote %s" % seeds_path)
    log("wrote %s" % csv_path)
    log("wrote %s" % (out / "olympiad_collect_report.txt"))


if __name__ == "__main__":
    main()

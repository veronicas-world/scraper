"""Score OpenAlex identity proposals for tracked people. Pure, offline, no I/O.

Inputs are a known person's stored evidence and one bounded OpenAlex candidate
(author record, at most ~25 works with IDs and years only, affiliations with
ROR IDs, co-authors). Output is a compact, reversible proposal with itemized
evidence and a decision: ``auto_link``, ``needs_review`` or ``reject``.

Hard rules encoded here:
- Never overwrite an existing identifier. A different existing OpenAlex ID is
  a conflict (reject, not actionable); the same ID is a no-op (already_linked).
- Name plus institution alone is never auto_link.
- Auto-link needs strong corroboration: an ORCID match, a stored work/DOI in
  the candidate's works, or co-author overlap + matching ROR institution +
  a plausible date window.
- Common-name and transliteration cases always degrade to needs_review.
- Olympiad-cohort proposals need two independent corroborations to auto-link.
- Auto-linking is gated: ``auto_link_enabled`` defaults False so would-be
  auto-links are reported for the measurement pilot but stay needs_review
  in effect until the false-match rate is measured and linking is enabled.

Missing data is unknown, never negative evidence.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

SCORER_VERSION = 1
METHOD = "openalex_identity_scorer"

# Decision thresholds. The sanctioned auto-link ROUTES (ORCID, stored work,
# co-author+institution+date, or two independent olympiad corroborations) are
# the real gate; the score floor of 60 is the weakest complete route's total
# (name 10 + co-author 25 + ROR institution 20 + date window 10 = 65).
AUTO_LINK_SCORE = 60
REVIEW_SCORE = 30

# Evidence point values. Only ORCID/WORK/COAUTH+INST+DATE combinations can
# reach the auto-link threshold; name/institution/context points alone cannot.
POINTS = {
    "ORCID": 100,      # exact ORCID match
    "WORK": 80,        # stored DOI/OpenAlex work appears in candidate works
    "COAUTH": 25,      # per shared identified co-author, capped at 2
    "INST_ROR": 20,    # ROR-normalized institution overlap
    "DATE_OK": 10,     # plausible activity date window
    "NAME_EXACT": 10,  # exact normalized name
    "NAME_NORM": 5,    # accent/case/punctuation variant
    "ICPC_INST": 30,   # official ICPC roster supplies the institution (olympiad)
    "OLY_COUNTRY": 10,  # earliest candidate affiliation country matches (context)
    "OLY_DATE": 10,    # medal-to-publication/university window plausible (context)
    "SECTOR": 0,       # sector/topic similarity is context, never identity proof
    "INST_NAME": 0,    # name-only institution match is weak context
}
COAUTH_CAP = 2

# Flags that cap any proposal at needs_review.
REVIEW_FLAGS = {"NAME_COMMON", "NAME_TRANS", "NAME_VARIANT"}

_DOI_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/)?", re.I)
_OA_RE = re.compile(r"^(?:https?://openalex\.org/)?([AVWISCFP]\d+)/?$", re.I)
_ORCID_RE = re.compile(r"^(?:https?://orcid\.org/)?(\d{4}-\d{4}-\d{4}-\d{3}[\dX])/?$", re.I)


def _norm_openalex(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    m = _OA_RE.match(value.strip())
    return m.group(1).upper() if m else None


def _norm_orcid(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    m = _ORCID_RE.match(value.strip())
    return m.group(1).upper() if m else None


def _norm_doi(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    doi = _DOI_RE.sub("", value.strip()).lower()
    return doi if doi.startswith("10.") and "/" in doi else None


def _norm_name(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    name = unicodedata.normalize("NFKD", value)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", name.lower()).split())


def _name_tokens(value: str) -> list[str]:
    return [t for t in _norm_name(value).split() if t]


def _name_match(person_name: str, candidate_name: str) -> str:
    """exact | norm | variant | translit | none."""
    if not person_name or not candidate_name:
        return "none"
    if person_name.strip().lower() == candidate_name.strip().lower():
        return "exact"
    p_norm, c_norm = _norm_name(person_name), _norm_name(candidate_name)
    if p_norm and p_norm == c_norm:
        return "norm"
    p_tok, c_tok = _name_tokens(person_name), _name_tokens(candidate_name)
    if p_tok and c_tok and p_tok[0][0] == c_tok[0][0]:
        # Same given initial and an equal or near-equal family name: possible
        # transliteration or spelling variant. Never strong enough; always
        # degrades to review. Completely different names are "none".
        if p_tok[-1] == c_tok[-1] or _one_edit(p_tok[-1], c_tok[-1]):
            non_ascii = any(ord(c) > 127 for c in person_name + candidate_name)
            return "translit" if non_ascii else "variant"
    return "none"


def _one_edit(a: str, b: str) -> bool:
    """True when two short tokens differ by at most one insertion,
    deletion or substitution (a transliteration/typo heuristic)."""
    if abs(len(a) - len(b)) > 1 or not a or not b:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    i = j = 0
    edits = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            edits += 1
            j += 1
    return edits + (len(b) - j) <= 1


def _year(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None
    return year if 1900 <= year <= 2100 else None


def _years(rows: Any, keys=("year", "publication_year")) -> list[int]:
    result = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        for key in keys:
            year = _year(row.get(key))
            if year:
                result.append(year)
                break
    return result


def _person_work_keys(person: dict) -> tuple[set[str], set[str]]:
    """(normalized DOIs, normalized OpenAlex work IDs) from stored evidence."""
    dois, works = set(), set()
    for work in person.get("works") or []:
        if not isinstance(work, dict):
            continue
        doi = _norm_doi(work.get("doi"))
        wid = _norm_openalex(work.get("openalex_work_id") or work.get("work_id"))
        if doi:
            dois.add(doi)
        if wid and wid.startswith("W"):
            works.add(wid)
    return dois, works


def _candidate_works(candidate: dict) -> list[dict]:
    works = candidate.get("works") or []
    return [w for w in works if isinstance(w, dict)][:25]


def _candidate_rors(candidate: dict) -> set[str]:
    rors = set()
    for aff in candidate.get("affiliations") or []:
        if isinstance(aff, dict):
            ror = aff.get("ror_id") or aff.get("ror")
            if isinstance(ror, str) and ror.strip():
                rors.add(ror.strip().rsplit("/", 1)[-1])
    for work in _candidate_works(candidate):
        for auth in work.get("authorships") or []:
            if not isinstance(auth, dict):
                continue
            for inst in auth.get("institutions") or []:
                if isinstance(inst, dict):
                    ror = inst.get("ror_id") or inst.get("ror")
                    if isinstance(ror, str) and ror.strip():
                        rors.add(ror.strip().rsplit("/", 1)[-1])
    return rors


def _person_rors(person: dict) -> set[str]:
    rors = set()
    sources = list(person.get("affiliations") or [])
    icpc = person.get("icpc_roster")
    if isinstance(icpc, dict):
        sources.append(icpc)  # official roster supplies the institution
    for aff in sources:
        if isinstance(aff, dict):
            ror = aff.get("ror_id") or aff.get("ror")
            if isinstance(ror, str) and ror.strip():
                rors.add(ror.strip().rsplit("/", 1)[-1])
    return rors


def _coauthor_ids(rows: Any) -> set[str]:
    ids = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        oa = _norm_openalex(row.get("openalex_author_id") or row.get("id"))
        orcid = _norm_orcid(row.get("orcid"))
        if oa and oa.startswith("A"):
            ids.add("oa:" + oa)
        if orcid:
            ids.add("orcid:" + orcid)
    return ids


def _candidate_coauthors(candidate: dict) -> set[str]:
    ids = _coauthor_ids(candidate.get("coauthors"))
    for work in _candidate_works(candidate):
        ids |= _coauthor_ids(work.get("authorships"))
    return ids


def _date_window_ok(person: dict, candidate: dict) -> bool:
    p_years = _years(person.get("works"))
    for aff in person.get("affiliations") or []:
        if isinstance(aff, dict):
            p_years += [y for y in (_year(aff.get("start_year")), _year(aff.get("end_year"))) if y]
    oly = person.get("olympiad")
    if isinstance(oly, dict):
        year = _year(oly.get("year"))
        if year:
            p_years.append(year)
    c_years = _years(_candidate_works(candidate))
    if not p_years or not c_years:
        return False
    lo, hi = min(p_years) - 3, max(p_years) + 20
    return any(lo <= y <= hi for y in c_years)


def _olympiad_corroborations(person: dict, candidate: dict, shared_rors: set[str],
                             date_ok: bool, coauth: set[str]) -> list[str]:
    """Independent corroborations available to the olympiad cohort."""
    found = []
    oly = person.get("olympiad")
    if not isinstance(oly, dict):
        return found
    # Official ICPC roster independently supplies an institution, and it
    # matches the candidate by ROR.
    icpc = person.get("icpc_roster")
    if isinstance(icpc, dict) and shared_rors and (icpc.get("ror_id") or icpc.get("ror")):
        icpc_ror = str(icpc.get("ror_id") or icpc.get("ror")).rsplit("/", 1)[-1]
        if icpc_ror in shared_rors:
            found.append("ICPC_INST")
    if date_ok:
        found.append("OLY_DATE")
    country = (oly.get("country") or "").strip().upper()
    if country:
        earliest = candidate.get("earliest_affiliation_country") or candidate.get("country")
        if isinstance(earliest, str) and earliest.strip().upper() == country:
            found.append("OLY_COUNTRY")
    if coauth:
        found.append("COAUTH")
    return found


def score_proposal(known_person: dict, candidate: dict, context: dict | None = None,
                   *, auto_link_enabled: bool = False) -> dict:
    """Score one candidate for one person. Inputs are not mutated.

    ``context`` may carry ``same_name_candidates`` (count of other candidates
    sharing the normalized name; >1 marks a common-name case) and ``as_of``.
    Returns a full proposal dict; see ``compact_proposal`` for storage.
    """
    if not isinstance(known_person, dict) or not isinstance(candidate, dict):
        raise TypeError("known_person and candidate must be dicts")
    wrapped = candidate.get("candidate")
    if (any(key in candidate for key in ("schema", "subject_ref", "claims"))
            or candidate.get("kind") in ("published_name", "lab_membership", "competition_result")
            or (isinstance(wrapped, dict) and any(
                key in wrapped for key in ("schema", "subject_ref", "claims")))):
        return _claim_proposal(known_person, candidate, context)
    # The direct scorer accepts the same explicit OpenAlex envelope as the
    # source hook. Unknown/case-variant claim keys cannot be ignored on a
    # strong ORCID/work route merely because this caller bypassed the hook.
    author = candidate.get("author")
    author_id = _norm_openalex(author.get("id")) if isinstance(author, dict) else None
    if (set(candidate) - {"author", "works", "affiliations", "coauthors"}
            or not author_id or not re.fullmatch(r"A[0-9]{1,15}", author_id)
            or any(candidate.get(key) is not None and not isinstance(candidate[key], list)
                   for key in ("works", "affiliations", "coauthors"))):
        from scrapers.identity_claims import ClaimValidationError
        raise ClaimValidationError("invalid_candidate") from None
    person = copy.deepcopy(known_person)
    cand = copy.deepcopy(candidate)
    ctx = dict(context or {})
    author = cand.get("author") if isinstance(cand.get("author"), dict) else {}
    candidate_id = _norm_openalex(author.get("id")) or _norm_openalex(cand.get("id"))

    evidence: list[dict] = []  # {code, points, ref}
    flags: set[str] = set()

    def add(code: str, ref: Any = None, points: int | None = None):
        evidence.append({"code": code,
                         "points": POINTS.get(code, 0) if points is None else points,
                         "ref": ref})

    # Existing identifiers: never overwrite.
    existing = (_norm_openalex(person.get("openalex_author_id"))
                or _norm_openalex((person.get("identifiers") or {}).get("openalex")
                                  if isinstance(person.get("identifiers"), dict) else None))
    if existing:
        if candidate_id and existing == candidate_id:
            return _proposal(person, candidate_id, "already_linked", 0, evidence,
                             flags, auto_link_enabled,
                             conflict={"type": "same_identifier", "openalex_author_id": existing})
        return _proposal(person, candidate_id, "reject", 0, evidence, flags,
                         auto_link_enabled, actionable=False,
                         conflict={"type": "existing_identifier",
                                   "openalex_author_id": existing})

    # Name compatibility.
    person_name = str(person.get("name") or "")
    candidate_name = str(author.get("display_name") or cand.get("display_name") or "")
    match = _name_match(person_name, candidate_name)
    if match == "exact":
        add("NAME_EXACT")
    elif match == "norm":
        add("NAME_NORM")
    elif match in ("variant", "translit"):
        flags.add("NAME_TRANS" if match == "translit" else "NAME_VARIANT")
    if int(ctx.get("same_name_candidates") or 1) > 1:
        flags.add("NAME_COMMON")

    # Strong corroboration routes.
    person_orcid = _norm_orcid(person.get("orcid")) or _norm_orcid(
        (person.get("identifiers") or {}).get("orcid")
        if isinstance(person.get("identifiers"), dict) else None)
    candidate_orcid = _norm_orcid(author.get("orcid") or cand.get("orcid"))
    orcid_match = bool(person_orcid and candidate_orcid and person_orcid == candidate_orcid)
    if orcid_match:
        add("ORCID", person_orcid)

    p_dois, p_works = _person_work_keys(person)
    work_hit = None
    for work in _candidate_works(cand):
        c_doi = _norm_doi(work.get("doi"))
        c_wid = _norm_openalex(work.get("id") or work.get("openalex_work_id"))
        if c_doi and c_doi in p_dois:
            work_hit = "doi:" + c_doi
            break
        if c_wid and c_wid in p_works:
            work_hit = "work:" + c_wid
            break
    if work_hit:
        add("WORK", work_hit)

    coauth = _coauthor_ids(person.get("coauthors")) & _candidate_coauthors(cand)
    for ref in sorted(coauth)[:COAUTH_CAP]:
        add("COAUTH", ref)

    shared_rors = _person_rors(person) & _candidate_rors(cand)
    if shared_rors:
        add("INST_ROR", sorted(shared_rors)[0])
    elif person.get("affiliations") and (author.get("last_known_institutions")
                                         or cand.get("affiliations")):
        add("INST_NAME")  # weak context only, zero points

    date_ok = _date_window_ok(person, cand)
    if date_ok:
        add("DATE_OK")

    if person.get("olympiad"):
        for code in _olympiad_corroborations(person, cand, shared_rors, date_ok, coauth):
            add(code, person.get("olympiad", {}).get("competition") if code == "ICPC_INST" else None)

    score = sum(e["points"] for e in evidence)

    # Decision.
    if match == "none" and not (orcid_match or work_hit):
        decision = "reject"
    else:
        olympiad = isinstance(person.get("olympiad"), dict)
        if olympiad:
            independent = [e["code"] for e in evidence
                           if e["code"] in ("ICPC_INST", "OLY_DATE", "OLY_COUNTRY", "COAUTH",
                                            "ORCID", "WORK")]
            strong = orcid_match or work_hit or len(set(independent)) >= 2
        else:
            strong = orcid_match or work_hit or (coauth and shared_rors and date_ok)
        if strong and score >= AUTO_LINK_SCORE and not (flags & REVIEW_FLAGS):
            decision = "auto_link"
        elif (score >= REVIEW_SCORE or orcid_match or work_hit
              or flags & REVIEW_FLAGS
              # An olympiad-cohort proposal with any corroboration is always
              # reviewed, never silently rejected or auto-linked.
              or (olympiad and independent)):
            decision = "needs_review"
        else:
            decision = "reject"

    return _proposal(person, candidate_id, decision, score, evidence, flags,
                     auto_link_enabled)


def _claim_proposal(person: dict, candidate: dict, context: dict | None) -> dict:
    """A validated assertion can request review, never grant a link."""
    from scrapers.identity_claims import ClaimValidationError, validate_claim_candidate

    ctx = dict(context or {})
    as_of = ctx.get("as_of")
    if isinstance(as_of, str):
        try:
            as_of = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        except ValueError:
            raise ClaimValidationError("invalid_as_of") from None
    claim = validate_claim_candidate(candidate, as_of=as_of,
                                     approved_hosts=ctx.get("approved_hosts", ()))
    if not isinstance(person.get("name"), str):
        raise ClaimValidationError("invalid_candidate") from None
    match = _name_match(person["name"], claim["claims"]["name"])
    evidence = [{"code": "CLAIM_CITED", "points": 0, "ref": None}]
    flags = {"CLAIM_REVIEW_ONLY"}
    if match == "exact":
        evidence.append({"code": "NAME_EXACT", "points": 10, "ref": None})
    elif match == "norm":
        evidence.append({"code": "NAME_NORM", "points": 5, "ref": None})
    elif match in {"variant", "translit"}:
        flags.add("NAME_TRANS" if match == "translit" else "NAME_VARIANT")
    decision = "reject" if match == "none" else "needs_review"
    result = _proposal(person, None, decision, sum(e["points"] for e in evidence),
                       evidence, flags, False)
    result.update(
        method="identity_claim_review",
        auto_link_gate="claim_review_only",
        claim_kind=claim["kind"],
        candidate_subject_ref=claim["subject_ref"],
        claim_source=urlsplit(claim["evidence"]["url"]).hostname,
        claim_observed_at=claim["evidence"]["observed_at"],
        claim_hash=hashlib.sha256(json.dumps(
            claim, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest(),
    )
    return result


def _proposal(person: dict, candidate_id: str | None, decision: str, score: int,
              evidence: list[dict], flags: set[str], auto_link_enabled: bool,
              actionable: bool | None = None, conflict: dict | None = None) -> dict:
    gated = decision == "auto_link" and not auto_link_enabled
    result = {
        "version": SCORER_VERSION,
        "method": METHOD,
        "person_id": person.get("id") or person.get("person_id"),
        "candidate_openalex_id": candidate_id,
        "score": score,
        "decision": decision,
        "effective_action": "needs_review" if gated else decision,
        "auto_link_gate": "pilot_pending" if gated else None,
        "actionable": (decision in ("auto_link", "needs_review") if actionable is None
                       else actionable),
        "evidence": evidence,
        "flags": sorted(flags),
    }
    if conflict:
        result["conflict"] = conflict
        result["actionable"] = False
    return result


def compact_proposal(proposal: dict) -> dict:
    """Compact storage form: short keys, evidence as code+ID pairs (<1 KB target)."""
    return {
        "v": proposal["version"],
        "m": proposal["method"],
        "pid": proposal["person_id"],
        "aid": proposal["candidate_openalex_id"],
        "sc": proposal["score"],
        "d": proposal["decision"],
        "ea": proposal["effective_action"],
        "ev": [[e["code"], e["ref"]] for e in proposal["evidence"] if e["points"] > 0
               or e["code"] in ("INST_NAME", "SECTOR")],
        "fl": proposal["flags"],
        **({"ck": proposal["claim_kind"], "sub": proposal["candidate_subject_ref"],
            "src": proposal["claim_source"], "at": proposal["claim_observed_at"],
            "h": proposal["claim_hash"]}
           if "claim_kind" in proposal else {}),
        **({"cf": proposal["conflict"]["type"]} if proposal.get("conflict") else {}),
    }


def compact_json(proposal: dict) -> str:
    return json.dumps(compact_proposal(proposal), separators=(",", ":"),
                      ensure_ascii=True, sort_keys=True)

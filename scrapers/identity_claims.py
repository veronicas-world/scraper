"""Strict, offline validation of review-only public identity assertions.

Validation checks shape and provenance, not whether a name belongs to a tracked
person. Competition callers must supply genuine person rows, never team facts.
"""
from __future__ import annotations

import ipaddress
import html
import json
import re
import unicodedata
from datetime import datetime
from urllib.parse import quote, unquote, urlencode, urlsplit, urlunsplit

MAX_CLAIM_BYTES = 2048
_KEYS = {"schema", "kind", "subject_ref", "claims", "evidence"}
_ROLES = {"pi", "researcher", "postdoc", "graduate", "undergraduate", "staff",
          "visitor", "alumni", "member", "unknown"}
_AWARDS = {"gold", "silver", "bronze", "honorable_mention", "finalist", "participant"}
_COUNTRIES = frozenset("""
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL
BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV
CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD
GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM
IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK
LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW
MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR
PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS
ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY
UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
""".split())
_CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"
_FIXED_HOSTS = {
    "published_name": {"huggingface.co"},
    "ICPC": {"icpc.global", "www.icpc.global"},
    "IOI": {"stats.ioinformatics.org"},
    "IMO": {"imo-official.org", "www.imo-official.org"},
}
_CREDENTIAL = re.compile(
    r"(?:^|[^a-z0-9])(?:bearer|authorization|password|api[_ -]?key|"
    r"access[_ -]?token|token|secret|credentials?)(?=$|[^a-z0-9])|"
    r"(?:hf_|ghp_|github_pat_)[A-Za-z0-9_]{12,}|"
    r"(?:sk-|glpat-|xox[baprs]-)[A-Za-z0-9_-]{6,}|"
    r"AKIA[A-Z0-9]{16}|eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",
    re.I,
)
_UNSAFE = re.compile(
    r"[<>@;]|(?:[a-z][a-z0-9+.-]*://|//|mailto:|tel:|javascript:|data:)|"
    r"\b(?:www\.|linkedin\.com/|t\.me/)|"
    r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}/|"
    r"(?:\{\{|\}\}|\{%|%\}|\$\{)|"
    r"\b[\w.+-]+\s*(?:\(\s*at\s*\)|\[\s*at\s*\]|\bat\b)\s*"
    r"[\w.-]+(?:\s*(?:\(\s*dot\s*\)|\[\s*dot\s*\]|\bdot\b|\.)\s*[\w-]+)+",
    re.I,
)
_PHONE = re.compile(r"(?:\+?\d[\s()._/\-\u2010-\u2015]*){7,}")
_SECRET_URL = re.compile(
    r"(?:^|[?&#;/])(?:[^?&#;/]*[_-])?"
    r"(?:api[_-]?key|access[_-]?token|auth[_-]?token|token|key|secret|password|"
    r"auth|authorization|credential|email|phone|signature|sig|jwt|session|sessionid|sid|code|pwd|passwd|pass)"
    r"(?:[_-][^?&#;/=]*)?=", re.I,
)


class ClaimValidationError(ValueError):
    """A fixed code only, never the rejected value."""

    def __init__(self, code: str):
        self.code = code if code in {
            "invalid_candidate", "candidate_too_large", "invalid_as_of",
            "invalid_schema", "invalid_kind", "invalid_subject_ref",
            "invalid_claims", "unsafe_content", "invalid_evidence",
            "invalid_observed_at", "future_date", "invalid_year",
            "invalid_country_code", "invalid_ror", "invalid_arxiv_id",
            "unapproved_host", "invalid_approved_hosts", "icpc_person_claims_disabled",
        } else "invalid_candidate"
        super().__init__(self.code)


def _fail(code):
    raise ClaimValidationError(code) from None


def _canonical_size(value):
    try:
        size = len(json.dumps(value, ensure_ascii=False, sort_keys=True,
                              separators=(",", ":"), allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError, UnicodeError, RecursionError):
        _fail("invalid_candidate")
    if size > MAX_CLAIM_BYTES:
        _fail("candidate_too_large")


def _keys(value, required, optional=()):
    if type(value) is not dict or not required <= value.keys() or value.keys() - (required | set(optional)):
        _fail("invalid_claims")


def _text(value, limit, *, contact=True):
    if not isinstance(value, str) or not value or len(value) > limit:
        _fail("invalid_claims")
    text = _decoded(value, "unsafe_content").strip()
    if (not text or len(text) > limit or _UNSAFE.search(text) or _CREDENTIAL.search(text)
            or (contact and _PHONE.search(text))):
        _fail("unsafe_content")
    return text


def _decoded(value, code):
    """Inspect bounded nested encodings; do not leave an unchecked inner value."""
    text = value
    settled = False
    for _ in range(8):
        if any(unicodedata.category(char).startswith("C") or
               unicodedata.category(char) in {"Zl", "Zp"} for char in text):
            _fail(code)
        try:
            decoded = unquote(html.unescape(unicodedata.normalize("NFKC", text)), errors="strict")
        except UnicodeError:
            decoded = None
        if decoded is None:
            _fail(code)
        if decoded == text:
            settled = True
            break
        text = decoded
    if (not settled or "%" in text or any(unicodedata.category(char).startswith("C") or
                          unicodedata.category(char) in {"Zl", "Zp"} for char in text)):
        _fail(code)
    return text


def _ror(value):
    if not isinstance(value, str):
        _fail("invalid_ror")
    raw = value.removeprefix("https://ror.org/")
    if not re.fullmatch(r"0[0-9a-hjkmnp-tv-z]{6}[0-9]{2}", raw):
        _fail("invalid_ror")
    number = 0
    for char in raw[:7]:
        number = number * 32 + _CROCKFORD.index(char)
    if number == 0 or int(raw[-2:]) != 98 - (number * 100) % 97:
        _fail("invalid_ror")
    return raw


def _year(value, latest):
    if type(value) is not int or not 1900 <= value <= latest:
        _fail("invalid_year")
    return value


def _public_query(query, as_of, competition):
    """Only legacy official IMO numeric id/year queries are currently needed."""
    if not query:
        return ""
    if competition != "IMO":
        _fail("invalid_evidence")
    params = {}
    for pair in query.split("&"):
        key, separator, value = pair.partition("=")
        # Check original keys/values, not decoded aliases. No unknown, encoded,
        # duplicate, redirect or freeform argument can enter a saved claim.
        if not separator or key not in {"id", "year"} or key in params:
            _fail("invalid_evidence")
        if key == "id":
            if not re.fullmatch(r"[0-9]{1,9}", value) or int(value) == 0:
                _fail("invalid_evidence")
        elif not re.fullmatch(r"[0-9]{4}", value) or not 1959 <= int(value) <= as_of.year:
            _fail("invalid_evidence")
        params[key] = str(int(value))
    return urlencode(sorted(params.items()))


def _evidence(value, as_of, hosts, competition):
    if type(value) is not dict or set(value) != {"url", "observed_at"}:
        _fail("invalid_evidence")
    url, stamp = value["url"], value["observed_at"]
    if (not isinstance(url, str) or not 1 <= len(url) <= 256
            or any(char.isspace() or unicodedata.category(char).startswith("C") for char in url)
            or "\\" in url):
        _fail("invalid_evidence")
    parsed, host, port = None, None, None
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        parsed = None
    if (parsed is None or parsed.scheme != "https" or parsed.username or parsed.password
            or port not in (None, 443) or parsed.fragment or not host
            or not re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", host)
            or "." not in host or host.endswith((".local", ".internal"))
            or parsed.netloc.lower() not in {host, host + ":443"}):
        _fail("invalid_evidence")
    is_ip = True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        is_ip = False
    if is_ip:
        _fail("invalid_evidence")
    query = _public_query(parsed.query, as_of, competition)
    try:
        decoded = _decoded(url, "invalid_evidence")
    except (UnicodeError, ValueError):
        # ClaimValidationError already has a fixed code, but decoder errors
        # may contain a raw byte sequence. Raise outside the handler below.
        decoded = None
    if decoded is None:
        _fail("invalid_evidence")
    if (_SECRET_URL.search(decoded) or _CREDENTIAL.search(decoded)
            or any(char.isspace() for char in decoded)
            or any(char in decoded for char in '<>"\\@')):
        _fail("invalid_evidence")
    decoded_parts = urlsplit(decoded)
    if (decoded_parts.hostname != host or decoded_parts.query != parsed.query or decoded_parts.fragment or
            any(char in decoded_parts.path for char in ";=") or
            any(part in {".", ".."} for part in decoded_parts.path.split("/"))):
        _fail("invalid_evidence")
    url = urlunsplit(("https", host, quote(decoded_parts.path, safe="/-._~!$&'()*+,;=:"),
                      query, ""))
    if len(url) > 256:
        _fail("invalid_evidence")
    if host not in hosts:
        _fail("unapproved_host")
    if (not isinstance(stamp, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", stamp)):
        _fail("invalid_observed_at")
    try:
        observed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        _fail("invalid_observed_at")
    if observed > as_of:
        _fail("future_date")
    return {"url": url, "observed_at": observed.isoformat()}, observed


def validate_claim_candidate(candidate, *, as_of: datetime, approved_hosts: tuple = ()) -> dict:
    """Return a normalized copy of an exact, <=2048-byte identity_claim.v1.

    ``as_of`` must be aware UTC. Lab evidence requires caller-approved hosts;
    other kinds allow only their fixed official hosts.
    Only legacy IMO numeric id/year query arguments are accepted; current
    published-name, IOI and lab claims require query-free evidence URLs.
    No network, storage, membership inference, or identity linking occurs.
    """
    if not isinstance(as_of, datetime) or as_of.utcoffset() is None or as_of.utcoffset().total_seconds() != 0:
        _fail("invalid_as_of")
    if (type(approved_hosts) is not tuple or any(
            not isinstance(host, str) or not re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", host)
            or "." not in host for host in approved_hosts)):
        _fail("invalid_approved_hosts")
    if type(candidate) is not dict or set(candidate) != _KEYS:
        _fail("invalid_candidate")
    _canonical_size(candidate)
    if candidate["schema"] != "identity_claim.v1":
        _fail("invalid_schema")
    kind = candidate["kind"]
    if not isinstance(kind, str) or kind not in {"published_name", "competition_result", "lab_membership"}:
        _fail("invalid_kind")
    subject = candidate["subject_ref"]
    if not isinstance(subject, str):
        _fail("invalid_subject_ref")
    if _UNSAFE.search(subject) or _CREDENTIAL.search(subject):
        _fail("unsafe_content")
    claims = candidate["claims"]
    hosts = set()
    if kind == "published_name":
        if not re.fullmatch(r"hf_username:[A-Za-z0-9](?:[A-Za-z0-9_-]{0,94}[A-Za-z0-9])?", subject):
            _fail("invalid_subject_ref")
        _keys(claims, {"name", "arxiv_id"})
        hosts |= _FIXED_HOSTS[kind]
    elif kind == "lab_membership":
        hosts = set(approved_hosts)
        if not re.fullmatch(r"lab:[a-z0-9][a-z0-9_-]{0,99}", subject):
            _fail("invalid_subject_ref")
        _keys(claims, {"name", "institution_ror", "role", "is_current"}, {"start_year", "end_year"})
    else:
        match = re.fullmatch(r"result:(ICPC|IOI|IMO):([A-Za-z0-9][A-Za-z0-9_.:-]{0,99})", subject)
        if not match:
            _fail("invalid_subject_ref")
        _keys(claims, {"name", "competition", "year", "result_id"}, {"country_code", "award", "institution_ror"})
        if claims["competition"] != match[1] or claims["result_id"] != match[2]:
            _fail("invalid_subject_ref")
        if match[1] == "ICPC":
            _fail("icpc_person_claims_disabled")
        hosts |= _FIXED_HOSTS[match[1]]
    evidence, observed = _evidence(candidate["evidence"], as_of, hosts,
                                   claims.get("competition") if kind == "competition_result" else None)
    latest = min(observed.year, as_of.year)
    normalized = {"name": _text(claims["name"], 160)}
    if kind == "published_name":
        arxiv = claims["arxiv_id"]
        if not isinstance(arxiv, str) or not re.fullmatch(r"\d{4}\.\d{4,5}(?:v[1-9]\d{0,3})?", arxiv):
            _fail("invalid_arxiv_id")
        year, month = 2000 + int(arxiv[:2]), int(arxiv[2:4])
        serial = arxiv.split(".", 1)[1].split("v", 1)[0]
        if (not 1 <= month <= 12 or (year, month) < (2007, 4)
                or (year, month) > (observed.year, observed.month)
                or len(serial) != (4 if year < 2015 else 5)):
            _fail("invalid_arxiv_id")
        normalized["arxiv_id"] = arxiv
    elif kind == "lab_membership":
        normalized["institution_ror"] = _ror(claims["institution_ror"])
        if not isinstance(claims["role"], str) or claims["role"] not in _ROLES or type(claims["is_current"]) is not bool:
            _fail("invalid_claims")
        normalized.update(role=claims["role"], is_current=claims["is_current"])
        for key in ("start_year", "end_year"):
            if key in claims:
                normalized[key] = _year(claims[key], latest)
        if normalized.get("start_year", 1900) > normalized.get("end_year", latest):
            _fail("invalid_year")
    else:
        normalized.update(competition=claims["competition"], year=_year(claims["year"], latest),
                          result_id=claims["result_id"])
        if "country_code" in claims:
            if not isinstance(claims["country_code"], str) or claims["country_code"] not in _COUNTRIES:
                _fail("invalid_country_code")
            normalized["country_code"] = claims["country_code"]
        if "award" in claims:
            if not isinstance(claims["award"], str) or claims["award"] not in _AWARDS:
                _fail("invalid_claims")
            normalized["award"] = claims["award"]
        if "institution_ror" in claims:
            normalized["institution_ror"] = _ror(claims["institution_ror"])
    result = {"schema": "identity_claim.v1", "kind": kind, "subject_ref": subject,
              "claims": normalized, "evidence": evidence}
    _canonical_size(result)
    return result

"""Bounded, read-first Macondo application service for chat and the CLI.

Existing public evidence is read through PostgREST. Private lists and history
live behind ScoutingStore; public providers are never called by a search.
"""
from __future__ import annotations

import json
import os
import re
import base64
import ipaddress
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
LOOKUP_EXECUTION_DIR = ROOT / "tmp"
PERSON_FIELDS = (
    "id,name,bio,university,degree_level,github_username,openalex_author_id,website_url,"
    "research_topics,student_status,student_confidence,builder_score,"
    "research_impact_score,paper_count,total_citations,recent_paper_count,"
    "github_total_repos,github_total_commits,github_followers,"
    "company_formation_score,formation_company,formation_role,sector,sector_source,"
    "scouting_priority,current_organization,current_organization_type,"
    "current_organization_source,current_organization_seen_at,"
    "last_reverified_at,last_github_checked_at,last_openalex_checked_at,"
    "last_student_evidence_at,needs_reverification,source_platforms,"
    "created_at,updated_at"
)
SIGNAL_FIELDS = (
    "builder_id,signal_type,company_name,role,evidence,source_url,observed_at,confidence"
)
EVIDENCE_PER_PERSON = 12


class ServiceError(Exception):
    """Safe operational error. Never include remote bodies or credentials."""

    def __init__(self, status: str, message: str):
        self.status = status
        super().__init__(message)


def settings() -> dict[str, str]:
    """Read local credentials without printing or changing process variables."""
    values: dict[str, str] = {}
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text().splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                values[key.removeprefix("export ").strip()] = value.strip().strip("'\"")
    values.update(os.environ)
    return values


def bounded(value: int, maximum: int = 50, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ServiceError("invalid_input", f"Limit must be between {minimum} and {maximum}.")
    return value


def person_id(value: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ServiceError("invalid_input", "Person identifiers must be UUIDs.") from None


def since_date(value: str) -> str:
    if not isinstance(value, str):
        raise ServiceError("invalid_input", "A past ISO date or timestamp is required.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        if parsed > datetime.now(timezone.utc):
            raise ValueError
        return parsed.isoformat()
    except (ValueError, TypeError):
        raise ServiceError("invalid_input", "Use a past ISO date or timestamp, for example 2026-11-01.") from None


def public_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2000 or "\x00" in value:
        raise ServiceError("invalid_input", "A public HTTP(S) evidence URL is required.")
    try:
        parsed = urlsplit(value)
    except ValueError:
        raise ServiceError("invalid_input", "Invalid public evidence URL.") from None
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
        raise ServiceError("invalid_input", "Use a public HTTP(S) URL without embedded credentials.")
    if host in {"localhost", "0.0.0.0"} or host.endswith((".local", ".internal")):
        raise ServiceError("invalid_input", "Evidence URLs must be public.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise ServiceError("invalid_input", "Evidence URLs must be public.")
    if re.search(r"(?i)(?:api[_-]?key|key|token|secret|password|signature|authorization|email|phone)=", parsed.query):
        raise ServiceError("invalid_input", "Evidence URLs must not contain credentials.")
    return value


def validate_person_fields(fields: dict) -> dict:
    allowed = {"name", "university", "bio", "github_username", "website_url", "sector",
               "degree_level", "student_status"}
    if not fields or set(fields) - allowed:
        raise ServiceError("invalid_input", "Select supported person fields explicitly.")
    result = {}
    for key, value in fields.items():
        if not isinstance(value, str) or not value.strip() or "\x00" in value or len(value) > (5000 if key == "bio" else 300):
            raise ServiceError("invalid_input", f"Invalid or empty value for {key}.")
        result[key] = value.strip()
    if "website_url" in result:
        result["website_url"] = public_url(result["website_url"])
    if "github_username" in result:
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", result["github_username"]):
            raise ServiceError("invalid_input", "Invalid GitHub username.")
        result["github_username"] = result["github_username"].lower()
    if result.get("degree_level") not in {None, "undergraduate", "masters", "phd"}:
        raise ServiceError("invalid_input", "Choose undergraduate, masters, or phd.")
    if result.get("student_status") not in {None, "verified", "unverified", "alumni"}:
        raise ServiceError("invalid_input", "Unknown student status.")
    if "sector" in result and not re.fullmatch(r"[a-z][a-z0-9-]{0,79}", result["sector"]):
        raise ServiceError("invalid_input", "Sector must be a lowercase slug.")
    return result


def _text(value, *, maximum=2000, allow_empty=False) -> str:
    if not isinstance(value, str) or "\x00" in value or len(value) > maximum or (not value.strip() and not allow_empty):
        raise ServiceError("invalid_input", f"Text must be nonempty, NUL-free, and at most {maximum} characters.")
    return value


def factory_sql_plan(operation: str, arguments: dict) -> dict:
    """Typed RPC arguments only, never arbitrary SQL or a credentialed call.

    Base64 transports UTF-8 JSON inside one fixed SQL expression. Quotes,
    backslashes, and Unicode in names/notes cannot become SQL syntax.
    """
    from scrapers.scouting_store import StoreError, management_plan
    def check_nul(value):
        if isinstance(value, dict):
            for key, item in value.items():
                check_nul(key)
                check_nul(item)
        elif isinstance(value, list):
            for item in value:
                check_nul(item)
        elif isinstance(value, str) and "\x00" in value:
            raise ServiceError("invalid_input", "NUL characters are not accepted.")
    check_nul(arguments)
    arguments = clean_output(arguments)
    try:
        management_plan(operation, arguments)  # Shared whitelist + method signature validation.
    except StoreError:
        raise ServiceError("invalid_input", "Unsupported Factory operation or arguments.") from None
    query = _factory_sql(operation, arguments)
    return {"status": "requires_factory_execution", "operation": operation,
            "arguments": clean_output(arguments), "sql": query,
            "execution": "Factory assistant must execute through the connected Supabase management tool, then verify the returned result.",
            "writes": 0, "database_requests": 0, "provider_requests": 0}


def _factory_sql(operation, arguments):
    """Shared serializer, called only after operation/envelope validation."""
    if not isinstance(operation, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", operation):
        raise ServiceError("invalid_input", "Invalid operation name.")
    encoded = base64.b64encode(json.dumps(arguments, ensure_ascii=True, allow_nan=False).encode()).decode("ascii")
    return (
        "SELECT public.macondo_chat_operation("
        f"p_operation => '{operation}', "
        f"p_arguments => convert_from(decode('{encoded}', 'base64'), 'UTF8')::jsonb"
        ") AS result;"
    )


def clean_output(value: Any) -> Any:
    """Do not expose credentials, raw provider blobs, or personal contacts."""
    if isinstance(value, dict):
        return {
            key: clean_output(item) for key, item in value.items()
            if not re.search(r"email|phone|home_address|birthdate|date_of_birth|token|secret|password|api.?key|authorization|raw_payload", key, re.I)
        }
    if isinstance(value, (list, tuple)):
        return [clean_output(item) for item in value]
    if isinstance(value, str):
        value = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[contact redacted]", value, flags=re.I)
        value = re.sub(r"(?<!\w)(?:\+?1[-.\s]?)?\(?[2-9]\d{2}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\w)",
                       "[contact redacted]", value)
        value = re.sub(r"\+\d{1,3}(?:[ .()-]*\d){7,12}(?!\d)", "[contact redacted]", value)
        value = re.sub(r"\b(?:gh[pousr]_[A-Za-z0-9_]{15,}|github_pat_[A-Za-z0-9_]+|sb_secret_[A-Za-z0-9_]+)\b", "[secret redacted]", value)
        value = re.sub(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b", "[secret redacted]", value)
        value = re.sub(r"(?i)(api[_-]?key|access_token|token|secret|password)=([^&\s]+)", r"\1=[redacted]", value)
        return value
    return value


class EvidenceReader:
    """Small HTTP read adapter with fixed timeouts and sanitized failures."""

    def __init__(self, config: dict[str, str] | None = None, opener=None):
        self.config = settings() if config is None else config
        self.opener = opener or urlopen

    @property
    def configured(self) -> bool:
        return bool(self.config.get("SUPABASE_URL") and (
            self.config.get("SUPABASE_KEY") or self.config.get("SUPABASE_SERVICE_ROLE_KEY")
        ))

    @property
    def credential_role(self) -> str:
        key = self.config.get("SUPABASE_SERVICE_ROLE_KEY") or self.config.get("SUPABASE_KEY", "")
        if key.startswith("sb_secret_"):
            return "service_role"
        try:
            body = key.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            return claims.get("role") if claims.get("role") in {"anon", "service_role", "authenticated"} else "unknown"
        except (IndexError, ValueError, TypeError):
            return "unknown"

    def write(self, table: str, payload: dict, *, identifier=None, updated_at=None):
        if self.credential_role != "service_role":
            raise ServiceError("permission_denied", "Direct writes require privileged credentials. Use --via-factory for a validated execution plan.")
        if table not in {"builders", "outreach"}:
            raise ServiceError("invalid_input", "Unsupported write target.")
        base = self.config["SUPABASE_URL"].rstrip("/")
        key = self.config.get("SUPABASE_SERVICE_ROLE_KEY") or self.config["SUPABASE_KEY"]
        params = {"select": "id"} if table == "outreach" else {"select": PERSON_FIELDS}
        if identifier:
            params["id"] = "eq." + person_id(identifier)
            if updated_at:
                params["updated_at"] = "eq." + updated_at
        request = Request(base + "/rest/v1/" + table + "?" + urlencode(params),
                          data=json.dumps(payload).encode(),
                          headers={"apikey": key, "Authorization": f"Bearer {key}",
                                   "Content-Type": "application/json", "Prefer": "return=representation"},
                          method="PATCH" if identifier else "POST")
        try:
            with self.opener(request, timeout=25) as response:
                return json.loads(response.read(1024 * 1024))
        except HTTPError as error:
            raise ServiceError("write_failed", f"Database write failed (HTTP {error.code}); no remote body is shown.") from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise ServiceError("write_failed", "Database write could not be confirmed; verify before retrying.") from None

    def read(self, table: str, params: dict | None = None, *, rpc: bool = False):
        if not self.configured:
            raise ServiceError("credentials_not_configured", "Supabase credentials are not configured.")
        base = self.config["SUPABASE_URL"].rstrip("/")
        if urlsplit(base).scheme != "https" or not urlsplit(base).hostname:
            raise ServiceError("invalid_configuration", "Supabase URL must use HTTPS.")
        key = self.config.get("SUPABASE_KEY") or self.config["SUPABASE_SERVICE_ROLE_KEY"]
        suffix = f"rpc/{table}" if rpc else table
        url = f"{base}/rest/v1/{suffix}"
        headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        data = json.dumps(params or {}).encode() if rpc else None
        if params and not rpc:
            url += "?" + urlencode(params)
        request = Request(url, headers=headers, data=data, method="POST" if rpc else "GET")
        try:
            with self.opener(request, timeout=25) as response:
                payload = response.read(4 * 1024 * 1024 + 1)
                if len(payload) > 4 * 1024 * 1024:
                    raise ServiceError("response_too_large", "Database response exceeded the safety limit.")
                return json.loads(payload)
        except HTTPError as error:
            code = error.code
            status = "permission_denied" if code in (401, 403) else "database_unavailable"
            raise ServiceError(status, f"Database request failed (HTTP {code}); no remote body is shown.") from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise ServiceError("database_unavailable", "Database could not be read; check connectivity and configuration.") from None


def _literal(value: str) -> str:
    # PostgREST grammar reserves commas, parentheses, quotes, and backslashes.
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def search_intent(text: str, school: str | None = None, sector: str | None = None,
                  degree: str | None = None) -> dict:
    """Small transparent parser. Explicit filters always win."""
    remaining = text.strip()
    schools = {
        "stanford": "Stanford University", "mit": "Massachusetts Institute of Technology",
        "columbia": "Columbia University", "nyu": "New York University",
        "cmu": "Carnegie Mellon University", "berkeley": "University of California, Berkeley",
        "harvard": "Harvard University", "cornell": "Cornell University",
        "princeton": "Princeton University",
    }
    for alias, canonical in schools.items():
        if re.search(rf"\b{re.escape(alias)}\b", remaining, re.I):
            school = school or canonical
            remaining = re.sub(rf"\b{re.escape(alias)}\b", " ", remaining, flags=re.I)
    for pattern, canonical in [(r"ph\.?d\.?|doctoral", "phd"), (r"undergrads?|undergraduates?", "undergraduate"),
                               (r"masters?|master's", "masters")]:
        if re.search(rf"\b(?:{pattern})\b", remaining, re.I):
            degree = degree or canonical
            remaining = re.sub(rf"\b(?:{pattern})\b", " ", remaining, flags=re.I)
    remaining = re.sub(r"\b(top|best|people|students?|researchers?|builders?|engineers?|at|in|with|recent|papers?|the|find|show|me)\b",
                       " ", remaining, flags=re.I)
    terms = re.findall(r"[\w][\w'-]*", remaining)[:6]
    return {"school": school, "sector": sector, "degree": degree, "terms": terms}


def _v2_plan(operation: str, arguments: dict) -> dict:
    """Locked 043 envelope: real typed SQL once the 044 dispatch lands, pending until then."""
    from scrapers.scouting_store import MANAGEMENT_OPERATIONS
    if operation not in {"find_index", "lookup_claim", "lookup_finish", "lookup_keep"}:
        raise ServiceError("invalid_input", "Unsupported interactive operation.")
    if clean_output(arguments) != arguments:
        raise ServiceError("invalid_input", "Interactive arguments must not contain contacts or credentials.")
    sql_bytes = len(_factory_sql(operation, arguments).encode("utf-8"))
    if sql_bytes > 48_000:
        raise ServiceError("transport_limit",
                           "This operation exceeds 48,000 SQL bytes. Select a smaller explicit page; nothing was sent.")
    if operation in MANAGEMENT_OPERATIONS:
        return {**factory_sql_plan(operation, arguments), "sql_bytes": sql_bytes,
                "contract_status": "locked_offline_unvalidated",
                "note": "This typed plan is unexecuted. Local support does not establish installed 043/044 migrations."}
    return {"status": "contract_pending_dispatch", "pending_contract": "044",
            "operation": operation, "arguments": arguments, "sql": None,
            "sql_bytes": sql_bytes, "writes": 0, "database_requests": 0, "provider_requests": 0,
            "message": "Arguments follow the locked 043 envelope. The 044 bridge dispatch is not "
                       "installed, so no SQL was generated and nothing was executed."}


def _find_filters(filters) -> dict:
    from scrapers.find_people import INDEX_NAMESPACES
    if not isinstance(filters, dict) or set(filters) - {"namespaces", "kinds", "person_id", "source"}:
        raise ServiceError("invalid_input",
                           "Find filters allow only namespaces, kinds, person_id and source.")
    cleaned = {}
    namespaces = filters.get("namespaces")
    if namespaces is not None:
        if (not isinstance(namespaces, list) or not 1 <= len(namespaces) <= 6
                or any(not isinstance(item, str) or item not in INDEX_NAMESPACES for item in namespaces)):
            raise ServiceError("invalid_input",
                               "Filter namespaces must be 1 to 6 of fact, route, resource, catalog, list, map.")
        cleaned["namespaces"] = list(dict.fromkeys(namespaces))
    kinds = filters.get("kinds")
    if kinds is not None:
        if (not isinstance(kinds, list) or not 1 <= len(kinds) <= 8
                or any(not isinstance(kind, str) or not 1 <= len(kind) <= 100 for kind in kinds)):
            raise ServiceError("invalid_input", "Filter kinds must be 1 to 8 short strings.")
        cleaned["kinds"] = list(kinds)
    if filters.get("person_id") is not None:
        cleaned["person_id"] = person_id(filters["person_id"])
    source = filters.get("source")
    if source is not None:
        if not isinstance(source, str) or not 1 <= len(source) <= 100:
            raise ServiceError("invalid_input", "Filter source must be a short string.")
        cleaned["source"] = source
    return cleaned


def _lookup_finish_arguments(request_id, requests_used, result, session, *, source) -> dict:
    """Settle one executed source: usage, bounded codes and a digest manifest.

    Source comes from the executed plan, not returned facts: empty/failed
    requests still count, and a zero-HTTP result must not invent another source.
    """
    from scrapers.find_people import manifest_entry
    errors = []
    reported_errors = result.get("errors", [])
    if not isinstance(reported_errors, list):
        reported_errors = [{"code": "invalid_error_metadata"}]
    for error in reported_errors[:8]:
        if not isinstance(error, dict):
            continue
        code = error.get("code") or error.get("type") or "source_error"
        entry = {"code": code if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_]{1,100}", code)
                 else "source_error"}
        if error.get("source") == source:
            entry["source"] = error["source"]
        status = error.get("http_status")
        if isinstance(status, int) and not isinstance(status, bool):
            entry["status"] = status
        errors.append(entry)
    live_facts = [row for row in session["results"] if row["origin"] == "source_fact"]
    return {"request_id": request_id,
            "usage": {"lookups_used": requests_used, "by_source": {source: requests_used}},
            "errors": errors,
            "result_manifest": {"results": [manifest_entry(row) for row in live_facts[:30]],
                                "truncated": len(live_facts) > 30}}


class ScoutingService:
    def __init__(self, reader=None, store=None, ranker=None, refresh_runner=None,
                 maintenance_operation=None, automation_reader=None, maintenance_runner=None):
        self.reader = reader or EvidenceReader()
        self._store = store
        self._ranker = ranker
        self._refresh_runner = refresh_runner
        self._maintenance_operation = maintenance_operation
        self._automation_reader = automation_reader
        self._maintenance_runner = maintenance_runner

    def _private_store(self):
        if self._store is None:
            from scrapers.scouting_store import ScoutingStore, StoreError
            try:
                self._store = ScoutingStore.from_env()
            except StoreError as error:
                message = ("Direct private storage is read-only with this key. Use --via-factory through Factory's connected database tool."
                           if error.status == "privileged_credentials_required" else
                           "Private scouting storage is unavailable; check schema health through Factory.")
                raise ServiceError(error.status, message) from None
        return self._store

    def _store_call(self, method: str, *args, **kwargs):
        from scrapers.scouting_store import StoreError
        try:
            return getattr(self._private_store(), method)(*args, **kwargs)
        except StoreError as error:
            message = ("No explicit review checkpoint exists. Review this list/map first, or use --since DATE. No older history is assumed."
                       if error.status == "review_baseline_required" else
                       "Private scouting operation could not complete; no remote details are shown.")
            raise ServiceError(error.status, message) from None

    def factory_plan(self, args) -> dict:
        """Validate CLI arguments before producing one privileged RPC call."""
        if args.command == "bootstrap":
            return factory_sql_plan("bootstrap", {"include_candidates": bool(args.include_candidates),
                                                  "candidate_limit": bounded(args.limit)})
        operation = None
        arguments = {}
        selected_map_id = None
        if args.command == "lists":
            action = args.action or "list"
            if action == "list":
                operation = "list_lists"
            else:
                arguments["name"] = _text(args.name, maximum=120)
                if action == "create":
                    operation = "create_list"
                    arguments["description"] = _text(args.description, maximum=2000, allow_empty=True)
                elif action == "show":
                    operation = "get_list"
                elif action == "members":
                    operation = "list_members"
                    arguments["limit"] = bounded(args.limit)
                elif action == "add":
                    operation = "add_member"
                    arguments.update(person_id=person_id(args.person),
                                     note=_text(args.note, maximum=4000, allow_empty=True))
                elif action == "note":
                    operation = "add_note"
                    arguments.update(person_id=person_id(args.person) if args.person else None,
                                     note=_text(args.text, maximum=4000))
                elif action == "review":
                    operation = "mark_reviewed" if args.person else "mark_list_reviewed"
                    if args.person:
                        arguments["person_id"] = person_id(args.person)
                elif action == "progress":
                    operation = "progress"
        elif args.command == "maps":
            action = args.action or "list"
            if action == "list":
                operation = "sector_maps"
            else:
                arguments["map_id"] = _text(args.slug, maximum=120)
                if action == "define":
                    operation = "refresh_map"
                    arguments["definition"] = {
                        "name": _text(args.name, maximum=200),
                        "description": _text(args.description, maximum=2000, allow_empty=True),
                        "sector": _text(args.sector, maximum=80),
                        "source_url": public_url(args.source_url), "membership_claim": "none",
                    }
                elif action == "members":
                    operation = "map_members"
                    arguments["limit"] = bounded(args.limit)
                elif action == "show":
                    operation = "sector_maps"
                    selected_map_id = arguments["map_id"].strip()
                    if clean_output(selected_map_id) != selected_map_id:
                        raise ServiceError("invalid_input", "Map IDs must not contain contacts or credentials.")
                    arguments = {}
                elif action == "refresh":
                    if not args.apply:
                        return {"status": "planned", "dry_run": True, "map_id": args.slug,
                                "writes": 0, "database_requests": 0, "provider_requests": 0,
                                "membership_claim": "none"}
                    operation = "refresh_map"
                elif action == "add":
                    operation = "refresh_map"
                    identifier = (person_id(args.entity_id) if args.entity_type in {"person", "lab"}
                                  else _text(args.entity_id, maximum=180))
                    arguments["members"] = [{
                        "entity_type": args.entity_type, "entity_id": identifier,
                        "source_url": public_url(args.source_url), "observed_at": since_date(args.observed_at),
                        "reason": _text(args.reason, maximum=2000),
                    }]
                elif action == "review":
                    operation = "mark_map_reviewed"
                    if args.reviewed_at:
                        arguments["reviewed_at"] = since_date(args.reviewed_at)
        elif args.command == "whats-new":
            if args.input_file:
                raise ServiceError("invalid_input", "Offline comparison does not require --via-factory.")
            operation = "changes_since"
            arguments = {"since": since_date(args.since) if args.since else None,
                         "list_name": _text(args.list_name, maximum=120) if args.list_name else None,
                         "limit": bounded(args.limit)}
            if args.map_id:
                arguments["map_id"] = _text(args.map_id, maximum=180)
        elif args.command == "evidence":
            operation = "observations"
            arguments = {"person_id": person_id(args.person_id), "limit": bounded(args.limit)}
        elif args.command == "person" and args.identifier in {"add", "edit"}:
            operation = "person_" + args.identifier
            fields = {key: getattr(args, flag) for flag, key in [
                ("name", "name"), ("school", "university"), ("bio", "bio"),
                ("github", "github_username"), ("website", "website_url"),
                ("sector", "sector"), ("degree", "degree_level"), ("student_status", "student_status"),
            ] if getattr(args, flag) is not None}
            arguments = {"fields": validate_person_fields(fields),
                         "source_url": public_url(args.source_url), "observed_at": since_date(args.observed_at)}
            if args.identifier == "add" and not fields.get("name"):
                raise ServiceError("invalid_input", "Adding a person requires a name.")
            if args.identifier == "edit":
                arguments["person_id"] = person_id(args.edit_id)
                arguments["expected_updated_at"] = since_date(args.expected_updated_at)
        elif args.command == "outreach":
            if args.status not in {"not_contacted", "contacted", "responded", "meeting_scheduled", "passed", "accepted"}:
                raise ServiceError("invalid_input", "Unknown outreach status.")
            operation = "outreach_log"
            arguments = {"person_id": person_id(args.person), "status": args.status,
                         "note": _text(args.note, maximum=5000), "occurred_at": since_date(args.occurred_at)}
        elif args.command == "catalog" and args.import_catalog:
            catalog = self._catalog_data()
            entries = catalog.get("entries", [])
            if not entries or len(entries) > 1000:
                raise ServiceError("invalid_input", "Catalog must contain between one and 1000 definitions.")
            for entry in entries:
                if entry.get("membership_claim") != "none":
                    raise ServiceError("invalid_input", "Catalog definitions cannot claim person membership.")
                public_url(entry.get("source_url"))
            operation = "import_catalog"
            arguments = {"entries": entries, "catalog_version": catalog.get("catalog_version", 1)}
        if operation is None:
            raise ServiceError("invalid_input", "--via-factory supports private lists, maps, changes, person mutations, outreach, and selected refreshes.")
        plan = factory_sql_plan(operation, arguments)
        if selected_map_id is not None:
            # Project the existing read RPC on the server. Do not return every
            # rich definition to chat when the caller requested one map.
            call = plan["sql"].removeprefix("SELECT ").removesuffix(" AS result;")
            selection = base64.b64encode(json.dumps({"map_id": selected_map_id}).encode()).decode("ascii")
            plan["sql"] = (
                "SELECT (SELECT entry FROM jsonb_array_elements(" + call +
                ") AS selected(entry) WHERE entry->>'id' = "
                "(convert_from(decode('" + selection + "', 'base64'), 'UTF8')::jsonb->>'map_id') "
                "LIMIT 1) AS result;"
            )
            plan["selection"] = {"map_id": selected_map_id, "not_found_result": None}
        return plan

    def bootstrap(self, *, include_candidates=False, candidate_limit=20) -> dict:
        if not isinstance(include_candidates, bool):
            raise ServiceError("invalid_input", "Candidate inclusion must be true or false.")
        arguments = {"include_candidates": include_candidates, "candidate_limit": bounded(candidate_limit)}
        if self._store is None and self.reader.credential_role != "service_role":
            plan = factory_sql_plan("bootstrap", arguments)
            plan["note"] = "Execute this private read through Factory to load the current database mission and gaps."
            return plan
        return {"status": "ok", "bootstrap": self._store_call("bootstrap", **arguments),
                "writes": 0, "provider_requests": 0}

    def maintain_v2_build_plan(self, *, input_file=None, expansion_file=None,
                               directory_file=None, output_file=None):
        """Use the original fair cohort, not new sidecar routes, without source HTTP."""
        from scrapers.find_people import save_session
        from scrapers.maintenance import context_from_bootstrap, plan_maintenance

        if not any((input_file, expansion_file, directory_file, output_file)):
            return {"status": "requires_factory_execution", "read_plans": [
                factory_sql_plan("bootstrap", {"include_candidates": True, "candidate_limit": 40}),
                factory_sql_plan("bootstrap_expansion", {"include_candidates": False, "candidate_limit": 20})],
                "next_step": "After the required candidate-free startup bootstrap, execute both private reads. "
                             "Save their actual result objects in owner-only files, then repeat --build-plan "
                             "--input-file BOOTSTRAP --expansion-file EXPANSION --output-file NEW_PLAN. "
                             "The existing original-directory reader will fetch only id,openalex_author_id "
                             "for that bounded cohort, unless --directory-file supplies that exact projection.",
                "provider_requests": 0, "database_requests": 0, "writes": 0}
        if not input_file or not expansion_file or not output_file:
            raise ServiceError("invalid_input", "Plan building needs bootstrap, expansion and new output files.")
        snapshot = self._private_input(input_file, sanitize=False)
        expansion = self._private_input(expansion_file, sanitize=False)
        snapshot = snapshot.get("bootstrap", snapshot)
        try:
            context = context_from_bootstrap(snapshot)
            candidates = context["people"]
            if not isinstance(candidates, list) or len(candidates) > 40:
                raise ValueError
            ids = [person_id(row["id"]) for row in candidates]
            if len(set(ids)) != len(ids):
                raise ValueError
            installed = expansion["policy"]
            policy = installed["policy"]
            slot = expansion["slot"]
            if (expansion["schema_version"] != 2 or installed["schema_version"] != 2
                    or policy["schema_version"] != 2
                    or not re.fullmatch(r"[0-9a-f]{64}", installed["hash"])
                    or "people" not in policy["enabled_lanes"]):
                raise ValueError
            version, sequence = slot["scheduler"]["version"], slot["next_batch_sequence"]
            if any(type(value) is not int or value < 0 for value in (version, sequence)):
                raise ValueError
            slot_id = slot["slot_id"]
            slot_time = datetime.fromisoformat(slot_id.replace("Z", "+00:00"))
            if slot_time.tzinfo is None:
                raise ValueError
            batch = policy["batch"]
            for key, cap in (("people", 40), ("requests", 20), ("items", 50),
                             ("bytes", 64000), ("fact_bytes", 2048)):
                bounded(batch[key], maximum=cap)
            if len(candidates) > batch["people"]:
                raise ValueError
            budget = {}
            for key in ("requests", "items", "bytes", "github_points",
                        "openalex_microdollars", "ror_requests"):
                values = [policy[period][key] for period in ("slot", "day")]
                if any(type(value) is not int or value < 0 for value in values):
                    raise ValueError
                budget[key] = min(values)
            sources = [name for name in ("github", "openalex") if name in policy["sources"]]
            if not sources or clean_output(policy) != policy:
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ServiceError("installed_expansion_required",
                               "Use actual bounded bootstrap and installed v2 policy/slot receipts; "
                               "a local candidate policy or sidecar route list is not a planning context.") from None
        record = slot.get("record") or {}
        if not isinstance(record, dict):
            raise ServiceError("invalid_input", "Use a valid installed slot record.")
        old_scheduler = snapshot["maintenance"]["scheduler"]
        last = (old_scheduler.get("last_completed_slot")
                or old_scheduler.get("cursor", {}).get("last_completed_slot")
                or (snapshot.get("automation") or {}).get("last_completed_slot"))
        last_time = (datetime.fromisoformat(str(last).removeprefix("weekly:").replace("Z", "+00:00"))
                     if last else None)
        if (record.get("status") in {"complete", "stopped", "not_due"}
                or slot.get("maintenance_due") is False
                or (snapshot.get("automation") or {}).get("maintenance_due") is False
                or last_time == slot_time
                or context["schedule"].get("maintenance_due") is False):
            raise ServiceError("maintenance_not_due", "The current slot is complete or stopped; do not replay it.")
        storage = expansion.get("storage") or {}
        if storage.get("storage_hold") is not False:
            raise ServiceError("storage_hold", "The installed expansion read has not established available storage.")
        if (type(storage.get("headroom_bytes")) is not int or storage["headroom_bytes"] <= 2048):
            raise ServiceError("storage_hold", "No measured headroom remains for bounded maintenance.")
        budget["bytes"] = min(budget["bytes"], storage["headroom_bytes"] - 2048)
        if not budget["requests"] or not budget["items"] or not budget["bytes"]:
            raise ServiceError("budget_exhausted", "The installed policy has no usable people batch capacity.")
        if not ids:
            return {"status": "no_candidates", "maintenance_version": 2,
                    "provider_requests": 0, "database_requests": 0, "writes": 0,
                    "private_file_writes": 0}
        database_requests = 0
        if directory_file:
            directory = self._private_input(directory_file, sanitize=False).get("people")
        else:
            directory = self.reader.read("builders", {
                "select": "id,openalex_author_id", "id": "in.(" + ",".join(ids) + ")",
                "limit": len(ids), "order": "id.asc"}) if ids else []
            database_requests = int(bool(ids))
        if (not isinstance(directory, list) or len(directory) != len(ids)
                or any(not isinstance(row, dict) or set(row) != {"id", "openalex_author_id"}
                       for row in directory)):
            raise ServiceError("invalid_input", "Directory receipt must contain the exact bounded id/OpenAlex projection.")
        by_id = {}
        for row in directory:
            identifier = person_id(row["id"])
            author = row["openalex_author_id"]
            if (identifier in by_id or identifier not in ids
                    or (author is not None and (not isinstance(author, str)
                        or not re.fullmatch(r"(?:https://openalex\.org/)?A[0-9]+", author)))):
                raise ServiceError("invalid_input", "Directory identifiers must match the original bootstrap cohort.")
            by_id[identifier] = row
        people = [{**row, "openalex_author_id": by_id[identifier]["openalex_author_id"]}
                  for row, identifier in zip(candidates, ids)]
        # Lists/maps are not provider inputs and are never automatically reviewed.
        context.update(people=people, lists=[], maps=[], sources=sources,
                       scheduler={**context["scheduler"], "version": version})
        try:
            def planned(rows):
                return plan_maintenance({**context, "people": rows}, adapter_mode=True,
                    max_requests=min(budget["requests"], batch["requests"]),
                    max_items=min(budget["items"], batch["items"]),
                    max_bytes_per_run=batch["bytes"],
                    max_cost_usd=budget["openalex_microdollars"] / 1_000_000)
            # Probe the entire bounded original cohort with the existing pure
            # planner. Route-less rows before its 20-person selection limit
            # must not hide later known routes in the same server window.
            eligible = set()
            size = min(20, budget["items"], batch["items"])
            for start in range(0, len(people), size):
                eligible.update(planned(people[start:start + size])["people_with_jobs"])
            routed = [row for row in people if row["id"] in eligible]
            parts = [planned(routed[start:start + size])
                     for start in range(0, len(routed), size)] or [planned([])]
            plan = parts[0]
            # Preserve every eligible source job in this policy-bounded
            # window, without widening the legacy planner's selection limit.
            # The runner still applies one shared budget across all jobs.
            jobs = [job for part in parts for job in part["provider_plan"]["jobs"]]
            plan["provider_plan"] = {**plan["provider_plan"], "jobs": jobs,
                "jobs_total": sum(part["provider_plan"]["jobs_total"] for part in parts),
                "jobs_truncated": any(part["provider_plan"]["jobs_truncated"] for part in parts)}
            plan["selected_person_ids"] = [identifier for identifier in ids if identifier in eligible]
            plan["people_with_jobs"] = list(plan["selected_person_ids"])
            for field in ("known_github_identities", "target_sequences"):
                plan[field] = {key: value for part in parts for key, value in part[field].items()}
            gaps = [gap for part in parts for gap in part["gaps"]]
            plan["gaps"], plan["gaps_truncated"] = gaps[:50], len(gaps) > 50
            job_sources = {job["source"] for job in jobs}
            skipped = []
            for part in parts:
                for entry in part["provider_plan"]["skipped"]:
                    if (entry.get("status") == "no_identifiers" and entry.get("source") in job_sources):
                        continue
                    if entry not in skipped:
                        skipped.append(entry)
            plan["provider_plan"]["skipped"] = skipped
        except (ValueError, TypeError, KeyError):
            raise ServiceError("invalid_input", "Stored identifiers could not form a bounded provider plan.") from None
        plan.update(lane="people", v2_budget=budget, scheduler_version=version,
                    batch_sequence=sequence, policy_hash=installed["hash"],
                    schedule={**plan["schedule"], "slot_id": slot_id},
                    planning_inputs={"bootstrap_checked_at": snapshot.get("checked_at"),
                                     "expansion_checked_at": expansion.get("checked_at"),
                                     "original_cohort_size": len(ids),
                                     "original_ordered_ids": ids,
                                     "original_route_empty_count": len(ids) - len(eligible),
                                     "sidecar_routes_required": False},
                    budget_authority="Installed policy ceilings only. The database claim enforces current "
                                     "remaining capacity, legacy reservations, source caps and storage.")
        if len(eligible) < len(ids):
            plan["gaps"] = (plan["gaps"] + [{
                "kind": "original_cohort_routes_missing", "people": len(ids) - len(eligible),
                "next_action": "Missing or held routes stay unknown, not fresh. Only an authoritative "
                               "metadata scan commit advances the original cohort frontier."}])[:50]
        if clean_output(plan) != plan:
            raise ServiceError("invalid_input", "The plan contains unsafe provider fields.")
        filename = save_session(output_file, plan)
        return {"status": "planned",
                "maintenance_version": 2, "maintenance_plan_file": filename,
                "selected_people": len(plan["selected_person_ids"]),
                "people_with_jobs": len(plan["people_with_jobs"]),
                "provider_jobs": len(plan["provider_plan"]["jobs"]), "sources": sources,
                "scheduler_version": version, "batch_sequence": sequence,
                "provider_requests": 0, "database_requests": database_requests, "writes": 0,
                "private_file_writes": 1}

    def maintain_v2(self, *, input_file=None, apply=False, via_factory=False):
        """Opt-in v2 entry, offline unless explicit administrative callbacks exist."""
        from scrapers.maintenance import run_maintenance_v2
        if not input_file:
            if apply:
                raise ServiceError("maintenance_context_required",
                                   "Prepare the owner-only contract-v3 maintenance plan and approved six-dimension budget first.")
            plan = factory_sql_plan("bootstrap_expansion", {"include_candidates": True, "candidate_limit": 40})
            return {**plan, "maintenance_version": 2,
                    "next_step": "Execute this read through Factory. Prepare an explicit contract-v3 provider plan, "
                                 "scheduler_version, batch_sequence, selected_person_ids and approved v2_budget; "
                                 "then use maintain --v2 --input-file FILE."}
        data = self._private_input(input_file, sanitize=False)
        plan = data.get("maintenance_plan", data)
        if not isinstance(plan, dict) or clean_output(plan) != plan:
            raise ServiceError("invalid_input", "Use a professional-only v2 maintenance plan without contacts or credentials.")
        if not apply:
            try:
                result = run_maintenance_v2(plan, allow_network=False)
            except (ValueError, TypeError, KeyError):
                raise ServiceError("invalid_input", "Use a valid contract-v3 maintenance plan.") from None
            return {**result, "maintenance_version": 2, "dry_run": True,
                    "next_step": "Apply requires --via-factory and an explicitly connected administrative operation "
                                 "callback plus a fresh actual Factory automation reader. This plan ran nothing."}
        if (not via_factory or not callable(self._maintenance_operation)
                or not callable(self._automation_reader)):
            raise ServiceError("administrative_bridge_required",
                               "V2 apply requires --via-factory, an explicit administrative bridge and a fresh "
                               "actual Factory automation reader. No database or provider request was made.")

        def operation(name, arguments):
            if name not in {"maintenance_claim_v2", "maintenance_commit_v2"}:
                raise ServiceError("invalid_input", "The v2 maintenance bridge accepts only claim and commit.")
            if clean_output(arguments) != arguments:
                raise ServiceError("invalid_input", "V2 maintenance arguments contain unsafe fields.")
            typed = factory_sql_plan(name, arguments)
            if len(typed["sql"].encode("utf-8")) > 48_000:
                raise ServiceError("transport_limit", "The typed operation exceeds 48,000 SQL bytes.")
            return self._maintenance_operation(name, typed["arguments"])

        try:
            result = run_maintenance_v2(plan, operation=operation,
                                        automation_status=self._automation_reader,
                                        allow_network=True, runner=self._maintenance_runner)
        except (ValueError, TypeError, KeyError):
            raise ServiceError("invalid_input", "The v2 plan, budget, or callback contract is invalid.") from None
        return {**result, "maintenance_version": 2, "dry_run": False}

    def maintain_v2_stage(self, *, stage, input_file, output_file, automation_file=None,
                          claim_file=None, commit_file=None, apply=False, via_factory=False):
        """Native-tool/file bridge. Replay settled groups from disk, never HTTP."""
        import copy
        from scrapers.maintenance import consume_execution, run_maintenance_v2
        from scrapers.providers import execute_refresh

        if (stage not in {"prepare", "execute", "advance"} or not input_file or not output_file
                or (stage == "execute" and (not apply or not via_factory or not claim_file or commit_file))
                or (stage == "advance" and (not commit_file or claim_file or apply))
                or (stage == "prepare" and (claim_file or commit_file or apply))):
            raise ServiceError("invalid_input", "Use the explicit staged prepare, execute, or advance file handoff.")
        data = self._private_input(input_file, sanitize=False)
        if stage == "prepare":
            plan = data.get("maintenance_plan", data)
            state = {"maintenance_stage_version": 1, "plan": plan, "run_ids": [], "journal": {},
                     "plan_sha256": hashlib.sha256(json.dumps(
                         plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()}
        else:
            state = data
        if (state.get("maintenance_stage_version") != 1
                or not isinstance(state.get("plan"), dict)
                or not isinstance(state.get("run_ids"), list) or len(state["run_ids"]) > 1000
                or not isinstance(state.get("journal"), dict)
                or state.get("plan_sha256") != hashlib.sha256(json.dumps(
                    state["plan"], sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()):
            raise ServiceError("invalid_input", "Use a saved staged-v2 state.")
        # Provider plans are professional-only; native automation prompts are
        # handled separately and are never sent to a provider.
        if clean_output(state) != state:
            raise ServiceError("invalid_input", "The staged state contains unsafe fields.")
        state = copy.deepcopy(state)
        current = state.get("pending") or {}
        if stage != "prepare":
            expected_op = "maintenance_claim_v2" if stage == "execute" else "maintenance_commit_v2"
            if current.get("operation") != expected_op:
                raise ServiceError("invalid_input", "The saved state is not awaiting this receipt.")
            args = current.get("arguments") or {}
            receipt = self._private_input(claim_file if stage == "execute" else commit_file, sanitize=False)
            entry = state["journal"].get(args.get("run_id"))
            if not isinstance(entry, dict):
                raise ServiceError("invalid_input", "The staged journal is missing its frozen operation.")
            authority_free = False
            if stage == "execute" and receipt.get("status") == "storage_budget_insufficient":
                # This SQL refusal grants no claim authority and reserves
                # nothing. Only the existing pre-HTTP GitHub prefix shrink may
                # consume it; never synthesize a run id or an executable lease.
                parts = receipt.get("bytes")
                closing = receipt.get("closing_limits")
                expected_closing = {
                    "max_resources": 0,
                    "max_routes": len(args["targets"]) * len(args["route_kinds"]),
                    "max_proposals": args["budget"]["items"], "max_gap_updates": 20,
                    "max_gap_payload_bytes": 10240, "max_status_payload_bytes": 64,
                    "max_route_payload_bytes": 8192}
                authority_free = (
                    set(receipt) == {"status", "reason", "slot_id", "batch_sequence",
                                     "execute_provider_reads", "bytes", "closing_limits"}
                    and receipt["reason"] == "complete_closing_reservation_does_not_fit"
                    and receipt["execute_provider_reads"] is False
                    and args["lane"] == "people" and not args.get("scan_only")
                    and args["route_kinds"] == ["github_graphql"] and len(args["targets"]) > 1
                    and type(receipt["batch_sequence"]) is int
                    and receipt["batch_sequence"] == args["batch_sequence"]
                    and isinstance(receipt["slot_id"], str)
                    and (not args.get("slot_id") or receipt["slot_id"] == args["slot_id"])
                    and isinstance(parts, dict) and set(parts) == {"required_bytes", "reserved_bytes"}
                    and all(type(value) is int for value in parts.values())
                    and parts["reserved_bytes"] == args["budget"]["bytes"]
                    and parts["required_bytes"] > parts["reserved_bytes"]
                    and isinstance(closing, dict)
                    and set(closing) == set(expected_closing) | {
                        "commit_bound_bytes", "resource_gap_requires_empty_resources"}
                    and all(type(closing[key]) is int and closing[key] == value
                            for key, value in expected_closing.items())
                    and closing["resource_gap_requires_empty_resources"] is False
                    and type(closing["commit_bound_bytes"]) is int
                    and 0 < closing["commit_bound_bytes"] <= parts["required_bytes"])
                if not authority_free:
                    raise ServiceError("invalid_input", "Use the exact authority-free GitHub closing refusal.")
            if not authority_free and receipt.get("run_id") != args.get("run_id"):
                raise ServiceError("invalid_input", "The actual receipt belongs to another run.")
            original = entry["claim_arguments"]
            if receipt.get("status") in {"claimed", "already_claimed"} or stage == "advance":
                if (receipt.get("lane") != original["lane"]
                        or receipt.get("scan_only", False) is not original.get("scan_only", False)
                        or type(receipt.get("batch_sequence")) is not int
                        or receipt["batch_sequence"] != original["batch_sequence"]
                        or not isinstance(receipt.get("slot_id"), str)
                        or (original.get("slot_id") and receipt["slot_id"] != original["slot_id"])):
                    raise ServiceError("invalid_input", "The actual receipt's slot, lane or sequence does not match.")
                byte_parts = receipt.get("bytes")
                fields = ({"charged_growth_bytes", "reserved_bytes", "remaining_reserved_bytes"}
                          if stage == "execute" else {
                              "charged_growth_bytes", "reserved_bytes", "claim_charged_growth_bytes",
                              "total_charged_growth_bytes", "fact_payload_bytes", "resource_payload_bytes"})
                if (not isinstance(byte_parts, dict) or not fields <= set(byte_parts)
                        or any(type(byte_parts[key]) is not int or byte_parts[key] < 0 for key in fields)
                        or byte_parts["reserved_bytes"] != original["budget"]["bytes"]):
                    raise ServiceError("invalid_input", "The actual accounting components are missing or invalid.")
                control_charge = byte_parts.get("control_charged_growth_bytes", 0)
                if type(control_charge) is not int or control_charge < 0:
                    raise ServiceError("invalid_input", "The actual control charge must be a nonnegative integer.")
                if stage == "execute":
                    policy = receipt.get("policy") or {}
                    if (not isinstance(policy.get("hash"), str)
                            or not re.fullmatch(r"[0-9a-f]{64}", policy["hash"])
                            or (state["plan"].get("policy_hash") and
                                policy["hash"] != state["plan"]["policy_hash"])
                            or byte_parts["charged_growth_bytes"] + byte_parts["remaining_reserved_bytes"]
                               != byte_parts["reserved_bytes"]):
                        raise ServiceError("invalid_input", "The claim policy hash or storage components do not match.")
                elif (byte_parts["claim_charged_growth_bytes"] !=
                      entry["claim_receipt"]["bytes"]["charged_growth_bytes"]
                      or byte_parts["total_charged_growth_bytes"] !=
                         byte_parts["claim_charged_growth_bytes"] + byte_parts["charged_growth_bytes"]
                         + control_charge
                      or byte_parts["total_charged_growth_bytes"] > byte_parts["reserved_bytes"]):
                    raise ServiceError("invalid_input", "Claim and commit charges must remain separate and sum correctly.")
                if original["lane"] == "resources":
                    budget = receipt.get("resource_budget")
                    keys = {"ceiling_bytes", "used_bytes", "reserved_bytes", "remaining_bytes"}
                    if (not isinstance(budget, dict) or set(budget) != keys
                            or any(type(budget[key]) is not int or budget[key] < 0 for key in keys)
                            or budget["ceiling_bytes"] != 20000
                            or sum(budget[key] for key in keys - {"ceiling_bytes"}) != 20000):
                        raise ServiceError("invalid_input", "Use the actual authoritative resource budget receipt.")
            if stage == "advance":
                submitted = entry["commit_arguments"]["result"]
                expected_status = submitted.get("status") or "observed"
                if (not original.get("scan_only") and not submitted.get("observations")
                        and not submitted.get("resources") and submitted.get("requests_used") == 0):
                    expected_status = "skipped"
                if receipt.get("status") != expected_status:
                    raise ServiceError("invalid_input", "The actual public commit status does not match the frozen result.")
                if (submitted.get("requests_used") == 0 and (
                        entry["commit_arguments"].get("visited_target_ids")
                        or submitted.get("observations") or submitted.get("resources")
                        or submitted.get("routes") or submitted.get("proposals")
                        or submitted.get("source_runs") or submitted.get("cursor")
                        or entry["commit_arguments"].get("gap_updates"))):
                    # Mirrors the backend rule: zero-HTTP settlement cannot
                    # advance targets, health, gaps, evidence or cursors.
                    raise ServiceError("invalid_input",
                                       "Zero-HTTP settlement cannot advance targets, health, gaps, evidence or cursors.")
                if (type(receipt.get("batch_sequence")) is not int
                        or receipt["batch_sequence"] != original["batch_sequence"]
                        or type((receipt.get("scheduler") or {}).get("version")) is not int
                        or receipt["scheduler"]["version"] <= original["expected_scheduler_version"]
                        or type(receipt.get("next_batch_sequence")) is not int
                        or receipt["next_batch_sequence"] != original["batch_sequence"] + 1
                        or type(receipt.get("slot_final")) is not bool):
                    raise ServiceError("invalid_input", "Advance requires an actual commit receipt with server scheduler fields.")
                entry["commit_receipt"] = receipt
            else:
                entry["claim_receipt"] = receipt

        proof = None
        if automation_file:
            native = self._private_input(automation_file, sanitize=False)
            try:
                checked = datetime.fromisoformat(native["read_at"].replace("Z", "+00:00"))
                age = (datetime.now(timezone.utc) - checked).total_seconds()
                first = native["raw_read_automation"].splitlines()[0]
                if (native.get("execution_location") != "local"
                        or native.get("automation_id") != "macondo-weekly-refresh-and-coverage-review"
                        or not first.startswith("macondo-weekly-refresh-and-coverage-review · ")):
                    raise ValueError
                if not 0 <= age <= 120 and stage != "execute":
                    raise ValueError
                proof = {"status": ("active" if " · active · " in first else "paused")
                         if 0 <= age <= 120 else "unknown",
                         "checked_at": checked.isoformat()}
            except (KeyError, TypeError, ValueError, AttributeError, IndexError):
                raise ServiceError("automation_not_verified", "Save a fresh actual native ReadAutomation response (within 120 seconds).") from None

        output = Path(output_file)
        if not output.is_absolute() or output.parent.is_symlink() or not output.parent.is_dir():
            raise ServiceError("invalid_input", "Use a new absolute state path in an existing private directory.")
        try:
            fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except OSError:
            raise ServiceError("invalid_input", "The output state must be new; no file is overwritten.") from None
        pending = None
        counter = -1
        invocation_requests = 0
        automation_checks = {}
        state.pop("pending", None)

        def persist():
            payload = json.dumps(clean_output(state), ensure_ascii=True, allow_nan=False).encode()
            os.lseek(fd, 0, os.SEEK_SET)
            written = 0
            while written < len(payload):
                written += os.write(fd, payload[written:])
            os.ftruncate(fd, len(payload))
            os.fsync(fd)

        def run_id():
            nonlocal counter
            counter += 1
            if counter == len(state["run_ids"]):
                state["run_ids"].append(str(uuid4()))
            identifier = person_id(state["run_ids"][counter])
            state["journal"].setdefault(identifier, {})
            return identifier

        def entry():
            return state["journal"][state["run_ids"][counter]]

        def clock():
            saved = entry().get("executed_at") if (
                "provider_result" in entry() or entry().get("no_http_settlement")) else None
            return datetime.fromisoformat(saved) if saved else datetime.now(timezone.utc)

        def automation():
            # Historical cached work is replayed only to rebuild runner state.
            # Every new claim or new HTTP group needs the fresh native proof.
            record = entry()
            identifier = state["run_ids"][counter]
            checks = automation_checks.get(identifier, 0)
            automation_checks[identifier] = checks + 1
            if "provider_result" in record:
                return {"status": "active"}
            if record.get("no_http_settlement"):
                if record.get("claim_arguments", {}).get("scan_only") is True:
                    # Rebuild the exact historical scan/no-op, not the live
                    # automation state. The next new group still needs proof.
                    scanned = record.get("commit_arguments", {}).get("result", {}).get("status") == "scanned"
                    return {"status": "active" if checks == 0 or scanned else "paused"}
                return {"status": "active" if checks == 0 else "paused"}
            # This first read gates claim creation, not an already returned
            # actual claim. Ingest that receipt, then honor pause/unknown at
            # the separate pre-HTTP check and settle without provider reads.
            if checks == 0 and "claim_receipt" in record:
                return {"status": "active"}
            if proof and 0 <= (datetime.now(timezone.utc) - datetime.fromisoformat(
                    proof["checked_at"])).total_seconds() <= 120:
                entry()["automation_proof"] = dict(proof)
                return proof
            return {"status": "unknown"}

        def operation(name, arguments):
            nonlocal pending
            record = entry()
            key = "claim" if name == "maintenance_claim_v2" else "commit"
            if record.get(key + "_arguments", arguments) != arguments:
                raise ServiceError("invalid_input", "Frozen staged arguments changed; do not execute a modified selection.")
            record[key + "_arguments"] = arguments
            typed = factory_sql_plan(name, arguments)
            sql_hash = hashlib.sha256(typed["sql"].encode()).hexdigest()
            if record.get(key + "_sql_sha256", sql_hash) != sql_hash:
                raise ServiceError("invalid_input", "The frozen operation SQL hash changed.")
            record[key + "_sql_sha256"] = sql_hash
            if key == "commit" and "provider_result" not in record:
                result = arguments.get("result") or {}
                if (result.get("requests_used") == 0 and not result.get("observations")
                        and not result.get("resources") and not result.get("source_runs")):
                    if not record.get("execution_marker"):
                        # Consumed non-HTTP settlement must also prevent an
                        # older copied claim from later acquiring HTTP locally.
                        record["execution_marker"] = consume_execution(
                            state["run_ids"][counter], LOOKUP_EXECUTION_DIR)
                    record["no_http_settlement"] = True
                    record.setdefault("executed_at", datetime.now(timezone.utc).isoformat())
            if key + "_receipt" in record:
                return record[key + "_receipt"]
            if len(typed["sql"].encode()) > 48000:
                raise ServiceError("transport_limit", "The complete operation exceeds 48,000 SQL bytes.")
            pending = typed
            state["pending"] = pending
            persist()
            raise RuntimeError("native_operation_required")

        def provider(provider_plan, **kwargs):
            nonlocal invocation_requests
            record = entry()
            if "provider_result" in record:
                if record.get("provider_plan") != provider_plan:
                    raise ServiceError("invalid_input", "The cached execution group does not match the frozen plan.")
                return copy.deepcopy(record["provider_result"])
            if stage != "execute" or not proof or proof["status"] != "active":
                raise ServiceError("automation_not_verified", "No new HTTP without fresh active native automation proof.")
            record["provider_plan"] = provider_plan
            record["executed_at"] = datetime.now(timezone.utc).isoformat()
            # Shared checkout guard survives copied states, crash and restart.
            record["execution_marker"] = consume_execution(state["run_ids"][counter], LOOKUP_EXECUTION_DIR)
            record["provider_outcome"] = "unknown"
            persist()
            raw = (self._maintenance_runner or execute_refresh)(provider_plan, **kwargs)
            record["provider_result"] = clean_output(raw)
            record["provider_outcome"] = "returned"
            invocation_requests += raw.get("requests_used", 0)
            persist()  # Durable before settlement packing or native handoff.
            return raw

        try:
            persist()
            report = run_maintenance_v2(state["plan"], operation=operation,
                automation_status=automation, runner=provider, allow_network=True,
                now=clock, run_id_factory=run_id)
            state["report"] = report
            persist()
        finally:
            os.close(fd)
        return {"status": "requires_factory_execution" if pending else report["status"],
                "maintenance_version": 2, "stage": stage, "state_file": str(output),
                "pending_plan": pending, "runner_status": report["status"],
                "provider_requests": invocation_requests, "database_requests": 0, "writes": 0,
                "next_scheduler_version": report.get("next_scheduler_version"),
                "next_batch_sequence": report.get("next_batch_sequence"),
                "next_step": "Execute only pending_plan.sql through the native Supabase tool and save the actual result; "
                             "use a new owner-only output state for the next stage. Never repeat HTTP after unknown outcomes."}

    def maintain(self, *, input_file=None, claim_file=None, apply=False, via_factory=False,
                 max_requests=20, max_items=50) -> dict:
        """Prepare, claim, execute once, then hand off one atomic DB commit."""
        from scrapers.maintenance import (consume_execution, context_from_bootstrap, current_gap_updates,
                                         execute_maintenance, plan_maintenance)
        bounded(max_requests, 20, minimum=0)
        bounded(max_items, 50)
        if not input_file:
            if apply:
                raise ServiceError("maintenance_context_required", "Load and save a private bootstrap candidate context first.")
            pending = factory_sql_plan("bootstrap", {"include_candidates": True, "candidate_limit": 50})
            pending["next_step"] = "Execute the read, save its response as owner-only JSON, then run maintain --input-file FILE."
            return pending
        data = self._private_input(input_file)
        if "maintenance_plan" in data:
            prepared = data
            plan = prepared.get("maintenance_plan")
            if not isinstance(plan, dict):
                raise ServiceError("invalid_input", "The prepared maintenance plan is malformed.")
        else:
            if apply:
                raise ServiceError("maintenance_plan_required", "Prepare a maintenance plan before executing its database claim.")
            snapshot = data.get("bootstrap", data)
            if (snapshot.get("automation") or {}).get("status") != "active":
                return {"status": "blocked", "blocker": "automation_not_verified_active",
                        "note": "Read and record actual Factory status first. A paused or unknown job permits no maintenance claim.",
                        "writes": 0, "provider_requests": 0, "database_requests": 0}
            try:
                plan = plan_maintenance(context_from_bootstrap(snapshot),
                                        max_requests=max_requests, max_items=max_items)
            except (ValueError, TypeError, KeyError):
                raise ServiceError("invalid_input", "Use a valid private bootstrap v1 candidate context.") from None
            if not plan["schedule"]["maintenance_due"]:
                return {"status": "not_due", "schedule": plan["schedule"],
                        "note": "The current weekly slot is already complete. Stale long-tail rows do not trigger another run.",
                        "writes": 0, "provider_requests": 0, "database_requests": 0}
            if not max_requests and plan["provider_plan"]["jobs"]:
                return {"status": "budget_exhausted", "schedule": plan["schedule"],
                        "note": "Provider work is pending but no requests are allocated. Do not mark the weekly slot refreshed.",
                        "writes": 0, "provider_requests": 0, "database_requests": 0}
            if not plan["requested_sources"]:
                return {"status": "permission_hold", "schedule": plan["schedule"],
                        "gaps": current_gap_updates(plan.get("gaps", [])),
                        "note": "No registered source can be claimed. No claim or provider request was made.",
                        "writes": 0, "provider_requests": 0, "database_requests": 0}
            arguments = {
                "run_id": str(uuid4()), "expected_scheduler_version": plan["scheduler_version"],
                "person_ids": plan["selected_person_ids"], "sources": plan["requested_sources"],
                "scope": plan["schedule"]["scope"], "max_requests": plan["provider_plan"]["max_requests"],
                "max_items": max_items,
                "lease_seconds": 900,
            }
            prepared = {"maintenance_version": 1, "run_id": arguments["run_id"],
                        "maintenance_plan": plan, "claim_plan": factory_sql_plan("maintenance_claim", arguments)}
        claim_arguments = (prepared.get("claim_plan") or {}).get("arguments")
        if not isinstance(claim_arguments, dict):
            raise ServiceError("invalid_input", "The prepared database claim is missing.")
        try:
            identifier = str(UUID(str(prepared["run_id"])))
            selected = [person_id(value) for value in plan["selected_person_ids"]]
            provider = plan["provider_plan"]
            expected = {"run_id": identifier, "expected_scheduler_version": plan["scheduler_version"],
                        "person_ids": selected, "sources": plan.get("requested_sources", provider["sources"]),
                        "scope": plan["schedule"]["scope"],
                        "max_requests": bounded(provider["max_requests"], 20, minimum=0),
                        "max_items": bounded(provider["max_items"], 50), "lease_seconds": 900}
        except (ValueError, TypeError, KeyError):
            raise ServiceError("invalid_input", "The prepared maintenance selection is malformed.") from None
        if claim_arguments != expected or len(selected) != len(set(selected)) or len(selected) > 50:
            raise ServiceError("invalid_input", "The frozen selection and database claim do not match.")
        # Regenerate typed SQL rather than trusting executable text from a file.
        prepared["claim_plan"] = factory_sql_plan("maintenance_claim", expected)
        if not apply:
            return {**prepared, "status": "planned", "dry_run": True, "writes": 0,
                    "provider_requests": 0, "database_requests": 0,
                    "next_step": "Execute claim_plan through Factory, save the actual receipt, then apply this saved prepared plan with --claim-file."}
        if not via_factory or not claim_file:
            raise ServiceError("maintenance_claim_required", "Apply requires --via-factory and an actual executed --claim-file receipt.")
        receipt = self._private_input(claim_file)
        metadata_only = expected["max_requests"] == 0 and not provider.get("jobs")
        permits_execution = (receipt.get("execute_provider_reads") is True or
                             (metadata_only and receipt.get("execute_provider_reads") is False))
        if (receipt.get("status") != "claimed" or not permits_execution or receipt.get("run_id") != identifier):
            raise ServiceError("maintenance_claim_not_executable", "The receipt does not authorize a first execution of this claimed run.")
        if receipt.get("person_ids") != selected:
            raise ServiceError("maintenance_claim_invalid", "The receipt's ordered existing-person selection does not match the frozen plan.")
        if any((receipt.get("target_sequences") or {}).get(value) != sequence
               for value, sequence in plan.get("target_sequences", {}).items()):
            raise ServiceError("maintenance_claim_invalid", "Per-person target rotation changed; read a fresh bootstrap before external requests.")
        try:
            expires = datetime.fromisoformat(receipt["lease_expires_at"].replace("Z", "+00:00"))
            if expires.tzinfo is None:
                raise ValueError
            expires = expires.astimezone(timezone.utc)
            now = datetime.now(timezone.utc)
            if expires <= now or (expires - now).total_seconds() > 1800:
                raise ValueError
            claim_version = receipt["claim_version"]
            if (isinstance(claim_version, bool) or not isinstance(claim_version, int) or
                    claim_version != expected["expected_scheduler_version"] + 1):
                raise ValueError
            budget = receipt["budget"]
            request_cap = bounded(budget["max_requests"], expected["max_requests"], minimum=0)
            item_cap = bounded(budget["max_items"], expected["max_items"])
            allowed = receipt["allowed_sources"]
            if not isinstance(allowed, list) or any(source not in expected["sources"] for source in allowed):
                raise ValueError
            cursor_version = receipt["expected_cursor_version"]
            if isinstance(cursor_version, bool) or not isinstance(cursor_version, int) or cursor_version < 0:
                raise ValueError
        except (ValueError, TypeError, KeyError):
            raise ServiceError("maintenance_claim_invalid", "The lease, reserved budget, or allowed sources are invalid or expired.") from None
        profiles = self.reader.read("builders", {
            "select": "id,github_username", "id": "in.(" + ",".join(selected) + ")",
            "limit": len(selected), "order": "id.asc",
        }) if selected else []
        stored = {row["id"]: row for row in profiles}
        if set(stored) != set(selected):
            raise ServiceError("not_found", "Some selected existing people could not be verified; no provider request was made.")
        for job in provider.get("jobs", []):
            if str(job.get("target", "")).startswith("user:"):
                login = str(stored.get(job.get("person_id"), {}).get("github_username") or "").lower()
                if job["source"] != "github" or job["target"] != "user:" + login:
                    raise ServiceError("identity_changed", "A stored GitHub identity changed; no provider request was made.")
        effective = {**provider, "max_requests": request_cap, "max_items": item_cap,
                     "sources": allowed, "jobs": [job for job in provider.get("jobs", [])
                                                   if job.get("source") in allowed]}
        blocked_gaps = [{
            "kind": "source_blocked", "source": row["source"],
            "evidence": {"claim_run_id": identifier, "reason": row.get("reason", "blocked")},
            "next_action": "Honor the authoritative claim's source hold; inspect source health and do not retry early or bypass permission.",
        } for row in receipt.get("blocked_sources", []) if isinstance(row, dict) and
                       row.get("source") in expected["sources"]]
        execution = {**plan, "provider_plan": effective,
                     "gaps": blocked_gaps + plan.get("gaps", []),
                     "people_with_jobs": list(dict.fromkeys(job["person_id"] for job in effective["jobs"]))}
        gaps = current_gap_updates(plan.get("gaps", []))
        now = datetime.now(timezone.utc)
        day_end = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        deadline = min(expires, day_end) - timedelta(seconds=60)
        if deadline <= now:
            raise ServiceError("lease_near_expiry", "The lease or UTC day is inside the commit margin. No provider request was made; do not retry this reservation early.")
        try:
            marker = consume_execution(identifier, ROOT / "tmp")
        except FileExistsError:
            raise ServiceError("maintenance_already_executed", "This run already entered external execution. Verify or commit its saved result; do not fetch again.") from None
        try:
            report = execute_maintenance(execution, allow_network=True, runner=self._refresh_runner,
                                         deadline_at=deadline)
        except Exception:
            raise ServiceError("maintenance_usage_unknown", "Execution failed after reservation. Usage is unknown, not zero; do not retry this run.") from None
        result = report["refresh"]
        if result.get("complete") is not True:
            result["cursor"] = {}
        if not result.get("requests_used") and result.get("status") == "empty":
            result["status"] = "no_op"
        result["maintenance"] = {
            "resource_discovery_status": "not_configured", "new_resources": [],
            "slot_id": plan["schedule"]["slot_id"],
            "provider_deadline_at": deadline.isoformat(),
        }
        gaps = current_gap_updates(report.get("gaps", []))
        pending = factory_sql_plan("maintenance_commit", {
            "run_id": identifier, "claim_version": claim_version, "result": result,
            "visited_person_ids": report["visited_person_ids"], "gap_updates": gaps,
        })
        path = ROOT / "tmp" / ("macondo_maintenance_commit_" + identifier + ".json")
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                                 getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(descriptor, "w") as stream:
                json.dump(pending, stream, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            raise ServiceError("maintenance_usage_unknown", "Provider reads may have run but the commit handoff could not be saved. Keep the reservation; do not fetch again.") from None
        return {"status": "requires_factory_execution", "operation": "maintenance_commit",
                "run_id": identifier, "persistence_plan_file": str(path),
                "persistence_status": "not_executed", "refresh_status": report["status"],
                "provider_requests": report["provider_requests"], "items_used": result.get("items_used", 0),
                "observations_pending": len(result.get("observations", [])),
                "visited_person_ids": report["visited_person_ids"], "gaps": gaps,
                "new_resources": [], "resource_discovery_status": "not_configured",
                "execution_marker_file": marker, "local_files_written": 2,
                "database_requests": int(bool(selected)), "writes": 0,
                "next_step": "Execute the saved typed commit plan through Factory, then verify its receipt. Do not repeat provider execution."}

    def evidence(self, identifier, *, limit=20) -> dict:
        return {"status": "ok", "observations": self._store_call(
            "observations", person_id(identifier), limit=bounded(limit)),
            "coverage": "Recorded evidence only. A linked artifact is not proof of authorship or current enrollment.",
            "writes": 0, "provider_requests": 0}

    @staticmethod
    def _private_input(filename, *, sanitize=True) -> dict:
        path = Path(filename)
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            raise ServiceError("invalid_input", "Use an absolute path to an existing regular private JSON file.")
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ServiceError("invalid_input", "Evidence bundles must be owned by the current user and readable only by that owner (mode 600).")
        if info.st_size > 4 * 1024 * 1024:
            raise ServiceError("invalid_input", "Evidence bundle exceeds the 4 MB limit.")
        try:
            with path.open() as stream:
                data = json.load(stream)
        except (ValueError, OSError):
            raise ServiceError("invalid_input", "Evidence bundle is not readable JSON.") from None
        if not isinstance(data, dict):
            raise ServiceError("invalid_input", "Evidence bundle must be an object.")
        observations = data.get("observations", [])
        if not isinstance(observations, list) or len(observations) > 1000 or any(not isinstance(row, dict) for row in observations):
            raise ServiceError("invalid_input", "Evidence bundle accepts at most 1000 structured observations.")
        return clean_output(data) if sanitize else data

    # -- Interactive find (locked 043 envelopes; 044 dispatch pending) --

    def find_index_step(self, query=None, *, limit=10, after=None, filters=None) -> dict:
        """Read-only private index page, always the first find step."""
        from scrapers.find_people import query_text
        arguments = {}
        if query is not None:
            text = query_text(query)
            if len(text) > 256:
                raise ServiceError("invalid_input", "The find query is limited to 256 characters.")
            arguments["query"] = text
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 30:
            raise ServiceError("invalid_input", "Find pages hold 1 to 30 results; the default is 10.")
        arguments["limit"] = limit
        if after is not None:
            if not isinstance(after, str) or not 1 <= len(after) <= 700:
                raise ServiceError("invalid_input", "Continue with the exact opaque 'after' key from a prior page.")
            arguments["after"] = after
        if filters is not None:
            arguments["filters"] = _find_filters(filters)
        plan = _v2_plan("find_index", arguments)
        plan["next_step"] = ("Execute the read through Factory, save the owner-only receipt, then run "
                             "find --query QUERY --index-file FILE. The index is always read before any "
                             "provider lookup.")
        return plan

    def find_claim_step(self, *, max_lookups=10, source_budgets=None, lease_seconds=900) -> dict:
        """Interactive UTC-day lookup reservation, always before any provider HTTP."""
        if isinstance(max_lookups, bool) or not isinstance(max_lookups, int) or not 1 <= max_lookups <= 30:
            raise ServiceError("invalid_input", "Interactive lookups are 1 to 30 per claim; the default is 10.")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 60 <= lease_seconds <= 1800:
            raise ServiceError("invalid_input", "Lookup leases are 60 to 1800 seconds and never cross UTC midnight.")
        arguments = {"request_id": str(uuid4()), "max_lookups": max_lookups,
                     "lease_seconds": lease_seconds}
        # This CLI implements the OpenAlex topic route. Reserve that source
        # explicitly rather than depending on an unspecified server default.
        if source_budgets is None:
            source_budgets = {"openalex": max_lookups}
        if source_budgets is not None:
            if (not isinstance(source_budgets, dict) or not source_budgets
                    or any(not isinstance(key, str) or isinstance(value, bool)
                           or not isinstance(value, int) or not 0 <= value <= 30
                           for key, value in source_budgets.items())
                    or sum(source_budgets.values()) > max_lookups):
                raise ServiceError("invalid_input",
                                   "Source budgets are registry source ids with 0 to 30 lookups inside the "
                                   "claim total.")
            arguments["source_budgets"] = dict(source_budgets)
        plan = _v2_plan("lookup_claim", arguments)
        plan["next_step"] = ("Execute the claim through Factory, save the receipt, then run find --live "
                             "--lookup-receipt FILE. No provider request may run before this reservation.")
        return plan

    def find(self, query, *, index_file, ror_id=None, live=False, lookup_receipt_file=None,
             max_lookups=10, limit=10, session_file=None, now=None, _execute=None) -> dict:
        """Ephemeral find session: index first, optional claimed live lookup, nothing stored."""
        from scrapers.find_people import (MAX_LOOKUPS, _now, consume_lookup, create_session,
                                          query_text, save_session)
        text = query_text(query)
        if len(text) > 256:
            raise ServiceError("invalid_input", "The find query is limited to 256 characters.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 30:
            raise ServiceError("invalid_input", "Find pages hold 1 to 30 results; the default is 10.")
        if isinstance(max_lookups, bool) or not isinstance(max_lookups, int) or not 1 <= max_lookups <= MAX_LOOKUPS:
            raise ServiceError("invalid_input", f"Live lookups are 1 to {MAX_LOOKUPS}; the default is 10.")
        moment = _now(now)
        if not index_file:
            raise ServiceError("index_required",
                               "Find is index-first: execute the find_index plan, save the receipt, and pass "
                               "--index-file. Provider search never runs before the private index read.")
        index_result = self._private_input(index_file, sanitize=False)
        # Validate the entire index before claiming execution or calling a provider.
        session = create_session(text, index_result, None, limit=limit, now=moment)
        if session_file:
            path = Path(session_file)
            if (not path.is_absolute() or not path.parent.is_dir()
                    or path.exists() or path.is_symlink()):
                raise ServiceError("invalid_input", "Use a new absolute session-file path.")
        lookup_result, report, finish_plan = None, None, None
        if live:
            if session["index"].get("after") is not None:
                raise ServiceError("index_continuation_required",
                                   "Follow the index's after key before provider lookup; the stored scan is incomplete.")
            receipt, request_id, lease = self._lookup_receipt(lookup_receipt_file, moment)
            openalex_budget = receipt["budget"]["source_budgets"].get("openalex", 0)
            if openalex_budget < 1:
                raise ServiceError("lookup_claim_invalid", "The claim reserves no OpenAlex lookups.")
            target = {"query": text}
            if len(text) > 200:
                raise ServiceError("invalid_input", "The live OpenAlex topic query is limited to 200 characters.")
            if ror_id is not None:
                if not isinstance(ror_id, str) or not re.fullmatch(r"0[a-z0-9]{8}", ror_id):
                    raise ServiceError("invalid_input", "Use the nine-character public ROR identifier.")
                target["ror_id"] = ror_id
            from scrapers import providers
            from scrapers.scouting_store import MANAGEMENT_OPERATIONS
            if _execute is None and not {"lookup_finish", "lookup_keep"} <= MANAGEMENT_OPERATIONS:
                raise ServiceError("lookup_dispatch_unavailable",
                                   "The lookup settlement bridge is not wired locally. No provider request was made.")
            request_cap = min(20, max_lookups, openalex_budget)
            try:
                lookup_plan = providers.plan_lookup(
                    {"source": "openalex", "identifier_kind": "people_search", "target": target},
                    max_requests=request_cap, max_items=30,
                    max_bytes_per_run=16384, max_cost_usd=0.002, max_graphql_points=100)
            except ValueError:
                raise ServiceError("lookup_rejected",
                                   "The lookup facade rejected the bounded people search.") from None
            deadline = lease - timedelta(seconds=30)
            if deadline <= moment:
                raise ServiceError("lease_expired", "The interactive lookup lease expired.")
            execute = _execute or providers.execute_refresh
            consume_lookup(request_id, LOOKUP_EXECUTION_DIR)
            try:
                result = execute(lookup_plan, allow_network=True, deadline_at=deadline)
            except Exception:
                # Unknown usage is charged conservatively. Never rerun HTTP to
                # recover a provider failure, and never include exception text.
                result = {"status": "failed", "complete": False, "requests_used": request_cap,
                          "persistence_mode": "lookup", "persistable": False,
                          "observations": [], "candidates": [],
                          "errors": [{"source": "openalex", "code": "execution_usage_unknown"}]}
            if not isinstance(result, dict):
                result = {}
            requests_used = result.get("requests_used")
            if (isinstance(requests_used, bool) or not isinstance(requests_used, int)
                    or not 0 <= requests_used <= request_cap):
                requests_used = request_cap
                result = {"status": "failed", "complete": False, "requests_used": requests_used,
                          "persistence_mode": "lookup", "persistable": False,
                          "observations": [], "candidates": [],
                          "errors": [{"source": "openalex", "code": "execution_usage_unknown"}]}
            lookup_result = {"persistence_mode": "lookup", "persistable": False,
                             "requests_used": requests_used,
                             "telemetry": result.get("telemetry", {}),
                             "candidates": result.get("candidates") or [],
                             "observations": result.get("observations") or []}
            try:
                if result.get("persistence_mode") != "lookup" or result.get("persistable") is not False:
                    raise ServiceError("lookup_failed", "Provider output is not explicitly ephemeral.")
                materialized = providers.materialize_person_candidates(result, observed_at=moment.isoformat())
                materialized_ids = {fact["data"]["openalex_author_id"] for fact in materialized}
                # Display the same compact unconfirmed fact that would be kept.
                # Never show a second, different candidate envelope for it.
                lookup_result["observations"] = lookup_result["observations"] + materialized
                lookup_result["candidates"] = [
                    wrapper for wrapper in lookup_result["candidates"]
                    if not isinstance(wrapper, dict) or not isinstance(wrapper.get("candidate"), dict)
                    or (wrapper["candidate"].get("author") or {}).get("id") not in materialized_ids
                ]
                session = create_session(text, index_result, lookup_result, limit=limit, now=moment)
            except (ServiceError, ValueError, TypeError, AttributeError):
                # Discard malformed content, but always produce a settlement plan
                # for requests that already happened.
                result = {"status": "failed", "complete": False,
                          "errors": [{"source": "openalex", "code": "invalid_lookup_result"}]}
                session = create_session(text, index_result, None, limit=limit, now=moment)
                session["usage"]["requests_used"] = requests_used
            report = {"status": result.get("status"), "complete": result.get("complete") is True,
                      "requests_used": requests_used, "request_id": request_id}
            finish_arguments = _lookup_finish_arguments(
                request_id, requests_used, result, session,
                source=lookup_plan["jobs"][0]["source"])
            session["lookup"] = {"request_id": request_id,
                                 "result_manifest": finish_arguments["result_manifest"]}
            finish_plan = _v2_plan("lookup_finish", finish_arguments)
        saved = save_session(session_file, session) if session_file else None
        response = {"status": ("partial" if session["index"].get("after") is not None
                               else "complete" if not report or report["complete"] else "partial"),
                    "live": bool(live), "session": session, "saved_session": saved,
                    "lookup": report, "finish_plan": finish_plan, "writes": 0,
                    "message": "Results are ephemeral; unkept results are never stored."}
        if finish_plan is not None:
            response["next_step"] = ("Execute finish_plan to settle the reservation, then keep explicit "
                                     "result ids with find --session-file FILE --keep IDS "
                                     "--finish-receipt FILE.")
        return response

    def find_keep(self, session_file, result_ids, *, finish_receipt_file=None, now=None) -> dict:
        """Plan persistence of explicitly selected live facts only (locked 043 lookup_keep)."""
        from scrapers.find_people import _now, manifest_entry, select_kept
        moment = _now(now)
        if not session_file:
            raise ServiceError("invalid_input", "Pass --session-file with the saved find session.")
        session = self._private_input(session_file, sanitize=False)
        rows = select_kept(session, result_ids, now=moment)
        if any(row["origin"] != "source_fact" for row in rows):
            raise ServiceError("keep_not_persistable",
                               "Only live lookup facts can be kept. Index entries are already stored and "
                               "identity candidates need a separately defined proposal operation.")
        if not finish_receipt_file:
            raise ServiceError("lookup_finish_required",
                               "Pass --finish-receipt with the executed lookup_finish receipt so the keep "
                               "binds to its request id and receipt version.")
        receipt = self._private_input(finish_receipt_file, sanitize=False)
        try:
            token = receipt["keep_token"]
            request_id = str(UUID(str(token["request_id"])))
            version = token["receipt_version"]
            expires = datetime.fromisoformat(str(token["expires_at"]).replace("Z", "+00:00"))
            if (receipt.get("status") != "finished" or expires.tzinfo is None
                    or receipt.get("request_id") != request_id
                    or (session.get("lookup") or {}).get("request_id") != request_id
                    or isinstance(version, bool) or not isinstance(version, int) or version < 1):
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ServiceError("lookup_finish_invalid",
                               "The finish receipt must be status finished with a valid keep token.") from None
        if expires.astimezone(timezone.utc) <= moment:
            raise ServiceError("lease_expired", "The keep token expired; run the lookup again.")
        manifest = (session.get("lookup") or {}).get("result_manifest") or {}
        entries = manifest.get("results")
        if (not isinstance(entries, list) or len(entries) > 30
                or any(not isinstance(entry, dict) for entry in entries)):
            raise ServiceError("lookup_finish_invalid", "The saved result manifest is malformed.")
        by_id = {entry.get("result_id"): entry for entry in entries
                 if isinstance(entry.get("result_id"), str)}
        if len(by_id) != len(entries) or any(by_id.get(row["result_id"]) != manifest_entry(row) for row in rows):
            raise ServiceError("lookup_finish_invalid", "Selected content differs from the saved finish manifest.")
        arguments = {"request_id": request_id,
                     "selected": [{"result_id": row["result_id"], "fact": row["content"]} for row in rows],
                     "expected_receipt": version}
        plan = _v2_plan("lookup_keep", arguments)
        return {**plan, "selected_count": len(rows), "writes": 0,
                "message": "Only these explicitly selected facts would persist, digest-checked against the "
                           "finish manifest. Nothing was written."}

    def _lookup_receipt(self, filename, moment):
        """Locked 043 interactive claim receipt; an exact replay never re-executes provider reads."""
        if not filename:
            raise ServiceError("lookup_claim_required",
                               "Live find needs an interactive lookup claim first: run find --claim, execute "
                               "the reservation, then pass --lookup-receipt. No provider request runs "
                               "without it.")
        receipt = self._private_input(filename, sanitize=False)
        status = receipt.get("status")
        if status in {"storage_hold", "interactive_budget_exhausted"}:
            raise ServiceError("lookup_claim_refused",
                               "The interactive lookup claim was refused; no reservation exists and no "
                               "provider request may run.")
        if status != "claimed" or receipt.get("execute_provider_reads") is not True:
            raise ServiceError("lookup_claim_not_executable",
                               "The receipt does not authorize a first lookup execution; an exact replay "
                               "(already_claimed) never re-executes provider reads.")
        try:
            request_id = str(UUID(str(receipt["request_id"])))
            lease = datetime.fromisoformat(str(receipt["lease_expires_at"]).replace("Z", "+00:00"))
            if lease.tzinfo is None:
                raise ValueError
            lease = lease.astimezone(timezone.utc)
            day = receipt["day"]
            budget = receipt["budget"]
            max_lookups = budget["max_lookups"]
            source_budgets = budget["source_budgets"]
            remaining = budget.get("remaining_day_lookups")
            version = receipt["claim_version"]
            control_bytes = receipt.get("control_reserved_bytes")
            if (isinstance(version, bool) or not isinstance(version, int) or version < 1
                    or type(control_bytes) is not int or not 1 <= control_bytes <= 1_000_000):
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ServiceError("lookup_claim_invalid",
                               "The lookup receipt is missing its request id, day, lease or budget.") from None
        if not isinstance(day, str) or day != moment.date().isoformat() or lease.date().isoformat() != day:
            raise ServiceError("lookup_claim_invalid",
                               "The interactive lease must stay inside its claimed UTC day.")
        if lease <= moment or lease - moment > timedelta(seconds=1800):
            raise ServiceError("lease_expired", "The interactive lookup lease is expired or invalid.")
        if (isinstance(max_lookups, bool) or not isinstance(max_lookups, int) or not 1 <= max_lookups <= 30
                or not isinstance(source_budgets, dict) or not source_budgets
                or any(not isinstance(key, str) or isinstance(value, bool) or not isinstance(value, int)
                       or not 0 <= value <= 30 for key, value in source_budgets.items())
                or sum(source_budgets.values()) > max_lookups
                or (remaining is not None and (isinstance(remaining, bool) or not isinstance(remaining, int)
                                               or remaining < 0))):
            raise ServiceError("lookup_claim_invalid", "The claimed lookup budget is malformed.")
        return receipt, request_id, lease

    def rank_snapshot(self, filename, *, lane="people") -> dict:
        data = self._private_input(filename)
        people = data.get("people")
        if not isinstance(people, list) or not 1 <= len(people) <= 50 or any(not isinstance(row, dict) for row in people):
            raise ServiceError("invalid_input", "Supply between one and fifty safe people records.")
        safe_fields = set(PERSON_FIELDS.split(","))
        projected = []
        for row in people:
            person = {key: value for key, value in row.items() if key in safe_fields}
            handle = row.get("huggingface_username")
            if handle is not None:
                from scrapers.sources.huggingface import plan_jobs
                jobs = plan_jobs({"id": row.get("id"), "huggingface_username": handle})
                if (not isinstance(handle, str) or not jobs
                        or jobs[0].get("identifier_kind") != "hf_author"
                        or jobs[0].get("target") != handle.strip()):
                    raise ServiceError("invalid_input", "Use an explicit valid known Hugging Face account handle.")
                # Bundle-only private route context, never a builders column.
                person["huggingface_username"] = handle.strip()
            projected.append(person)
        people = projected
        identifiers = {person_id(row.get("id")) for row in people}
        if len(identifiers) != len(people):
            raise ServiceError("invalid_input", "People must have unique UUIDs.")
        signals = data.get("signals", [])
        if not isinstance(signals, list) or len(signals) > 1000 or any(not isinstance(row, dict) for row in signals):
            raise ServiceError("invalid_input", "Supply at most 1000 structured signals.")
        grouped = {}
        for row in signals + data.get("observations", []):
            identifier = row.get("person_id") or row.get("builder_id")
            if identifier not in identifiers:
                raise ServiceError("invalid_input", "Every evidence row must link to a supplied person UUID.")
            content = row.get("data") if isinstance(row.get("data"), dict) else {}
            grouped.setdefault(identifier, []).append({**content, **row, "kind": row.get("kind") or content.get("kind")})
        from scrapers.scouting_ranker import rank_people
        context = {"lane": lane, "candidate_pool_complete": False, "evidence_complete": False}
        if data.get("as_of"):
            context["as_of"] = since_date(data["as_of"])
        return {"status": "ok", "people": rank_people(people, grouped, context=context),
                "coverage": "Only the supplied candidate and evidence bundle. No database or public-profile fields were changed.",
                "provider_requests": 0, "database_requests": 0, "writes": 0}

    def _signals(self, ids: list[str]) -> list[dict]:
        if not ids:
            return []
        return self.reader.read("company_formation_signals", {
            "select": SIGNAL_FIELDS, "builder_id": "in.(" + ",".join(ids) + ")",
            "limit": 200, "order": "observed_at.desc",
        })

    def _rank(self, people: list[dict], signals: list[dict], lane: str, sort="evidence") -> list[dict]:
        if self._ranker:
            return self._ranker(people, signals, lane=lane)
        from scrapers.scouting_ranker import rank_people
        evidence = {}
        for row in signals:
            evidence.setdefault(row["builder_id"], []).append(row)
        return rank_people(people, evidence_by_person=evidence, context={
            "lane": lane, "sort": sort, "candidate_pool_complete": False, "evidence_complete": False,
        })

    @staticmethod
    def _shortlist(person: dict) -> dict:
        if "scouting_rank" not in person:
            return person
        rank = person["scouting_rank"]
        coverage = rank.get("coverage", {})
        def brief(value):
            value = str(value or "")
            return value if len(value) <= 40 else value[:37] + "..."
        citations = []
        for row in rank.get("citations", []):
            url = row.get("url")
            if isinstance(url, str) and len(url) <= 240:
                observed = row.get("observed_at")
                citations.append({"url": url, "observed_at": observed[:10] if isinstance(observed, str) else None})
            if len(citations) == 2:
                break
        explanations = [{
            "reason": brief(row.get("reason"))
        } for row in rank.get("explanations", [])[:1]]
        return {key: person.get(key) for key in
                ("id", "name", "university", "student_status", "builder_score")} | {
            "scouting_rank": {
                "rank": rank.get("rank"), "score": rank.get("score"),
                "lane_scores": rank.get("lane_scores"), "heuristic": True,
                "coverage": {
                    "candidate_pool_complete": coverage.get("candidate_pool_complete"),
                    "evidence_complete": coverage.get("evidence_complete"),
                    "warnings": [brief(value) for value in coverage.get("warnings", [])[:1]],
                },
                "citations": citations, "explanations": explanations,
            },
        }

    def search(self, query: str = "", *, school=None, sector=None, degree=None,
               lane="people", limit=10, sort="evidence", full_evidence=False) -> dict:
        bounded(limit)
        if len(query) > 500:
            raise ServiceError("invalid_input", "Search text must be at most 500 characters.")
        intent = search_intent(query, school, sector, degree)
        candidate_order = {"people": "builder_score", "talent": "builder_score", "research": "research_impact_score",
                           "formation": "company_formation_score"}.get(lane)
        if not candidate_order:
            raise ServiceError("invalid_input", "Choose people, talent, research, or formation.")
        if sort not in {"evidence", "review_priority"}:
            raise ServiceError("invalid_input", "Choose evidence or review_priority sorting.")
        params = {
            "select": PERSON_FIELDS + ",company_formation_signals(" + SIGNAL_FIELDS + ")",
            "limit": min(50, max(20, limit * 2)),
            "order": candidate_order + ".desc,id.asc",
            "company_formation_signals.limit": EVIDENCE_PER_PERSON,
            "company_formation_signals.order": "observed_at.desc,id.asc",
        }
        if lane == "formation":
            params["select"] = PERSON_FIELDS + ",company_formation_signals!inner(" + SIGNAL_FIELDS + ")"
            params["company_formation_signals.signal_type"] = (
                "in.(founder_language,founder_role,company_affiliation,accelerator_participation,"
                "research_translation,team_formation,product_launch,customer_evidence,funding_round,hiring_signal)"
            )
        for key, field in [("school", "university"), ("sector", "sector"), ("degree", "degree_level")]:
            if intent[key]:
                params[field] = "eq." + _literal(intent[key])
        if intent["terms"]:
            clauses = []
            for term in intent["terms"]:
                clauses.extend(f"{field}.ilike.{_literal('*' + term + '*')}"
                               for field in ("name", "bio", "university", "github_username", "formation_company", "sector"))
                clauses.append("research_topics.cs.{" + _literal(term.lower()) + "}")
            params["or"] = "(" + ",".join(clauses) + ")"
        cohort_params = [("selected_lane", params)]
        if lane == "people":
            cohort_params = [
                ("talent", {**params, "order": "builder_score.desc,id.asc", "limit": 50}),
                ("research", {**params, "order": "research_impact_score.desc,id.asc", "limit": 50}),
                ("review_priority", {**params, "order": "scouting_priority.asc,id.asc",
                                     "scouting_priority": "not.is.null", "limit": 30}),
            ]
        # Independent bounded reads overlap; no provider call or DB write.
        with ThreadPoolExecutor(max_workers=len(cohort_params)) as pool:
            responses = list(pool.map(lambda pair: self.reader.read("builders", pair[1]), cohort_params))
        by_id = {}
        cohorts = []
        for (name, options), rows in zip(cohort_params, responses):
            cohorts.append({"name": name, "order": options["order"], "limit": options["limit"],
                            "returned": len(rows), "may_be_truncated": len(rows) == options["limit"]})
            for row in rows:
                by_id.setdefault(row["id"], row)
        people = [by_id[identifier] for identifier in sorted(by_id)]
        signals = []
        capped = []
        for row in people:
            evidence = row.pop("company_formation_signals", [])
            signals.extend(evidence)
            if len(evidence) == EVIDENCE_PER_PERSON:
                capped.append(row["id"])
        candidate_limit = sum(options["limit"] for _, options in cohort_params)
        ranked = self._rank(people, signals, lane, sort=sort)[:limit]
        shown = ranked if full_evidence else [self._shortlist(row) for row in ranked]
        return {"status": "ok", "people": shown,
                "intent": intent, "lane": lane, "candidate_count": len(people),
                "sort": sort, "candidate_limit": candidate_limit, "candidate_cohorts": cohorts,
                "candidate_order": [row["order"] for row in cohorts] if lane == "people" else params["order"],
                "database_requests": len(cohorts),
                "candidates_may_be_truncated": any(row["may_be_truncated"] for row in cohorts),
                "coverage": "Bounded candidate set, not an exhaustive ranking of the database.",
                "evidence_per_person_limit": EVIDENCE_PER_PERSON,
                "people_with_possibly_truncated_evidence": capped,
                "evidence_display_truncated": not full_evidence,
                "full_evidence_available": "person UUID; evidence UUID --via-factory; search --full-evidence",
                "student_status_caveat": "Stored assessment, not fresh enrollment verification.",
                "writes": 0, "provider_requests": 0}

    def person(self, identifier: str, lane="people") -> dict:
        identifier = person_id(identifier)
        people = self.reader.read("builders", {
            "select": PERSON_FIELDS, "id": "eq." + identifier, "limit": 1,
        })
        if not people:
            return {"status": "not_found", "person_id": identifier}
        signals = self._signals([identifier])
        memberships = self.reader.read("lab_members", {
            "select": "lab_id,role,is_current,source,created_at", "builder_id": "eq." + identifier, "limit": 30,
        })
        projects = self.reader.read("projects", {
            "select": "name,description,url,repo_url,is_winner,stars,created_at",
            "builder_id": "eq." + identifier, "limit": 20, "order": "created_at.desc",
        })
        return {"status": "ok", "people": self._rank(people, signals, lane),
                "signals": signals, "lab_memberships": memberships, "projects": projects,
                "evidence_coverage": {"signals_limit": 200, "signals_may_be_truncated": len(signals) == 200,
                                      "lab_memberships_limit": 30, "projects_limit": 20,
                                      "lab_memberships_may_be_truncated": len(memberships) == 30,
                                      "projects_may_be_truncated": len(projects) == 20},
                "company_status": "Unknown unless dated evidence establishes it; not inferred from score.",
                "writes": 0, "provider_requests": 0}

    def status(self, *, live=True) -> dict:
        result = {"status": "ok" if self.reader.configured else "credentials_not_configured",
                  "database_configured": self.reader.configured, "schedules": "paused",
                  "paid_providers": "disabled", "default_mode": "read-only",
                  "private_lists": "Use the Factory bridge; direct anonymous access is blocked.",
                  "provider_requests": 0, "writes": 0}
        result["credential_role"] = getattr(self.reader, "credential_role", "fixture")
        result["direct_private_writes"] = "available_if_schema_ready" if result["credential_role"] == "service_role" else "blocked"
        result["factory_bridge"] = "Use --via-factory to prepare validated privileged operations; execution is separate."
        result["private_schema_status"] = "not_checked"
        from scrapers.providers import list_providers
        result["providers"] = list_providers()
        if live and self.reader.configured:
            health = self.reader.read("get_source_health", rpc=True)
            result["source_health"] = [{
                key: row.get(key) for key in (
                    "source", "last_status", "last_run_at", "records_found",
                    "records_written", "records_failed", "hours_since_success"
                )
            } | {"has_error": bool(row.get("error_message"))} for row in health]
            try:
                readiness = self.reader.read("macondo_chat_readiness", rpc=True)
                if isinstance(readiness, dict):
                    result["bridge_readiness"] = readiness
                    result["private_schema_status"] = readiness.get("status", "not_ready")
                else:
                    result["private_schema_status"] = "not_ready"
            except ServiceError:
                result["private_schema_status"] = "readiness_unavailable"
        return result

    def catalog(self, kind: str, *, school=None, limit=20) -> dict:
        bounded(limit)
        selects = {
            "labs": "id,name,university,description,website_url,focus_areas,updated_at",
            "resources": "id,group_name,university,group_type,description",
            "spinouts": "id,lab_id,name,description,year_founded,founders,funding_stage,website_url,created_at",
        }
        tables = {"labs": "labs", "resources": "student_groups", "spinouts": "lab_spinouts"}
        if kind not in tables:
            raise ServiceError("invalid_input", "Unknown catalog.")
        params = {"select": selects[kind], "limit": limit,
                  "order": "group_name.asc" if kind == "resources" else "name.asc"}
        if school:
            if kind == "spinouts":
                raise ServiceError("invalid_input", "Spinout school filtering is not available; use lab links.")
            params["university"] = "eq." + _literal(school)
        return {"status": "ok", kind: self.reader.read(tables[kind], params),
                "coverage": "Stored catalog, not a fresh source verification.",
                "source_url_status": "Use each record's website_url when available; unknown otherwise.",
                "observed_at": None, "verification_status": "unknown_legacy_catalog",
                "writes": 0, "provider_requests": 0}

    def _catalog_data(self) -> dict:
        import yaml
        path = ROOT / "scrapers" / "config" / "macondo_catalog.yaml"
        if not path.is_file():
            raise ServiceError("not_configured", "The local ecosystem catalog is not available.")
        return yaml.safe_load(path.read_text())

    def definitions(self, *, kind=None, sector=None, limit=20, import_catalog=False) -> dict:
        """Read the editable ecosystem directory, never infer person membership."""
        bounded(limit, 100)
        catalog = self._catalog_data()
        if import_catalog:
            return {"status": "ok", "import": self._store_call(
                "import_catalog", catalog.get("entries", []), catalog_version=catalog.get("catalog_version", 1))}
        entries = catalog.get("entries", [])
        selected = [entry for entry in entries if
                    (not kind or entry.get("kind") == kind) and
                    (not sector or sector in entry.get("sectors", []))]
        return {"status": "ok", "catalog_version": catalog.get("catalog_version"),
                "scope": "definitions_only", "total_matching": len(selected),
                "definitions": selected[:limit], "membership_claim": "none",
                "caveat": "Directory presence is not evidence of a person's membership, selection, or enrollment.",
                "writes": 0, "provider_requests": 0, "database_requests": 0}

    def lists(self, action: str, **arguments) -> dict:
        name = arguments.get("name")
        identifier = arguments.get("person")
        if identifier:
            identifier = person_id(identifier)
        if action == "list":
            return {"status": "ok", "lists": self._store_call("list_lists")}
        if action == "create":
            data = self._store_call("create_list", name, arguments.get("description", ""))
        elif action == "show":
            data = self._store_call("get_list", name)
        elif action == "add":
            data = self._store_call("add_member", name, identifier, note=arguments.get("note", ""))
        elif action == "note":
            data = self._store_call("add_note", name, identifier, arguments["text"])
        elif action == "members":
            data = self._store_call("list_members", name, limit=bounded(arguments.get("limit", 20)))
        elif action == "review":
            if identifier:
                data = self._store_call("mark_reviewed", name, identifier)
            else:
                data = self._store_call("mark_list_reviewed", name)
        elif action == "progress":
            data = self._store_call("progress", name)
        else:
            raise ServiceError("invalid_input", "Unknown list action.")
        return {"status": "ok", "action": action, "result": data, "provider_requests": 0}

    def whats_new(self, *, since=None, list_name=None, map_id=None, limit=20, input_file=None) -> dict:
        bounded(limit)
        if sum(bool(value) for value in (since, list_name, map_id)) != 1:
            raise ServiceError("invalid_input", "Choose an explicit --since date, --list name, or --map ID.")
        normalized = since_date(since) if since else None
        if input_file:
            if list_name or map_id or not normalized:
                raise ServiceError("invalid_input", "Offline comparison requires an explicit --since date.")
            from scrapers.scouting_changes import detect_changes
            data = self._private_input(input_file)
            compared = detect_changes(data.get("observations", []), since=normalized,
                                      as_of=data.get("as_of"))
            changes = compared.get("changes", [])
            return {"status": "ok", **compared, "changes": changes[:limit],
                    "change_limit": limit, "changes_may_be_truncated": len(changes) > limit,
                    "writes": 0, "database_requests": 0, "provider_requests": 0}
        kwargs = {"list_name": list_name, "limit": limit}
        if map_id:
            kwargs["map_id"] = _text(map_id, maximum=180)
        changes = self._store_call("changes_since", normalized, **kwargs)
        return {"status": "ok", "since": normalized, "list": list_name, "map": map_id, "changes": changes,
                "coverage": "Recorded observations only; legacy history is not reconstructed.",
                "unobserved_change_status": "unknown", "writes": 0, "provider_requests": 0}

    def maps(self, action: str, **arguments) -> dict:
        if action == "refresh" and not arguments.get("apply"):
            return {"status": "planned", "dry_run": True, "map_id": arguments.get("slug"),
                    "selection_status": "unresolved_no_database_read", "writes": 0,
                    "database_requests": 0, "provider_requests": 0,
                    "membership_claim": "none"}
        if action == "list":
            return {"status": "ok", "maps": self._store_call("sector_maps"), "writes": 0}
        slug = arguments.get("slug")
        if action == "define":
            source_url = public_url(arguments["source_url"])
            definition = {key: arguments[key] for key in ("name", "description", "sector")}
            definition.update(source_url=source_url, membership_claim="none")
            result = self._store_call("refresh_map", slug, definition=definition)
            return {"status": "ok", "definition": result, "membership_claim": "none"}
        if action == "add":
            identifier = (person_id(arguments["entity_id"]) if arguments["entity_type"] in {"person", "lab"}
                          else _text(arguments["entity_id"], maximum=180))
            member = {"entity_type": arguments["entity_type"], "entity_id": identifier,
                      "source_url": public_url(arguments["source_url"]),
                      "observed_at": since_date(arguments["observed_at"]),
                      "reason": _text(arguments["reason"], maximum=2000)}
            return {"status": "ok", "map": self._store_call("refresh_map", slug, members=[member])}
        if action == "review":
            reviewed_at = since_date(arguments["reviewed_at"]) if arguments.get("reviewed_at") else None
            row = self._store_call("mark_map_reviewed", _text(slug, maximum=180), reviewed_at=reviewed_at)
            return {"status": "ok", "map_id": row.get("id"), "last_reviewed_at": row.get("last_reviewed_at"),
                "reviewed_event_count": len(row.get("last_seen_change_ids", [])),
                "note": "Review checkpoint recorded explicitly; viewing a map never records one."}
        definitions = self._store_call("sector_maps")
        definition = next((row for row in definitions
                           if slug in {row.get("id"), row.get("map_id"), row.get("slug")}), None)
        if definition is None:
            raise ServiceError("not_found", "Sector map not found.")
        if action == "show":
            return {"status": "ok", "map": definition, "writes": 0}
        limit = bounded(arguments.get("limit", 20))
        map_id = definition.get("id") or definition.get("map_id") or slug
        if action == "members":
            return {"status": "ok", "members": self._store_call("map_members", map_id, limit=limit), "writes": 0}
        if action == "refresh":
            # A definition is not a membership assertion. Refresh never enrolls
            # everyone from a school/program or deletes existing membership.
            if not arguments.get("apply"):
                return {"status": "planned", "map_id": map_id, "dry_run": True,
                        "writes": 0, "provider_requests": 0,
                        "note": "Definition-only refresh. No person membership is inferred."}
            return {"status": "ok", "map": self._store_call("refresh_map", map_id),
                    "membership_claim": "none", "note": "Existing proven members preserved."}
        raise ServiceError("invalid_input", "Unknown map action.")

    def _persist_refresh(self, result: dict, *, source, scope, expected_cursor_version=None) -> dict:
        """Storage owns atomic observation/cursor commits and partial retries."""
        if result.get("status") == "empty":
            return {"status": "no_op", "refresh": result, "observations_recorded": 0,
                    "writes": 0, "provider_requests": result.get("requests_used", 0),
                    "note": "No refreshable linked identifiers were found. No cursor or history was written."}
        persisted = self._store_call("persist_refresh", result, source=source, scope=scope,
                                     expected_cursor_version=expected_cursor_version)
        return {"status": result.get("outcome", result.get("status", "unknown")), "refresh": result, "persistence": persisted,
                "provider_requests": result.get("requests_used", 0),
                "note": "New observations are not automatically claimed as role/company changes."}

    def refresh(self, people: list[str], sources: list[str], *, apply=False,
                max_requests=5, max_items=10, known_urls=None, via_factory=False) -> dict:
        identifiers = list(dict.fromkeys(person_id(value) for value in people))
        bounded(len(identifiers), 20)
        bounded(max_requests, 20)
        bounded(max_items, 50)
        if not sources or len(sources) > 8:
            raise ServiceError("invalid_input", "Select between one and eight named sources.")
        known_urls = [public_url(url) for url in (known_urls or [])]
        if len(known_urls) > 10 or (known_urls and len(identifiers) != 1):
            raise ServiceError("invalid_input", "Known URLs are limited to ten and require exactly one selected person.")
        from scrapers.providers import execute_refresh, list_providers, plan_refresh
        registry = {row["name"]: row for row in list_providers()}
        for source in sources:
            if source not in registry:
                raise ServiceError("invalid_input", "Unknown provider; inspect status for supported providers.")
            if not registry[source].get("query_enabled"):
                raise ServiceError("permission_hold", f"Source '{source}' is not enabled for bounded queries.")
        if not apply:
            plan = plan_refresh([{"id": identifier, "source_urls": known_urls} for identifier in identifiers], sources,
                                max_requests=max_requests, max_items=max_items)
            return {"status": "planned", "dry_run": True, "plan": plan,
                    "selected_person_ids": identifiers,
                    "selection_status": "unresolved_no_database_read",
                    "next_step": "Apply resolves only these stored profiles and their public source identifiers.",
                    "provider_requests": 0, "database_requests": 0, "writes": 0}
        # Refuse to spend network budget until privileged persistence is ready.
        store = None
        if not via_factory:
            store = self._private_store()
            self._store_call("list_lists")
        else:
            try:
                readiness = self.reader.read("macondo_chat_readiness", rpc=True)
            except ServiceError:
                readiness = None
            if not (isinstance(readiness, dict) and readiness.get("status") == "ready" and
                    readiness.get("bridge_ready") is True and readiness.get("private_store_ready") is True and
                    readiness.get("schema_version") == 40):
                raise ServiceError("factory_bridge_not_ready", "Factory storage readiness could not be verified. No provider request was made.")
        profiles = self.reader.read("builders", {
            "select": PERSON_FIELDS + ",projects(url,repo_url),company_formation_signals(source_url)",
            "projects.limit": 5, "projects.order": "created_at.desc,id.asc",
            "company_formation_signals.limit": 12,
            "company_formation_signals.order": "observed_at.desc,id.asc",
            "id": "in.(" + ",".join(identifiers) + ")",
            "limit": len(identifiers), "order": "id.asc",
        })
        found = {row["id"] for row in profiles}
        if found != set(identifiers):
            raise ServiceError("not_found", "Some selected people do not exist; no provider request was made.")
        for profile in profiles:
            profile["source_urls"] = [row["source_url"] for row in
                                      profile.pop("company_formation_signals", []) if row.get("source_url")]
            if known_urls:
                # Explicit artifact scope must not silently expand to every
                # repository owned by the profile's GitHub username.
                profile.update(source_urls=known_urls, projects=[], website_url=None, github_username=None)
        plan = plan_refresh(profiles, sources, max_requests=max_requests, max_items=max_items)
        scope = "people:" + hashlib.sha256(json.dumps(
            [sorted(identifiers), plan.get("jobs", [])], sort_keys=True).encode()).hexdigest()
        source = "+".join(sorted(set(sources)))
        expected_cursor_version = None
        if not via_factory:
            cursor = self._store_call("get_cursor", source, scope=scope)
            expected_cursor_version = cursor.get("version", 0) if cursor else 0
        runner = self._refresh_runner or execute_refresh
        result = runner(plan, allow_network=True)
        provider_status = result.get("status")
        if provider_status == "observed":
            result = {**result, "provider_status": provider_status, "status": "success"}
        elif provider_status == "bounded":
            result = {**result, "provider_status": provider_status, "status": "partial"}
        elif provider_status == "empty" and result.get("requests_used", 0) > 0 and not result.get("errors"):
            result = {**result, "provider_status": provider_status, "status": "success", "outcome": "success_empty"}
        if via_factory:
            if result.get("status") == "empty":
                return {"status": "no_op", "refresh": result, "writes": 0, "provider_requests": 0,
                        "note": "No refreshable linked identifiers were found. No Factory write is required."}
            pending = factory_sql_plan("persist_refresh", {"result": result,
                                       "source": source, "scope": scope, "run_id": str(uuid4())})
            pending.update(provider_requests=result.get("requests_used", 0), database_requests=2,
                           refresh=result, persistence_status="not_executed")
            return pending
        return self._persist_refresh(result, source=source, scope=scope,
                                     expected_cursor_version=expected_cursor_version)

    def mutate_person(self, action, identifier, fields, *, source_url, observed_at, expected_updated_at=None):
        fields = validate_person_fields(fields)
        source_url = public_url(source_url)
        observed_at = since_date(observed_at)
        if action not in {"add", "edit"}:
            raise ServiceError("invalid_input", "Unknown person action.")
        if action == "add" and not fields.get("name"):
            raise ServiceError("invalid_input", "Adding a person requires a name.")
        identifier = person_id(identifier) if action == "edit" else str(uuid4())
        self._store_call("list_lists")  # schema/privilege preflight, before mutation
        existing = []
        if action == "edit":
            existing = self.reader.read("builders", {"select": PERSON_FIELDS, "id": "eq." + identifier, "limit": 1})
            if not existing:
                raise ServiceError("not_found", "Person not found; no update was made.")
            if expected_updated_at and since_date(existing[0]["updated_at"]) != since_date(expected_updated_at):
                raise ServiceError("concurrent_change", "The profile changed since it was read; no update was made.")
        if fields.get("github_username"):
            matches = self.reader.read("builders", {
                "select": "id", "github_username": "ilike." + fields["github_username"], "limit": 2,
            })
            if any(row["id"] != identifier for row in matches):
                raise ServiceError("identity_conflict", "This GitHub identifier is already assigned; no merge or write was made.")
        payload = fields if action == "edit" else {"id": identifier, "student_status": "unverified", **fields}
        written = self.reader.write("builders", payload, identifier=identifier if action == "edit" else None,
                                    updated_at=existing[0].get("updated_at") if existing else None)
        if not written:
            raise ServiceError("concurrent_change", "The profile changed during editing; no update was applied.")
        try:
            self._store_call("record_observation", identifier, "manual_review", {"fields": fields},
                             observed_at=observed_at, source_url=source_url)
        except ServiceError:
            return {"status": "partial", "person_id": identifier, "profile_written": True,
                    "provenance_written": False, "message": "Profile saved but provenance could not be confirmed. Verify before retrying."}
        return {"status": "ok", "person_id": identifier, "fields_changed": list(fields),
                "source_url": source_url, "observed_at": observed_at, "provider_requests": 0}

    def log_outreach(self, identifier, status, note, occurred_at):
        identifier = person_id(identifier)
        note = _text(note, maximum=5000)
        occurred_at = since_date(occurred_at)
        if status not in {"not_contacted", "contacted", "responded", "meeting_scheduled", "passed", "accepted"}:
            raise ServiceError("invalid_input", "Unknown outreach status.")
        self._store_call("list_lists")
        result = self.reader.write("outreach", {"builder_id": identifier, "status": status,
                                               "notes": note, "contacted_at": occurred_at})
        return {"status": "ok", "outreach": result, "message_sent": False, "provider_requests": 0}

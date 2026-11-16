"""Hugging Face Hub public metadata: compact summaries, never weights or cards.

Reads the documented public Hub API anonymously for identifiers the caller
already holds: a username or organization, an explicit repository, or an
arXiv ID. Nothing is enumerated beyond one bounded page per repository type,
and no file, model card, README, discussion or profile endpoint is requested.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote, unquote, urlencode, urlsplit

from .registry import AdapterSpec, SourceError

API = "https://huggingface.co/api"
AUTHOR_WINDOW = 50
TOP_ARTIFACTS = 3
MAX_ARXIV_JOBS_PER_RECORD = 5
SPEC = AdapterSpec(
    name="huggingface",
    identifier_kinds=("hf_author", "hf_repo", "arxiv_id"),
    hosts=("huggingface.co",),
    terms_url="https://huggingface.co/terms-of-service",
    terms_reviewed_on="2026-11-11",
    rate_limit={
        "min_interval_seconds": 1.0,
        "documented_limit": "Anonymous Hub API: 500 requests per 5-minute fixed window per IP "
                            "(https://huggingface.co/docs/hub/rate-limits; RateLimit-Policy header "
                            "observed 2026-11-11).",
        "requests_per_job": {"hf_author": 2, "hf_repo": 1, "arxiv_id": 1},
        "credential": "none",
    },
    max_fact_bytes=1024,
    fact_kinds={
        "hub_author_summary": "linked_or_discovery",
        "hub_artifact": "linked_or_discovery",
        "hub_paper_artifacts": "linked_or_discovery",
        "source_unavailable": "linked_or_discovery",
    },
    max_unlinked_per_run=5,
)

_NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,94}[A-Za-z0-9])?"
_AUTHOR = re.compile(_NAME)
_REPO = re.compile(_NAME + "/" + _NAME)
_ARXIV = re.compile(r"[0-9]{4}\.[0-9]{4,5}")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TAG_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+-]{0,95}")
_GITHUB_PART = re.compile(r"[A-Za-z0-9_.-]{1,100}")
_SHA = re.compile(r"[0-9a-f]{40}")
# First path segments of huggingface.co that are site sections, not accounts.
_RESERVED = {
    "api", "blog", "chat", "collections", "datasets", "docs", "enterprise", "join",
    "learn", "login", "models", "new", "organizations", "papers", "posts", "pricing",
    "privacy", "search", "settings", "spaces", "tasks", "terms-of-service", "users",
}
_LIST_FIELDS = {
    "model": ("author", "createdAt", "lastModified", "downloads", "likes", "gated",
              "private", "disabled", "tags", "pipeline_tag"),
    "dataset": ("author", "createdAt", "lastModified", "downloads", "likes", "gated",
                "private", "disabled", "tags"),
}
_DETAIL_FIELDS = {
    "model": _LIST_FIELDS["model"] + ("library_name", "sha"),
    "dataset": _LIST_FIELDS["dataset"] + ("sha",),
}


def _valid_name(value: str) -> bool:
    return bool(_AUTHOR.fullmatch(value)) and ".." not in value and "--" not in value


def _valid_repo(value: str) -> bool:
    return bool(_REPO.fullmatch(value)) and all(_valid_name(part) for part in value.split("/"))


def _arxiv_id(value: Any) -> str:
    text = str(value or "").strip()
    parsed = urlsplit(text)
    if parsed.scheme == "https" and parsed.hostname in {"arxiv.org", "www.arxiv.org"}:
        parts = parsed.path.strip("/").split("/")
        text = parts[1] if len(parts) == 2 and parts[0] in {"abs", "pdf"} else ""
    text = re.sub(r"(?i)^arxiv:", "", text)
    text = re.sub(r"v[0-9]{1,3}$", "", text)
    return text if _ARXIV.fullmatch(text) else ""


def _hub_target(value: Any) -> tuple[str, str] | None:
    """Map an explicit huggingface.co link or typed identifier to a job target."""
    text = str(value or "").strip()
    for prefix in ("model:", "dataset:"):
        if text.startswith(prefix):
            repo = text[len(prefix):]
            return ("hf_repo", prefix + repo) if _valid_repo(repo) else None
    parsed = urlsplit(text)
    if parsed.scheme != "https" or parsed.hostname != "huggingface.co":
        return None
    parts = [unquote(part) for part in parsed.path.strip("/").split("/") if part]
    if len(parts) == 2 and parts[0] == "papers":
        paper = _arxiv_id(parts[1])
        return ("arxiv_id", paper) if paper else None
    if len(parts) >= 3 and parts[0] == "datasets":
        repo = "/".join(parts[1:3])
        return ("hf_repo", "dataset:" + repo) if _valid_repo(repo) else None
    if not parts or parts[0].lower() in _RESERVED:
        return None
    if len(parts) == 1:
        return ("hf_author", parts[0]) if _valid_name(parts[0]) else None
    repo = "/".join(parts[:2])
    return ("hf_repo", "model:" + repo) if _valid_repo(repo) else None


def plan_jobs(record: dict) -> list[dict]:
    """Jobs from identifiers a record already holds. No name search, no I/O.

    Person records use ``id``; lab, program and company records carry
    ``tracked_entity: {kind, id}``. Recognized fields: ``huggingface_username``,
    ``huggingface_org``, ``huggingface_repos``, ``arxiv_ids``,
    ``papers[{arxiv_id}]``, ``source_urls``, ``website_url``, ``projects[{url}]``.
    """
    if not isinstance(record, dict):
        return []

    def values(key):
        value = record.get(key) or []
        return value if isinstance(value, list) else []

    found: dict[tuple[str, str], None] = {}
    for key in ("huggingface_username", "huggingface_org"):
        name = str(record.get(key) or "").strip()
        if _valid_name(name) and name.lower() not in _RESERVED:
            found[("hf_author", name)] = None
    links = values("huggingface_repos") + values("source_urls") + [record.get("website_url")]
    for project in values("projects"):
        if isinstance(project, dict):
            links.extend(project.get(key) for key in ("url", "repo_url"))
    papers = [_arxiv_id(value) for value in values("arxiv_ids")]
    for paper in values("papers"):
        if isinstance(paper, dict):
            papers.append(_arxiv_id(paper.get("arxiv_id")))
    for link in links:
        target = _hub_target(link)
        if target and target[0] == "arxiv_id":
            papers.append(target[1])
        elif target:
            found[target] = None
        else:
            papers.append(_arxiv_id(link))
    # New-style arXiv IDs sort chronologically; check the most recent first.
    for paper in sorted({paper for paper in papers if paper}, reverse=True)[:MAX_ARXIV_JOBS_PER_RECORD]:
        found[("arxiv_id", paper)] = None
    tracked = record.get("tracked_entity")
    job_base: dict[str, Any] = {"source": SPEC.name, "person_id": record.get("id")}
    if isinstance(tracked, dict) and not record.get("id"):
        job_base["tracked_entity"] = {"kind": tracked.get("kind"), "id": tracked.get("id")}
    return [{**job_base, "identifier_kind": kind, "target": target} for kind, target in found]


def _day(value: Any) -> str | None:
    text = str(value or "")[:10]
    return text if _DAY.fullmatch(text) else None


def _count(value: Any) -> int:
    return value if type(value) is int and 0 <= value <= 10 ** 12 else 0


def _tags(row: dict, prefix: str, limit: int) -> list[str]:
    result = []
    for tag in row.get("tags") if isinstance(row.get("tags"), list) else []:
        if isinstance(tag, str) and tag.startswith(prefix):
            value = tag[len(prefix):]
            if _TAG_VALUE.fullmatch(value) and value not in result:
                result.append(value)
    return result[:limit]


def _row(repo_type: str, row: Any, *, owner: str | None = None, repo: str | None = None) -> dict:
    """Validate one public repository record and keep only whitelisted facts."""
    if not isinstance(row, dict) or row.get("private") is not False:
        raise SourceError("unexpected_schema")
    repo_id = row.get("id")
    if not isinstance(repo_id, str) or not _valid_repo(repo_id):
        raise SourceError("unexpected_schema")
    if owner is not None and repo_id.split("/")[0].lower() != owner.lower():
        raise SourceError("identity_mismatch")
    if repo is not None and repo_id.lower() != repo.lower():
        raise SourceError("identity_mismatch")
    gated = row.get("gated")
    license_tags = _tags(row, "license:", 1)
    return {
        "id": repo_id, "type": repo_type,
        "created": _day(row.get("createdAt")), "modified": _day(row.get("lastModified")),
        "downloads": _count(row.get("downloads")), "likes": _count(row.get("likes")),
        "gated": gated if gated in ("auto", "manual") else bool(gated),
        "disabled": row.get("disabled") is True,
        "license": license_tags[0] if license_tags else None,
        "arxiv": [value for value in _tags(row, "arxiv:", 5) if _ARXIV.fullmatch(value)],
    }


def _list_url(repo_type: str, author: str) -> str:
    query = [("author", author), ("sort", "downloads"), ("direction", "-1"),
             ("limit", str(AUTHOR_WINDOW))] + [("expand", name) for name in _LIST_FIELDS[repo_type]]
    return f"{API}/{repo_type}s?{urlencode(query)}"


def _truncate_bytes(text: str, limit: int) -> str:
    """Deterministic UTF-8 byte truncation at a character boundary."""
    return text.encode("utf-8")[:limit].decode("utf-8", "ignore")


def _emit_shrinking(ctx, source_id: str, source_url: str, kind: str, data: dict,
                    steps: list) -> None:
    """Emit a fact, applying deterministic shrink steps if the byte cap bites.

    The registry measures the complete canonical fact (envelope included), so a
    fixed data-side estimate is unreliable; retry with less data instead. Each
    step is (action, key): "pop" drops the last list entry, "drop" removes the
    key, "text" shortens the string by 64 bytes (floor 48 bytes). Required
    identity fields are never listed in steps; if every step is spent the cap
    error propagates rather than emitting a mutilated fact.
    """
    index = 0
    while True:
        try:
            ctx.emit(source_id, source_url, kind, data)
            return
        except SourceError as error:
            if error.code != "fact_byte_cap_exceeded":
                raise
            while index < len(steps):
                action, key = steps[index]
                value = data.get(key)
                if action == "pop" and isinstance(value, list) and value:
                    value.pop()
                    break
                if action == "drop" and key in data:
                    del data[key]
                    break
                if action == "text" and isinstance(value, str) and len(value.encode()) > 48:
                    data[key] = _truncate_bytes(value, max(48, len(value.encode()) - 64))
                    break
                index += 1
            else:
                raise


def _author(job: dict, ctx, author: str) -> None:
    if not _valid_name(author) or author.lower() in _RESERVED:
        raise SourceError("invalid_identifier")
    rows: list[dict] = []
    counts: dict[str, int] = {}
    more: dict[str, bool] = {}
    # Both lists must succeed before anything is emitted: an in-place refresh
    # with half the picture would overwrite a complete earlier summary.
    for repo_type in ("model", "dataset"):
        payload = ctx.json(_list_url(repo_type, author))
        if not isinstance(payload, list):
            raise SourceError("unexpected_schema")
        ctx.returned(len(payload))
        parsed = [_row(repo_type, row, owner=author) for row in payload[:AUTHOR_WINDOW]]
        counts[repo_type], more[repo_type] = len(parsed), len(payload) >= AUTHOR_WINDOW
        rows.extend(row for row in parsed if not row["disabled"])
    if not rows:
        return
    rows.sort(key=lambda row: (-row["downloads"], -row["likes"], row["id"].lower()))
    arxiv_ids: list[str] = []
    licenses: dict[str, int] = {}
    for row in rows:
        arxiv_ids.extend(value for value in row["arxiv"] if value not in arxiv_ids)
        if row["license"]:
            licenses[row["license"]] = licenses.get(row["license"], 0) + 1
    created = [row["created"] for row in rows if row["created"]]
    modified = [row["modified"] for row in rows if row["modified"]]
    top = []
    for row in rows[:TOP_ARTIFACTS]:
        entry = {"id": row["id"], "type": row["type"], "modified": row["modified"],
                 "downloads": row["downloads"], "likes": row["likes"]}
        if row["arxiv"]:
            entry["arxiv"] = row["arxiv"][:2]
        if row["gated"]:
            entry["gated"] = row["gated"]
        top.append(entry)
    data = {
        "author": rows[0]["id"].split("/")[0],
        "models": counts["model"], "models_more": more["model"],
        "datasets": counts["dataset"], "datasets_more": more["dataset"],
        "downloads": sum(row["downloads"] for row in rows),
        "likes": sum(row["likes"] for row in rows),
        "gated": sum(1 for row in rows if row["gated"]),
        "first_created": min(created) if created else None,
        "last_modified": max(modified) if modified else None,
        "licenses": [name for name, _ in sorted(licenses.items(), key=lambda item: (-item[1], item[0]))[:3]],
        "arxiv_ids": arxiv_ids[:6],
        "top": top,
        "rule": f"top{TOP_ARTIFACTS}_by_downloads_within_{AUTHOR_WINDOW}_per_type",
    }
    _emit_shrinking(ctx, "author:" + author.lower(), "https://huggingface.co/" + data["author"],
                    "hub_author_summary", data,
                    [("pop", "arxiv_ids"), ("pop", "licenses"), ("pop", "top")])


def _repo(job: dict, ctx, target: str) -> None:
    repo_type, _, repo = target.partition(":")
    if repo_type not in _DETAIL_FIELDS or not _valid_repo(repo):
        raise SourceError("invalid_identifier")
    page = "https://huggingface.co/" + ("datasets/" if repo_type == "dataset" else "") + repo
    query = urlencode([("expand", name) for name in _DETAIL_FIELDS[repo_type]])
    source_id = f"{repo_type}:{repo.lower()}"
    try:
        payload = ctx.json(f"{API}/{repo_type}s/{quote(repo, safe='/')}?{query}")
    except SourceError as error:
        # 404 is a definite not-found and is recorded as unavailable. 401 is
        # ambiguous - private, deleted, never existed or a transient auth
        # failure - so it stays unknown: the error propagates as failed
        # telemetry, the cursor does not advance, and no fact supersedes an
        # earlier positive observation.
        if error.code == "http_error" and error.metadata.get("http_status") == 404:
            ctx.emit(source_id, page, "source_unavailable",
                     {"repo_id": repo, "type": repo_type, "reason": "not_found",
                      "http_status": 404})
            return
        raise
    ctx.returned(1)
    row = _row(repo_type, payload, repo=repo)
    sha = payload.get("sha")
    data = {
        "repo_id": row["id"], "type": repo_type,
        "revision": sha if isinstance(sha, str) and _SHA.fullmatch(sha) else None,
        "created": row["created"], "modified": row["modified"],
        "downloads": row["downloads"], "likes": row["likes"],
        "license": row["license"], "gated": row["gated"], "disabled": row["disabled"],
        "arxiv_ids": row["arxiv"],
        "base_models": [value for value in _tags(payload, "base_model:", 6) if _valid_repo(value)][:3],
        "datasets": _tags(payload, "dataset:", 3),
    }
    if repo_type == "model":
        for key, field in (("task", "pipeline_tag"), ("library", "library_name")):
            value = payload.get(field)
            data[key] = value if isinstance(value, str) and _TAG_VALUE.fullmatch(value) else None
    page = "https://huggingface.co/" + ("datasets/" if repo_type == "dataset" else "") + row["id"]
    _emit_shrinking(ctx, source_id, page, "hub_artifact", data,
                    [("pop", "datasets"), ("pop", "base_models"), ("pop", "arxiv_ids"),
                     ("drop", "library"), ("drop", "task"), ("drop", "license"),
                     ("drop", "revision"), ("drop", "created")])


def _linked_ids(payload: dict, key: str, limit: int) -> list[str]:
    result = []
    for row in payload.get(key) if isinstance(payload.get(key), list) else []:
        if (isinstance(row, dict) and row.get("private") is False and
                isinstance(row.get("id"), str) and _valid_repo(row["id"])):
            result.append(row["id"])
    return result[:limit]


def _paper(job: dict, ctx, target: str) -> None:
    if not _ARXIV.fullmatch(target):
        raise SourceError("invalid_identifier")
    try:
        payload = ctx.json(f"{API}/papers/{target}")
    except SourceError as error:
        # 404 means no public repository cites the paper yet. Unknown, not negative.
        if error.code == "http_error" and error.metadata.get("http_status") == 404:
            return
        raise
    if not isinstance(payload, dict) or payload.get("id") != target:
        raise SourceError("identity_mismatch")
    ctx.returned(1)
    totals = {name: _count(payload.get(field)) for name, field in (
        ("models", "numTotalModels"), ("datasets", "numTotalDatasets"), ("spaces", "numTotalSpaces"))}
    code = None
    parsed = urlsplit(str(payload.get("githubRepo") or ""))
    parts = parsed.path.strip("/").split("/")
    if (parsed.scheme == "https" and parsed.hostname == "github.com" and len(parts) == 2 and
            all(_GITHUB_PART.fullmatch(part) and part not in {".", ".."} for part in parts)):
        code = "/".join(parts)
    if not any(totals.values()) and not code:
        return
    title = payload.get("title")
    # A structured title would stringify authorship/contact values into the
    # fact, bypassing the identity filter; titles must be plain bounded text.
    if not isinstance(title, str) or not title.strip():
        raise SourceError("unexpected_schema")
    authors = payload.get("authors") if isinstance(payload.get("authors"), list) else []
    visible = [row for row in authors if isinstance(row, dict) and row.get("hidden") is not True]
    # Counts only. Author names and claimed accounts are identity evidence and
    # are not stored as facts here.
    data = {
        "arxiv_id": target,
        "title": " ".join(title.split())[:160],
        "published": _day(payload.get("publishedAt")),
        **totals,
        "top_models": _linked_ids(payload, "linkedModels", 3),
        "top_datasets": _linked_ids(payload, "linkedDatasets", 2),
        "code_repo": code,
        "code_stars": _count(payload.get("githubStars")) if code else None,
        "authors": len(visible),
        "authors_with_hub_account": sum(1 for row in visible if isinstance(row.get("user"), dict)),
    }
    _emit_shrinking(ctx, "paper:" + target, "https://huggingface.co/papers/" + target,
                    "hub_paper_artifacts", data,
                    [("pop", "top_datasets"), ("pop", "top_models"), ("drop", "code_stars"),
                     ("drop", "code_repo"), ("text", "title"), ("drop", "published")])


def collect(job: dict, ctx) -> None:
    kind, target = job.get("identifier_kind"), str(job.get("target") or "")
    if kind == "hf_author":
        _author(job, ctx, target)
    elif kind == "hf_repo":
        _repo(job, ctx, target)
    elif kind == "arxiv_id":
        _paper(job, ctx, target)
    else:
        raise SourceError("unsupported_identifier_kind")

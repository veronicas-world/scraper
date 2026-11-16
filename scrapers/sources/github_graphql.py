"""Small public-artifact GraphQL batches, compact summaries, never profiles."""
import json
import re
from datetime import datetime
from urllib.error import HTTPError

from scrapers.providers import _http_failure_metadata
from scrapers.research_freshness import date_observation
from .registry import AdapterSpec, SourceError, credential

SPEC = AdapterSpec(
    name="github", identifier_kinds=("github_username", "github_repository", "github_batch"),
    hosts=("api.github.com",), credential_env=("GITHUB_TOKEN",),
    terms_url="https://docs.github.com/en/site-policy/github-terms/github-terms-of-service#h-api-terms",
    terms_reviewed_on="2026-11-11",
    rate_limit={"min_interval_seconds": 1.0, "user_primary_points_per_hour": 5000,
                "secondary_read_points_per_minute": 2000, "max_people_per_query": 20,
                "repos_per_user": 2, "releases_per_repo": 1, "max_query_nodes": 101},
    max_fact_bytes=2048, fact_kinds={"software_summary": "linked_or_discovery"},
    max_unlinked_per_run=2,
)
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
REPO_FIELDS = """nameWithOwner isPrivate isFork stargazerCount
releases(first:1,orderBy:{field:CREATED_AT,direction:DESC}){
nodes{publishedAt} pageInfo{hasNextPage}}"""
# Runtime shape pin: a new nested connection/page size needs a reviewed cost
# model, not silent reuse of the old pre-claim primary-point authority.
_REVIEWED_REPO_SHAPE = (
    "nameWithOwnerisPrivateisForkstargazerCount"
    "releases(first:1,orderBy:{field:CREATED_AT,direction:DESC}){"
    "nodes{publishedAt}pageInfo{hasNextPage}}")
RESEARCH_REPO_FIELDS = """nameWithOwner isPrivate isFork stargazerCount pushedAt updatedAt
defaultBranchRef{target{... on Commit{committedDate}}}
latestRelease{publishedAt}"""
_REVIEWED_RESEARCH_SHAPE = (
    "nameWithOwnerisPrivateisForkstargazerCountpushedAtupdatedAt"
    "defaultBranchRef{target{...onCommit{committedDate}}}latestRelease{publishedAt}")


def plan_jobs(record):
    repos = [value for value in record.get("github_repos", []) if isinstance(value, str) and REPO.fullmatch(value)]
    if repos:
        return [{"source": SPEC.name, "person_id": record.get("id"),
                 "identifier_kind": "github_repository", "target": repos[:2]}]
    username = record.get("github_username", "")
    return [{"source": SPEC.name, "person_id": record.get("id"),
             "identifier_kind": "github_username", "target": username}] if isinstance(username, str) and LOGIN.fullmatch(username) else []


def plan_batch(records, *, max_people=20):
    targets = []
    for record in records[:min(20, max_people)]:
        for job in plan_jobs(record):
            targets.append({"person_id": job["person_id"], "kind": job["identifier_kind"],
                            "target": job["target"]})
    return {"source": "github", "identifier_kind": "github_batch",
            "person_id": None, "target": targets}


def _rate_error(ctx):
    metadata = _http_failure_metadata(HTTPError(
        "https://api.github.com/graphql", 429, "", ctx.last_response_headers, None))
    if not any(key in metadata for key in ("retry_after_seconds", "rate_limit_reset_at")):
        metadata["retry_after_seconds"] = 60
    return SourceError("graphql_rate_limited", **metadata)


def build_query(entries):
    """Build the exact bounded POST and its expanded connection-cost bound.

    GitHub estimates primary points from fully expanded connection requests,
    divided by 100 and rounded, minimum one. Ceiling is conservative. This
    is reservation authority only; rateLimit.cost remains the actual usage.
    """
    if not isinstance(entries, list) or not 1 <= len(entries) <= 20:
        raise SourceError("invalid_github_batch")
    if (SPEC.rate_limit.get("max_people_per_query") != 20
            or SPEC.rate_limit.get("repos_per_user") != 2
            or SPEC.rate_limit.get("releases_per_repo") != 1
            or SPEC.rate_limit.get("max_query_nodes") != 101
            or re.sub(r"\s+", "", REPO_FIELDS) != _REVIEWED_REPO_SHAPE):
        raise SourceError("unsupported_github_query_shape")
    repo_limit = SPEC.rate_limit["repos_per_user"]
    release_limit = SPEC.rate_limit["releases_per_repo"]
    fields = []
    aliases = []
    connection_requests, max_nodes = 0, 1  # rateLimit is one non-connection node.
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise SourceError("invalid_github_batch")
        alias = f"p{index}"
        if entry.get("kind") == "github_username":
            login = entry.get("target", "")
            if not isinstance(login, str) or not LOGIN.fullmatch(login):
                raise SourceError("invalid_github_identifier")
            fields.append(alias + ":user(login:" + json.dumps(login) + "){"
                f"login databaseId repositories(first:{repo_limit},privacy:PUBLIC,ownerAffiliations:[OWNER],"
                "isFork:false,orderBy:{field:STARGAZERS,direction:DESC}){"
                "totalCount nodes{" + REPO_FIELDS + "}}}")
            aliases.append((alias, entry, None))
            # One repositories fetch per user, plus one releases fetch for
            # EACH of the two possible repository nodes (not one field).
            connection_requests += 1 + repo_limit
            max_nodes += 1 + repo_limit + repo_limit * release_limit
        elif entry.get("kind") == "github_repository":
            repos = entry.get("target", [])
            repos = [repos] if isinstance(repos, str) else repos
            if not isinstance(repos, list) or not 1 <= len(repos) <= 2:
                raise SourceError("invalid_github_identifier")
            for offset, repo in enumerate(repos):
                if not isinstance(repo, str) or not REPO.fullmatch(repo) or any(p in {".", ".."} for p in repo.split("/")):
                    raise SourceError("invalid_github_identifier")
                owner, name = repo.split("/")
                repo_alias = f"{alias}r{offset}"
                fields.append(f"{repo_alias}:repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{{REPO_FIELDS}}}")
                aliases.append((repo_alias, entry, repo))
                connection_requests += 1  # One releases fetch per explicit repo.
                max_nodes += 1 + release_limit
        else:
            raise SourceError("unsupported_identifier_kind")
    query = "query MacondoPublicArtifacts{" + " ".join(fields) + " rateLimit{cost limit remaining resetAt}}"
    return {"query": query, "aliases": aliases,
            "connection_requests": connection_requests, "max_nodes": max_nodes,
            "point_upper_bound": max(1, (connection_requests + 99) // 100)}


def build_research_query(entries, *, date_basis=None):
    """One research target, at most two repos and 12 expanded nodes.

    Keep the independently pinned legacy builder and operation unchanged.
    Its connection reservation remains a conservative upper bound here.
    """
    if not isinstance(entries, list) or len(entries) != 1:
        raise SourceError("invalid_github_research_batch")
    if re.sub(r"\s+", "", RESEARCH_REPO_FIELDS) != _REVIEWED_RESEARCH_SHAPE:
        raise SourceError("unsupported_github_research_query_shape")
    built = build_query(entries)
    order = "UPDATED_AT" if date_basis == "provider_update" else "PUSHED_AT"
    built["query"] = (built["query"].replace("query MacondoPublicArtifacts{", "query StargateResearchArtifacts{")
                      .replace(REPO_FIELDS, RESEARCH_REPO_FIELDS)
                      .replace("field:STARGAZERS", "field:" + order))
    built["max_nodes"] += 6  # Two bounded refs, commit targets and latest releases.
    if built["max_nodes"] > 12:
        raise SourceError("unsupported_github_research_query_shape")
    return built


def collect(job, ctx):
    research = getattr(ctx, "persistence_mode", None) == "research"
    if job["identifier_kind"] == "github_batch":
        entries = job["target"]
    else:
        entries = [{"person_id": job.get("person_id"), "kind": job["identifier_kind"],
                    "target": job["target"]}]
    if not isinstance(entries, list) or not entries:
        raise SourceError("invalid_github_batch")
    slots = min(20, ctx.remaining_items,
                (ctx.budget.max_bytes_per_run - ctx.budget.bytes_emitted) // SPEC.max_fact_bytes)
    if not slots:
        raise SourceError("byte_budget_exhausted")
    if ctx.budget.graphql_cost >= ctx.budget.max_graphql_points:
        raise SourceError("graphql_budget_exhausted")
    offset = job.get("entry_offset", 0)
    if type(offset) is not int or not 0 <= offset < len(entries):
        raise SourceError("invalid_github_batch_cursor")
    selected = entries[offset:offset + slots]
    ctx.attempted_person_ids = [entry["person_id"] for entry in selected if entry.get("person_id")]
    ctx.window_limited = offset + len(selected) < len(entries)
    if ctx.window_limited:
        ctx.next_entry = offset + len(selected)
    basis = getattr(ctx, "freshness_policy", {}).get("date_basis")
    built = build_research_query(selected, date_basis=basis) if research else build_query(selected)
    if built["point_upper_bound"] > ctx.budget.max_graphql_points - ctx.budget.graphql_cost:
        raise SourceError("graphql_budget_exhausted")
    query, aliases = built["query"], built["aliases"]
    payload = ctx.json("https://api.github.com/graphql", method="POST",
                       headers={"Authorization": "Bearer " + credential("GITHUB_TOKEN")},
                       body={"query": query})
    if not isinstance(payload, dict):
        raise SourceError("invalid_graphql_response")
    data = payload.get("data") or {}
    rate = data.get("rateLimit") or {}
    cost = rate.get("cost")
    if type(cost) is int and cost >= 0:
        ctx.graphql_points(cost)
    else:
        ctx.state["graphql_cost_unknown"] = True
    if type(rate.get("limit")) is int:
        ctx.state["github_rate_limit"] = {key: rate[key] for key in ("limit", "remaining", "cost")
                                         if type(rate.get(key)) is int}
    errors = payload.get("errors") or []
    error_types = {str(error.get("type") or (error.get("extensions") or {}).get("type") or
                       (error.get("extensions") or {}).get("code") or "").upper()
                   for error in errors if isinstance(error, dict)}
    rate_limited = bool(error_types & {"RATE_LIMITED", "RATE_LIMIT", "ABUSE_DETECTED"}) or (
        bool(errors) and rate.get("remaining") == 0)
    grouped = {}
    invalid = False
    for alias, entry, known_repo in aliases:
        value = data.get(alias)
        if value is None:
            invalid = True
            continue
        if not isinstance(value, dict):
            raise SourceError("invalid_graphql_response")
        if known_repo is None:
            login = entry["target"]
            if str(value.get("login", "")).lower() != login.lower():
                invalid = True
                continue
            connection = value.get("repositories") or {}
            repos = connection.get("nodes")
            if not isinstance(repos, list) or type(connection.get("totalCount")) is not int:
                invalid = True
                continue
            if research and connection["totalCount"] > len(repos):
                ctx.window_limited = True
            key = (entry.get("person_id"), login.lower())
            grouped[key] = {"entry": entry, "url": "https://github.com/" + login,
                            "source_id": "user:" + str(value.get("databaseId") or login.lower()),
                            "count": connection["totalCount"], "repos": []}
        else:
            repos = [value]
            key = (entry.get("person_id"), "known_repositories")
            grouped.setdefault(key, {"entry": entry, "url": "https://github.com/" + known_repo,
                                     "source_id": "known-public-artifacts", "count": None, "repos": []})
        for repo in repos[:2]:
            if not isinstance(repo, dict) or repo.get("isPrivate") is not False:
                invalid = True
                continue
            name = repo.get("nameWithOwner", "")
            if not REPO.fullmatch(name) or (known_repo and name.lower() != known_repo.lower()) or (
                    known_repo is None and name.split("/")[0].lower() != entry["target"].lower()):
                invalid = True
                continue
            ctx.returned(1)
            # Forks stay excluded even if a malformed fixture ignores isFork:false.
            if repo.get("isFork") is not False:
                continue
            if research:
                projection = {"name": name, "stars": max(0, int(repo.get("stargazerCount", 0)))}
                branch = repo.get("defaultBranchRef")
                target = branch.get("target") if isinstance(branch, dict) else None
                release = repo.get("latestRelease")
                for output, field, value, date_basis in (
                    ("pushed_at", "pushedAt", repo.get("pushedAt"), "activity"),
                    ("updated_at", "updatedAt", repo.get("updatedAt"), "provider_update"),
                    ("default_branch_committed_at", "defaultBranchRef.target.committedDate",
                     target.get("committedDate") if isinstance(target, dict) else None, "activity"),
                    ("release_at", "latestRelease.publishedAt",
                     release.get("publishedAt") if isinstance(release, dict) else None, "release"),
                ):
                    observed = date_observation(date_basis, field, value)
                    if observed is not None:
                        projection[output] = observed["value"]
                grouped[key]["repos"].append(projection)
                continue
            releases = (repo.get("releases") or {}).get("nodes")
            if not isinstance(releases, list):
                invalid = True
                releases = []
            release_at = releases[0].get("publishedAt") if releases and isinstance(releases[0], dict) else None
            if release_at:
                ctx.returned(1)
            grouped[key]["repos"].append({"name": name, "stars": max(0, int(repo.get("stargazerCount", 0))),
                                          **({"release_at": release_at} if release_at else {})})
    for value in grouped.values():
        if research:
            date_key = "updated_at" if basis == "provider_update" else "pushed_at"
            repos = sorted(value["repos"], key=lambda row: (row.get(date_key, ""), row["name"]), reverse=True)[:2]
        else:
            repos = sorted(value["repos"], key=lambda row: (-row["stars"], row["name"]))[:2]
        summary = {"rule": "top2_public_original_by_stars", "top_repos": repos,
                   "original_repo_count": value["count"], "forks_credited": 0}
        if research:
            summary["rule"] = ("known_public_original_repositories" if value["count"] is None else
                               "top2_public_original_by_provider_update" if basis == "provider_update" else
                               "top2_public_original_by_push")
            summary["release_semantics"] = "github_latestRelease_field_not_maximum_release_publication_date"
        if errors or invalid:
            summary["partial"] = True
        ctx.emit(value["source_id"], value["url"], "software_summary", summary,
                 person_id=value["entry"].get("person_id"))
    if rate_limited:
        raise _rate_error(ctx)
    if errors or invalid:
        code = "github_not_found_or_renamed" if "NOT_FOUND" in error_types else "graphql_partial"
        raise SourceError(code)
    if not isinstance(cost, int):
        raise SourceError("graphql_cost_unavailable")

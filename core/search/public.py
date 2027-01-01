"""Константы public search embed."""

from __future__ import annotations

from typing import Final, Literal

from core.types import JsonObject

PublicSearchMode = Literal["quick", "deep", "research", "source"]

PUBLIC_SEARCH_FLOW_ID: Final = "public_search"
PUBLIC_SEARCH_SESSION_ISSUER: Final = "frontend.public_search"

# Единый wall-clock лимит цепочки public search (flow nodes, MCP flows->search,
# search->rag HTTP, rerank). RAG hybrid retrieve + rerank + LLM answer суммарно
# укладываются в это окно; более жёсткие 30-45с рвали медленные runet-запросы.
PUBLIC_SEARCH_WALL_TIME_SECONDS: Final = 300

PUBLIC_SEARCH_EMBED_ID_BY_MODE: Final[dict[PublicSearchMode, str]] = {
    "quick": "public_search_quick",
    "deep": "public_search_deep",
    "research": "public_search_research",
    "source": "public_search_source",
}

PUBLIC_SEARCH_BRANCH_ID_BY_MODE: Final[dict[PublicSearchMode, str]] = {
    "quick": "quick",
    "deep": "deep",
    "research": "research",
    "source": "source",
}


def public_search_embed_id(mode: PublicSearchMode) -> str:
    return PUBLIC_SEARCH_EMBED_ID_BY_MODE[mode]


def public_search_branch_id(mode: PublicSearchMode) -> str:
    return PUBLIC_SEARCH_BRANCH_ID_BY_MODE[mode]


def public_search_access(metadata: JsonObject, path: str, method: str) -> bool:
    """Only the signed action grants access. Never infer it from a client payload."""
    branch = metadata.get("embed_branch_id")
    embed = metadata.get("embed_id")
    action = metadata.get("search_action")
    if (metadata.get("embed_flow_id") != PUBLIC_SEARCH_FLOW_ID
            or not isinstance(branch, str) or not isinstance(embed, str)
            or not any(public_search_branch_id(mode) == branch and expected == embed
                       for mode, expected in PUBLIC_SEARCH_EMBED_ID_BY_MODE.items())
            or not isinstance(metadata.get("search_anonymous"), bool)):
        return False
    if branch == public_search_branch_id("source"):
        if action != "source":
            return False
    elif action not in ("run", "serp"):
        return False
    path = path.rstrip("/")
    if path.removeprefix("/frontend") in ("/api/public/search/serp/more", "/api/public/search/serp/click"):
        return method == "POST" and action != "source"
    if action == "serp":
        return False
    if path.removeprefix("/flows") == f"/api/v1/embed/{embed}":
        return method == "POST"
    files_path = path.removeprefix("/frontend")
    if action != "run" or not files_path.startswith("/api/v1/files/"):
        return False
    endpoint = files_path.removeprefix("/api/v1/files/")
    if method == "GET":
        return endpoint == "upload-config" or endpoint.startswith("download/")
    return method in ("POST", "PUT", "DELETE") and (endpoint == "uploads" or endpoint.startswith("uploads/"))

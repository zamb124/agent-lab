"""Поиск и снимки страниц через Browser MCP."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable
from urllib.parse import urlparse

from apps.flows.src.services.platform_facades import call_mcp_tool
from apps.flows.src.state import ExecutionState
from core.types import JsonObject, parse_json_object, require_json_object

_DUCKDUCKGO_SESSION_CREATE: JsonObject = {
    "page_mode": "interactive",
    "anti_bot_tier": "gray",
    "interaction_profile": "human",
    "timeout_ms": 120000,
    "context": {
        "page_mode": "interactive",
        "anti_bot_tier": "gray",
        "stealth_init_version": "v1",
        "interaction_profile": "human",
    },
}

_CRAWL_SESSION_CREATE: JsonObject = {
    "page_mode": "crawl",
    "anti_bot_tier": "gray",
    "interaction_profile": "human",
    "timeout_ms": 120000,
    "context": {
        "page_mode": "crawl",
        "anti_bot_tier": "gray",
        "stealth_init_version": "v1",
        "interaction_profile": "human",
    },
}

# HTTP-таймаут MCP-вызова обязан быть больше самого долгого inner-таймаута инструмента
# (browser_wait ждёт до 60s), иначе клиент рвёт соединение до ответа сервера.
_MCP_CALL_TIMEOUT_SECONDS = 90.0


def _normalize_ref(raw_ref: str) -> str:
    value = raw_ref.strip()
    if value == "":
        raise ValueError("Empty ref")
    if value.startswith("@"):
        return value
    return f"@{value}"


def _pick_search_ref(snapshot_text: str) -> str:
    for line in snapshot_text.splitlines():
        low = line.lower()
        if ("combobox" not in low) and ("searchbox" not in low) and ("textbox" not in low):
            continue
        match = re.search(r"ref=([^\]\s]+)", line)
        if match is None:
            continue
        return _normalize_ref(match.group(1))
    raise ValueError("Search field ref not found in snapshot.text")


def _extract_links(
    snapshot_text: str,
    *,
    per_query_limit: int,
    blocked_hosts: tuple[str, ...],
) -> list[str]:
    urls: list[str] = re.findall(r"https?://[^\s\]\\\"\')]+", snapshot_text)
    links: list[str] = []
    seen: set[str] = set()
    for raw in urls:
        url = raw.rstrip(".,)")
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or parsed.netloc == "":
            continue
        host = parsed.netloc.lower()
        if any(blocked in host for blocked in blocked_hosts):
            continue
        if url in seen:
            continue
        seen.add(url)
        links.append(url)
        if len(links) >= per_query_limit:
            break
    return links


def _required_text(payload: JsonObject, field_name: str) -> str:
    value = payload[field_name]
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must be a non-empty string")
    return value.strip()


async def _mcp_json(
    server_id: str,
    state: ExecutionState,
    tool_name: str,
    arguments: JsonObject,
) -> JsonObject:
    result = await call_mcp_tool(
        server_id, tool_name, arguments, state=state, timeout=_MCP_CALL_TIMEOUT_SECONDS,
    )
    if result.is_error:
        raise ValueError(f"MCP {tool_name} returned is_error=true")
    if len(result.content) == 0:
        raise ValueError(f"MCP {tool_name} returned empty content")
    first = result.content[0]
    text = first.get("text")
    if not isinstance(text, str) or text.strip() == "":
        raise ValueError(f"MCP {tool_name}: empty text")
    return parse_json_object(text, f"MCP {tool_name}.text")


class DuckDuckGoBrowserSearch:
    """
    Поиск ссылок через DuckDuckGo в браузере (MCP browser).

    Поведение совпадает с нодой search_duckduckgo_batch в simple_crawler.
    """

    def __init__(
        self,
        *,
        server_id: str = "browser",
        per_query_limit: int = 5,
        blocked_hosts: tuple[str, ...] = ("duckduckgo.com",),
    ) -> None:
        if server_id.strip() == "":
            raise ValueError("server_id is required")
        if per_query_limit < 1:
            raise ValueError("per_query_limit must be >= 1")
        self._server_id: str = server_id.strip()
        self._per_query_limit: int = per_query_limit
        self._blocked_hosts: tuple[str, ...] = blocked_hosts

    async def links(self, state: ExecutionState, query: str) -> list[str]:
        if query.strip() == "":
            raise ValueError("query is required")
        return await self._duckduckgo_one_query(state, query.strip())

    async def links_many(self, state: ExecutionState, queries: list[str]) -> list[str]:
        """Несколько запросов параллельно; URL дедуплицируются в порядке первого появления."""
        coroutines: list[Awaitable[list[str]]] = []
        for raw in queries:
            q = raw.strip()
            if q == "":
                continue
            coroutines.append(self._duckduckgo_one_query(state, q))
        if len(coroutines) == 0:
            raise ValueError("queries: no non-empty queries")
        batches = await asyncio.gather(*coroutines)
        out: list[str] = []
        seen: set[str] = set()
        for batch in batches:
            for link in batch:
                if link in seen:
                    continue
                seen.add(link)
                out.append(link)
        return out

    async def _duckduckgo_one_query(self, state: ExecutionState, q: str) -> list[str]:
        created = await _mcp_json(
            self._server_id,
            state,
            "browser_create_session",
            dict(_DUCKDUCKGO_SESSION_CREATE),
        )
        session_id = _required_text(created, "session_id")
        try:
            _ = await _mcp_json(
                self._server_id,
                state,
                "browser_navigate",
                {
                    "session_id": session_id,
                    "url": "https://duckduckgo.com/",
                    "wait_policy": "domcontentloaded",
                    "navigation_timeout_ms": 45000,
                },
            )
            observed = await _mcp_json(
                self._server_id,
                state,
                "browser_observe",
                {
                    "session_id": session_id,
                    "include_snapshot_refs": False,
                },
            )
            snapshot = require_json_object(observed["snapshot"], "browser_observe.snapshot")
            snapshot_text = _required_text(snapshot, "text")
            search_ref = _pick_search_ref(snapshot_text)
            _ = await _mcp_json(
                self._server_id,
                state,
                "browser_fill",
                {
                    "session_id": session_id,
                    "ref": search_ref,
                    "text": q,
                    "timeout_ms": 15000,
                    "typing_delay_ms": 95,
                },
            )
            _ = await _mcp_json(
                self._server_id,
                state,
                "browser_press",
                {
                    "session_id": session_id,
                    "key": "Enter",
                },
            )
            _ = await _mcp_json(
                self._server_id,
                state,
                "browser_wait",
                {
                    "session_id": session_id,
                    "selector": "a[data-testid='result-title-a'], h2 a",
                    "timeout_ms": 60000,
                },
            )
            results_observe = await _mcp_json(
                self._server_id,
                state,
                "browser_observe",
                {
                    "session_id": session_id,
                    "include_snapshot_refs": False,
                },
            )
            results_snapshot = require_json_object(
                results_observe["snapshot"],
                "browser_observe.results.snapshot",
            )
            result_text = _required_text(results_snapshot, "text")
            return _extract_links(
                result_text,
                per_query_limit=self._per_query_limit,
                blocked_hosts=self._blocked_hosts,
            )
        finally:
            _ = await _mcp_json(
                self._server_id,
                state,
                "browser_close_session",
                {"session_id": session_id},
            )


class BrowserClient:
    """Поиск ссылок и снимок страницы через MCP browser."""

    async def duckduckgo_links(
        self,
        state: ExecutionState,
        query: str,
        *,
        server_id: str = "browser",
        per_query_limit: int = 5,
    ) -> list[str]:
        search = DuckDuckGoBrowserSearch(server_id=server_id, per_query_limit=per_query_limit)
        return await search.links(state, query)

    async def duckduckgo_links_batch(
        self,
        state: ExecutionState,
        queries: list[str],
        *,
        server_id: str = "browser",
        per_query_limit: int = 5,
    ) -> list[str]:
        search = DuckDuckGoBrowserSearch(server_id=server_id, per_query_limit=per_query_limit)
        return await search.links_many(state, queries)

    async def page_snapshot(
        self,
        state: ExecutionState,
        url: str,
        *,
        max_markdown_chars: int,
        server_id: str = "browser",
        navigation_timeout_ms: int = 30000,
        ingest_source: str = "simple_crawler",
    ) -> JsonObject:
        page_url = url.strip()
        if not page_url:
            raise ValueError("url is required")
        created = await _mcp_json(
            server_id,
            state,
            "browser_create_session",
            dict(_CRAWL_SESSION_CREATE),
        )
        session_id = _required_text(created, "session_id")
        try:
            _ = await _mcp_json(
                server_id,
                state,
                "browser_navigate",
                {
                    "session_id": session_id,
                    "url": page_url,
                    "wait_policy": "domcontentloaded",
                    "navigation_timeout_ms": navigation_timeout_ms,
                },
            )
            saved = await _mcp_json(
                server_id,
                state,
                "browser_save_html_to_s3",
                {
                    "session_id": session_id,
                    "original_name": "snapshot.html",
                    "max_markdown_chars": max_markdown_chars,
                    "metadata": {
                        "source_url": page_url,
                        "source": ingest_source,
                    },
                },
            )
            file_id = _required_text(saved, "file_id")
            s3_path = _required_text(saved, "s3_path")
            source_url = _required_text(saved, "source_url")
        finally:
            _ = await _mcp_json(
                server_id,
                state,
                "browser_close_session",
                {"session_id": session_id},
            )

        markdown = require_json_object(saved["markdown"], "browser snapshot markdown")
        text = _required_text(markdown, "text")
        original = markdown["original_chars"]
        truncated = markdown["truncated"]
        if (
            type(original) is not int or original < len(text) or len(text) > max_markdown_chars
            or truncated is not (original > max_markdown_chars)
        ):
            raise ValueError("Invalid browser snapshot length")
        return {
            "url": source_url,
            "file_id": file_id,
            "s3_path": s3_path,
            "text": text,
            "truncated": truncated,
            "original_chars": original,
            "max_markdown_chars": max_markdown_chars,
        }

"""
E2E: Browser MCP HTTP API (JSON-RPC 2.0) по реальному CDP.

Проверяем MCP контракт:
- initialize -> Mcp-Session-Id header
- tools/list -> содержит browser tools
- tools/call -> create_session / navigate / observe / close_session
"""

from __future__ import annotations

import json

import pytest
from httpx2 import AsyncClient

from core.tracing.models import Span
from core.types import JsonObject, JsonValue, require_json_object


@pytest.mark.e2e
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.timeout(300, func_only=True)
async def test_mcp_http_api_initialize_list_and_call(browser_client_http: AsyncClient, unique_id: str) -> None:
    # initialize
    r0 = await browser_client_http.post(
        "/browser/api/v1/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert r0.status_code == 200, r0.text
    assert "Mcp-Session-Id" in r0.headers
    init_body = r0.json()
    assert init_body["jsonrpc"] == "2.0"
    assert init_body["id"] == 1
    assert init_body["result"]["protocolVersion"]

    mcp_sid = r0.headers["Mcp-Session-Id"]

    browser_client_http.headers["Mcp-Session-Id"] = mcp_sid
    browser_client_http.headers["MCP-Protocol-Version"] = init_body["result"]["protocolVersion"]
    listing = await browser_client_http.post(
        "/browser/api/v1/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    assert listing.status_code == 200, listing.text
    names = {tool["name"] for tool in listing.json()["result"]["tools"]}
    assert {"browser_create_session", "browser_observe", "browser_save_html_to_s3", "browser_close_session"} <= names

    session_id = f"sess-mcp-{unique_id}"

    async def call(number: int, tool: str, **args: JsonValue) -> JsonObject:
        response = await browser_client_http.post("/browser/api/v1/mcp", json={
            "jsonrpc": "2.0", "id": number, "method": "tools/call",
            "params": {"name": tool, "arguments": {"session_id": session_id, **args}},
        })
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["jsonrpc"] == "2.0" and body["id"] == number and "error" not in body, body
        result = require_json_object(body["result"], tool)
        assert result["isError"] is False, result
        return result

    _ = await call(
        3, "browser_create_session", page_mode="crawl", timeout_ms=60_000,
        session_mode="warm", context={"page_mode": "crawl"},
    )
    try:
        _ = await call(
            4, "browser_navigate", url="https://example.com", wait_policy="domcontentloaded",
            screenshot=False, snapshot=False, capture_pdf=False, navigation_timeout_ms=60_000,
        )
        observed = await call(5, "browser_observe")
        content = observed["content"]
        assert isinstance(content, list) and content
        text = require_json_object(content[0], "observation")["text"]
        assert isinstance(text, str) and text
        snapshot = json.loads(text)["snapshot"]
        assert isinstance(snapshot.get("text"), str) and snapshot["text"]
        assert "refs" not in snapshot
    finally:
        _ = await call(6, "browser_close_session")

    calls = await Span.objects.filter(
        resource_type="browser_session", resource_id=session_id, operation_name="browser.mcp.tool_call",
    ).order_by("start_time").all()
    assert all(span.attributes["platform.mcp.session_id"] == session_id for span in calls)
    assert [span.attributes["platform.mcp.tool_name"] for span in calls] == [
        "browser_create_session", "browser_navigate", "browser_observe", "browser_close_session",
    ]
    assert all(span.status == "OK" for span in calls)

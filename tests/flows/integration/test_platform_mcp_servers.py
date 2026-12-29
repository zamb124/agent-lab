"""
Platform MCP (browser, search): flows API test/sync против реальных peer-сервисов.

Отдельно от stub-тестов в test_mcp.py — здесь проверяется цепочка
POST /flows/api/v1/mcp/servers/{platform_id}/test|sync → HTTP MCP peer.
"""

from __future__ import annotations

import pytest

from apps.flows.config import get_settings
from apps.flows.src.services.mcp_sync import ensure_default_mcp_servers_for_company
from core.integrations.mcp import mcp_tool_reference_id
from tests.flows.integration.mcp_catalog_helpers import list_server_tools

pytestmark = pytest.mark.usefixtures("search_worker_prerequisites")


@pytest.mark.asyncio
async def test_platform_search_mcp_test_endpoint(search_service, client) -> None:
    """Default server `search` → POST .../test возвращает 4 tools через Search MCP."""
    _ = search_service
    servers = await ensure_default_mcp_servers_for_company()
    search_server = next(item for item in servers if item.server_id == "search")
    expected_url = f"{get_settings().server.get_service_url('search').rstrip('/')}/search/api/v1/mcp"
    assert search_server.url == expected_url

    test_response = await client.post("/flows/api/v1/mcp/servers/search/test")
    assert test_response.status_code == 200, test_response.text
    body = test_response.json()
    assert body["success"] is True
    assert body["tools_count"] == 8
    assert body["transport_type"] == "http"
    assert body["url"] == expected_url


@pytest.mark.asyncio
async def test_platform_search_mcp_sync_endpoint(search_service, client) -> None:
    """Default server `search` → POST .../sync upsert'ит tool references."""
    _ = search_service
    _ = await ensure_default_mcp_servers_for_company()

    sync_response = await client.post("/flows/api/v1/mcp/servers/search/sync")
    assert sync_response.status_code == 200, sync_response.text
    body = sync_response.json()
    assert body["success"] is True
    assert body["tools_count"] == 8
    tool_names = sorted(tool["tool_name"] for tool in body["tools"])
    assert tool_names == [
        "build_search_artifact",
        "build_search_query",
        "meta_web_search",
        "prepare_search_inputs",
        "prepare_search_prompt",
        "refine_serp",
        "search_result_insights",
        "search_suggest",
    ]

    mcp_tools = await list_server_tools(client, "search")
    assert len(mcp_tools) == 8
    assert mcp_tool_reference_id("search", "meta_web_search") in {
        tool["tool_id"] for tool in mcp_tools
    }


@pytest.mark.asyncio
async def test_platform_search_mcp_test_returns_502_when_peer_down(client, unique_id: str) -> None:
    """Недоступный upstream → 502 (fail-closed), без silent fallback."""
    server_id = f"dead_search_{unique_id}"
    create_response = await client.post(
        "/flows/api/v1/mcp/servers",
        json={
            "server_id": server_id,
            "name": "Dead search peer",
            "url": "http://127.0.0.1:59998/search/api/v1/mcp",
            "transport_type": "http",
        },
    )
    assert create_response.status_code == 200

    test_response = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/test")
    assert test_response.status_code == 502

    _ = await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")

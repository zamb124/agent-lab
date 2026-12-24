"""
Strict integration tests: все режимы MCP transport/runtime.

Покрывает реальные ветки `MCPClient` и API sync/test без mocks:
- JSON vs SSE (Streamable HTTP)
- session / no-session
- multi-tool discovery
- tool call: success, isError, structuredContent, RPC error
- HTTP 401 / empty body
- custom headers и @var: resolution
- catalog crawl: streamable-http vs sse remote types
"""

from __future__ import annotations

from typing import Literal

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.mcp import (
    MCPServerConfig,
    MCPSyncResponse,
    MCPTestResponse,
    MCPTransportType,
)
from apps.flows.src.models.mcp_catalog import MCPCatalogEntry, MCPCatalogVerifyStatus
from apps.flows.src.services.mcp_catalog_crawler import crawl_mcp_registry
from apps.flows.src.services.mcp_catalog_ids import (
    catalog_id_from_registry_name,
    server_id_from_catalog_id,
)
from apps.flows.src.services.mcp_catalog_provisioner import provision_mcp_catalog_for_company
from apps.flows.src.services.mcp_client import MCPClient, MCPClientError
from apps.flows.src.services.mcp_sync import sync_mcp_server_tools
from core.integrations.mcp import MCP_PROTOCOL_VERSION, MCPToolDefinition, mcp_tool_reference_id
from core.types import JsonObject, parse_json_object
from tests.fixtures.mcp_modes_stub import (
    MCPStubFactory,
    MCPStubMode,
    default_stub_tools,
)
from tests.fixtures.mcp_registry_stub import MCPRegistryStubState, build_registry_server_item
from tests.flows.integration.mcp_catalog_helpers import (
    build_verified_catalog_entry,
    cleanup_catalog_and_server,
    list_server_tools,
    mcp_catalog_settings,
    persist_catalog_entry,
)


def _server_config(*, url: str, server_id: str, transport_type: MCPTransportType = MCPTransportType.HTTP) -> MCPServerConfig:
    return MCPServerConfig(
        server_id=server_id,
        name=f"MCP mode test {server_id}",
        url=url,
        transport_type=transport_type,
        headers={},
        is_active=True,
    )


@pytest.mark.asyncio
async def test_mcp_json_response_initialize_list_and_call(mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """Базовый режим: application/json на initialize/tools/list/tools/call."""
    url, state = mcp_modes_stub(MCPStubMode(tools=default_stub_tools()))
    client = MCPClient(_server_config(url=url, server_id=f"json_{unique_id}"), timeout=10.0)

    init = await client.initialize()
    assert init.protocol_version == MCP_PROTOCOL_VERSION
    assert client.session_id == "stub-session-id"

    tools = await client.list_tools()
    assert len(tools) == 1
    assert tools[0].tool_name == "stub_resolve_library"

    result = await client.call_tool("stub_resolve_library", {"libraryName": "lit"})
    assert result.is_error is False
    assert result.get_text() == '{"ok": true}'

    rpc_methods = [item.jsonrpc_method for item in state.recorded_requests if item.jsonrpc_method]
    assert rpc_methods[0] == "initialize"
    assert "tools/list" in rpc_methods
    assert "tools/call" in rpc_methods
    assert state.recorded_requests[0].headers.get("Accept") == "application/json, text/event-stream"


@pytest.mark.asyncio
@pytest.mark.parametrize("extra_events", [False, True], ids=["single", "noise-and-done"])
async def test_mcp_sse_response_initialize_list_and_call(
    mcp_modes_stub: MCPStubFactory, unique_id: str, extra_events: bool,
) -> None:
    """Streamable HTTP: сервер отвечает text/event-stream с data: JSON-RPC envelope."""
    url, _state = mcp_modes_stub(
        MCPStubMode(response_format="sse", tools=default_stub_tools(), sse_extra_events=extra_events)
    )
    client = MCPClient(_server_config(url=url, server_id=f"sse_{unique_id}"), timeout=10.0)

    _ = await client.initialize()
    tools = await client.list_tools()
    assert len(tools) == 1

    result = await client.call_tool("stub_resolve_library", {"libraryName": "react"})
    assert result.is_error is False
    assert '{"ok": true}' in result.get_text()


@pytest.mark.asyncio
async def test_mcp_works_without_session_id_header(mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """Некоторые MCP не выдают Mcp-Session-Id — клиент продолжает работу."""
    url, _state = mcp_modes_stub(
        MCPStubMode(issue_session_id=False, tools=default_stub_tools())
    )
    client = MCPClient(_server_config(url=url, server_id=f"nosess_{unique_id}"), timeout=10.0)

    _ = await client.initialize()
    assert client.session_id is None
    tools = await client.list_tools()
    assert len(tools) == 1


@pytest.mark.asyncio
async def test_mcp_sse_sync_api_end_to_end(client: AsyncClient, mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """API sync/test работает когда upstream отвечает SSE."""
    url, _state = mcp_modes_stub(
        MCPStubMode(response_format="sse", tools=default_stub_tools())
    )
    server_id = f"sse_api_{unique_id}"
    create_response = await client.post(
        "/flows/api/v1/mcp/servers",
        json={
            "server_id": server_id,
            "name": "SSE MCP",
            "url": url,
            "transport_type": "sse",
        },
    )
    assert create_response.status_code == 200, create_response.text
    assert parse_json_object(create_response.content)["transport_type"] == "sse"

    sync_response = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/sync")
    assert sync_response.status_code == 200, sync_response.text
    sync_body = MCPSyncResponse.model_validate_json(sync_response.content)
    assert sync_body.success is True
    assert sync_body.tools_count == 1
    assert sync_body.tools[0].tool_name == "stub_resolve_library"

    test_response = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/test")
    assert test_response.status_code == 200
    assert MCPTestResponse.model_validate_json(test_response.content).tools_count == 1

    _ = await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")


@pytest.mark.asyncio
async def test_mcp_multi_tool_discovery_and_sync(client: AsyncClient, mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """tools/list с несколькими tools → все попадают в tool_repository."""
    tools_payload: list[JsonObject] = [
        {
            "name": "alpha_tool",
            "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
        },
        {
            "name": "beta-tool",
            "inputSchema": {"type": "object", "properties": {"n": {"type": "integer"}}},
        },
    ]
    url, _state = mcp_modes_stub(MCPStubMode(tools=tools_payload))
    server_id = f"multi_{unique_id}"
    _ = await client.post(
        "/flows/api/v1/mcp/servers",
        json={
            "server_id": server_id,
            "name": "Multi tool MCP",
            "url": url,
            "transport_type": "http",
        },
    )
    sync_response = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/sync")
    assert sync_response.status_code == 200
    sync_body = MCPSyncResponse.model_validate_json(sync_response.content)
    names = sorted(tool.tool_name for tool in sync_body.tools)
    assert names == ["alpha_tool", "beta-tool"]

    mcp_tools = await list_server_tools(client, server_id)
    assert len(mcp_tools) == 2

    _ = await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")


@pytest.mark.asyncio
async def test_mcp_tool_call_is_error_result(mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """tools/call может вернуть isError=true без JSON-RPC error."""
    url, _state = mcp_modes_stub(
        MCPStubMode(
            tools=default_stub_tools(),
            tool_call_result={
                "content": [{"type": "text", "text": "business failure"}],
                "isError": True,
            },
        )
    )
    client = MCPClient(_server_config(url=url, server_id=f"iserr_{unique_id}"), timeout=10.0)
    result = await client.call_tool("stub_resolve_library", {"libraryName": "x"})
    assert result.is_error is True
    assert result.get_text() == "business failure"


@pytest.mark.asyncio
async def test_mcp_tool_call_structured_content(mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """MCP 2025-11-25 structuredContent парсится в MCPCallResult."""
    url, _state = mcp_modes_stub(
        MCPStubMode(
            tools=default_stub_tools(),
            tool_call_result={
                "content": [],
                "structuredContent": {"providers": {"x": {"status": "ok"}}},
                "isError": False,
            },
        )
    )
    client = MCPClient(_server_config(url=url, server_id=f"struct_{unique_id}"), timeout=10.0)
    result = await client.call_tool("stub_resolve_library", {"libraryName": "x"})
    assert result.is_error is False
    assert result.structured_content == {"providers": {"x": {"status": "ok"}}}


@pytest.mark.asyncio
async def test_mcp_tool_call_rpc_error_envelope(mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """JSON-RPC error envelope → MCPClientError."""
    url, _state = mcp_modes_stub(
        MCPStubMode(
            tools=default_stub_tools(),
            tool_call_rpc_error={"code": -32000, "message": "upstream failed"},
        )
    )
    client = MCPClient(_server_config(url=url, server_id=f"rpcerr_{unique_id}"), timeout=10.0)
    with pytest.raises(MCPClientError, match="upstream failed"):
        _ = await client.call_tool("stub_resolve_library", {"libraryName": "x"})


@pytest.mark.asyncio
async def test_mcp_http_401_fails_closed(client: AsyncClient, mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """HTTP 401 на MCP endpoint → ошибка sync (без silent fallback)."""
    url, _state = mcp_modes_stub(MCPStubMode(http_status=401, tools=default_stub_tools()))
    server_id = f"http401_{unique_id}"
    _ = await client.post(
        "/flows/api/v1/mcp/servers",
        json={
            "server_id": server_id,
            "name": "401 MCP",
            "url": url,
            "transport_type": "http",
        },
    )
    sync_response = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/sync")
    assert sync_response.status_code >= 400
    _ = await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")



@pytest.mark.asyncio
async def test_mcp_custom_headers_reach_upstream(mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """Custom headers из MCPServerConfig реально уходят в HTTP запрос."""
    url, state = mcp_modes_stub(MCPStubMode(tools=default_stub_tools()))
    config = MCPServerConfig(
        server_id=f"hdr_{unique_id}",
        name="Headers",
        url=url,
        transport_type=MCPTransportType.HTTP,
        headers={"X-Custom-Probe": "probe-value"},
        is_active=True,
    )
    client = MCPClient(config, timeout=10.0)
    _ = await client.initialize()
    initialize_request = state.recorded_requests[0]
    assert initialize_request.headers.get("X-Custom-Probe") == "probe-value"


@pytest.mark.asyncio
async def test_mcp_empty_response_body_raises(mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """Пустое тело HTTP-ответа на tools/list → MCPClientError."""
    url, _state = mcp_modes_stub(
        MCPStubMode(tools=default_stub_tools(), empty_jsonrpc_body=True)
    )
    client = MCPClient(_server_config(url=url, server_id=f"empty_{unique_id}"), timeout=10.0)
    with pytest.raises(MCPClientError, match="empty response"):
        _ = await client.list_tools()


@pytest.mark.asyncio
@pytest.mark.usefixtures("di")
async def test_mcp_catalog_crawl_maps_streamable_http_to_http_transport(
    local_mcp_registry_stub: tuple[str, MCPRegistryStubState],
    mcp_modes_stub: MCPStubFactory,
    unique_id: str,
) -> None:
    """Registry remote type `streamable-http` → catalog.transport_type=http."""
    url, _state = mcp_modes_stub(MCPStubMode(tools=default_stub_tools()))
    registry_base_url, state = local_mcp_registry_stub
    registry_name = f"test.local/stream_{unique_id}"
    catalog_id = catalog_id_from_registry_name(registry_name)
    state.pages = [
        {
            "servers": [
                build_registry_server_item(
                    registry_name=registry_name,
                    upstream_url=url.replace("http://", "https://"),
                    remote_type="streamable-http",
                )
            ],
            "metadata": {},
        }
    ]
    with mcp_catalog_settings(
        registry_base_url=registry_base_url,
        max_verify_per_crawl=0,
        auto_provision="disabled",
    ):
        _ = await crawl_mcp_registry()

    entry = await MCPCatalogEntry.get(catalog_id)
    assert entry is not None
    assert entry.transport_type == "http"

    _ = await MCPCatalogEntry.delete_by_id(catalog_id)


@pytest.mark.asyncio
async def test_mcp_tool_not_found_rpc_error(mcp_modes_stub: MCPStubFactory, unique_id: str) -> None:
    """Вызов неизвестного tool → JSON-RPC error от upstream."""
    url, _state = mcp_modes_stub(MCPStubMode(tools=default_stub_tools()))
    client = MCPClient(_server_config(url=url, server_id=f"notfound_{unique_id}"), timeout=10.0)
    with pytest.raises(MCPClientError, match="Tool not found"):
        _ = await client.call_tool("missing_tool", {})


@pytest.mark.asyncio
async def test_mcp_secret_var_resolved_in_headers(client: AsyncClient, mcp_modes_stub: MCPStubFactory, unique_id: str, di: FlowsDi) -> None:
    """Secret @var: резолвится в реальное значение при sync (не маска ***)."""
    url, state = mcp_modes_stub(MCPStubMode(tools=default_stub_tools()))
    server_id = f"secvar_{unique_id}"
    variable_key = f"mcp_secret_hdr_{unique_id}"
    _ = await di.variables_service.set_var(variable_key, "fixture-value", is_secret=True, scope="agent")

    create_response = await client.post(
        "/flows/api/v1/mcp/servers",
        json={
            "server_id": server_id,
            "name": "Secret var headers",
            "url": url,
            "transport_type": "http",
            "headers": {"Authorization": f"Bearer @var:{variable_key}"},
        },
    )
    assert create_response.status_code == 200

    sync_response = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/sync")
    assert sync_response.status_code == 200, sync_response.text

    initialize_requests = [
        item for item in state.recorded_requests if item.jsonrpc_method == "initialize"
    ]
    assert initialize_requests
    assert initialize_requests[-1].headers.get("Authorization") == "Bearer fixture-value"

    _ = await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")


@pytest.mark.asyncio
@pytest.mark.usefixtures("di")
@pytest.mark.usefixtures("isolated_mcp_catalog")
async def test_mcp_catalog_crawl_maps_sse_remote_to_sse_transport(
    local_mcp_registry_stub: tuple[str, MCPRegistryStubState],
    mcp_modes_stub: MCPStubFactory,
    unique_id: str,
) -> None:
    """Registry remote type `sse` → catalog.transport_type=sse."""
    url, _state = mcp_modes_stub(MCPStubMode(response_format="sse", tools=default_stub_tools()))
    registry_base_url, state = local_mcp_registry_stub
    registry_name = f"test.local/sse_{unique_id}"
    catalog_id = catalog_id_from_registry_name(registry_name)
    state.pages = [
        {
            "servers": [
                build_registry_server_item(
                    registry_name=registry_name,
                    upstream_url=url.replace("http://", "https://"),
                    remote_type="sse",
                )
            ],
            "metadata": {},
        }
    ]
    with mcp_catalog_settings(
        registry_base_url=registry_base_url,
        max_verify_per_crawl=0,
        auto_provision="disabled",
    ):
        _ = await crawl_mcp_registry()

    entry = await MCPCatalogEntry.get(catalog_id)
    assert entry is not None
    assert entry.transport_type == "sse"

    verified = entry.model_copy(
        update={
            "upstream_url": url,
            "verify_status": MCPCatalogVerifyStatus.VERIFIED,
            "tool_count_snapshot": 1,
        }
    )
    verified.catalog_snapshot_hash = verified.recompute_snapshot_hash()
    _ = await persist_catalog_entry(entry=verified)

    _ = await MCPCatalogEntry.delete_by_id(catalog_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("transport", "status"),
    [
        pytest.param("http", MCPCatalogVerifyStatus.AUTH_REQUIRED, id="auth-required"),
        pytest.param("sse", MCPCatalogVerifyStatus.VERIFIED, id="sse"),
    ],
)
@pytest.mark.usefixtures("isolated_mcp_catalog")
async def test_mcp_catalog_provisions_selected_server(
    client: AsyncClient,
    mcp_modes_stub: MCPStubFactory,
    unique_id: str,
    di: FlowsDi,
    transport: Literal["http", "sse"],
    status: MCPCatalogVerifyStatus,
) -> None:
    """Сверяем конкретную установку в компании, каталог общий для всего стенда."""
    url, _state = mcp_modes_stub(MCPStubMode(response_format="sse" if transport == "sse" else "json"))
    catalog_id = f"catalog_{unique_id}"
    server_id = server_id_from_catalog_id(catalog_id)
    row_id = MCPServerConfig.server_row_id_for_active_company(server_id)
    assert await MCPServerConfig.get(row_id) is None
    entry = build_verified_catalog_entry(
        catalog_id=catalog_id, upstream_url=url, verify_status=status, transport_type=transport,
    )
    _ = await persist_catalog_entry(entry=entry)
    try:
        with mcp_catalog_settings(auto_provision="all_verified"):
            stats = await provision_mcp_catalog_for_company(
                variables_service=di.variables_service, flow_access_service=di.flow_access_service,
            )
        assert stats.added >= 1
        response = await client.get(f"/flows/api/v1/mcp/servers/{server_id}")
        assert response.status_code == 200
        server = MCPServerConfig.model_validate_json(response.content)
        assert server.server_id == server_id
        assert server.mcp_server_id == row_id
        assert server.catalog_id == catalog_id
        assert server.catalog_auto_provisioned
        assert server.transport_type.value == transport
        assert server.cached_tools == [mcp_tool_reference_id(server_id, "stub_resolve_library")]
    finally:
        await cleanup_catalog_and_server(client=client, catalog_id=catalog_id, server_id=server_id)


@pytest.mark.asyncio
async def test_mcp_wire_tool_meta_and_output_schema(mcp_modes_stub: MCPStubFactory, unique_id: str, di: FlowsDi) -> None:
    """Wire tool с outputSchema/annotations/meta → MCPDiscoveredTool."""
    wire_tool: JsonObject = {
        "name": "meta_tool",
        "title": "Meta Tool",
        "description": "Has meta",
        "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
        "outputSchema": {"type": "object", "properties": {"answer": {"type": "string"}}},
        "annotations": {"readOnlyHint": True},
        "_meta": {"source": "stub"},
    }
    url, _state = mcp_modes_stub(MCPStubMode(tools=[wire_tool]))
    server = _server_config(url=url, server_id=f"meta_{unique_id}")
    _ = await MCPServerConfig.set(server)
    tool_ids, tools = await sync_mcp_server_tools(
        variables_service=di.variables_service, flow_access_service=di.flow_access_service,
        server_config=server,
    )
    assert len(tool_ids) == 1
    discovered = tools[0]
    assert discovered.tool_name == "meta_tool"
    assert discovered.title == "Meta Tool"
    assert discovered.output_schema == {"type": "object", "properties": {"answer": {"type": "string"}}}
    assert discovered.annotations == {"readOnlyHint": True}
    assert discovered.meta == {"source": "stub"}

    _ = await MCPServerConfig.delete_by_id(MCPServerConfig.server_row_id_for_active_company(server.server_id))


def test_mcp_wire_tool_rejects_platform_aliases() -> None:
    """Wire contract: только MCP camelCase поля."""
    with pytest.raises(ValueError, match="inputSchema"):
        _ = MCPToolDefinition.from_wire(
            {
                "name": "bad",
                "parameters_schema": {"type": "object", "properties": {}},
            }
        )

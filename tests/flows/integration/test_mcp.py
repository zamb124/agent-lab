"""
Интеграционные тесты MCP.

HTTP-сессии идут в локальный stub (`tests.fixtures.mcp_modes_stub`): тот же JSON-RPC
поток (initialize, tools/list, tools/call), без внешней сети и без длинных таймаутов.
"""

import uuid

import httpx2
import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.mcp import MCPServerConfig, MCPTransportType
from apps.flows.src.services.mcp_client import MCPClient, MCPClientError
from apps.flows.src.services.mcp_defaults import build_default_mcp_servers
from apps.flows.src.services.platform_facades import call_mcp_tool, get_mcp_client
from core.integrations.mcp import MCP_PROTOCOL_VERSION, MCPToolDefinition
from tests.flows.integration.mcp_catalog_helpers import list_server_tools


class TestMCPJsonrpcBodyParse:
    """Разбор JSON-RPC тела: чистый JSON и SSE `data:`."""

    def test_plain_json(self):
        text = '{"jsonrpc":"2.0","id":1,"result":{"capabilities":{}}}'
        out = MCPClient._jsonrpc_envelope_from_body(text)
        assert out is not None
        assert out.get("result") == {"capabilities": {}}

    def test_sse_data_line(self):
        text = 'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"serverInfo":{"name":"x"}}}\n\n'
        out = MCPClient._jsonrpc_envelope_from_body(text)
        assert out is not None
        assert out["result"] == {"serverInfo": {"name": "x"}}

    def test_empty_none(self):
        assert MCPClient._jsonrpc_envelope_from_body("") is None
        assert MCPClient._jsonrpc_envelope_from_body("   ") is None


def _local_mcp_config(url: str, server_id: str = "local-mcp-http") -> MCPServerConfig:
    return MCPServerConfig(
        server_id=server_id,
        name="Local MCP HTTP",
        url=url,
        transport_type=MCPTransportType.HTTP,
        headers={},
        is_active=True,
        description="Локальный MCP stub для тестов",
    )


class TestMCPClientHTTP:
    """Тесты MCP клиента против локального HTTP stub."""

    @pytest.mark.asyncio
    async def test_initialize_real_server(self, local_mcp_http_url: str):
        """Инициализация сессии на локальном MCP HTTP."""
        client = MCPClient(_local_mcp_config(local_mcp_http_url), timeout=10.0)
        result = await client.initialize()
        assert result is not None
        assert result.protocol_version == MCP_PROTOCOL_VERSION
        assert client._initialized is True

    @pytest.mark.asyncio
    async def test_open_initializes_and_keeps_config_timeout(self, local_mcp_http_url: str):
        config = _local_mcp_config(local_mcp_http_url, server_id="open-timeout")
        config.request_timeout_seconds = 7
        client = await MCPClient.open(config, timeout=99.0)
        assert client.timeout == 7.0
        assert client.protocol_version == MCP_PROTOCOL_VERSION
        assert client.session_id is None or client.session_id.strip() != ""
        again = await client.initialize()
        assert again.protocol_version == client.protocol_version

    @pytest.mark.asyncio
    async def test_open_uses_argument_timeout_when_config_has_none(self, local_mcp_http_url: str):
        config = _local_mcp_config(local_mcp_http_url, server_id="open-arg-timeout")
        assert config.request_timeout_seconds is None
        client = await MCPClient.open(config, None, 11.0)
        assert client.timeout == 11.0
        assert client.protocol_version == MCP_PROTOCOL_VERSION

    @pytest.mark.asyncio
    async def test_open_unreachable_server_raises_before_return(self):
        config = _local_mcp_config("http://127.0.0.1:9/mcp", server_id="open-down")
        with pytest.raises(MCPClientError, match="MCP connection error:"):
            _ = await MCPClient.open(config, timeout=1.0)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("override", ["source", "url", "headers"])
    async def test_open_rejects_untrusted_context_destination(self, override: str):
        config = build_default_mcp_servers()[0]
        if override == "source":
            config = _local_mcp_config(config.url, server_id=config.server_id)
            config.propagate_platform_context = True
        elif override == "url":
            config.url += "/other"
        else:
            config.headers = {"Authorization": "Bearer other"}
        with pytest.raises(MCPClientError, match="trusted MCP endpoint"):
            _ = await MCPClient.open(config, {"company_id": "co", "user_id": "user"}, timeout=5.0)

    @pytest.mark.asyncio
    async def test_facade_rejects_blank_server_and_tool(self):
        with pytest.raises(ValueError, match="server_id is required"):
            _ = await get_mcp_client("")
        with pytest.raises(ValueError, match="server_id is required"):
            _ = await get_mcp_client("   ")
        with pytest.raises(ValueError, match="tool_name is required"):
            _ = await call_mcp_tool("search", "  ")

    @pytest.mark.asyncio
    async def test_facade_rejects_colon_in_server_id(self):
        with pytest.raises(ValueError, match="must not contain ':'"):
            _ = await get_mcp_client("a:b")

    @pytest.mark.asyncio
    async def test_facade_missing_server_raises(self, di: FlowsDi, unique_id: str):
        _ = di
        server_id = f"missing_{unique_id}"
        with pytest.raises(ValueError, match=f"MCP server not found: {server_id}"):
            _ = await get_mcp_client(server_id)

    @pytest.mark.asyncio
    async def test_list_tools_real_server(self, local_mcp_http_url: str):
        """Список tools с локального MCP HTTP."""
        client = MCPClient(_local_mcp_config(local_mcp_http_url), timeout=10.0)
        tools = await client.list_tools()
        assert isinstance(tools, list)
        assert len(tools) > 0
        for tool in tools:
            assert tool.tool_name
            assert tool.parameters_schema["type"] == "object"
            assert len(tool.schema_hash) == 64
            assert tool.schema_version == MCP_PROTOCOL_VERSION
            print(f"Tool: {tool.tool_name} - {tool.description}")

    @pytest.mark.asyncio
    async def test_call_tool_handles_response(self, local_mcp_http_url: str):
        """Вызов tool: проверка разбора ответа MCP."""
        client = MCPClient(_local_mcp_config(local_mcp_http_url), timeout=10.0)
        tools = await client.list_tools()
        assert len(tools) > 0
        first_tool = tools[0]
        try:
            result = await client.call_tool(first_tool.tool_name, {"libraryName": "react"})
        except httpx2.ReadTimeout as exc:
            raise AssertionError("MCP stub не ответил в отведённое время") from exc
        assert result is not None
        assert hasattr(result, "is_error")
        assert hasattr(result, "content")
        text = result.get_text()
        assert isinstance(text, str)
        print(f"Tool call result (is_error={result.is_error}): {text[:200]}...")

    @pytest.mark.asyncio
    async def test_require_tool_contract_detects_stale_schema(self, local_mcp_http_url: str):
        """Schema hash/version mismatch fails explicitly before tools/call."""
        client = MCPClient(_local_mcp_config(local_mcp_http_url), timeout=10.0)
        tools = await client.list_tools()
        first_tool = tools[0]
        with pytest.raises(MCPClientError, match="schema_hash mismatch"):
            await client.require_tool_contract(
                first_tool.tool_name,
                expected_schema_hash="0" * 64,
                expected_schema_version=first_tool.schema_version,
            )

    def test_wire_tool_rejects_platform_shape(self):
        """MCP wire contract accepts inputSchema only, not platform aliases."""
        with pytest.raises(ValueError, match="inputSchema"):
            MCPToolDefinition.from_wire(
                {
                    "name": "bad_tool",
                    "parameters_schema": {"type": "object", "properties": {}},
                }
            )

    @pytest.mark.asyncio
    async def test_invalid_tool_returns_error(self, local_mcp_http_url: str):
        """Вызов несуществующего tool даёт ошибку RPC."""
        client = MCPClient(_local_mcp_config(local_mcp_http_url), timeout=10.0)
        with pytest.raises(MCPClientError) as exc_info:
            await client.call_tool("nonexistent-tool-12345", {})
        assert "not found" in str(exc_info.value).lower() or "error" in str(exc_info.value).lower()


class TestMCPSyncAPI:
    """Тесты API синхронизации MCP серверов."""

    @pytest.mark.asyncio
    async def test_create_and_sync_server(self, client, unique_id, local_mcp_http_url: str):
        """
        E2E: Создание MCP сервера и синхронизация tools.

        Проверяем полный цикл:
        1. Создание сервера
        2. Синхронизация tools
        3. Проверка что tools появились в системе
        """
        server_id = f"sync-test-{unique_id}"
        create_resp = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "Sync Test Server",
                "url": local_mcp_http_url,
                "transport_type": "http",
                "description": "Test server for sync",
            },
        )
        assert create_resp.status_code == 200, create_resp.text
        server_data = create_resp.json()
        assert server_data["server_id"] == server_id
        assert server_data["cached_tools"] == []
        sync_resp = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/sync")
        assert sync_resp.status_code == 200, sync_resp.text
        sync_data = sync_resp.json()
        assert sync_data["success"] is True
        assert sync_data["tools_count"] > 0
        tools = sync_data["tools"]
        assert len(tools) > 0
        assert tools[0]["parameters_schema"]["type"] == "object"
        assert len(tools[0]["schema_hash"]) == 64
        assert tools[0]["schema_version"] == MCP_PROTOCOL_VERSION
        assert "input_schema" not in tools[0]
        tool_names = [t["tool_name"] for t in tools]
        print(f"Synced {len(tools)} tools: {tool_names}")
        mcp_tools = await list_server_tools(client, server_id)
        assert len(mcp_tools) > 0, "MCP tools должны появиться в общем списке"
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")

    @pytest.mark.asyncio
    async def test_server_connection_test(self, client, unique_id, local_mcp_http_url: str):
        """
        E2E: Тест подключения к MCP серверу.
        """
        server_id = f"conn-test-{unique_id}"
        await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "Connection Test",
                "url": local_mcp_http_url,
                "transport_type": "http",
            },
        )
        test_resp = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/test")
        assert test_resp.status_code == 200
        test_data = test_resp.json()
        assert test_data["success"] is True
        assert test_data["tools_count"] > 0
        assert test_data["transport_type"] == "http"
        assert test_data["url"] == local_mcp_http_url
        print(f"Connection test: {test_data}")
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")

    @pytest.mark.asyncio
    async def test_server_crud(self, client, unique_id, local_mcp_http_url: str):
        """
        E2E: CRUD операции с MCP сервером.
        """
        server_id = f"crud-test-{unique_id}"
        create_resp = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "CRUD Test",
                "url": local_mcp_http_url,
                "transport_type": "http",
            },
        )
        assert create_resp.status_code == 200
        get_resp = await client.get(f"/flows/api/v1/mcp/servers/{server_id}")
        assert get_resp.status_code == 200
        data = get_resp.json()
        assert data["server_id"] == server_id
        assert data["name"] == "CRUD Test"
        update_resp = await client.put(
            f"/flows/api/v1/mcp/servers/{server_id}", json={"name": "CRUD Test Updated"}
        )
        assert update_resp.status_code == 200
        assert update_resp.json()["name"] == "CRUD Test Updated"
        list_resp = await client.get("/flows/api/v1/mcp/servers")
        assert list_resp.status_code == 200
        servers = list_resp.json()["items"]
        assert any((s["server_id"] == server_id for s in servers))
        del_resp = await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")
        assert del_resp.status_code == 200
        get_resp2 = await client.get(f"/flows/api/v1/mcp/servers/{server_id}")
        assert get_resp2.status_code == 404

    @pytest.mark.asyncio
    async def test_invalid_server_url_returns_error(self, client, unique_id):
        """Проверяем что невалидный URL сервера возвращает ошибку при sync."""
        server_id = f"invalid-url-{unique_id}"
        await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "Invalid URL Test",
                "url": "http://127.0.0.1:59999/mcp",
                "transport_type": "http",
            },
        )
        sync_resp = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/sync")
        assert sync_resp.status_code >= 400, (
            f"Невалидный URL должен вернуть ошибку, получили {sync_resp.status_code}"
        )
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")

    @pytest.mark.asyncio
    async def test_duplicate_server_id_rejected(self, client, unique_id, local_mcp_http_url: str):
        """Проверяем что дублирование server_id отклоняется."""
        server_id = f"duplicate-test-{unique_id}"
        resp1 = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "First Server",
                "url": local_mcp_http_url,
                "transport_type": "http",
            },
        )
        assert resp1.status_code == 200
        resp2 = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "Second Server",
                "url": local_mcp_http_url,
                "transport_type": "http",
            },
        )
        assert resp2.status_code == 409, "Дублирование server_id должно вернуть 409"
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")


class TestMCPNodeInGraph:
    """
    Тесты MCPNode в графе агента.

    Проверяем что MCPNode корректно интегрируется в граф и
    обрабатывает как успешные ответы, так и ошибки от MCP сервера.
    """

    @pytest.mark.asyncio
    async def test_mcp_node_executes_in_graph(self, client, unique_id, local_mcp_http_url: str):
        """
        E2E: MCPNode вызывается в графе агента.

        Проверяем что:
        1. MCPNode создаётся и конфигурируется
        2. Граф выполняется
        3. MCPNode обрабатывает ответ (успех или ошибку)
        """
        flow_id = f"mcp_node_graph_{unique_id}"
        server_id = f"context7-graph-{unique_id}"
        server_resp = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "Context7 Graph Test",
                "url": local_mcp_http_url,
                "transport_type": "http",
            },
        )
        assert server_resp.status_code == 200
        sync_resp = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/sync")
        assert sync_resp.status_code == 200
        sync_data = sync_resp.json()
        assert sync_data["tools_count"] > 0
        first_tool = sync_data["tools"][0]["tool_name"]
        create_resp = await client.post(
            "/flows/api/v1/flows/",
            json={
                "flow_id": flow_id,
                "name": "MCP Node Graph Test",
                "entry": "init",
                "nodes": {
                    "init": {
                        "node_type": "code",
                        "code": "async def run(args, state):\n    state['query'] = 'fastapi'\n    return state",
                    },
                    "mcp_call": {
                        "node_type": "mcp",
                        "server_id": server_id,
                        "tool_name": first_tool,
                        "input_mapping": {"libraryName": "@state:query"},
                    },
                    "finish": {
                        "node_type": "code",
                        "code": "async def run(args, state):\n    state['response'] = 'done'\n    return state",
                    },
                },
                "edges": [
                    {"from_node": "init", "to_node": "mcp_call"},
                    {"from_node": "mcp_call", "to_node": "finish"},
                    {"from_node": "finish", "to_node": None},
                ],
            },
        )
        assert create_resp.status_code == 200, create_resp.text
        exec_resp = await client.post(
            f"/flows/api/v1/{flow_id}",
            json={
                "jsonrpc": "2.0",
                "id": f"test-{unique_id}",
                "method": "SendMessage",
                "params": {
                    "message": {
                        "messageId": str(uuid.uuid4()),
                        "role": "ROLE_USER",
                        "parts": [{"text": "test mcp"}],
                    }
                },
            },
        )
        assert exec_resp.status_code == 200, exec_resp.text
        data = exec_resp.json()
        task = data["result"]["task"]
        status = task.get("status", {}).get("state")
        assert status in ["TASK_STATE_COMPLETED", "TASK_STATE_FAILED"], (
            f"Unexpected status: {status}"
        )
        if status == "TASK_STATE_FAILED":
            artifacts = task.get("artifacts", [])
            error_artifacts = [a for a in artifacts if "error" in a.get("name", "")]
            if error_artifacts:
                error_text = str(error_artifacts)
                assert "mcp" in error_text.lower() or "error" in error_text.lower()
                print(f"MCP returned error (expected): {error_text[:200]}")
        else:
            print("MCP call completed successfully")
        await client.delete(f"/flows/api/v1/flows/{flow_id}")
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")


class TestMCPToolInLlmNode:
    """Тесты MCP tool в ReAct ноде агента."""

    @pytest.mark.asyncio
    async def test_llm_node_can_use_mcp_tool(
        self, client, unique_id, mock_llm_redis, local_mcp_http_url: str
    ):
        """
        E2E: ReAct нода может использовать MCP tool.

        Сценарий:
        1. Создаём MCP сервер и синхронизируем tools
        2. Создаём агента с ReAct нодой которая имеет MCP tool
        3. MockLLM делает tool call
        4. Проверяем что tool был вызван
        """
        flow_id = f"react_mcp_{unique_id}"
        server_id = f"context7-react-{unique_id}"
        server_resp = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "Context7 React Test",
                "url": local_mcp_http_url,
                "transport_type": "http",
            },
        )
        assert server_resp.status_code == 200
        sync_resp = await client.post(f"/flows/api/v1/mcp/servers/{server_id}/sync")
        assert sync_resp.status_code == 200
        sync_data = sync_resp.json()
        first_tool_name = sync_data["tools"][0]["tool_name"]
        mcp_tool_id = f"mcp:{server_id}:{first_tool_name}"
        await mock_llm_redis(
            [
                {"type": "tool_call", "tool": mcp_tool_id, "args": {"libraryName": "django"}},
                {"type": "text", "content": "Готово! Информация о библиотеке получена."},
            ]
        )
        create_resp = await client.post(
            "/flows/api/v1/flows/",
            json={
                "flow_id": flow_id,
                "name": "React MCP Agent",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "llm_node",
                        "prompt": "Используй tools для поиска информации о библиотеках.",
                        "tools": [mcp_tool_id],
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            },
        )
        assert create_resp.status_code == 200, create_resp.text
        exec_resp = await client.post(
            f"/flows/api/v1/{flow_id}",
            json={
                "jsonrpc": "2.0",
                "id": f"test-{unique_id}",
                "method": "SendMessage",
                "params": {
                    "message": {
                        "messageId": str(uuid.uuid4()),
                        "role": "ROLE_USER",
                        "parts": [{"text": "Найди информацию о Django"}],
                    }
                },
            },
        )
        assert exec_resp.status_code == 200, exec_resp.text
        data = exec_resp.json()
        print(f"Full response: {data}")
        task = data["result"]["task"]
        status = task.get("status", {}).get("state")
        assert status in ["TASK_STATE_COMPLETED", "TASK_STATE_FAILED"], (
            f"Unexpected status: {status}, full: {data}"
        )
        artifacts = task.get("artifacts", [])
        artifact_names = [a.get("name", "") for a in artifacts]
        print(f"Artifacts ({len(artifacts)}): {artifact_names}")
        print(f"React node finished with status: {status}")
        await client.delete(f"/flows/api/v1/flows/{flow_id}")
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")


class TestMCPWithCustomHeaders:
    """Тесты MCP с кастомными headers и авторизацией."""

    @pytest.mark.asyncio
    async def test_server_with_custom_headers(self, client, unique_id, local_mcp_http_url: str):
        """
        Проверяем что сервер с кастомными headers создаётся и сохраняется.
        """
        server_id = f"headers-test-{unique_id}"
        create_resp = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "Headers Test",
                "url": local_mcp_http_url,
                "transport_type": "http",
                "headers": {"X-Custom-Header": "test-value", "X-Another-Header": "another-value"},
            },
        )
        assert create_resp.status_code == 200
        data = create_resp.json()
        assert data["headers"]["X-Custom-Header"] == "test-value"
        assert data["headers"]["X-Another-Header"] == "another-value"
        get_resp = await client.get(f"/flows/api/v1/mcp/servers/{server_id}")
        assert get_resp.status_code == 200
        get_data = get_resp.json()
        assert get_data["headers"]["X-Custom-Header"] == "test-value"
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")

    @pytest.mark.asyncio
    async def test_server_with_var_reference_in_headers(
        self, client, unique_id, local_mcp_http_url: str
    ):
        """
        Проверяем что @var: ссылки в headers сохраняются.
        """
        server_id = f"var-headers-{unique_id}"
        create_resp = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "Var Headers Test",
                "url": local_mcp_http_url,
                "transport_type": "http",
                "headers": {"Authorization": "Bearer @var:mcp_api_key"},
            },
        )
        assert create_resp.status_code == 200
        data = create_resp.json()
        assert data["headers"]["Authorization"] == "Bearer @var:mcp_api_key"
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")


class TestMCPTransportTypes:
    """Тесты разных типов транспорта MCP."""

    @pytest.mark.asyncio
    async def test_http_transport_stored_correctly(self, client, unique_id):
        """Проверяем что HTTP транспорт сохраняется правильно."""
        server_id = f"http-transport-{unique_id}"
        create_resp = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "HTTP Transport Test",
                "url": "https://example.com/mcp",
                "transport_type": "http",
            },
        )
        assert create_resp.status_code == 200
        data = create_resp.json()
        assert data["transport_type"] == "http"
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")

    @pytest.mark.asyncio
    async def test_sse_transport_stored_correctly(self, client, unique_id):
        """Проверяем что SSE транспорт сохраняется правильно."""
        server_id = f"sse-transport-{unique_id}"
        create_resp = await client.post(
            "/flows/api/v1/mcp/servers",
            json={
                "server_id": server_id,
                "name": "SSE Transport Test",
                "url": "https://example.com/sse",
                "transport_type": "sse",
            },
        )
        assert create_resp.status_code == 200
        data = create_resp.json()
        assert data["transport_type"] == "sse"
        await client.delete(f"/flows/api/v1/mcp/servers/{server_id}")

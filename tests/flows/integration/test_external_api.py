"""
Интеграционные тесты для ExternalAPINode и ExternalAPITool.

Тестируют:
- ExternalAPIClient - HTTP вызовы
- ExternalAPINode - нода flow
- ExternalAPITool - tool для react агентов
- @var: резолвинг
- Протокол ответа (completed/waiting_input)
"""

import pytest
from httpx2 import ASGITransport, AsyncClient

from apps.flows.src.models import Edge, FlowConfig
from apps.flows.src.models.external_api import ExternalAPIConfig, HTTPMethod
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.nodes import ExternalAPINode, create_node
from apps.flows.src.services.external_api_client import ExternalAPIClient
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.base import ExternalAPITool
from tests.flows.durable_runtime_harness import run_flow, run_node
from tests.flows.fixtures.external_api.main import external_api_app


@pytest.fixture
async def asgi_api_client():
    """ASGI клиент для тестового API."""
    transport = ASGITransport(app=external_api_app)
    async with AsyncClient(transport=transport, base_url="http://test-api") as client:
        yield client


class TestExternalAPIClient:
    """Тесты ExternalAPIClient."""

    @pytest.mark.asyncio
    async def test_simple_post_request(self, asgi_api_client):
        """Простой POST запрос."""
        response = await asgi_api_client.post(
            "/echo", json={"message": "Hello", "uppercase": False}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["data"]["result"] == "Hello"

    @pytest.mark.asyncio
    async def test_echo_uppercase(self, asgi_api_client):
        """Echo с uppercase."""
        response = await asgi_api_client.post(
            "/echo", json={"message": "hello world", "uppercase": True}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["data"]["result"] == "HELLO WORLD"

    @pytest.mark.asyncio
    async def test_calculator_add(self, asgi_api_client):
        """Калькулятор - сложение."""
        response = await asgi_api_client.post(
            "/calculate", json={"a": 10, "b": 5, "operation": "add"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["data"]["result"] == 15

    @pytest.mark.asyncio
    async def test_calculator_divide_by_zero(self, asgi_api_client):
        """Калькулятор - деление на ноль."""
        response = await asgi_api_client.post(
            "/calculate", json={"a": 10, "b": 0, "operation": "divide"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "error"
        assert "Division by zero" in data["error"]

    @pytest.mark.asyncio
    async def test_interrupt_response(self, asgi_api_client):
        """Ответ с interrupt."""
        response = await asgi_api_client.post("/ask-clarification", json={"message": "short"})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "waiting_input"
        assert "interrupt" in data
        assert "question" in data["interrupt"]


class TestExternalAPIClientWithConfig:
    """Тесты ExternalAPIClient с конфигурацией."""

    @pytest.mark.asyncio
    async def test_client_call_echo(self, monkeypatch):
        """Вызов echo через клиент."""
        import httpx2

        async def mock_request(*args, **kwargs):
            return httpx2.Response(
                200, json={"status": "completed", "data": {"result": "test message"}}
            )

        monkeypatch.setattr(httpx2.AsyncClient, "request", mock_request)
        config = ExternalAPIConfig(
            api_id="echo",
            name="Echo API",
            url="http://test/echo",
            method=HTTPMethod.POST,
            body_template="{}",
        )
        client = ExternalAPIClient()
        state = ExecutionState(task_id="t", context_id="c", user_id="u", session_id="s:s")
        result = await client.call(config, {"message": "test message"}, state=state)
        assert result["status"] == "completed"
        assert result["data"]["result"] == "test message"

    @pytest.mark.asyncio
    async def test_var_resolution_in_url(self):
        """Резолвинг @var: в URL."""
        client = ExternalAPIClient()
        url = "@var:base_url/api/test"
        variables = {"base_url": "http://example.com"}
        state = ExecutionState(
            task_id="t", context_id="c", user_id="u", session_id="f:c", variables=variables
        )
        resolved = client._resolve_url(url, {}, variables, state)
        assert resolved == "http://example.com/api/test"

    @pytest.mark.asyncio
    async def test_var_resolution_in_headers(self):
        """Резолвинг @var: в headers."""
        client = ExternalAPIClient()
        config = ExternalAPIConfig(
            api_id="test",
            name="Test",
            url="http://test",
            headers={"Authorization": "@var:api_token"},
        )
        state = ExecutionState(
            task_id="t",
            context_id="c",
            user_id="u",
            session_id="f:c",
            variables={"api_token": "Bearer secret123"},
        )
        headers = client._build_headers(config, state.variables, state)
        assert headers["Authorization"] == "Bearer secret123"


class TestExternalAPINode:
    """Тесты ExternalAPINode."""

    @pytest.mark.asyncio
    async def test_create_external_api_node(self, di):
        """Создание ExternalAPINode."""
        node_config = {
            "node_type": "external_api",
            "name": "Echo API",
            "url": "http://test/echo",
            "method": "POST",
            "body_template": '{"message": "@state:message"}',
        }
        node = await create_node("echo_node", node_config, node_constructor=di.node_constructor, tool_registry=di.tool_registry, flow_factory=di.flow_factory)
        assert isinstance(node, ExternalAPINode)
        assert node.node_id == "echo_node"

    @pytest.mark.asyncio
    async def test_external_api_node_with_asgi(self, di, asgi_api_client, monkeypatch, unique_id):
        """ExternalAPINode с ASGI транспортом."""
        import httpx2

        async def mock_request(self, *args, **kwargs):
            url = kwargs.get("url", args[1] if len(args) > 1 else "")
            if "/echo" in str(url):
                return httpx2.Response(
                    200, json={"status": "completed", "data": {"result": "Hello from API"}}
                )
            raise httpx2.RequestError("Unknown URL")

        monkeypatch.setattr(httpx2.AsyncClient, "request", mock_request)
        node = ExternalAPINode(
            node_id="echo_node",
            config={
                "node_type": "external_api",
                "url": "http://test/echo",
                "method": "POST",
                "body_template": '{"message": "@state:message"}',
            },
            execution=execution_context_for(di.node_constructor.workflow_runtime), redis_client=di.node_constructor.redis_client,
        )
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            message="Hello",
        )
        result = await run_node(di=di, node=node, state=state)
        assert result["api_status"] == "completed"
        assert result["api_response"]["result"] == "Hello from API"

    @pytest.mark.asyncio
    async def test_external_api_node_interrupt(self, di, monkeypatch, unique_id):
        """ExternalAPINode с interrupt."""
        import httpx2

        async def mock_request(self, *args, **kwargs):
            return httpx2.Response(
                200,
                json={
                    "status": "waiting_input",
                    "interrupt": {"kind": "user_message", "question": "Need more info"},
                },
            )

        monkeypatch.setattr(httpx2.AsyncClient, "request", mock_request)
        node = ExternalAPINode(
            node_id="clarify_node",
            config={
                "node_type": "external_api",
                "url": "http://test/clarify",
                "method": "POST",
                "body_template": "{}",
            },
            execution=execution_context_for(di.node_constructor.workflow_runtime), redis_client=di.node_constructor.redis_client,
        )
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        result = await run_node(di=di, node=node, state=state)
        assert result.interrupt is not None
        assert result.interrupt.question == "Need more info"

    @pytest.mark.asyncio
    async def test_external_api_node_with_var(self, di, monkeypatch, unique_id):
        """ExternalAPINode с @var: переменными."""
        import httpx2

        captured_headers = {}

        async def mock_request(self, *args, **kwargs):
            captured_headers.update(kwargs.get("headers", {}))
            return httpx2.Response(200, json={"status": "completed", "data": {"ok": True}})

        monkeypatch.setattr(httpx2.AsyncClient, "request", mock_request)
        node = ExternalAPINode(
            node_id="auth_node",
            config={
                "node_type": "external_api",
                "url": "http://test/auth",
                "method": "POST",
                "headers": {"Authorization": "@var:auth_token"},
            },
            execution=execution_context_for(di.node_constructor.workflow_runtime), redis_client=di.node_constructor.redis_client,
        )
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            variables={"auth_token": "Bearer secret123"},
        )
        await run_node(di=di, node=node, state=state)
        assert captured_headers.get("Authorization") == "Bearer secret123"


class TestExternalAPITool:
    """Тесты ExternalAPITool."""

    @pytest.mark.asyncio
    async def test_create_external_api_tool(self):
        """Создание ExternalAPITool."""
        tool = ExternalAPITool(
            api_id="echo_tool",
            url="http://test/echo",
            method="POST",
            description="Echo API tool",
            parameters_schema={
                "type": "object",
                "properties": {"message": {"type": "string", "description": "Message to echo"}},
                "required": ["message"],
            },
        )
        assert tool.name == "echo_tool"
        assert "message" in tool.parameters["properties"]
        assert "message" in tool.parameters["required"]

    @pytest.mark.asyncio
    async def test_external_api_tool_execute(self, monkeypatch, unique_id):
        """Выполнение ExternalAPITool через _run_impl (обходит test mock)."""
        import httpx2

        async def mock_request(self, *args, **kwargs):
            return httpx2.Response(
                200, json={"status": "completed", "data": {"result": "processed"}}
            )

        monkeypatch.setattr(httpx2.AsyncClient, "request", mock_request)
        tool = ExternalAPITool(
            api_id="process_tool",
            url="http://test/process",
            method="POST",
            parameters_schema={
                "type": "object",
                "properties": {"input": {"type": "string"}},
                "required": ["input"],
            },
        )
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        result = await tool._run_impl({"input": "test data"}, state)
        assert result["result"] == "processed"

    @pytest.mark.asyncio
    async def test_external_api_tool_openai_schema(self):
        """Схема для OpenAI."""
        tool = ExternalAPITool(
            api_id="calc_tool",
            url="http://test/calc",
            description="Calculator tool",
            parameters_schema={
                "type": "object",
                "properties": {
                    "a": {"type": "number", "description": "First number"},
                    "b": {"type": "number", "description": "Second number"},
                },
                "required": ["a", "b"],
            },
        )
        schema = tool.to_openai_schema()
        assert schema["type"] == "function"
        assert schema["function"]["name"] == "calc_tool"
        assert "a" in schema["function"]["parameters"]["properties"]
        assert "b" in schema["function"]["parameters"]["properties"]
        req = schema["function"]["parameters"].get("required") or []
        assert "a" in req and "b" in req

    @pytest.mark.asyncio
    async def test_external_api_tool_with_response_mapping(self, monkeypatch, unique_id):
        """ExternalAPITool с маппингом ответа."""
        import httpx2

        async def mock_request(self, *args, **kwargs):
            return httpx2.Response(
                200,
                json={
                    "status": "completed",
                    "data": {"calculation_result": 42, "details": "some info"},
                },
            )

        monkeypatch.setattr(httpx2.AsyncClient, "request", mock_request)
        tool = ExternalAPITool(
            api_id="calc",
            url="http://test/calc",
            response_mapping={"calculation_result": "answer"},
            parameters_schema={"type": "object", "properties": {}, "required": []},
        )
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        result = await tool._run_impl({}, state)
        assert result == {"answer": 42}


class TestFlowWithExternalAPI:
    """Тесты Agent с ExternalAPINode."""

    @pytest.mark.asyncio
    async def test_flow_with_external_api_node(self, app, monkeypatch, unique_id, di):
        """Agent с ExternalAPINode."""
        from apps.flows.src.services.external_api_client import ExternalAPIClient

        async def mock_request(self, method, url, **kwargs):
            import httpx2

            return httpx2.Response(200, json={"status": "completed", "data": {"processed": True}})

        monkeypatch.setattr(ExternalAPIClient, "_request_with_proxy_fallback", mock_request)
        flow_config = FlowConfig(
            flow_id="external_api_flow",
            name="External API Agent",
            entry="api_call",
            nodes={
                "api_call": {
                    "node_type": "external_api",
                    "url": "http://test/process",
                    "method": "POST",
                    "body_template": "{}",
                }
            },
            edges=[Edge(from_node="api_call", to_node=None)],
        )
        await FlowConfig.create_version(flow_config)
        flow = await di.flow_factory.get_flow("external_api_flow", tool_registry=di.tool_registry)
        context_id = f"test-context-{unique_id}"
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=context_id,
            user_id="test-user",
            session_id=f"external_api_flow:{context_id}",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert result["api_status"] == "completed"
        assert result["api_response"]["processed"] is True

"""
Тесты для A2A Client.
Используется реальный HTTP сервер.
"""

import pytest
from aiohttp import web

from core.clients.a2a_client import A2AClient, A2AClientError, _extract_task_status_message
from core.types import require_json_object
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server


class TestA2AClient:
    """Тесты A2AClient с реальным HTTP сервером."""

    @pytest.fixture
    async def mock_agent_server(self):
        """Поднимает тестовый HTTP сервер, имитирующий A2A агента."""
        public = {"base": "http://127.0.0.1:0"}

        async def handle_agent_card(request):
            skills = [{"id": "default", "name": "Default Skill"}]
            return web.json_response({
                "name": "Test Agent",
                "url": public["base"],
                "version": "1.0.0",
                "skills": skills,
                "branches": skills,
            })

        async def handle_send_task(request):
            assert request.headers.get("A2A-Version") == "1.0"
            data = await request.json()
            method = data["method"]
            if method == "GetTask":
                task_id = data["params"]["id"]
                return web.json_response({
                    "jsonrpc": "2.0",
                    "id": data["id"],
                    "result": {
                        "id": task_id,
                        "contextId": "test-session",
                        "status": {"state": "TASK_STATE_COMPLETED"},
                        "artifacts": [
                            {
                                "artifactId": "echo-1",
                                "name": "response",
                                "parts": [{"text": "Echo: polled"}],
                            }
                        ],
                    },
                })
            assert method == "SendMessage"
            assert data["params"]["configuration"]["returnImmediately"] is True
            assert data["params"]["message"]["role"] == "ROLE_USER"
            content = data["params"]["message"]["parts"][0]["text"]
            context_id = data["params"]["message"].get("contextId")
            assert isinstance(context_id, str) and context_id.strip()

            return web.json_response({
                "jsonrpc": "2.0",
                "id": data["id"],
                "result": {
                    "task": {
                        "id": "task-echo-1",
                        "contextId": context_id,
                        "status": {"state": "TASK_STATE_COMPLETED"},
                        "artifacts": [
                            {
                                "artifactId": "echo-1",
                                "name": "response",
                                "parts": [{"text": f"Echo: {content}"}],
                            }
                        ],
                    }
                },
            })
        app = web.Application()
        app.router.add_get("/.well-known/agent-card.json", handle_agent_card)
        app.router.add_post("/", handle_send_task)

        async with ephemeral_web_server(app) as base_url:
            public["base"] = base_url
            yield base_url

    @pytest.fixture
    async def error_server(self):
        """Сервер который возвращает ошибки."""

        async def handle_error(request):
            return web.json_response(
                {"jsonrpc": "2.0", "id": (await request.json())["id"], "error": {"code": -32600, "message": "Bad request"}},
                status=200
            )

        async def handle_404(request):
            return web.Response(status=404, text="Not Found")

        app = web.Application()
        app.router.add_get("/.well-known/agent-card.json", handle_404)
        app.router.add_post("/", handle_error)

        async with ephemeral_web_server(app) as base_url:
            yield base_url

    @pytest.mark.asyncio
    async def test_get_agent_card_success(self, mock_agent_server):
        """Успешное получение agent-card."""
        client = A2AClient()
        result = await client.get_agent_card(mock_agent_server)

        assert result["name"] == "Test Agent"
        skills = result["skills"]
        assert isinstance(skills, list)
        assert len(skills) == 1
        assert result["branches"] == skills

    @pytest.mark.asyncio
    async def test_get_agent_card_not_found(self, error_server):
        """404 при запросе agent-card."""
        client = A2AClient()

        with pytest.raises(A2AClientError, match="Failed to get agent-card"):
            await client.get_agent_card(error_server)

    @pytest.mark.asyncio
    async def test_submit_task_success(self, mock_agent_server):
        """Успешная постановка задачи (returnImmediately)."""
        client = A2AClient()
        result = await client.submit_task(
            base_url=mock_agent_server,
            content="Hello world",
            session_id="test-session",
        )

        assert result.response == "Echo: Hello world"
        assert result.status == "completed"

    @pytest.mark.asyncio
    async def test_submit_task_with_skill_id(self, mock_agent_server):
        """Отправка с указанием branch_id."""
        client = A2AClient()
        result = await client.submit_task(
            base_url=mock_agent_server,
            content="Test",
            branch_id="custom_skill",
        )

        assert result.response

    @pytest.mark.asyncio
    async def test_submit_task_returns_submitted_without_polling(self):
        """returnImmediately: SUBMITTED возвращается сразу, GetTask не вызывается."""
        methods: list[str] = []

        async def handle_rpc(request):
            data = await request.json()
            methods.append(data["method"])
            assert data["method"] == "SendMessage"
            assert data["params"]["configuration"]["returnImmediately"] is True
            return web.json_response({
                "jsonrpc": "2.0",
                "id": data["id"],
                "result": {
                    "task": {
                        "id": "task-async-1",
                        "contextId": "ctx-1",
                        "status": {"state": "TASK_STATE_SUBMITTED"},
                        "artifacts": [],
                    },
                },
            })

        app = web.Application()
        app.router.add_post("/", handle_rpc)
        async with ephemeral_web_server(app) as base_url:
            client = A2AClient()
            result = await client.submit_task(base_url=base_url, content="go")

        assert methods == ["SendMessage"]
        assert result.status == "submitted"

    @pytest.mark.asyncio
    async def test_submit_task_error_response(self, error_server):
        """A2A ошибка в ответе."""
        client = A2AClient()

        with pytest.raises(A2AClientError, match="A2A error"):
            await client.submit_task(error_server, "Hello")

    @pytest.mark.asyncio
    async def test_check_health_success(self, mock_agent_server):
        """Агент доступен."""
        client = A2AClient()
        result = await client.check_health(mock_agent_server)

        assert result is True

    @pytest.mark.asyncio
    async def test_check_health_failure(self):
        """Агент недоступен."""
        client = A2AClient(timeout=1.0)
        result = await client.check_health("http://localhost:19999")

        assert result is False

    @pytest.mark.asyncio
    async def test_trailing_slash_normalized(self, mock_agent_server):
        """URL нормализуется."""
        client = A2AClient()
        result = await client.get_agent_card(f"{mock_agent_server}/")

        assert result["name"] == "Test Agent"

    def test_extract_task_status_message_text_parts(self):
        """Текст ошибки из A2A 1.0 status.message.parts (Part.text)."""
        status = {
            "state": "TASK_STATE_FAILED",
            "message": {
                "parts": [
                    {"text": "httpx2.ReadTimeout"},
                ],
            },
        }
        assert _extract_task_status_message(require_json_object(status, "status")) == "httpx2.ReadTimeout"

    def test_parse_a2a_response_failed_uses_nested_message(self):
        client = A2AClient()
        raw = {
            "jsonrpc": "2.0", "id": "1",
            "result": {
                "id": "task", "contextId": "ctx",
                "status": {
                    "state": "TASK_STATE_FAILED",
                    "message": {
                        "parts": [
                            {"text": "stream stalled"},
                        ],
                    },
                },
            },
        }
        with pytest.raises(A2AClientError, match="stream stalled"):
            client._parse_a2a_response(require_json_object(raw, "raw"), method="GetTask", request_id="1")


@pytest.mark.parametrize("variant", ["flat", "ambiguous", "wrong_id", "wrong_version", "missing_result"])
@pytest.mark.asyncio
async def test_invalid_send_message_response_is_rejected(variant):
    async def handle_rpc(request):
        data = await request.json()
        task = {"id": "task", "contextId": "ctx", "status": {"state": "TASK_STATE_COMPLETED"}}
        response = {"jsonrpc": "2.0", "id": data["id"], "result": {"task": task}}
        if variant == "flat":
            response["result"] = task
        elif variant == "ambiguous":
            response["result"] = {"task": task, "message": {}}
        elif variant == "wrong_id":
            response["id"] = "another"
        elif variant == "wrong_version":
            response["jsonrpc"] = "1.0"
        elif variant == "missing_result":
            del response["result"]
        return web.json_response(response)

    app = web.Application()
    app.router.add_post("/", handle_rpc)
    async with ephemeral_web_server(app) as base_url:
        with pytest.raises(A2AClientError):
            await A2AClient().submit_task(base_url, "hello")

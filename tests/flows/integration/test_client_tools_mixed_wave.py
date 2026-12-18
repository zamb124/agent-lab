"""Mixed wave E2E: серверный tool и клиентский local_* в одной параллельной волне.

Проверяет на реальном durable runtime (без моков кроме MockLLM):
1. Серверный tool исполняется, клиентский паркуется — батч несёт только клиентские вызовы.
2. Результат серверного tool записан в state.messages ДО парковки (парность tool_call/result).
3. Resume с client_tool_results: волна закрывается, серверный результат не дублируется.
4. HITL-перебитие: ask_user в волне с клиентскими — клиентские закрываются синтетикой superseded.
"""

from __future__ import annotations

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.state.interrupt import ClientToolsInterrupt
from core.a2a.client_tools import (
    CLIENT_TOOL_SUPERSEDED_CONTENT,
    ClientToolOutcome,
    ClientToolResultItem,
)
from core.clients.llm import setup_mock_responses
from core.types import JsonObject
from tests.flows.durable_runtime_harness import run_flow, tool_result_contents, workflow_state


@pytest.fixture(autouse=True)
async def _system_context(di: FlowsDi):
    """Tool authz gate требует active company; test_user имеет доступ к system (канон тест-стека)."""
    from core.context import reset_context, set_context
    from core.models.context_models import Context
    from core.models.identity_models import User
    from tests.fixtures.ai_provider_defaults import make_test_company

    token = set_context(
        Context(
            user=User(user_id="test_user", name="Test User"),
            active_company=make_test_company(company_id="system", name="System"),
            session_id="test_session",
            channel="test",
            metadata={"user_id": "test_user", "email": "test@example.com", "grps": []},
        )
    )
    try:
        await di.client_tool_dispatch_service.presence.heartbeat(
            company_id="system", user_id="test_user", device_name="mixed-wave-desktop"
        )
        yield
    finally:
        reset_context(token)


_ECHO_TOOL_CODE = (
    '\nasync def run(args, state):'
    '\n    return "echo:" + str(args.get("text", ""))\n'
)

_ECHO_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {"text": {"type": "string", "description": "Текст"}},
    "required": ["text"],
}


def _mixed_flow_config(*extra_tools: JsonObject) -> JsonObject:
    return {
        "flow_id": "mixed_wave_flow",
        "name": "Mixed Wave Agent",
        "entry": "main",
        "nodes": {
            "main": {
                "node_type": "llm_node",
                "prompt": "Ты агент смешанных волн.",
                "tools": [
                    {
                        "tool_id": "echo_server",
                        "description": "Серверный echo",
                        "code": _ECHO_TOOL_CODE,
                        "parameters_schema": _ECHO_SCHEMA,
                    },
                    {"tool_id": "local_read"},
                    *extra_tools,
                ],
                "llm": {"provider": "mock", "model": "mock-gpt-4"},
            }
        },
        "edges": [{"from_node": "main", "to_node": None}],
    }


async def _build_flow(di: FlowsDi, config_json: JsonObject) -> Flow:
    config = FlowConfig.model_validate(config_json)
    return await Flow.from_config(
        config.model_dump(mode="json"),
        node_constructor=di.node_constructor,
        tool_registry=di.tool_registry,
        flow_factory=di.flow_factory,
    )


@pytest.mark.asyncio
class TestMixedWave:
    async def test_server_completes_client_parks_single_batch(self, di: FlowsDi, unique_id: str):
        """Смешанная волна: серверный echo исполняется, local_read паркуется одиночным батчем."""
        _ = setup_mock_responses(
            response_queue=[
                {
                    "type": "tool_calls",
                    "calls": [
                        {"tool": "echo_server", "args": {"text": "server-done"}},
                        {"tool": "local_read", "args": {"path": "a.txt"}},
                    ],
                },
            ])
        flow = await _build_flow(di, _mixed_flow_config())
        state = workflow_state(
            flow_id="mixed_wave_flow",
            unique_id=f"mixed-wave-{unique_id}",
            user_id="test_user",
            content="прочитай файл и сделай echo",
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.interrupt is not None, "волна с клиентским вызовом обязана припарковаться"
        body = result.interrupt.body if hasattr(result.interrupt, "body") else None
        assert isinstance(body, ClientToolsInterrupt), f"ожидался ClientToolsInterrupt, получен {type(body)}"
        # Батч несёт только клиентский вызов — серверный уже исполнен.
        assert len(body.calls) == 1
        assert body.calls[0].name == "local_read"
        assert body.calls[0].workspace_revision == "on_device"

        # Результат серверного tool записан ДО парковки: у assistant.tool_calls парные результаты.
        contents = tool_result_contents(result)
        echo_results = [c for c in contents.values() if c.startswith("echo:server-done")]
        assert len(echo_results) == 1, f"серверный результат обязан быть в messages: {contents}"

    async def test_editor_and_desktop_split_preserves_server_result(self, di: FlowsDi, unique_id: str):
        """Два разных исполнителя не делят батч. Серверный результат остаётся доступным модели."""
        editor = "flows_editor_get_selection"
        _ = setup_mock_responses(response_queue=[
            {
                "type": "tool_calls",
                "calls": [
                    {"tool": "echo_server", "args": {"text": "done"}},
                    {"tool": "local_read", "args": {"path": "a.txt"}},
                    {"tool": editor, "args": {}},
                ],
            },
            "Продолжу отдельными шагами.",
        ])
        flow = await _build_flow(di, _mixed_flow_config({"tool_id": editor}))
        state = workflow_state(
            flow_id="mixed_wave_flow",
            unique_id=f"mixed-clients-{unique_id}",
            user_id="test_user",
            content="start",
        )
        state.client_tool_names = [editor]
        result = await run_flow(di=di, flow=flow, state=state)
        assert result.interrupt is None
        contents = list(tool_result_contents(result).values())
        assert len(contents) == 3, contents
        assert contents.count("echo:done") == 1
        assert sum("отдельные шаги" in content for content in contents) == 2

    async def test_resume_closes_wave_without_server_duplicate(self, di: FlowsDi, unique_id: str):
        """Resume результатами клиента: волна закрывается, серверный результат не дублируется."""
        _ = setup_mock_responses(
            response_queue=[
                {
                    "type": "tool_calls",
                    "calls": [
                        {"tool": "echo_server", "args": {"text": "srv"}},
                        {"tool": "local_read", "args": {"path": "a.txt"}},
                    ],
                },
                "Файл прочитан, echo сделан — готово.",
            ])
        flow = await _build_flow(di, _mixed_flow_config())
        state = workflow_state(
            flow_id="mixed_wave_flow",
            unique_id=f"mixed-resume-{unique_id}",
            user_id="test_user",
            content="start",
        )
        state.device_name = "mixed-wave-desktop"
        state.workspace_revision = "6f7cd927-f23e-4b3d-b180-a743fde06d48"
        result1 = await run_flow(di=di, flow=flow, state=state)
        assert result1.interrupt is not None
        body = result1.interrupt.body
        assert isinstance(body, ClientToolsInterrupt)
        assert body.calls[0].workspace_revision == state.workspace_revision
        call_id = body.calls[0].tool_call_id

        echo_count_before = len(tool_result_contents(result1))

        # Клиент вернул результат одним батчем: interrupt остаётся в state (его читает
        # resume-диспетчер runner'а), content пуст — чистый results-resume без текстового перехвата.
        result1.client_tool_results = [
            ClientToolResultItem(
                tool_call_id=call_id,
                outcome=ClientToolOutcome.OK,
                output="file-content-42",
            ),
        ]
        result1.content = ""
        result2 = await run_flow(di=di, flow=flow, state=result1)

        assert result2.interrupt is None, f"после resume флоу завершается: {result2.interrupt}"
        contents = tool_result_contents(result2)
        # Клиентский результат записан, серверный не продублирован.
        assert contents.get(call_id) == "file-content-42"
        echo_results = [c for c in contents.values() if c.startswith("echo:srv")]
        assert len(echo_results) == 1, f"серверный результат ровно один раз: {contents}"
        assert len(contents) == echo_count_before + 1, "добавился только клиентский результат"

    async def test_hitl_supersedes_client_calls_in_wave(self, di: FlowsDi, unique_id: str):
        """ask_user в волне с клиентскими вызовами: клиентские закрываются синтетикой superseded."""
        ask_user_code = (
            '\nasync def run(args, state):'
            '\n    raise FlowInterrupt(args.get("question", "?"))\n'
        )
        config_json = _mixed_flow_config(
            {
                "tool_id": "ask_user",
                "description": "Вопрос пользователю",
                "code": ask_user_code,
                "parameters_schema": {
                    "type": "object",
                    "properties": {"question": {"type": "string"}},
                    "required": ["question"],
                },
            },
        )

        _ = setup_mock_responses(
            response_queue=[
                {
                    "type": "tool_calls",
                    "calls": [
                        {"tool": "local_read", "args": {"path": "a.txt"}},
                        {"tool": "ask_user", "args": {"question": "Уточните?"}},
                    ],
                },
            ])
        flow = await _build_flow(di, config_json)
        state = workflow_state(
            flow_id="mixed_wave_flow",
            unique_id=f"mixed-hitl-{unique_id}",
            user_id="test_user",
            content="start",
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.interrupt is not None
        # HITL важнее клиентского батча: прерывание — вопрос, не client-tools.
        body = result.interrupt.body if hasattr(result.interrupt, "body") else None
        assert not isinstance(body, ClientToolsInterrupt), "HITL обязан перебивать клиентский батч"
        # Клиентский вызов закрыт синтетикой — парность сохранена.
        contents = tool_result_contents(result)
        assert CLIENT_TOOL_SUPERSEDED_CONTENT in contents.values(), (
            f"клиентский вызов обязан быть закрыт синтетикой superseded: {contents}"
        )

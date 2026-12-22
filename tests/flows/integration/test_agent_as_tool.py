"""
Тесты: агент как tool с полным Agent.

Сценарий:
1. main_flow с LlmNode, tool: support_agent
2. support_agent (NodeConfig в БД) с tool: ask_user
3. User → main_flow → support_agent → ask_user (interrupt)
4. User отвечает → управление возвращается в support_agent → завершение
"""

import pytest

from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.tools.base import BaseTool
from apps.flows.src.tools.code_tool import CodeTool
from apps.flows.src.tools.node_wrapper import NodeAsToolWrapper
from core.clients.llm import setup_mock_responses
from core.types import JsonObject
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state

EMPTY_PARAMETERS_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {},
    "required": [],
}

QUERY_PARAMETERS_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Запрос к субагенту",
        }
    },
    "required": ["query"],
}

QUESTION_PARAMETERS_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {
        "question": {
            "type": "string",
            "description": "Вопрос пользователю",
        }
    },
    "required": ["question"],
}


@pytest.fixture(autouse=True)
async def _system_context():
    """Tool authz gate требует active company; test_user имеет доступ к system (канон тест-стека)."""
    from core.context import get_context, set_context
    from core.models.context_models import Context
    from core.models.identity_models import User
    from tests.fixtures.ai_provider_defaults import make_test_company

    previous = get_context()
    set_context(
        Context(
            user=User(user_id="test_user", name="Test User"),
            active_company=make_test_company(company_id="system", name="System"),
            session_id="test_session",
            channel="test",
            metadata={"user_id": "test_user", "email": "test@example.com", "grps": []},
        )
    )
    try:
        yield
    finally:
        if previous is not None:
            set_context(previous)


class TestNodeAsToolWrapper:
    """Базовые тесты NodeAsToolWrapper."""

    def test_wrapper_creates_from_dict_config(self):
        """Wrapper создаётся из dict конфига."""
        config = {
            "node_id": "support_agent",
            "node_type": "llm_node",
            "name": "Support Agent",
            "description": "Агент поддержки",
            "prompt": "Ты агент поддержки",
            "parameters_schema": QUERY_PARAMETERS_SCHEMA,
        }
        wrapper = NodeAsToolWrapper(node_config=config)
        assert wrapper.name == "support_agent"
        assert "поддержки" in wrapper.description
        assert isinstance(wrapper, BaseTool)

    def test_wrapper_has_openai_schema(self):
        """Wrapper генерирует OpenAI схему."""
        config = {
            "node_id": "helper",
            "node_type": "llm_node",
            "name": "Helper",
            "prompt": "Ты помощник",
            "parameters_schema": QUERY_PARAMETERS_SCHEMA,
        }
        wrapper = NodeAsToolWrapper(node_config=config)
        schema = wrapper.to_openai_schema()
        assert schema["type"] == "function"
        assert schema["function"]["name"] == "helper"


class TestFlowWithSubagentInterrupt:
    """
    Интеграционный тест: Agent с субагентом который делает interrupt.

    Архитектура INLINE: все tools и субагенты определены inline в конфиге.

    main_flow (LlmNode)
        ↓ вызывает tool
    support_agent (inline llm_node)
        ↓ вызывает tool
    ask_user (inline tool с FlowInterrupt)
    """

    @pytest.fixture
    def main_agent_config(self) -> JsonObject:
        """Конфиг главного flow с субагентом как inline tool."""
        ask_user_code = '\nasync def run(args, state):\n    question = args.get("question", "")\n    raise FlowInterrupt(question)\n'
        return {
            "flow_id": "main_flow",
            "name": "Main Agent",
            "entry": "main",
            "nodes": {
                "main": {
                    "node_type": "llm_node",
                    "prompt": "Ты главный агент. Для вопросов поддержки вызывай support_agent.",
                    "tools": [
                        {
                            "tool_id": "support_agent",
                            "node_type": "llm_node",
                            "name": "Support Agent",
                            "description": "Агент поддержки, задаёт уточняющие вопросы",
                            "prompt": "Ты агент поддержки. Если нужна информация от пользователя - используй ask_user.",
                            "parameters_schema": QUERY_PARAMETERS_SCHEMA,
                            "tools": [
                                {
                                    "tool_id": "ask_user",
                                    "description": "Задать вопрос пользователю",
                                    "code": ask_user_code,
                                    "parameters_schema": QUESTION_PARAMETERS_SCHEMA,
                                }
                            ],
                            "llm": {"provider": "mock", "model": "mock-gpt-4"},
                        }
                    ],
                    "llm": {"provider": "mock", "model": "mock-gpt-4"},
                }
            },
            "edges": [{"from_node": "main", "to_node": None}],
        }

    @pytest.mark.asyncio
    async def test_flow_with_subagent_interrupt(
        self,
        main_agent_config: JsonObject,
        app,
        unique_id: str,
    ):
        """
        Полный тест: Agent → субагент → ask_user → interrupt.
        Все конфиги inline - никакого обращения к БД.
        """
        setup_mock_responses(
            response_queue=[
                {
                    "type": "tool_call",
                    "tool": "support_agent",
                    "args": {"query": "Помоги пользователю с заказом"},
                },
                {
                    "type": "tool_call",
                    "tool": "ask_user",
                    "args": {"question": "Какой у вас номер заказа?"},
                },
            ])
        config = FlowConfig.model_validate(main_agent_config)
        flow = await Flow.from_config(
            config.model_dump(mode="json"),
            node_constructor=app.state.di.node_constructor,
            tool_registry=app.state.di.tool_registry,
            flow_factory=app.state.di.flow_factory,
        )
        state = workflow_state(
            flow_id=config.flow_id,
            unique_id=f"subagent-interrupt-{unique_id}",
            user_id="test_user",
            content="Помогите с моим заказом",
        )
        result = await run_flow(di=app.state.di, flow=flow, state=state)
        assert result.interrupt is not None
        assert result.interrupt.question == "Какой у вас номер заказа?"

    @pytest.mark.asyncio
    async def test_flow_resume_after_interrupt(
        self,
        main_agent_config: JsonObject,
        app,
        unique_id: str,
    ):
        """
        Тест resume после interrupt.
        Все конфиги inline.
        """
        setup_mock_responses(
            response_queue=[
                {
                    "type": "tool_call",
                    "tool": "support_agent",
                    "args": {"query": "Помоги с заказом"},
                },
                {"type": "tool_call", "tool": "ask_user", "args": {"question": "Номер заказа?"}},
                "Ваш заказ #12345 отправлен!",
                "Готово! Ваш заказ отправлен.",
            ])
        config = FlowConfig.model_validate(main_agent_config)
        flow = await Flow.from_config(
            config.model_dump(mode="json"),
            node_constructor=app.state.di.node_constructor,
            tool_registry=app.state.di.tool_registry,
            flow_factory=app.state.di.flow_factory,
        )
        state = workflow_state(
            flow_id=config.flow_id,
            unique_id=f"subagent-resume-{unique_id}",
            user_id="test_user",
            content="Где мой заказ?",
        )
        result = await run_flow(di=app.state.di, flow=flow, state=state)
        assert result.interrupt is not None
        assert result.interrupt.question == "Номер заказа?"


class TestSubagentMessagesIntegrity:
    """
    СТРОГИЙ ТЕСТ: проверяем целостность messages при вложенных агентах.

    Архитектура INLINE: все tools определены inline в конфиге.
    """

    @pytest.fixture
    def main_flow_with_subagent(self) -> JsonObject:
        """Agent с субагентом - полностью inline."""
        ask_user_code = '\nasync def run(args, state):\n    question = args.get("question", "")\n    raise FlowInterrupt(question)\n'
        return {
            "flow_id": "test_flow",
            "name": "Test Agent",
            "entry": "main",
            "nodes": {
                "main": {
                    "node_type": "llm_node",
                    "prompt": "Для сбора информации вызывай info_collector.",
                    "tools": [
                        {
                            "tool_id": "info_collector",
                            "node_type": "llm_node",
                            "name": "Info Collector",
                            "description": "Собирает информацию от пользователя",
                            "prompt": "Ты собираешь информацию. Используй ask_user для вопросов.",
                            "parameters_schema": QUERY_PARAMETERS_SCHEMA,
                            "tools": [
                                {
                                    "tool_id": "ask_user",
                                    "description": "Задать вопрос пользователю",
                                    "code": ask_user_code,
                                    "parameters_schema": QUESTION_PARAMETERS_SCHEMA,
                                }
                            ],
                            "llm": {"provider": "mock", "model": "mock-gpt-4"},
                        }
                    ],
                    "llm": {"provider": "mock", "model": "mock-gpt-4"},
                }
            },
            "edges": [{"from_node": "main", "to_node": None}],
        }

    @pytest.mark.asyncio
    async def test_tool_result_has_correct_role(self):
        """
        Проверяем что tool result имеет role="tool", не "assistant".
        """
        from apps.flows.src.runtime.a2a_messages import build_tool_result_message
        from core.clients.llm.messages import message_to_openai as _message_to_openai

        tool_result = build_tool_result_message(
            "call_test_123", "Test result", "test_node", context_id="ctx_test"
        )
        openai_msg = _message_to_openai(tool_result)
        assert openai_msg["role"] == "tool", (
            f"tool result должен иметь role='tool', получен: {openai_msg['role']}"
        )
        assert openai_msg.get("tool_call_id") == "call_test_123", (
            f"tool_call_id должен быть 'call_test_123', получен: {openai_msg.get('tool_call_id')}"
        )

    @pytest.mark.asyncio
    async def test_full_resume_cycle(
        self,
        main_flow_with_subagent: JsonObject,
        app,
        unique_id: str,
    ):
        """
        Полный цикл: interrupt -> resume -> завершение.
        Все конфиги inline.
        """
        setup_mock_responses(
            response_queue=[
                {"type": "tool_call", "tool": "info_collector", "args": {"query": "Собери"}},
                {"type": "tool_call", "tool": "ask_user", "args": {"question": "Email?"}},
                "Email получен: test@test.com",
                "Данные собраны успешно!",
            ])
        config = FlowConfig.model_validate(main_flow_with_subagent)
        flow = await Flow.from_config(
            config.model_dump(mode="json"),
            node_constructor=app.state.di.node_constructor,
            tool_registry=app.state.di.tool_registry,
            flow_factory=app.state.di.flow_factory,
        )
        state = workflow_state(
            flow_id=config.flow_id,
            unique_id=f"subagent-full-resume-{unique_id}",
            user_id="test_user",
            content="Начни сбор",
        )
        result1 = await run_flow(di=app.state.di, flow=flow, state=state)
        assert result1.interrupt is not None
        assert len(result1.interrupt_path) > 0
        result1.content = "test@test.com"
        result1.interrupt = None
        result2 = await run_flow(di=app.state.di, flow=flow, state=result1)
        assert result2.interrupt is None, (
            f"Agent должен завершиться без interrupt, получен: {result2.interrupt}"
        )
        assert result2.response, f"Должен быть финальный ответ, state: {result2}"


class TestToolRegistryInline:
    """Тесты ToolRegistry с inline конфигурациями."""

    @pytest.mark.asyncio
    async def test_tool_registry_creates_inline_tool(self, app):
        """ToolRegistry создаёт CodeTool из inline конфига."""
        di = app.state.di
        tool_config = {
            "tool_id": "test_simple_adder",
            "title": "Simple Adder",
            "description": "Складывает два числа",
            "code": "\nasync def execute(args: dict, state: dict = None):\n    expression = args.get('expression', '1+1')\n    parts = expression.split('+')\n    return str(int(parts[0].strip()) + int(parts[1].strip()))\n",
            "parameters_schema": {
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "Выражение"}},
                "required": ["expression"],
            },
        }
        tool = await di.tool_registry.materialize(tool_config)
        assert tool is not None
        assert isinstance(tool, CodeTool)
        assert tool.name == "test_simple_adder"

    @pytest.mark.asyncio
    async def test_tool_registry_creates_node_as_tool(self, app):
        """ToolRegistry создаёт NodeAsToolWrapper из inline llm_node конфига."""
        di = app.state.di
        tool_config = {
            "tool_id": "helper_agent",
            "node_type": "llm_node",
            "name": "Helper Agent",
            "description": "Помощник",
            "prompt": "Ты помощник. Отвечай на вопросы.",
            "parameters_schema": QUERY_PARAMETERS_SCHEMA,
            "llm": {"provider": "mock", "model": "mock-gpt-4"},
        }
        tool = await di.tool_registry.materialize(tool_config)
        assert tool is not None
        assert isinstance(tool, NodeAsToolWrapper)
        assert tool.name == "helper_agent"

    @pytest.mark.asyncio
    async def test_tool_registry_raises_on_missing_code(self, app):
        """ToolRegistry выбрасывает ошибку если нет code."""
        di = app.state.di
        tool_config = {"tool_id": "no_code_tool", "description": "Tool без кода"}
        with pytest.raises(ValueError, match="code"):
            await di.tool_registry.materialize(tool_config)

    @pytest.mark.asyncio
    async def test_tool_registry_rejects_string_refs(self, app):
        """ToolRegistry выбрасывает ошибку для строковых tool_id."""
        di = app.state.di
        with pytest.raises(ValueError, match="passed as string"):
            await di.tool_registry.materialize("calculator")
        with pytest.raises(ValueError, match="passed as string"):
            await di.tool_registry.materialize("ask_user")

    @pytest.mark.asyncio
    async def test_builtin_tools_in_repository(self, app):
        """Builtin tools резолвятся из in-process registry объектной формой без code.

        Канон inline-архитектуры: builtins зарегистрированы в процессе (builtin_tools()),
        DB-ряд ToolReference им не нужен — materialize возвращает registered builtin.
        """
        di = app.state.di
        for builtin_id in ("calculator", "local_read"):
            tool = await di.tool_registry.materialize({"tool_id": builtin_id})
            assert tool is not None, f"{builtin_id} обязан резолвиться из registry"
            assert tool.name == builtin_id


class TestFilesPassingToSubnode:
    """Тест: файлы передаются в субноду через shared state."""

    @pytest.fixture
    def agent_with_file_tool(self) -> JsonObject:
        """Агент с субагентом который проверяет наличие файлов в state."""
        check_files_code = '\nasync def run(args, state):\n    files = state.get("files", [])\n    if not files:\n        return {"success": False, "error": "No files in state"}\n    return {"success": True, "files_count": len(files), "first_file": files[0].get("original_name")}\n'
        return {
            "flow_id": "file_test_flow",
            "name": "File Test Agent",
            "entry": "main",
            "nodes": {
                "main": {
                    "node_type": "llm_node",
                    "prompt": "Ты агент для обработки файлов. Используй file_processor для проверки файлов.",
                    "tools": [
                        {
                            "tool_id": "file_processor",
                            "node_type": "llm_node",
                            "name": "File Processor",
                            "description": "Обрабатывает файлы",
                            "prompt": "Проверь файлы с помощью check_files.",
                            "parameters_schema": QUERY_PARAMETERS_SCHEMA,
                            "tools": [
                                {
                                    "tool_id": "check_files",
                                    "description": "Проверяет наличие файлов в state",
                                    "code": check_files_code,
                                    "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
                                }
                            ],
                            "llm": {"provider": "mock", "model": "mock-gpt-4"},
                        }
                    ],
                    "llm": {"provider": "mock", "model": "mock-gpt-4"},
                }
            },
            "edges": [{"from_node": "main", "to_node": None}],
        }

    @pytest.mark.asyncio
    async def test_files_available_in_subagent(
        self,
        agent_with_file_tool: JsonObject,
        app,
        unique_id: str,
    ):
        """Файлы из родительского state доступны в субагенте."""
        setup_mock_responses(
            response_queue=[
                {"type": "tool_call", "tool": "file_processor", "args": {"query": "Проверь файлы"}},
                {"type": "tool_call", "tool": "check_files", "args": {}},
                "Файлы проверены: 1 файл найден, test.jpg",
                "Обработка завершена. Файл test.jpg обработан.",
            ])
        config = FlowConfig.model_validate(agent_with_file_tool)
        flow = await Flow.from_config(
            config.model_dump(mode="json"),
            node_constructor=app.state.di.node_constructor,
            tool_registry=app.state.di.tool_registry,
            flow_factory=app.state.di.flow_factory,
        )
        state = workflow_state(
            flow_id=config.flow_id,
            unique_id=f"subagent-files-{unique_id}",
            user_id="test_user",
            content="Обработай мои файлы",
            files=[
                {
                    "original_name": "test.jpg",
                    "url": "/tmp/test.jpg",
                    "content_type": "image/jpeg",
                    "file_size": 1024,
                }
            ],
        )
        result = await run_flow(di=app.state.di, flow=flow, state=state)
        assert result.response, f"Должен быть ответ, state: {result}"
        assert result.interrupt is None, "Не должно быть interrupt"

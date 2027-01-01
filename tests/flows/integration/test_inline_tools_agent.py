"""
Интеграционные тесты для inline tools в агентах.

Тестирует LlmNode с inline tool конфигами (dict).
"""

import pytest

from apps.flows.src.tools.code_tool import CodeTool
from apps.flows.src.tools.programs import snapshot_tool, tool_source
from core.capabilities import CAPABILITY_LANGUAGES
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.usefixtures("sandbox_services")]

EMPTY_PARAMETERS_SCHEMA = {"type": "object", "properties": {}, "required": []}


@pytest.mark.sandbox_vm
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_forwarder_matches_real_guest_execution(di, unique_id, signed_tool_actor, language) -> None:
    state = workflow_state(flow_id="test-agent", unique_id=unique_id, user_id=signed_tool_actor)
    item = await snapshot_tool({"tool_id": "calculator"})
    source = tool_source("calculator", language)
    item.update(language=language, tool_id="local_math", code=source)
    direct = await di.tool_registry.materialize(item)
    guest = await di.tool_registry.materialize({**item, "code": source + "\n"})
    assert isinstance(direct, CodeTool) and isinstance(guest, CodeTool)
    assert direct.direct is di.tool_registry.require_builtin("calculator")
    assert guest.direct is None
    arguments = {"expression": "7 * 6"}
    assert await direct.run(arguments, state) == "Результат: 42"
    assert direct.program.program_id is None
    assert await guest.run(arguments, state) == "Результат: 42"
    assert guest.program.program_id is not None


class TestToolRegistryInlineConfig:
    """Тесты ToolRegistry с inline tool конфигами."""

    @pytest.mark.asyncio
    async def test_program_settings_are_local_and_allow_explicit_arguments(self, di) -> None:
        settings = {"vision_model": "test:scan", "summarization_prompt": "Сохрани суммы"}
        registry = di.tool_registry
        configured = await registry.materialize(await snapshot_tool({"tool_id": "read_file", "params": settings}))
        plain = await registry.materialize(await snapshot_tool({"tool_id": "read_file"}))
        assert isinstance(configured, CodeTool) and isinstance(plain, CodeTool)
        defaults = plain.effective_arguments({})
        assert not defaults.get("vision_model") and not defaults.get("summarization_prompt")
        assert configured.effective_arguments({"vision_model": None}) == {**defaults, **settings}
        assert configured.effective_arguments({"vision_model": "test:other"}) == {
            **defaults, **settings, "vision_model": "test:other"
        }
        assert configured.effective_arguments({}) == {**defaults, **settings}
        assert "x-tool-setting" not in str(configured.to_openai_schema())
        for forbidden in ["transcription_company_id", "persist_assets_namespace", "file_ids"]:
            with pytest.raises(ValueError, match="not a configurable tool setting"):
                await registry.materialize(await snapshot_tool({"tool_id": "read_file", "params": {forbidden: "x"}}))

    @pytest.mark.asyncio
    async def test_profile_defaults_cannot_enable_analysis_or_modify_other_agents(self, di) -> None:
        registry = di.tool_registry
        settings = {
            "recognition": {"vision_prompt": "Read dates", "vision_model": "test:scan"},
            "analysis": {"model": "test:review", "prompt": "Check all dates"},
        }
        configured = await registry.materialize(await snapshot_tool({"tool_id": "compare_files", "params": settings}))
        other = await registry.materialize(await snapshot_tool({"tool_id": "compare_files"}))
        assert isinstance(configured, CodeTool) and isinstance(other, CodeTool)
        defaults = other.effective_arguments({})
        assert defaults.get("analysis") is None and defaults.get("recognition") is None
        assert configured.effective_arguments({"mode": "exact"}) == {**defaults, "mode": "exact"}
        assert configured.effective_arguments({}) == defaults
        assert other.effective_arguments({"mode": "both"}) == {**defaults, "mode": "both"}
        assert configured.effective_arguments({"mode": "semantic"}) == {
            **defaults, "mode": "semantic", "analysis": settings["analysis"]
        }
        actual = {"mode": "both", "recognition": {"image_mode": "ocr"}, "analysis": {"prompt": "Prices"}}
        applied = configured.effective_arguments(actual)
        assert applied == {
            **defaults,
            "mode": "both",
            "recognition": {"image_mode": "ocr", **settings["recognition"]},
            "analysis": {"model": "test:review", "prompt": "Prices"},
        }
        assert actual["analysis"] == {"prompt": "Prices"}
        assert "x-tool-setting" not in str(configured.to_openai_schema())
        for tool_id in ("grep_files", "create_file"):
            tool = await registry.materialize(await snapshot_tool({"tool_id": tool_id, "params": {"recognition": settings["recognition"]}}))
            assert isinstance(tool, CodeTool)
            assert tool.effective_arguments({}).get("recognition") is None
            assert tool.effective_arguments({"recognition": {"image_mode": "describe"}})["recognition"] == {
                "image_mode": "describe", **settings["recognition"]
            }
        for params in (
            {"analysis": {"max_changes": "10000"}},
            {"recognition": {"image_mode": "ocr"}},
            {"recognition": {"vision_prompt": " "}},
            {"left": {"file_id": "unauthorised"}},
        ):
            with pytest.raises(ValueError):
                await registry.materialize(await snapshot_tool({"tool_id": "compare_files", "params": params}))

    @pytest.mark.asyncio
    async def test_get_tool_from_dict_config(self, di, unique_id):
        """ToolRegistry создает CodeTool из dict конфига."""
        config = {
            "tool_id": "inline_calculator",
            "description": "Простой калькулятор",
            "parameters_schema": {
                "type": "object",
                "properties": {
                    "a": {"type": "integer", "description": "Первое число"},
                    "b": {"type": "integer", "description": "Второе число"},
                },
                "required": ["a", "b"],
            },
            "code": "async def run(args, state):\n    return args['a'] + args['b']",
        }
        tool = await di.tool_registry.materialize(config)
        assert isinstance(tool, CodeTool)
        assert tool.name == "inline_calculator"
        assert tool.description == "Простой калькулятор"
        state = workflow_state(unique_id=unique_id, user_id="test-user")
        result = await tool.run({"a": 10, "b": 20}, state)
        assert result == 30
        program_id = tool.program.program_id
        assert program_id and tool.program.code is None
        assert await tool.run({"a": 8, "b": 9}, state) == 17
        assert tool.program.program_id == program_id

    @pytest.mark.asyncio
    async def test_get_tool_from_dict_minimal(self, di, unique_id):
        """ToolRegistry создает CodeTool из минимального dict."""
        config = {
            "tool_id": "simple",
            "code": "async def run(args, state):\n    return 'ok'",
            "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
        }
        tool = await di.tool_registry.materialize(config)
        assert isinstance(tool, CodeTool)
        state = workflow_state(unique_id=unique_id, user_id="test-user")
        result = await tool.run({}, state)
        assert result == "ok"

    @pytest.mark.asyncio
    async def test_create_tools_string_raises_error(self, di):
        """ToolRegistry выбрасывает ошибку для строковых tool ID."""
        tools_config = ["calculator"]
        with pytest.raises(ValueError, match="passed as string"):
            await di.tool_registry.materialize_many(tools_config)

    @pytest.mark.asyncio
    async def test_create_tools_inline_list(self, di):
        """ToolRegistry обрабатывает список inline dict конфигов."""
        tools_config = [
            {
                "tool_id": "inline_calc",
                "code": "async def run(args, state):\n    return args['a'] + args['b']",
                "parameters_schema": {
                    "type": "object",
                    "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                    "required": ["a", "b"],
                },
            },
            {
                "tool_id": "inline_doubler",
                "code": "async def run(args, state):\n    return args['x'] * 2",
                "parameters_schema": {
                    "type": "object",
                    "properties": {"x": {"type": "integer"}},
                    "required": ["x"],
                },
            },
        ]
        tools = await di.tool_registry.materialize_many(tools_config)
        assert len(tools) == 2
        assert isinstance(tools[0], CodeTool)
        assert tools[0].name == "inline_calc"
        assert isinstance(tools[1], CodeTool)
        assert tools[1].name == "inline_doubler"

    @pytest.mark.asyncio
    async def test_get_tool_dict_missing_code_raises(self, di):
        """ToolRegistry выбрасывает ошибку если нет code в dict."""
        config = {"tool_id": "broken", "description": "Без кода"}
        with pytest.raises(
            ValueError,
            match="Code tool 'broken' requires 'code'",
        ):
            await di.tool_registry.materialize(config)


class TestCodeToolSchema:
    """Тесты схемы inline tools."""

    @pytest.mark.asyncio
    async def test_inline_tool_openai_schema(self, di):
        """CodeTool генерирует корректную OpenAI схему."""
        tool = CodeTool(
            sandbox_runner=di.sandbox_runner,
            tool_id="greeter",
            code="async def run(args, state):\n    return f\"Hello, {args['name']}!\"",
            description="Приветствует пользователя",
            parameters_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Имя пользователя"},
                    "formal": {"type": "boolean", "description": "Формальное приветствие"},
                },
                "required": ["name"],
            },
        )
        schema = tool.to_openai_schema()
        assert schema["type"] == "function"
        assert schema["function"]["name"] == "greeter"
        assert schema["function"]["description"] == "Приветствует пользователя"
        params = schema["function"]["parameters"]
        assert "name" in params["properties"]
        assert "formal" in params["properties"]
        assert params["properties"]["name"]["type"] == "string"
        assert params["properties"]["formal"]["type"] == ["boolean", "null"]

    @pytest.mark.asyncio
    async def test_inline_tool_with_state_access(self, di, unique_id):
        """CodeTool имеет доступ к state."""
        tool = CodeTool(
            sandbox_runner=di.sandbox_runner,
            tool_id="state_reader",
            code="async def run(args, state):\n    user = state.get('user', {})\n    return f\"User: {user.get('name', 'anonymous')}\"\n",
            description="Читает данные пользователя из state",
            parameters_schema=EMPTY_PARAMETERS_SCHEMA,
        )
        state = workflow_state(
            unique_id=unique_id,
            user_id="test_user",
            user={"name": "Alice", "id": 123},
        )
        result = await tool.run({}, state)
        assert result == "User: Alice"


class TestCodeToolsExecution:
    """Тесты выполнения inline tools."""

    @pytest.mark.asyncio
    async def test_inline_tool_with_complex_logic(self, di, unique_id):
        """Inline tool с complex логикой."""
        tool = CodeTool(
            sandbox_runner=di.sandbox_runner,
            tool_id="data_processor",
            code="async def run(args, state):\n    items = args.get('items', [])\n    multiplier = args.get('multiplier', 1)\n\n    processed = []\n    for item in items:\n        if isinstance(item, (int, float)):\n            processed.append(item * multiplier)\n        else:\n            processed.append(item)\n\n    return {\n        'processed': processed,\n        'count': len(processed),\n        'sum': sum(x for x in processed if isinstance(x, (int, float)))\n    }\n",
            description="Обрабатывает список элементов",
            parameters_schema={
                "type": "object",
                "properties": {
                    "items": {"type": "array"},
                    "multiplier": {"type": "number"},
                },
                "required": ["items"],
            },
        )
        state = workflow_state(unique_id=unique_id, user_id="test-user")
        result = await tool.run({"items": [1, 2, 3, "skip", 4], "multiplier": 10}, state)
        assert result["processed"] == [10, 20, 30, "skip", 40]
        assert result["count"] == 5
        assert result["sum"] == 100

    @pytest.mark.asyncio
    async def test_inline_tool_uses_allowed_modules(self, di, unique_id):
        """Inline tool может использовать разрешенные модули."""
        tool = CodeTool(
            sandbox_runner=di.sandbox_runner,
            tool_id="json_tool",
            code="async def run(args, state):\n    import json\n    data = {'key': args['value']}\n    return json.dumps(data)\n",
            description="Сериализует в JSON",
            parameters_schema={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
            },
        )
        state = workflow_state(unique_id=unique_id, user_id="test-user")
        result = await tool.run({"value": "test"}, state)
        assert result == '{"key": "test"}'

    @pytest.mark.asyncio
    async def test_inline_tool_math_operations(self, di, unique_id):
        """Inline tool с math операциями."""
        tool = CodeTool(
            sandbox_runner=di.sandbox_runner,
            tool_id="math_tool",
            code="async def run(args, state):\n    import math\n    return {\n        'sqrt': math.sqrt(args['x']),\n        'pow': math.pow(args['x'], 2),\n        'ceil': math.ceil(args['x'] / 3)\n    }\n",
            description="Математические операции",
            parameters_schema={
                "type": "object",
                "properties": {"x": {"type": "number"}},
                "required": ["x"],
            },
        )
        state = workflow_state(unique_id=unique_id, user_id="test-user")
        result = await tool.run({"x": 16}, state)
        assert result["sqrt"] == 4.0
        assert result["pow"] == 256.0
        assert result["ceil"] == 6


class TestCodeToolsInFlowConfig:
    """Тесты inline tools в конфигурации flow."""

    @pytest.mark.asyncio
    async def test_agent_config_with_inline_tools(self, di, unique_id):
        """Конфигурация агента с inline tools (после прохождения через FlowsLoader)."""
        agent_tools_config = [
            {
                "tool_id": "test_inline_calc",
                "description": "Калькулятор",
                "parameters_schema": {
                    "type": "object",
                    "properties": {"expression": {"type": "string"}},
                    "required": ["expression"],
                },
                "code": "async def run(args, state):\n    import ast\n    import operator\n    expr = args.get('expression', '0')\n    if not isinstance(expr, str):\n        expr = str(expr)\n    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}\n    def _eval(node):\n        if isinstance(node, ast.Expression): return _eval(node.body)\n        if isinstance(node, ast.Constant): return node.value\n        if isinstance(node, ast.BinOp): return ops[type(node.op)](_eval(node.left), _eval(node.right))\n        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub): return -_eval(node.operand)\n        raise ValueError(f\"Unsupported: {type(node)}\")\n    return _eval(ast.parse(expr, mode='eval'))\n",
            },
            {
                "tool_id": "custom_formatter",
                "description": "Форматирует текст",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Текст"},
                        "uppercase": {"type": "boolean", "description": "В верхнем регистре"},
                    },
                    "required": ["text", "uppercase"],
                },
                "code": "async def run(args, state):\n    text = args.get('text', '')\n    if args.get('uppercase', False):\n        return text.upper()\n    return text\n",
            },
        ]
        tools = await di.tool_registry.materialize_many(agent_tools_config)
        assert len(tools) == 2
        assert isinstance(tools[0], CodeTool)
        assert isinstance(tools[1], CodeTool)
        formatter = tools[1]
        state = workflow_state(unique_id=unique_id, user_id="test-user")
        result = await formatter.run({"text": "hello", "uppercase": True}, state)
        assert result == "HELLO"

    @pytest.mark.asyncio
    async def test_multiple_inline_tools(self, di, unique_id):
        """Несколько inline tools в одном агенте."""
        tools_config = [
            {
                "tool_id": "tool_a",
                "code": "async def run(args, state):\n    return 'A'",
                "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
            },
            {
                "tool_id": "tool_b",
                "code": "async def run(args, state):\n    return 'B'",
                "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
            },
            {
                "tool_id": "tool_c",
                "code": "async def run(args, state):\n    return 'C'",
                "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
            },
        ]
        tools = await di.tool_registry.materialize_many(tools_config)
        assert len(tools) == 3
        assert all((isinstance(t, CodeTool) for t in tools))
        state = workflow_state(unique_id=unique_id, user_id="test-user")
        results = [await t.run({}, state) for t in tools]
        assert results == ["A", "B", "C"]

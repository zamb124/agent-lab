"""Тесты для tools."""

from typing import override

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models import ToolReference
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.base import BaseTool, ToolArguments
from apps.flows.tools.misc.agent_session_tools import ask_user
from apps.flows.tools.misc.finish_tool import finish
from apps.flows.tools.misc.math_tools import calculator
from core.types import JsonObject, require_json_object

EMPTY_PARAMETERS_SCHEMA: JsonObject = {"type": "object", "properties": {}, "required": []}


class TestBaseTool:
    """Тесты BaseTool."""

    @pytest.mark.asyncio
    async def test_run_calls_run_impl(self, unique_id: str) -> None:
        """BaseTool.run вызывает каноническую реализацию _run_impl."""

        class EchoTask(BaseTool):
            name: str = "echo_task"
            description: str = "Echo task input"

            @override
            async def _run_impl(self, args: ToolArguments, state: ExecutionState) -> JsonObject:
                return {"task_id": state.task_id, "args": args}

        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )

        result = await EchoTask().run({"value": 0}, state)
        assert result == {"task_id": state.task_id, "args": {"value": 0}}


class TestCalculatorTool:
    """Тесты calculator tool (FunctionTool)."""

    @pytest.mark.asyncio
    async def test_calculator_works(self, unique_id: str) -> None:
        """Калькулятор вычисляет выражения."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        result = await calculator.run({"expression": "2 + 2"}, state)
        assert result == "Результат: 4"

    @pytest.mark.asyncio
    async def test_calculator_complex_expression(self, unique_id: str) -> None:
        """Сложные выражения."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        result = await calculator.run({"expression": "sqrt(144) + pow(2, 3)"}, state)
        # sqrt(144) = 12, pow(2,3) = 8, total = 20
        assert result == "Результат: 20.0"


class TestAskUserTool:
    """Тесты ask_user tool."""

    @pytest.mark.asyncio
    async def test_ask_user_raises_interrupt(self, unique_id: str) -> None:
        """ask_user всегда кидает FlowInterrupt."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        with pytest.raises(FlowInterrupt) as exc_info:
            _ = await ask_user.run({"question": "Как вас зовут?"}, state)

        assert exc_info.value.question == "Как вас зовут?"

    @pytest.mark.asyncio
    async def test_registry_builtin_ids_use_repository_templates(self, di: FlowsDi) -> None:
        """Builtin ids resolve to registered platform tools unless explicit inline code is supplied."""
        from apps.flows.src.tools.code_tool import CodeTool
        from apps.flows.src.tools.decorator import FunctionTool

        for tool_id in ("ask_user", "calculator"):
            tool = await di.tool_registry.materialize({"tool_id": tool_id})
            assert isinstance(tool, FunctionTool)
            assert tool.name == tool_id

            inline_tool = await di.tool_registry.materialize(
                {
                    "tool_id": tool_id,
                    "code": "async def run(args, state):\n    return 'inline'\n",
                    "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
                }
            )
            assert isinstance(inline_tool, CodeTool)
            assert inline_tool.name == tool_id

    @pytest.mark.asyncio
    async def test_registry_create_tool_from_repository_without_builtin(self, unique_id: str, di: FlowsDi) -> None:
        """Если tool_id не зарегистрирован как builtin, подтягивается шаблон из tool_repository → CodeTool."""
        from apps.flows.src.tools.code_tool import CodeTool

        tid = f"repo_only_{unique_id}"
        _ = await ToolReference.set(
            ToolReference(
                tool_id=tid,
                code="async def run(args, state):\n    return 'from_repo'",
                parameters_schema=EMPTY_PARAMETERS_SCHEMA,
            )
        )
        tool = await di.tool_registry.materialize({"tool_id": tid})
        assert isinstance(tool, CodeTool)
        assert tool.name == tid


class TestToolRegistryPolicy:
    """Инварианты процессного ToolRegistry."""

    async def test_register_rejects_code_tool(self, di: FlowsDi) -> None:
        from apps.flows.src.tools.code_tool import CodeTool
        from apps.flows.src.tools.registry import ToolRegistry

        reg = ToolRegistry(flow_factory=di.flow_factory, sandbox_runner=di.sandbox_runner)
        ct = CodeTool(
            sandbox_runner=di.sandbox_runner,
            tool_id="ephemeral",
            code="async def run(args, state):\n    return {}",
            parameters_schema=EMPTY_PARAMETERS_SCHEMA,
        )
        with pytest.raises(ValueError, match="CodeTool"):
            reg.register(ct)


class TestFinishTool:
    """Тесты finish tool."""

    @pytest.mark.asyncio
    async def test_finish_returns_answer(self, unique_id: str) -> None:
        """finish возвращает answer."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        result = await finish.run({"answer": "Готово!"}, state)
        assert result == "Готово!"


class TestToolSchema:
    """Тесты OpenAI схемы."""

    def test_to_openai_schema(self):
        """Генерация OpenAI схемы."""
        schema = calculator.to_openai_schema()

        assert schema["type"] == "function"
        function = require_json_object(schema["function"], "function")
        assert function["name"] == "calculator"
        parameters = require_json_object(function["parameters"], "parameters")
        assert "expression" in require_json_object(parameters["properties"], "properties")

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
from core.clients.service_client import ServiceClientError
from core.types import JsonObject, require_json_object
from tests.flows.fixtures.state import workflow_state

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

        state = workflow_state(unique_id=unique_id, user_id="test-user")

        result = await EchoTask().run({"value": 0}, state)
        assert result == {"task_id": state.task_id, "args": {"value": 0}}


@pytest.fixture
def tool_state(signed_tool_actor: str, unique_id: str) -> ExecutionState:
    return workflow_state(flow_id="test-agent", unique_id=unique_id, user_id=signed_tool_actor)


@pytest.mark.asyncio
@pytest.mark.parametrize(("expression", "expected"), [
    ("2 + 2", "4"),
    ("sqrt(144) + pow(2, 3)", "20.0"),
    ("sin(pi/2)", "1.0"),
])
async def test_calculator(tool_state, sandbox_client, expression, expected) -> None:
    result = await calculator.with_dependencies([sandbox_client]).run({"expression": expression}, tool_state)
    assert result == f"Результат: {expected}"


@pytest.mark.asyncio
async def test_calculator_invalid_expression(tool_state, sandbox_client) -> None:
    with pytest.raises(ServiceClientError) as rejected:
        await calculator.with_dependencies([sandbox_client]).run({"expression": "invalid_func()"}, tool_state)
    assert rejected.value.status_code == 400


class TestAskUserTool:
    """Тесты ask_user tool."""

    @pytest.mark.asyncio
    async def test_ask_user_raises_interrupt(self, tool_state, sandbox_client) -> None:
        with pytest.raises(FlowInterrupt) as exc_info:
            _ = await ask_user.with_dependencies([sandbox_client]).run({"question": "Как вас зовут?"}, tool_state)

        assert exc_info.value.question == "Как вас зовут?"

    @pytest.mark.asyncio
    async def test_registry_materializes_complete_programs(self, di: FlowsDi) -> None:
        from apps.flows.src.tools.code_tool import CodeTool
        from apps.flows.src.tools.programs import tool_source, tool_template
        from apps.flows.tools.builtin_catalog import builtin_tools

        for tool_id in ("ask_user", "calculator"):
            ref = tool_template(builtin_tools()[tool_id])
            assert ref.code == tool_source(tool_id)
            tool = await di.tool_registry.materialize(ref)
            assert isinstance(tool, CodeTool)
            assert tool.direct is di.tool_registry.require_builtin(tool_id)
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
    async def test_registry_rejects_runtime_library_lookup(self, unique_id: str, di: FlowsDi) -> None:
        """A saved graph cannot silently switch to a different library program."""
        from apps.flows.src.tools.code_tool import CodeTool

        tid = f"repo_only_{unique_id}"
        _ = await ToolReference.set(
            ToolReference(
                tool_id=tid,
                code="async def run(args, state):\n    return 'from_repo'",
                parameters_schema=EMPTY_PARAMETERS_SCHEMA,
            )
        )
        from apps.flows.src.tools.programs import snapshot_tool

        with pytest.raises(ValueError, match="requires 'code'"):
            await di.tool_registry.materialize({"tool_id": tid})
        document = await snapshot_tool({"tool_id": tid})
        tool = await di.tool_registry.materialize(document)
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


@pytest.mark.asyncio
async def test_finish_returns_answer(tool_state, sandbox_client) -> None:
    result = await finish.with_dependencies([sandbox_client]).run({"answer": "Готово!"}, tool_state)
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

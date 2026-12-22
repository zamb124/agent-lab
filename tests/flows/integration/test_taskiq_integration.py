"""Real TaskIQ tools, graph execution, interruption, resumption and A2A delivery."""

import asyncio

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.state import InterruptData
from core.clients.llm import LLMToolCall
from core.types import JsonObject, require_json_object
from tests.flows._flow_ui_session import a2a_send, text_message
from tests.flows._flow_versions import persist_owned_flow, save_flow_version
from tests.flows.fixtures.code_flow import code_pipeline
from tests.flows.fixtures.llm_runner import make_llm_runner
from tests.flows.fixtures.taskiq import QueuedFlows

pytestmark = [pytest.mark.real_taskiq, pytest.mark.asyncio, pytest.mark.usefixtures("taskiq_worker")]


class TestTaskIQToolExecution:
    @pytest.fixture
    def calculator_tool_config(self) -> JsonObject:
        """Inline конфиг calculator tool."""
        return {
            "tool_id": "taskiq_test_calculator",
            "title": "TaskIQ Test Calculator",
            "description": "Calculator for TaskIQ tests",
            "code": "\nasync def run(args, state):\n    a = args.get('a', 0)\n    b = args.get('b', 0)\n    op = args.get('op', 'add')\n    if op == 'add':\n        return a + b\n    elif op == 'mul':\n        return a * b\n    return 0\n",
            "parameters_schema": {
                "type": "object",
                "properties": {
                    "a": {"type": "number"},
                    "b": {"type": "number"},
                    "op": {"type": "string"},
                },
                "required": ["a", "b"],
            },
        }

    async def test_tool_executes_via_taskiq_kiq(
        self, queued_flows: QueuedFlows, calculator_tool_config: JsonObject,
    ) -> None:
        assert await queued_flows.tool(calculator_tool_config, {"a": 10, "b": 5, "op": "add"}) == 15

    @pytest.mark.sandbox_vm(exclusive=True)
    async def test_multiple_tools_execute_parallel_via_taskiq(
        self, queued_flows: QueuedFlows, calculator_tool_config: JsonObject,
    ) -> None:
        async with asyncio.TaskGroup() as jobs:
            results = [
                jobs.create_task(queued_flows.tool(calculator_tool_config, {"a": i, "b": i * 2, "op": "mul"}))
                for i in range(5)
            ]
        assert [task.result() for task in results] == [0, 2, 8, 18, 32]

    async def test_tool_receives_state(self, queued_flows: QueuedFlows) -> None:
        config: JsonObject = {
            "tool_id": "taskiq_state_tool",
            "title": "State Tool",
            "description": "Tool that uses state",
            "code": "async def run(args, state):\n    return state['prefix'] + ':' + args['value']\n",
            "parameters_schema": {
                "type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"],
            },
        }
        assert await queued_flows.tool(config, {"value": "test"}, fields={"prefix": "STATE"}) == "STATE:test"

    @pytest.mark.sandbox_vm(slots=2)
    async def test_tools_results_merged_to_state(
        self, di: FlowsDi, calculator_tool_config: JsonObject, unique_id: str
    ):
        """Результаты tools мержатся в state.tool_results."""
        from apps.flows.src.models import NodeConfig
        from apps.flows.src.models.enums import NodeType
        from tests.flows.durable_runtime_harness import ensure_workflow_started
        from tests.flows.fixtures.state import workflow_state

        tool2_id = f"taskiq_multiplier_{unique_id}"
        tool2_config: JsonObject = {
            "tool_id": tool2_id,
            "title": "Multiplier",
            "description": "Multiplies",
            "code": "\nasync def run(args, state):\n    return args.get('x', 0) * 2\n",
            "parameters_schema": {
                "type": "object",
                "properties": {"x": {"type": "number"}},
                "required": ["x"],
            },
        }
        tool1 = await di.tool_registry.materialize(calculator_tool_config)
        tool2 = await di.tool_registry.materialize(tool2_config)
        node_config = NodeConfig(
            node_id="test_node", name="Test Node", node_type=NodeType.LLM_NODE, prompt="Test"
        )
        runner = make_llm_runner(
            di=di, node_config=node_config, tools=[tool1, tool2], prompt="Test"
        )
        tool_calls = [
            LLMToolCall(
                name="taskiq_test_calculator",
                arguments={"a": 5, "b": 3, "op": "add"},
                id="call_1",
            ),
            LLMToolCall(name=tool2_id, arguments={"x": 10}, id="call_2"),
        ]
        state = workflow_state(unique_id=unique_id, user_id="test-user", content="test")
        await ensure_workflow_started(
            di=di,
            state=state,
            flow_id=state.session_flow_id,
            branch_id=state.branch_id,
        )
        _ = await runner._execute_tools_parallel(tool_calls, state)
        assert state.tool_results
        assert "taskiq_test_calculator" in state.tool_results
        assert tool2_id in state.tool_results
        assert state.tool_results["taskiq_test_calculator"] == 8
        assert state.tool_results[tool2_id] == 20


class TestTaskIQFlowExecution:
    async def test_flow_executes_via_taskiq_kiq(self, queued_flows: QueuedFlows, unique_id: str) -> None:
        flow = await save_flow_version(code_pipeline(
            f"taskiq_simple_flow_{unique_id}", init="state['step'] = 'init'",
            process="state['step'] = 'process'\nstate['response'] = 'Done'",
        ))
        result = await queued_flows.session(flow.flow_id).send("Test")
        assert result["task_state"] == "completed"
        assert result["response"] == "Done"


class TestTaskIQInterruptResume:
    @pytest.fixture
    async def setup_interrupt_flow(self, unique_id: str) -> str:
        flow = await save_flow_version(code_pipeline(
            f"taskiq_interrupt_flow_{unique_id}",
            ask="""
                if 'name' not in state:
                    if not state.get('asked_name'):
                        state['asked_name'] = True
                        raise FlowInterrupt(question='What is your name?')
                    state['name'] = state.get('content', '')
            """,
            greet="state['response'] = f\"Hello, {state.get('name', 'Unknown')}!\"",
        ))
        return flow.flow_id

    async def test_interrupt_via_taskiq(self, queued_flows: QueuedFlows, setup_interrupt_flow: str) -> None:
        result = await queued_flows.session(setup_interrupt_flow).send("Start")
        assert result["task_state"] == "input-required"
        interrupt = InterruptData.model_validate(result["interrupt"])
        assert interrupt.question == "What is your name?"

    async def test_resume_via_taskiq(self, queued_flows: QueuedFlows, setup_interrupt_flow: str) -> None:
        session = queued_flows.session(setup_interrupt_flow)
        assert (await session.send("Start"))["task_state"] == "input-required"
        result = await session.send("Alice")
        assert result["task_state"] == "completed"
        response = result["response"]
        assert isinstance(response, str) and "Alice" in response


class TestTaskIQAPIIntegration:
    @pytest.mark.sandbox_vm
    @pytest.mark.timeout(45)
    async def test_a2a_endpoint_uses_taskiq(self, client: AsyncClient, di: FlowsDi, unique_id: str) -> None:
        config = code_pipeline(f"taskiq_api_flow_{unique_id}", main="state['response'] = f\"Got: {state.get('content', '')}\"")
        await persist_owned_flow(di, config)
        message = text_message(context_id=f"a2a-taskiq-{unique_id}", task_id=f"task-{unique_id}", text="Hello A2A TaskIQ")
        task = await a2a_send(client, flow_id=config.flow_id, message=message)
        status = require_json_object(task["status"])
        assert status["state"] == "TASK_STATE_COMPLETED"
        parts = require_json_object(status["message"])["parts"]
        assert isinstance(parts, list) and parts
        text = require_json_object(parts[0])["text"]
        assert isinstance(text, str) and "Hello A2A TaskIQ" in text

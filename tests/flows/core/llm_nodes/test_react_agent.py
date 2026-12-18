"""
Тесты LlmNodeRunner - stream-first архитектура.

MockLLM - единственный мок.
Tools - реальные.
State и messages - A2A типы.
"""
import asyncio
import json

import pytest

from apps.flows.src.models.node_config import NodeConfig
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from apps.flows.src.streaming.memory import InMemoryEmitter
from apps.flows.src.tools.base import BaseTool
from apps.flows.tools.misc.math_tools import calculator
from apps.flows.tools.misc.sandbox_codegen import sandbox_codegen
from core.clients.llm import LLMToolCall, MockLLM
from tests.core.files.corpus.e2e_helpers import bind_persisted_user
from tests.flows.durable_runtime_harness import ensure_workflow_started, workflow_state


class _StateWritingTool(BaseTool):
    name = "state_writer"
    description = "Writes to state variables"

    async def _run_impl(self, args, state):
        state.variables = {**state.variables, self.name: args["value"]}
        return args["value"]


class _RendezvousTool(BaseTool):
    name = "rendezvous"
    description = "Wait for all parallel calls before committing their individual values"

    def __init__(self, participants: int) -> None:
        self.barrier = asyncio.Barrier(participants)

    async def _run_impl(self, args, state):
        key = args["key"]
        state.variables[key] = key
        await self.barrier.wait()
        return key


class _InterruptingTool(BaseTool):
    name = "ask_user"
    description = "Raises FlowInterrupt"

    async def _run_impl(self, args, state):
        raise FlowInterrupt(question=args["question"])


@pytest.fixture
def runner(di) -> LlmNodeRunner:
    services = di.node_constructor
    return LlmNodeRunner(
        node_config=NodeConfig(node_id="agent", node_type="llm_node", name="Agent", prompt="Calculate"),
        tools=[calculator],
        llm=None,
        prompt="Calculate",
        workflow_runtime=di.workflow_runtime,
        crm_client=services.crm_client,
        text_transform_service=services.text_transform_service,
        emitter_factory=services.emitter_factory,
        redis_client=services.redis_client,
        tool_registry=di.tool_registry,
        llm_runtime=services.llm_runtime,
        llm_models_service=services.llm_models_service,
        image_gen=services.image_gen,
    )


@pytest.fixture
async def started_state(di, unique_id: str) -> ExecutionState:
    state = workflow_state(flow_id="agent", unique_id=unique_id, user_id="test-user")
    await ensure_workflow_started(di=di, state=state, flow_id="agent", branch_id=state.branch_id)
    return state


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
async def test_calculator_replay_restores_tool_state(runner, started_state) -> None:
    call = LLMToolCall(name=calculator.name, arguments={"expression": "6 * 7"}, id="multiply")
    restored = started_state.model_copy(deep=True)
    first = await runner._execute_single_tool(call, started_state)
    assert first["tool_call_id"] == "multiply"
    assert "42" in first["content"]
    assert await runner._execute_single_tool(call, restored) == first
    assert restored.tool_results == started_state.tool_results
    assert calculator.name in restored.tool_results


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
async def test_parallel_calculator_calls_keep_order(runner, started_state) -> None:
    results = await runner._execute_tools_parallel([
        LLMToolCall(name=calculator.name, arguments={"expression": "2 + 3"}, id="sum"),
        LLMToolCall(name=calculator.name, arguments={"expression": "6 * 7"}, id="product"),
    ], started_state)
    assert [item["tool_call_id"] for item in results] == ["sum", "product"]
    assert "5" in results[0]["content"]
    assert "42" in results[1]["content"]


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
async def test_parallel_calls_reach_same_barrier_before_returning(runner, started_state) -> None:
    keys = ["first", "second", "third"]
    tool = _RendezvousTool(len(keys))
    runner.tools = [tool]
    calls = [LLMToolCall(name=tool.name, arguments={"key": key}, id=key) for key in keys]
    async with asyncio.timeout(10):
        results = await runner._execute_tools_parallel(calls, started_state)
    assert [item["content"] for item in results] == keys
    assert [started_state.variables[key] for key in keys] == keys


@pytest.mark.asyncio
async def test_completed_llm_stream_is_replayed_without_second_publication(runner, started_state) -> None:
    llm = MockLLM().configure(response_queue=[
        {"type": "text", "content": "  original stream\n", "reasoning": "think"},
        {"type": "tool_call", "tool": calculator.name, "args": {"expression": "6 * 7"}, "id": "calc"},
    ])

    async def read(iteration):
        return [item async for item in runner._call_llm(
            llm, None, [], None, started_state.context_id, started_state.task_id, None,
            started_state, iteration=iteration,
        )]

    first = await read(1)
    assert len(first) > 1
    assert first[-1].content == "  original stream\n"
    assert first[-1].had_reasoning_event
    assert await read(1) == [first[-1]]

    second = await read(2)
    assert len(second) > 1
    assert second[-1].tool_calls[0].id == "calc"
    assert second[-1].tool_calls[0].arguments == {"expression": "6 * 7"}
    assert await read(2) == [second[-1]]


class TestToolExecution:
    """Тесты выполнения отдельных tools."""

    @pytest.mark.asyncio
    async def test_calculator_tool_executes_correctly(self, unique_id):
        """Calculator tool выполняет вычисления корректно."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        result = await calculator.run({"expression": "2 + 2"}, state=state)
        assert "4" in result

    @pytest.mark.asyncio
    async def test_calculator_tool_handles_complex_math(self, unique_id):
        """Calculator tool обрабатывает сложные выражения."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        result = await calculator.run({"expression": "sin(pi/2)"}, state=state)
        # sin(pi/2) = 1.0
        assert "1" in result

    @pytest.mark.asyncio
    async def test_parallel_tool_interrupt_keeps_completed_sibling_state(self, runner, started_state):
        """Прерывание не теряет результаты других инструментов той же волны."""
        runner.tools = [_InterruptingTool(), _StateWritingTool()]
        runner._session_emitter = InMemoryEmitter(started_state)

        with pytest.raises(FlowInterrupt) as exc_info:
            await runner._execute_tools_parallel(
                [
                    LLMToolCall(
                        name="ask_user",
                        arguments={"question": "Need input"},
                        id="call_interrupt",
                    ),
                    LLMToolCall(
                        name="state_writer",
                        arguments={"value": "done"},
                        id="call_writer",
                    ),
                ],
                started_state,
            )

        assert started_state.variables["state_writer"] == "done"
        assert exc_info.value.tool_call is not None
        assert exc_info.value.tool_call.name == "ask_user"

    @pytest.mark.asyncio
    async def test_calculator_tool_raises_on_invalid_expression(self, unique_id):
        """Calculator tool бросает исключение на невалидное выражение."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )
        with pytest.raises(Exception):
            await calculator.run({"expression": "invalid_func()"}, state=state)


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_codegen_wave_calls_attached_calculator(
    runner: LlmNodeRunner, di, unique_id: str, system_user_id: str, mock_llm_redis, sandbox_service,
) -> None:
    _ = sandbox_service
    bind_persisted_user(system_user_id)
    state = workflow_state(flow_id="agent", unique_id=unique_id, user_id=system_user_id)
    await ensure_workflow_started(di=di, state=state, flow_id="agent", branch_id=state.branch_id)
    runner.tools = await di.tool_registry.materialize_many([
        {"tool_id": sandbox_codegen.name}, {"tool_id": calculator.name},
    ])
    await mock_llm_redis([{"type": "text", "content": json.dumps({
        "code": 'async def run(args, state):\n    return await tools.calculator(expression="6 * 7")',
    })}])
    result, = await runner._execute_tools_parallel([
        LLMToolCall(name=sandbox_codegen.name, arguments={"task": "Use tools.calculator", "max_iterations": 1}, id="sum"),
    ], state)
    assert "42" in result["content"]
    assert calculator.name not in state.tool_results

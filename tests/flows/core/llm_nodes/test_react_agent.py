"""
Тесты LlmNodeRunner - stream-first архитектура.

MockLLM - единственный мок.
Tools - реальные.
State и messages - A2A типы.
"""
import asyncio
import json
from collections.abc import Awaitable, Callable

import pytest
from a2a.types import TaskArtifactUpdateEvent, TaskStatusUpdateEvent

from apps.flows.di import FlowsDi
from apps.flows.src.durable_execution import DurableWorkflowRuntime
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from apps.flows.src.streaming.memory import InMemoryEmitter
from apps.flows.src.tools.base import BaseTool
from apps.flows.tools.misc.math_tools import calculator
from apps.flows.tools.misc.sandbox_codegen import sandbox_codegen
from core.clients.llm import LLMToolCall, MockLLM
from core.types import JsonObject, require_json_array, require_json_object
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.fixtures.llm_runner import make_llm_runner
from tests.flows.fixtures.state import workflow_state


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
        assert isinstance(key, str)
        state.variables[key] = key
        await self.barrier.wait()
        return key


class _InterruptingTool(BaseTool):
    name = "ask_user"
    description = "Raises FlowInterrupt"

    async def _run_impl(self, args, state):
        question = args["question"]
        assert isinstance(question, str)
        raise FlowInterrupt(question=question)


@pytest.fixture
def runner(di) -> LlmNodeRunner:
    return make_llm_runner(
        node_config=NodeConfig(
            node_id="agent", node_type=NodeType.LLM_NODE, name="Agent", prompt="Calculate"
        ),
        tools=[calculator],
        llm=None,
        prompt="Calculate",
        di=di,
    )


@pytest.fixture
async def started_state(di, unique_id: str, signed_tool_actor: str) -> ExecutionState:
    state = workflow_state(flow_id="agent", unique_id=unique_id, user_id=signed_tool_actor)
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
        return [item async for item in runner.stream_turn(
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


@pytest.mark.asyncio
async def test_parallel_tool_interrupt_keeps_completed_sibling_state(runner, started_state):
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
@pytest.mark.timeout(180)
async def test_codegen_wave_calls_attached_calculator(
    runner: LlmNodeRunner, di, started_state: ExecutionState, mock_llm_redis, sandbox_service,
) -> None:
    _ = sandbox_service
    state = started_state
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


def _summary_events(emitter: InMemoryEmitter) -> list[TaskArtifactUpdateEvent]:
    events = []
    for event in emitter.events:
        assert isinstance(event, TaskArtifactUpdateEvent)
        assert event.artifact.name == "context_compaction"
        events.append(event)
    return events


@pytest.mark.asyncio
async def test_summary_activity_closes_once_on_abort_and_reopens_with_new_id(started_state):
    from apps.flows.src.streaming import ContextActivity

    emitter = InMemoryEmitter(started_state)
    activity = ContextActivity(emitter)
    await activity.finish()
    for percent in (0, 0, 21, 21, 62):
        await activity.progress(percent)
    await activity.finish()
    await activity.finish()
    await activity.progress(0)
    await activity.finish()
    first, second, third, closed, restart, end = _summary_events(emitter)
    assert [dict(event.artifact.parts[0].data.struct_value) for event in (first, second, third)] == [
        {"running": True, "percent": value} for value in (0, 21, 62)
    ]
    assert all(not event.append for event in _summary_events(emitter))
    assert all(event.artifact.artifact_id == closed.artifact.artifact_id for event in (first, second, third))
    assert restart.artifact.artifact_id == end.artifact.artifact_id != closed.artifact.artifact_id
    for event in (closed, end):
        assert event.last_chunk and dict(event.artifact.parts[0].data.struct_value) == {"running": False}


@pytest.mark.asyncio
async def test_regular_chat_uses_private_summary_activity_once(runner, started_state):
    from apps.flows.src.runtime.a2a_messages import build_assistant_message, build_user_message
    from core.llm_context.resolver import resolve_llm_context_policy

    runner.llm_context_policy = resolve_llm_context_policy(node={
        "profile": "standard",
        "summary": {"keep_last_messages": 1, "prompt": "Preserve deadlines", "max_output_tokens": 128},
        "rules": [{
            "id": "every-two", "action": "summarize", "when": [[{"metric": "messages", "value": 2}]],
        }],
    })
    emitter = runner._session_emitter = InMemoryEmitter(started_state)
    llm = MockLLM().configure(response_queue=["private digest", "final answer", "second answer"])
    history = [
        build_user_message("When?", "agent", message_id="first"),
        build_assistant_message("Friday. " * 300, "agent"),
        build_user_message("Which deadline?", "agent", message_id="second"),
    ]
    async def read(iteration):
        items = []
        async for item in runner.stream_turn(
            llm, None, history, None, started_state.context_id, started_state.task_id, None,
            started_state, iteration=iteration,
        ):
            # Compaction is closed before the first answer delta, not at the trailing usage event.
            assert _summary_events(emitter)[-1].last_chunk
            items.append(item)
        return items
    first = await read(1)
    assert first[-1].content == "final answer"
    assert "private digest" not in str(first) and "private digest" not in str(emitter.events)
    pending, done = _summary_events(emitter)
    assert dict(pending.artifact.parts[0].data.struct_value) == {"running": True, "percent": 0}
    assert pending.artifact.artifact_id == done.artifact.artifact_id and not pending.last_chunk and done.last_chunk
    assert dict(done.artifact.parts[0].data.struct_value) == {
        "running": False, "summarized_messages": 2, "retained_messages": 1,
        "omitted_messages": 0, "changed_tool_results": 0,
    }
    assert (await read(1))[-1] == first[-1]
    assert len(emitter.events) == 2  # durable replay
    assert (await read(2))[-1].content == "second answer"
    assert len(emitter.events) == 3 and _summary_events(emitter)[-1].last_chunk  # cached prefix, no running state
    assert len(history) == 3 and history[1].parts[0].text == "Friday. " * 300


@pytest.mark.asyncio
@pytest.mark.parametrize(("reduce", "interrupt_at", "output_limit"), [
    (False, 0, False), (False, 2, False), (True, 0, False), (True, 2, False), (True, 3, False),
    (False, 2, True), (False, 3, True), (True, 4, True),
])
async def test_long_document_is_private_complete_and_replayable(
    di: FlowsDi, started_state: ExecutionState, reduce: bool, interrupt_at: int, output_limit: bool,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from apps.flows.src.runtime.a2a_messages import build_system_message, build_user_message
    from apps.flows.src.runtime.documents import DocumentContract, DocumentRun
    from core.llm_context import LLMContextBudget, LLMContextProfile

    schema: JsonObject = {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}
    runner = make_llm_runner(
        di=di, prompt="Extract facts", node_config=NodeConfig(
            node_id="agent", node_type=NodeType.LLM_NODE, name="Agent", prompt="Extract facts",
            structured_output=True, output_schema=schema,
        ),
    )
    runner.llm_context_policy = LLMContextProfile(
        mode="off", compaction="off",
        budget=LLMContextBudget(max_input_tokens=1024, output_reserve_tokens=128, safety_buffer_tokens=64),
    )
    text = "  Начало  " + "test " * (100 if output_limit else 1200) + "  Конец  "
    contract = DocumentContract(concatenate=["summary"], summary_key="summary" if reduce else None)
    llm = MockLLM(redis_client=di.redis_client).configure(response_queue=[
        {"type": "text", "content": json.dumps({"summary": value}),
         "finish_reason": "length" if value == "partial" else "stop"}
        for value in (["partial"] if output_limit else []) + ["first", "last", "merged", "unexpected replay"]
    ])

    async def read():
        messages = [build_system_message("Extract facts"), build_user_message(text, "agent", message_id="long")]
        fmt: JsonObject = {"type": "json_schema", "json_schema": {"name": "doc", "schema": schema, "strict": True}}
        job = DocumentRun.from_messages("agent", contract, "Extract facts", {}, messages, fmt)
        return [item async for item in runner.stream_turn(
            llm, 128, messages, None, started_state.context_id, started_state.task_id,
            fmt,
            started_state, iteration=1, document=job,
        )]

    if interrupt_at:
        manager = type(runner.workflow_runtime)
        original = manager.record_activity_started
        starts = 0

        async def interrupt_once(self: DurableWorkflowRuntime, *, activity_id: str) -> str:
            nonlocal starts
            starts += 1
            if starts == interrupt_at:
                raise RuntimeError("interrupted before next packet")
            return await original(self, activity_id=activity_id)

        with monkeypatch.context() as patch:
            patch.setattr(manager, "record_activity_started", interrupt_once)
            with pytest.raises(RuntimeError, match="interrupted before next packet"):
                _ = await read()
        assert len(await mock_llm_capture()) == interrupt_at - 1
    first, = await read()
    assert not isinstance(first, (TaskArtifactUpdateEvent, TaskStatusUpdateEvent))
    assert json.loads(first.content) == {"summary": "merged" if reduce else "first\nlast"}
    assert await read() == [first]
    calls = await mock_llm_capture()
    assert len(calls) == (3 if reduce else 2) + int(output_limit)
    if output_limit:
        assert require_json_object(require_json_array(calls[0]["messages"])[1])["text"] == text
        calls = calls[1:]
        assert "partial" not in json.dumps(calls)
    parts = [require_json_object(require_json_array(call["messages"])[1]) for call in calls[:2]]
    assert "".join(str(part["text"]) for part in parts) == text

"""Тесты режима exception_as_response для LlmNodeRunner и BaseNode."""
import asyncio
from typing import ClassVar

import pytest
from pydantic import BaseModel, ConfigDict, Field

from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.exceptions import BreakpointInterrupt, FlowInterrupt, RemoteTaskParked
from apps.flows.src.runtime.nodes import BaseNode
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.cancellation import FlowCancelled
from apps.flows.src.tools.base import BaseTool
from apps.flows.src.tools.decorator import FunctionTool
from apps.flows.tools.flows.agent_skill_tools import read_agent_skill_reference
from core.a2a.client_tools import ClientToolOutcome
from core.clients.llm import LLMToolCall
from core.errors import ToolExecutionError
from core.types import JsonObject
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.fixtures.llm_runner import make_llm_runner
from tests.flows.fixtures.state import workflow_state


class _FailingTool(BaseTool):
    name = "fail_tool"
    description = "Raises after a partial state change"

    def __init__(self, error: BaseException | None = None) -> None:
        self.attempts = 0
        self.error = error

    async def _run_impl(self, args: JsonObject, state: ExecutionState) -> str:
        _ = args
        self.attempts += 1
        if self.error is not None:
            raise self.error
        state.variables["incomplete"] = True
        raise TypeError("tool failed")


class _StrictArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    required_field: str = Field(..., min_length=1)


@FunctionTool.declare(
    name="strict_args_tool",
    description="Requires required_field",
    tags=["test"],
    parameters_model=_StrictArgs,
    listed_in_platform_tool_docs=False,
)
async def _strict_args_tool(required_field: str, *, state: ExecutionState) -> str:
    _ = state
    return required_field


class _FailingNode(BaseNode):
    async def _run_impl(self, state: ExecutionState, inputs: JsonObject) -> JsonObject:
        _ = state, inputs
        raise ValueError("node failed")


@pytest.mark.asyncio
async def test_llm_runner_returns_tool_error_by_default(app, unique_id: str, di) -> None:
    _ = app
    cfg = NodeConfig(
        node_id="agent1",
        node_type=NodeType.LLM_NODE,
        name="A",
        description="",
        llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
        exception_as_response=False,
    )
    tool = _FailingTool()
    runner = make_llm_runner(di=di, node_config=cfg, tools=[tool], prompt="p")
    state = workflow_state(flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id="u1")
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=state.session_flow_id,
        branch_id=state.branch_id,
    )
    restored = state.model_copy(deep=True)
    call = LLMToolCall(name="fail_tool", id="tc1", arguments={})
    out = await runner._execute_single_tool(call, state)
    assert out["raised"] is True
    assert out["outcome"] == ClientToolOutcome.ERROR
    assert "incomplete" not in state.variables
    replayed = await runner._execute_single_tool(call, restored)
    assert replayed == out
    assert restored.execution_exceptions == state.execution_exceptions
    assert restored.tool_results == state.tool_results
    assert tool.attempts == 1
    assert out["tool_call_id"] == "tc1"
    assert "TypeError" in out["content"]
    assert "tool failed" in out["content"]
    assert len(state.execution_exceptions) == 1
    assert state.execution_exceptions[0].source == "tool"
    assert state.execution_exceptions[0].exception_type == "TypeError"


@pytest.mark.asyncio
@pytest.mark.parametrize("node_policy", [True, False])
async def test_llm_runner_raises_when_policy_off(app, unique_id: str, di, node_policy: bool) -> None:
    _ = app

    cfg = NodeConfig(
        node_id="agent1",
        node_type=NodeType.LLM_NODE,
        name="A",
        description="",
        llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
        exception_as_response=node_policy,
    )
    tool = _FailingTool()
    tool.tool_exception_as_response = False
    runner = make_llm_runner(di=di, node_config=cfg, tools=[tool], prompt="p")
    state = workflow_state(flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id="u1")
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=state.session_flow_id,
        branch_id=state.branch_id,
    )
    with pytest.raises(ToolExecutionError):
        _ = await runner._execute_tools_parallel(
            [LLMToolCall(name="fail_tool", id="tc1", arguments={})],
            state,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("signal", [
    FlowCancelled("task"), asyncio.CancelledError(), BreakpointInterrupt("n", "code", {}, flow_id="f"),
    FlowInterrupt(question="Wait for user"),
    RemoteTaskParked(activity_id="a", a2a_task_id="t", node_id="n", base_url="https://example.test"),
])
async def test_tool_control_signals_propagate(di, unique_id: str, signal: BaseException) -> None:
    cfg = NodeConfig(node_id="agent", node_type=NodeType.LLM_NODE, name="A", exception_as_response=True)
    runner = make_llm_runner(di=di, node_config=cfg, tools=[_FailingTool(signal)], prompt="p")
    state = workflow_state(flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id="u1")
    await ensure_workflow_started(di=di, state=state, flow_id=state.session_flow_id, branch_id=state.branch_id)
    with pytest.raises(type(signal)):
        _ = await runner._execute_tools_parallel([LLMToolCall(name="fail_tool", id="stop", arguments={})], state)
    assert not state.execution_exceptions


@pytest.mark.asyncio
async def test_parallel_error_preserves_success_and_call_ids(di, unique_id: str) -> None:
    cfg = NodeConfig(node_id="agent", node_type=NodeType.LLM_NODE, name="A")
    failing = _FailingTool()
    failing.name = "files.read"
    runner = make_llm_runner(di=di, node_config=cfg, tools=[failing, _strict_args_tool], prompt="p")
    state = workflow_state(flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id="u1")
    await ensure_workflow_started(di=di, state=state, flow_id=state.session_flow_id, branch_id=state.branch_id)
    results = await runner._execute_tools_parallel([
        LLMToolCall(name="files_read", id="bad", arguments={}),
        LLMToolCall(name="strict_args_tool", id="good", arguments={"required_field": "ok"}),
        LLMToolCall(name="unknown", id="missing", arguments={}),
    ], state)
    assert [r["tool_call_id"] for r in results] == ["bad", "good", "missing"]
    assert "TypeError" in results[0]["content"]
    assert results[1]["content"] == "ok"
    assert "Tool not found" in results[2]["content"]
    assert [e.tool_call_id for e in state.execution_exceptions] == ["bad", "missing"]
    assert "incomplete" not in state.variables


@pytest.mark.asyncio
async def test_llm_runner_absorbs_arg_validation_error_when_policy_off(
    app, unique_id: str,
    di,
) -> None:
    """Невалидные аргументы по умолчанию возвращаются модели при выключенной политике ноды."""
    _ = app
    cfg = NodeConfig(
        node_id="agent1",
        node_type=NodeType.LLM_NODE,
        name="A",
        description="",
        llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
        exception_as_response=False,
    )
    runner = make_llm_runner(di=di, node_config=cfg, tools=[_strict_args_tool], prompt="p")
    state = workflow_state(flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id="u1")
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=state.session_flow_id,
        branch_id=state.branch_id,
    )
    out = await runner._execute_single_tool(
        LLMToolCall(name="strict_args_tool", id="tc_val", arguments={}),
        state,
    )
    assert out["tool_call_id"] == "tc_val"
    assert "ValidationError" in out["content"]
    assert "required_field" in out["content"]
    assert len(state.execution_exceptions) == 1
    assert state.execution_exceptions[0].source == "tool"
    assert state.execution_exceptions[0].exception_type == "ValidationError"


def test_read_agent_skill_reference_description_excludes_documents() -> None:
    description = read_agent_skill_reference.description
    assert "read_file" in description
    assert "Documents library" in description or "SPA UI" in description


@pytest.mark.asyncio
async def test_base_node_absorbs_run_impl_error_when_enabled(app, unique_id: str, di) -> None:
    _ = app
    node = _FailingNode(
        "n1",
        {"node_type": "test_failing", "exception_as_response": True, "exception_allow_types": []},
        execution=di.node_constructor.execution_context, redis_client=di.node_constructor.redis_client,
    )
    state = workflow_state(flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id="u1")
    await node.execute(state)
    assert len(state.execution_exceptions) == 1
    assert state.execution_exceptions[0].source == "node_run"
    assert state.execution_exceptions[0].exception_type == "ValueError"
    assert state["error"] is True
    assert state["error_type"] == "ValueError"


@pytest.mark.asyncio
async def test_base_node_raises_when_whitelist_mismatch(app, unique_id: str, di) -> None:
    _ = app
    node = _FailingNode(
        "n1",
        {"node_type": "test_failing", "exception_as_response": True, "exception_allow_types": ["RuntimeError"]},
        execution=di.node_constructor.execution_context, redis_client=di.node_constructor.redis_client,
    )
    state = workflow_state(flow_id=f"flow_{unique_id}", unique_id=unique_id, user_id="u1")
    with pytest.raises(ValueError, match="node failed"):
        await node.execute(state)

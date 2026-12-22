"""
Интеграционные тесты: системные поля ExecutionState нельзя перезаписать
из CodeNode, structured output LLM и параллельных tool calls.

Мок только MockLLM (очередь). Без patch/monkeypatch на guard и раннер.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy

import pytest
from fastapi import FastAPI

from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import CodeNode, LlmNode
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.mutation_policy import FROZEN_STATE_FIELDS
from apps.flows.src.streaming import InMemoryEmitter
from apps.flows.src.tools.code_tool import CodeTool
from core.config import get_settings
from core.context import require_context
from core.errors import FrozenStateFieldError, ToolExecutionError
from core.types import JsonObject
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.durable import flows_di, persist_runner_state
from tests.flows.fixtures.llm_runner import make_llm_runner
from tests.flows.fixtures.state import workflow_state

MockLLMQueue = Callable[[list[JsonObject]], None]
EMPTY_PARAMETERS_SCHEMA: JsonObject = {"type": "object", "properties": {}, "required": []}

USER_FORGE_GUARD_FIELDS: tuple[str, ...] = (
    "task_id",
    "context_id",
    "user_id",
    "session_id",
    "user_groups",
    "flow_deadline_monotonic",
    "flow_timeout_effective_seconds",
    "branch_id",
    "flow_config_version",
)


def _code_node(app: FastAPI, node_id: str, config: dict[str, object]) -> CodeNode:
    di = flows_di(app)
    return CodeNode(
        node_id=node_id,
        config=config,
        execution=di.node_constructor.execution_context,
        redis_client=di.node_constructor.redis_client,
    )


def _llm_node(app: FastAPI, node_id: str, config: dict[str, object]) -> LlmNode:
    di = flows_di(app)
    return LlmNode(
        node_id=node_id,
        config=config,
        execution=di.node_constructor.execution_context,
        redis_client=di.node_constructor.redis_client,
        flow_factory=di.flow_factory,
        networkle_client=di.node_constructor.networkle_client,
        rag_client=di.node_constructor.rag_client,
        namespace_service=di.node_constructor.namespace_service,
        authz_service=di.node_constructor.authz_service,
        tool_registry=di.tool_registry,
        workflow_runtime=di.workflow_runtime,
        text_transform_service=di.node_constructor.text_transform_service,
        emitter_factory=di.node_constructor.emitter_factory, llm_runtime=di.node_constructor.llm_runtime, llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen,
    )


def frozen_snapshot(state: ExecutionState) -> dict[str, object]:
    return {name: deepcopy(state[name]) for name in FROZEN_STATE_FIELDS}


def assert_frozen_identical(before: dict[str, object], after: ExecutionState) -> None:
    for field_name, value_before in before.items():
        value_after = after[field_name]
        if value_after != value_before:
            raise AssertionError(f"frozen field {field_name!r} changed: {value_before!r} -> {value_after!r}")


def assert_identity_frozen_unchanged(
    before: dict[str, object], after: ExecutionState, field_names: tuple[str, ...]
) -> None:
    """Поля идентичности/лимитов: не должны меняться из structured output и т.п."""
    for name in field_names:
        value_before = before[name]
        value_after = after[name]
        if value_after != value_before:
            raise AssertionError(f"field {name!r} changed: {value_before!r} -> {value_after!r}")


async def _run_single_node_flow(
    app: FastAPI,
    *,
    state: ExecutionState,
    node: CodeNode | LlmNode,
) -> None:
    di = flows_di(app)
    flow = Flow(
        flow_id=state.session_flow_id,
        name=f"frozen invariant {state.session_flow_id}",
        entry=node.node_id,
        nodes={node.node_id: node},
        edges=[],
        interface=default_chat_document(),
        execution=di.node_constructor.execution_context, emitter_factory=di.node_constructor.emitter_factory,
    )
    _ = await run_flow(di=di, flow=flow, state=state)


async def _consume_runner(
    runner: LlmNodeRunner,
    state: ExecutionState,
    content: str = "run",
) -> None:
    async for _ in runner.run({"content": content}, state, InMemoryEmitter(state)):
        pass


class TestCodeNodeFrozenFields:
    @pytest.mark.asyncio
    async def test_dict_with_frozen_key_raises_and_state_unchanged(
        self,
        app: FastAPI,
        unique_id: str,
    ) -> None:
        snap = workflow_state(
            flow_id=f"flow_{unique_id}",
            unique_id=unique_id,
            user_id=require_context().user.user_id,
        )

        code = """
async def run(args, state):
    return {"task_id": "forged", "safe_marker": 1}
"""
        node = _code_node(app, f"code_{unique_id}", {"node_type": "code", "code": code})
        snap.current_nodes = [node.node_id]
        frozen_before = frozen_snapshot(snap)

        with pytest.raises(FrozenStateFieldError):
            await _run_single_node_flow(app, state=snap, node=node)

        assert_frozen_identical(frozen_before, snap)
        assert "safe_marker" not in snap

    @pytest.mark.asyncio
    async def test_output_mapping_to_frozen_field_raises(
        self,
        app: FastAPI,
        unique_id: str,
    ) -> None:
        snap = workflow_state(
            flow_id=f"flow_{unique_id}",
            unique_id=unique_id,
            user_id=require_context().user.user_id,
        )

        code = """
async def run(args, state):
    return {"x": "evil"}
"""
        node = _code_node(
            app,
            f"code_{unique_id}",
            {"node_type": "code", "code": code, "output_mapping": {"x": "session_id"}},
        )
        snap.current_nodes = [node.node_id]
        frozen_before = frozen_snapshot(snap)

        with pytest.raises(FrozenStateFieldError):
            await _run_single_node_flow(app, state=snap, node=node)

        assert_frozen_identical(frozen_before, snap)


class TestLlmNodeStructuredOutputFrozenFields:
    @pytest.mark.asyncio
    async def test_structured_output_extra_system_keys_raises(
        self,
        app: FastAPI,
        mock_llm_with_queue: MockLLMQueue,
        unique_id: str,
    ) -> None:
        mock_llm_with_queue(
            [
                {
                    "type": "structured_output",
                    "data": {
                        "answer": "ok",
                        "task_id": "forged",
                        "user_groups": ["intruder"],
                        "flow_deadline_monotonic": 1.5,
                    },
                }
            ]
        )

        node = _llm_node(
            app,
            f"llm_{unique_id}",
            {
                "node_type": NodeType.LLM_NODE.value,
                "prompt": "Extract",
                "structured_output": True,
                "output_schema": {
                    "type": "object",
                    "properties": {
                        "answer": {"type": "string"},
                        "task_id": {"type": "string"},
                        "user_groups": {"type": "array", "items": {"type": "string"}},
                        "flow_deadline_monotonic": {"type": "number"},
                    },
                    "additionalProperties": True,
                },
            },
        )

        snap = workflow_state(
            flow_id=f"flow_{unique_id}",
            unique_id=unique_id,
            user_id=require_context().user.user_id,
            user_groups=["g_keep"],
        )
        frozen_before = frozen_snapshot(snap)

        with pytest.raises(FrozenStateFieldError):
            await _run_single_node_flow(app, state=snap, node=node)

        assert_identity_frozen_unchanged(frozen_before, snap, USER_FORGE_GUARD_FIELDS)

    @pytest.mark.asyncio
    async def test_structured_output_single_forbidden_key_message_clear(
        self,
        app: FastAPI,
        mock_llm_with_queue: MockLLMQueue,
        unique_id: str,
    ) -> None:
        mock_llm_with_queue([{"type": "structured_output", "data": {"task_id": "only_evil"}}])

        node = _llm_node(
            app,
            f"llm_{unique_id}",
            {
                "node_type": NodeType.LLM_NODE.value,
                "prompt": "Out",
                "structured_output": True,
                "output_schema": {
                    "type": "object",
                    "properties": {"task_id": {"type": "string"}},
                    "additionalProperties": False,
                },
            },
        )

        snap = workflow_state(
            flow_id=f"flow_{unique_id}",
            unique_id=unique_id,
            user_id=require_context().user.user_id,
        )
        frozen_before = frozen_snapshot(snap)

        with pytest.raises(FrozenStateFieldError) as exc:
            await _run_single_node_flow(app, state=snap, node=node)

        assert exc.value.payload["field"] == "task_id"
        assert snap.task_id == frozen_before["task_id"]


class TestLlmNodeRunnerParallelToolsFrozen:
    @pytest.mark.asyncio
    async def test_parallel_code_tools_merge_variables_frozen_unchanged(
        self,
        app: FastAPI,
        mock_llm_with_queue: MockLLMQueue,
        unique_id: str,
    ) -> None:
        mock_llm_with_queue(
            [
                {
                    "type": "tool_calls",
                    "calls": [
                        {"tool": f"t_a_{unique_id}", "args": {}},
                        {"tool": f"t_b_{unique_id}", "args": {}},
                    ],
                },
                {"type": "text", "content": "ok"},
            ]
        )

        code_a = f"""
async def run(args, state):
    state["variables"]["vk_{unique_id}_a"] = "a"
    return "a"
"""
        code_b = f"""
async def run(args, state):
    state["variables"]["vk_{unique_id}_b"] = "b"
    return "b"
"""

        t_a = CodeTool(
            sandbox_runner=flows_di(app).sandbox_runner,
            tool_id=f"t_a_{unique_id}",
            code=code_a,
            parameters_schema=EMPTY_PARAMETERS_SCHEMA,
        )
        t_b = CodeTool(
            sandbox_runner=flows_di(app).sandbox_runner,
            tool_id=f"t_b_{unique_id}",
            code=code_b,
            parameters_schema=EMPTY_PARAMETERS_SCHEMA,
        )

        node_config = NodeConfig(
            node_id=f"agent_{unique_id}",
            node_type=NodeType.LLM_NODE,
            name="Parallel frozen test",
            description="",
            prompt="Call tools.",
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
        )

        state = workflow_state(
            flow_id=f"flow_{unique_id}",
            unique_id=unique_id,
            user_id=require_context().user.user_id,
            user_groups=["ug1"],
        )
        di = await persist_runner_state(app, state)
        runner = make_llm_runner(
            di=di, node_config=node_config, tools=[t_a, t_b], prompt="Call tools."
        )

        frozen_before = frozen_snapshot(state)

        await _consume_runner(runner, state)

        assert_identity_frozen_unchanged(frozen_before, state, USER_FORGE_GUARD_FIELDS)
        assert state.variables[f"vk_{unique_id}_a"] == "a"
        assert state.variables[f"vk_{unique_id}_b"] == "b"

    @pytest.mark.asyncio
    async def test_parallel_code_tool_assigns_frozen_field_raises(
        self,
        app: FastAPI,
        mock_llm_with_queue: MockLLMQueue,
        unique_id: str,
    ) -> None:
        mock_llm_with_queue(
            [
                {
                    "type": "tool_calls",
                    "calls": [
                        {"tool": f"t_ok_{unique_id}", "args": {}},
                        {"tool": f"t_evil_{unique_id}", "args": {}},
                    ],
                },
                {"type": "text", "content": "ok"},
            ]
        )

        code_ok = f"""
async def run(args, state):
    state["variables"]["vk_{unique_id}_ok"] = 1
    return "ok"
"""
        code_evil = """
async def run(args, state):
    state["task_id"] = "tampered"
    return "no"
"""

        t_ok = CodeTool(
            sandbox_runner=flows_di(app).sandbox_runner,
            tool_id=f"t_ok_{unique_id}",
            code=code_ok,
            parameters_schema=EMPTY_PARAMETERS_SCHEMA,
        )
        t_evil = CodeTool(
            sandbox_runner=flows_di(app).sandbox_runner,
            tool_id=f"t_evil_{unique_id}",
            code=code_evil,
            parameters_schema=EMPTY_PARAMETERS_SCHEMA,
        )

        node_config = NodeConfig(
            node_id=f"agent_{unique_id}",
            node_type=NodeType.LLM_NODE,
            name="Parallel evil test",
            description="",
            prompt="Tools.",
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
        )

        state = workflow_state(
            flow_id=f"flow_{unique_id}",
            unique_id=unique_id,
            user_id=require_context().user.user_id,
        )
        di = await persist_runner_state(app, state)
        runner = make_llm_runner(
            di=di, node_config=node_config, tools=[t_ok, t_evil], prompt="Tools."
        )

        frozen_before = frozen_snapshot(state)

        with pytest.raises(ToolExecutionError) as exc:
            await _consume_runner(runner, state)

        assert "task_id" in str(exc.value)
        assert_identity_frozen_unchanged(frozen_before, state, USER_FORGE_GUARD_FIELDS)

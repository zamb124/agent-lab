"""Харнесс для надёжных тестов Agent Skills (без monkeypatch)."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Generator, Iterator
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from itertools import count

from pydantic import TypeAdapter

from apps.flows.di import FlowsDi
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.agent_skill import AgentSkill
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.resource import ResourceReference
from apps.flows.src.runtime.agent_skill_runtime import AgentSkillRuntimeHost
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import LlmNode
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.services.platform_assistant_skills import (
    LARA_PLATFORM_SKILL_ROOTS,
    PLATFORM_ASSISTANT_SEED_SKILL_IDS,
    seed_platform_assistant_skills,
)
from apps.flows.src.state import ExecutionState
from apps.flows.src.streaming import InMemoryEmitter
from core.a2a.codec import get_part_data
from core.clients.llm.mock import MockLLM, MockLLMQueuedResponse
from core.context import require_active_company, reset_context, set_context
from core.context.job_context import build_job_context
from core.identity.company_membership import remove_company_membership, set_company_member_roles
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject, JsonValue, require_json_array, require_json_object
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import lara_state, workflow_state
from tests.sandbox.evidence import FunctionRequest, observe


def company_context(company_id: str, unique_id: str) -> Context:
    return Context(
        user=User(user_id=f"user_{unique_id}", name="Test User"),
        active_company=Company(
            company_id=company_id,
            name=f"Company {company_id}",
            subdomain=f"sub-{unique_id}",
        ),
        session_id=f"session_{unique_id}",
        channel="test",
        metadata={},
    )


@asynccontextmanager
async def company_scope(company_id: str, unique_id: str, di: FlowsDi) -> AsyncGenerator[User]:
    ctx = company_context(company_id, unique_id)
    company = await Company.get(company_id)
    if company is None:
        company = ctx.active_company
        assert company is not None
        _ = await Company.set(company)
    _ = await set_company_member_roles(
        authz=di.authz_service, company=company, user=ctx.user, roles=["owner", "admin"],
    )
    token = set_context(ctx.model_copy(update={"active_company": company}))
    try:
        yield ctx.user
    finally:
        reset_context(token)
        await remove_company_membership(
            authz=di.authz_service, company=company, user=ctx.user, allow_empty_companies=True,
        )


@asynccontextmanager
async def skill_execution(
    di: FlowsDi, unique_id: str, *, flow_id: str | None = None, content: str = "run",
) -> AsyncGenerator[ExecutionState]:
    """Bind the execution to the user whose membership this scope owns."""
    async with company_scope(f"company_{unique_id}", unique_id, di=di) as actor:
        yield workflow_state(
            flow_id=flow_id if flow_id is not None else f"flow_{unique_id}",
            unique_id=unique_id, user_id=actor.user_id, content=content,
        )


@asynccontextmanager
async def lara_skill_session(
    di: FlowsDi, unique_id: str,
) -> AsyncGenerator[tuple[ExecutionState, AgentSkillRuntimeHost]]:
    async with skill_execution(di, unique_id, flow_id="lara") as state:
        await seed_lara_skills(di, require_active_company().company_id)
        roots = LARA_PLATFORM_SKILL_ROOTS
        yield state, AgentSkillRuntimeHost(
            attached_ids=frozenset(roots),
            index_entries=tuple(await AgentSkill.resolve_index(list(roots))),
        )


async def call_skill_tool(
    di: FlowsDi, name: str, args: JsonObject, state: ExecutionState,
) -> JsonObject:
    tool = di.tool_registry.get(name)
    assert tool is not None, name
    return require_json_object(await tool.run(args, state), name)


async def load_skill(di: FlowsDi, state: ExecutionState, skill_id: str) -> JsonObject:
    return await call_skill_tool(di, "load_agent_skill", {"agent_skill_id": skill_id}, state)


def memory_resource(namespace: str) -> ResourceReference:
    return ResourceReference.model_validate({
        "resource_type": "agent_memory",
        "config": {"namespace": namespace},
    })


async def consume_runner(runner: LlmNodeRunner, state: ExecutionState, content: str = "run") -> None:
    async for _ in runner.run({"content": content}, state, InMemoryEmitter(state)):
        pass


def mock_load_skill_then_calculator(
    *,
    agent_skill_id: str,
    expression: str = "2+2",
    final_text: str = "done",
) -> list[JsonObject]:
    return [
        {
            "type": "tool_calls",
            "calls": [
                {
                    "tool": "load_agent_skill",
                    "args": {"agent_skill_id": agent_skill_id},
                }
            ],
        },
        {
            "type": "tool_calls",
            "calls": [
                {
                    "tool": "calculator",
                    "args": {"expression": expression},
                }
            ],
        },
        {"type": "text", "content": final_text},
    ]


def node_agent_skills(main_node: JsonObject) -> list[str]:
    return [str(item) for item in require_json_array(main_node.get("agent_skills", []), "main.agent_skills")]


def node_tool_ids(main_node: JsonObject) -> list[str]:
    tools = require_json_array(main_node.get("tools", []), "main.tools")
    ids: list[str] = []
    for tool in tools:
        if isinstance(tool, str):
            ids.append(tool)
            continue
        tool_obj = require_json_object(tool, "main.tools[]")
        tool_id = tool_obj.get("tool_id")
        if isinstance(tool_id, str) and tool_id.strip():
            ids.append(tool_id)
    return ids


def assert_lara_attach(flow: FlowConfig) -> None:
    assert flow.flow_id == "lara"
    assert flow.nodes is not None
    main = flow.nodes["main"]
    assert node_agent_skills(main) == list(LARA_PLATFORM_SKILL_ROOTS)
    assert node_tool_ids(main) == ["ask_user"]
    device_standing = {"ask_user"}
    for branch_id, branch in (flow.branches or {}).items():
        if branch.nodes is None:
            continue
        branch_main = branch.nodes.get("main")
        if branch_main is None:
            continue
        branch_tools = set(node_tool_ids(branch_main))
        if not branch_tools:
            continue
        if branch_tools != device_standing:
            raise AssertionError(
                f"lara branch {branch_id} standing tools mismatch: {sorted(branch_tools)}"
            )


_JSON_OBJECT_ADAPTER: TypeAdapter[JsonObject] = TypeAdapter(JsonObject)


async def seed_lara_skills(di: FlowsDi, company_id: str) -> None:
    seeded = await seed_platform_assistant_skills(
        di.files_service,
        company_id,
    )
    assert seeded == len(PLATFORM_ASSISTANT_SEED_SKILL_IDS)


def tool_json(value: JsonValue) -> JsonObject:
    if isinstance(value, str):
        return _JSON_OBJECT_ADAPTER.validate_json(value)
    return _JSON_OBJECT_ADAPTER.validate_python(value)


def load_skills(*skill_ids: str) -> list[MockLLMQueuedResponse]:
    return [
        {
            "type": "tool_call",
            "tool": "load_agent_skill",
            "args": {"agent_skill_id": skill_id},
        }
        for skill_id in skill_ids
    ]


def text_response(content: str) -> MockLLMQueuedResponse:
    return {"type": "text", "content": content}


def tool_call(tool: str, **args: JsonValue) -> MockLLMQueuedResponse:
    return {"type": "tool_call", "tool": tool, "args": dict(args)}


@contextmanager
def employee_context(user: User, company: Company, *, namespace: str = "default") -> Generator[None]:
    context = build_job_context(
        company=company, user=user, host="", channel="a2a",
        trace_id=f"lara-{user.user_id}", session_id=f"skills-{user.user_id}",
    )
    previous = set_context(context.model_copy(update={"active_namespace": namespace}))
    try:
        yield
    finally:
        reset_context(previous)


def tool_rows(value: JsonValue) -> list[JsonObject]:
    return [require_json_object(row) for row in require_json_array(value)]


def tool_count(result: JsonObject) -> int:
    count = result["count"]
    assert type(count) is int, result
    return count


MockLLMQueue = Callable[[list[MockLLMQueuedResponse]], MockLLM]


@dataclass(frozen=True, slots=True)
class LaraTurn:
    """One actor per test. Each turn owns a fresh state and restores the caller's context."""

    di: FlowsDi
    enqueue: MockLLMQueue
    request: FunctionRequest
    unique_id: str
    user_id: str
    context: Callable[[], AbstractContextManager[None]]
    namespace: str = "default"
    _turns: Iterator[int] = field(default_factory=count, init=False, repr=False)

    async def __call__(
        self, branch: str, queue: list[MockLLMQueuedResponse], *,
        expect_interrupt: bool = False,
    ) -> ExecutionState:
        state = lara_state(
            branch_id=branch, unique_id=self.unique_id, user_id=self.user_id, suffix=f"-{next(self._turns)}",
        )
        _ = self.enqueue(queue)
        with self.context():
            result = await _run_lara(self.di, state)
            await self.check_activity(result)
        assert (result.interrupt is not None) == expect_interrupt, result.interrupt
        return result

    async def check_activity(self, result: ExecutionState) -> None:
        """Check the persisted public events used on reload. Retain names and outcomes only."""
        receipts = await tool_receipts(
            require_active_company().company_id, result.task_id, complete=result.interrupt is None,
        )
        for receipt in receipts.values():
            observe(self.request, "graph", receipt.name, "completed" if receipt.status == "ok" else receipt.status)
        for failure in result.execution_exceptions:
            if failure.source == "tool":
                assert failure.tool_call_id and receipts[failure.tool_call_id].status == "error"
        if result.interrupt is None:
            assert set(result.tool_results) <= {receipt.name for receipt in receipts.values()}


@dataclass(frozen=True, slots=True)
class ToolReceipt:
    name: str
    status: str
    result: JsonValue


async def tool_receipts(company_id: str, task_id: str, *, complete: bool = True) -> dict[str, ToolReceipt]:
    """Pair public calls and results by ID, even when several calls use the same tool."""
    task = await A2ATaskProjection.any_task_in_company(
        company_id=company_id, task_id=task_id,
    )
    assert task is not None
    calls: dict[str, str] = {}
    receipts: dict[str, ToolReceipt] = {}
    for artifact in task.artifacts:
        if not artifact.name.startswith(("tool_call:", "tool_result:")):
            continue
        data = require_json_object(get_part_data(artifact.parts[0]), artifact.name)
        name, key = data["tool"], data["tool_call_id"]
        assert isinstance(name, str) and isinstance(key, str)
        if artifact.name.startswith("tool_call:"):
            assert key not in calls
            calls[key] = name
            continue
        assert key not in receipts and calls[key] == name
        status = data["outcome"]
        assert isinstance(status, str) and status in {"ok", "error", "rejected", "cancelled"}
        receipts[key] = ToolReceipt(name, status, data["result"])
    if complete:
        assert calls.keys() == receipts.keys()
    return receipts


async def _run_lara(di: FlowsDi, state: ExecutionState) -> ExecutionState:
    flow = await di.flow_factory.get_flow(
        state.session_flow_id, branch_id=state.branch_id, tool_registry=di.tool_registry,
    )
    assert isinstance(flow, Flow)
    main = flow.nodes["main"]
    assert isinstance(main, LlmNode)
    assert main.agent_skill_ids == list(LARA_PLATFORM_SKILL_ROOTS)
    names = {tool.name for tool in await main.get_tools(state)}
    assert "load_agent_skill" in names
    assert names.isdisjoint({
        "networkle_search_entities", "documents_list_catalog", "sync_list_messages",
        "wiki_list_tree", "work_item_list_mine",
    })
    return await run_flow(di=di, flow=flow, state=state)


__all__ = [
    "load_skills",
    "LaraTurn",
    "MockLLMQueue",
    "employee_context",
    "tool_rows",
    "tool_count",
    "seed_lara_skills",
    "text_response",
    "tool_call",
    "tool_json",

    "assert_lara_attach",
    "call_skill_tool",
    "company_scope",
    "load_skill",
    "mock_load_skill_then_calculator",
    "node_agent_skills",
    "node_tool_ids",
]

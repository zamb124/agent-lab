"""Харнесс для надёжных тестов Agent Skills (без monkeypatch)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from pydantic import TypeAdapter

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.services.flows_loader import FlowsLoader
from apps.flows.src.services.platform_assistant_skills import (
    LARA_PLATFORM_SKILL_ROOTS,
    PLATFORM_ASSISTANT_SEED_SKILL_IDS,
    seed_platform_assistant_skills,
)
from apps.flows.src.state import ExecutionState
from core.clients.llm.mock import MockLLMQueuedResponse
from core.context import reset_context, set_context
from core.identity.company_membership import remove_company_membership, set_company_member_roles
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject, JsonValue, require_json_array, require_json_object

_BUNDLES_DIR = Path(__file__).resolve().parents[2] / "apps" / "flows" / "bundles"
_REGISTRY_PATH = Path(__file__).resolve().parents[2] / "apps" / "flows" / "registry.yaml"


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
async def company_scope(company_id: str, unique_id: str, di: FlowsDi) -> AsyncIterator[None]:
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
        yield
    finally:
        reset_context(token)
        await remove_company_membership(
            authz=di.authz_service, company=company, user=ctx.user, allow_empty_companies=True,
        )


async def call_skill_tool(
    di: FlowsDi, name: str, args: JsonObject, state: ExecutionState,
) -> JsonObject:
    tool = di.tool_registry.get(name)
    assert tool is not None, name
    return require_json_object(await tool.run(args, state), name)


async def load_skill(di: FlowsDi, state: ExecutionState, skill_id: str) -> JsonObject:
    return await call_skill_tool(di, "load_agent_skill", {"agent_skill_id": skill_id}, state)


def make_skill_state(*, flow_id: str, unique_id: str, content: str = "run") -> ExecutionState:
    context_id = f"ctx_{unique_id}"
    return ExecutionState(
        task_id=f"task_{unique_id}",
        context_id=context_id,
        user_id=f"user_{unique_id}",
        session_id=f"{flow_id}:{context_id}",
        content=content,
    )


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


def node_agent_skills(main_node: JsonObject | object) -> list[str]:
    if isinstance(main_node, dict):
        raw = main_node.get("agent_skills", [])
        return [str(item) for item in require_json_array(raw, "main.agent_skills")]
    skills = getattr(main_node, "agent_skills", [])
    return [str(item) for item in skills]


def node_tool_ids(main_node: JsonObject | object) -> list[str]:
    if isinstance(main_node, dict):
        tools_raw: JsonValue = main_node.get("tools", [])
    else:
        tools_raw = getattr(main_node, "tools", [])
    tools = require_json_array(tools_raw, "main.tools")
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


async def prepare_lara_runtime(di: FlowsDi, company_id: str) -> FlowConfig:
    """Полная конфигурация исполнения Lara после инициализации компании CRM."""
    flow = await ensure_lara_flow(di)
    await seed_lara_skills(di, company_id)
    return flow


async def ensure_lara_flow(di: FlowsDi) -> FlowConfig:
    loader = FlowsLoader(
        bundles_dir=_BUNDLES_DIR,
        registry_path=_REGISTRY_PATH,
        flow_access_service=di.flow_access_service,
        agent_memory_provisioner=di.agent_memory_provisioner,
    )
    flow_id = await loader.reload_flow_bundle("lara")
    loaded = await FlowConfig.current_for_flow(flow_id)
    if loaded is None:
        raise AssertionError(f"{flow_id} missing after bundle load")
    return loaded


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


async def seed_lara_skills(di: FlowsDi, company_id: str = "system") -> None:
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


def captured_tool_names(call: JsonObject) -> set[str]:
    raw_tools = call.get("tools")
    names: set[str] = set()
    if not isinstance(raw_tools, list):
        return names
    for tool in raw_tools:
        if not isinstance(tool, dict):
            continue
        direct_name = tool.get("name")
        if isinstance(direct_name, str) and direct_name.strip():
            names.add(direct_name)
            continue
        function = tool.get("function")
        if isinstance(function, dict):
            function_name = function.get("name")
            if isinstance(function_name, str) and function_name.strip():
                names.add(function_name)
    return names


async def require_lara_flow(
    di: FlowsDi,
    *,
    branch_id: str,
) -> Flow:
    _ = await ensure_lara_flow(di)
    flow = await di.flow_factory.get_flow("lara", branch_id=branch_id, tool_registry=di.tool_registry)
    assert isinstance(flow, Flow)
    return flow


__all__ = [
    "captured_tool_names",
    "load_skills",
    "require_lara_flow",
    "seed_lara_skills",
    "text_response",
    "tool_call",
    "tool_json",

    "assert_lara_attach",
    "call_skill_tool",
    "company_scope",
    "load_skill",
    "prepare_lara_runtime",
    "ensure_lara_flow",
    "make_skill_state",
    "mock_load_skill_then_calculator",
    "node_agent_skills",
    "node_tool_ids",
]

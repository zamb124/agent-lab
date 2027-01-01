"""Сессия держит загруженные skills через Flow.run: interrupt, каталог, child, вторая нода."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from a2a.types import Task

from apps.flows.di import FlowsDi
from apps.flows.src.models.a2a_projection.task_projection import A2ATaskProjection
from apps.flows.src.models.agent_skill import AgentSkill, AgentSkillUpdatePayload
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import InterruptKind
from apps.flows.src.tools.programs import snapshot_tool
from core.a2a.codec import get_part_data, part_has_data
from core.clients.llm import setup_mock_responses
from core.context import require_active_company, require_context
from core.errors import ToolExecutionError
from core.files.create_spec import FileCreateSpec
from core.files.file_ref import FileRef
from core.types import JsonObject, JsonValue
from core.ui_document.protocol import UI_ARTIFACT_ID
from tests.flows.agent_skills_harness import company_scope
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state
from tests.flows.fixtures.tools import captured_tool_names

_CALC_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {"expression": {"type": "string"}},
    "required": ["expression"],
    "additionalProperties": False,
}


pytestmark = pytest.mark.usefixtures("skill_actor")


@pytest.fixture
async def skill_actor(di: FlowsDi, unique_id: str) -> AsyncIterator[None]:
    async with company_scope(f"skills_{unique_id}", unique_id, di):
        yield


def _llm_node(
    node_id: str,
    *,
    prompt: str,
    agent_skills: list[str],
    tools: list[JsonObject] | None = None,
    llm_context: JsonObject | None = None,
    messages_filter: str | None = None,
) -> JsonObject:
    node: JsonObject = {
        "node_type": "llm_node",
        "node_id": node_id,
        "name": node_id,
        "description": "",
        "prompt": prompt,
        "llm": {"provider": "mock", "model": "mock-gpt-4"},
        "agent_skills": agent_skills,
        "tools": tools or [],
    }
    if llm_context is not None:
        node["llm_context"] = llm_context
    if messages_filter is not None:
        node["messages_filter"] = messages_filter
    return node


async def _open_flow(di: FlowsDi, flow_id: str) -> Flow:
    loaded = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
    if not isinstance(loaded, Flow):
        raise RuntimeError(f"{flow_id} did not build a Flow")
    return loaded


async def _save_flow(
    flow_id: str,
    nodes: dict[str, JsonObject],
    entry: str,
    edges: list[JsonObject] | None = None,
) -> None:
    _ = await FlowConfig.create_version(
        FlowConfig.model_validate(
            {
                "flow_id": flow_id,
                "name": flow_id,
                "entry": entry,
                "nodes": nodes,
                "edges": edges or [{"from_node": entry, "to_node": None}],
            }
        )
    )


def _history_texts(task: Task) -> list[str]:
    texts: list[str] = []
    for message in task.history:
        for part in message.parts:
            if part.text:
                texts.append(part.text)
    return texts


def _message_texts(state: ExecutionState) -> list[str]:
    texts: list[str] = []
    for message in state.messages:
        for part in message.parts:
            if part.text:
                texts.append(part.text)
    return texts


def _collect_skill_activity_ids(value: JsonValue, found: list[str]) -> None:
    if isinstance(value, dict):
        if value.get("type") == "skill_activity":
            skill_id = value.get("agent_skill_id")
            if not isinstance(skill_id, str) or not skill_id:
                raise AssertionError(f"skill_activity without agent_skill_id: {value!r}")
            found.append(skill_id)
        for nested in value.values():
            _collect_skill_activity_ids(nested, found)
        return
    if isinstance(value, list):
        for nested in value:
            _collect_skill_activity_ids(nested, found)


def _skill_activity_ids(task: Task) -> list[str]:
    found: list[str] = []
    for artifact in task.artifacts:
        if artifact.artifact_id != UI_ARTIFACT_ID and artifact.name != UI_ARTIFACT_ID:
            continue
        for part in artifact.parts:
            if not part_has_data(part):
                continue
            _collect_skill_activity_ids(get_part_data(part), found)
    return found


def _load_call(skill_id: str) -> JsonObject:
    return {
        "type": "tool_calls",
        "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": skill_id}}],
    }


async def _skill(
    skill_id: str,
    *,
    body: str,
    tool_id: str | None,
    depends_on: list[str],
    references: list[FileRef] | None = None,
) -> None:
    tool_refs: list[ToolReference] = []
    if tool_id is not None:
        tool_refs.append(
            ToolReference(
                tool_id=tool_id,
                description=tool_id,
                parameters_schema=dict(_CALC_SCHEMA),
            )
        )
    _ = await AgentSkill.create(
        AgentSkill(
            agent_skill_id=skill_id,
            name=skill_id,
            description=skill_id,
            body_markdown=body,
            tool_refs=tool_refs,
            depends_on=depends_on,
            references=references or [],
        )
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("edited", [False, pytest.param(True, marks=pytest.mark.sandbox_vm)])
async def test_ask_user_resume_keeps_skill_and_records_the_answer(
    unique_id: str, di: FlowsDi, edited: bool,
) -> None:
    """После ask_user новый Flow поднимает skill, а ответ пользователя есть в history Task."""
    skill_id = f"resume-skill-{unique_id}"
    flow_id = f"resume_flow_{unique_id}"
    node_id = f"main_{unique_id}"
    await _skill(skill_id, body="Use calculator.", tool_id="calculator", depends_on=[])
    tool: JsonObject = {"tool_id": "ask_user"}
    if edited:
        tool = await snapshot_tool(tool)
        tool["code"] = (
            'async def run(args, state):\n'
            '    return await tools.call("ask_user", question="Local: " + args["question"])\n'
        )
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(
                node_id,
                prompt="Ask then calculate.",
                agent_skills=[skill_id],
                tools=[tool],
            )
        },
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            {
                "type": "tool_calls",
                "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": skill_id}}],
            },
            {
                "type": "tool_calls",
                "calls": [{"tool": "ask_user", "args": {"question": "Считать?"}}],
            },
        ]
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=unique_id,
        content="start",
        user_id=require_context().user.user_id,
    )
    flow = await _open_flow(di, flow_id)
    parked = await run_flow(di=di, flow=flow, state=state)
    assert parked.interrupt is not None
    assert parked.interrupt.body.kind == InterruptKind.USER_MESSAGE
    assert parked.interrupt.body.question == ("Local: Считать?" if edited else "Считать?")
    assert parked.loaded_agent_skill_ids[node_id] == [skill_id]

    _ = setup_mock_responses(
        response_queue=[
            {"type": "tool_calls", "calls": [{"tool": "calculator", "args": {"expression": "4+4"}}]},
            {"type": "text", "content": "eight"},
        ]
    )
    parked.content = "считай"
    resumed_flow = await _open_flow(di, flow_id)
    resumed = await run_flow(di=di, flow=resumed_flow, state=parked)
    assert resumed.response == "eight"
    assert resumed.loaded_agent_skill_ids[node_id] == [skill_id]
    task = await A2ATaskProjection.any_task_in_company(
        company_id=require_active_company().company_id,
        task_id=parked.task_id,
    )
    assert task is not None
    history = _history_texts(task)
    assert history.count("start") == 1
    assert history.count("считай") == 1


@pytest.mark.asyncio
async def test_other_node_and_depends_on_do_not_receive_unloaded_tools(
    unique_id: str,
    di: FlowsDi,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    """Чужая нода и незагруженный depends_on не получают tools."""
    parent_id = f"parent-skill-{unique_id}"
    child_id = f"child-skill-{unique_id}"
    flow_id = f"scope_flow_{unique_id}"
    node_id = f"owner_{unique_id}"
    other_id = f"other_{unique_id}"
    await _skill(child_id, body="Child body", tool_id="calculator", depends_on=[])
    await _skill(parent_id, body="Parent body", tool_id=None, depends_on=[child_id])
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(node_id, prompt="Load parent only.", agent_skills=[parent_id]),
            other_id: _llm_node(other_id, prompt="other", agent_skills=[parent_id]),
        },
        node_id,
        edges=[
            {"from_node": node_id, "to_node": other_id},
            {"from_node": other_id, "to_node": None},
        ],
    )
    _ = setup_mock_responses(
        response_queue=[
            {
                "type": "tool_calls",
                "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": parent_id}}],
            },
            {"type": "text", "content": "parent only"},
            {"type": "text", "content": "other done"},
        ]
    )
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="load", user_id=require_context().user.user_id
    )
    flow = await _open_flow(di, flow_id)
    done = await run_flow(di=di, flow=flow, state=state)
    assert done.response == "other done"
    assert done.loaded_agent_skill_ids == {node_id: [parent_id]}
    calls = await mock_llm_capture()
    assert calls
    for call in calls:
        assert "calculator" not in captured_tool_names(call)


@pytest.mark.asyncio
async def test_catalog_edit_is_visible_on_the_next_run_without_reload(
    unique_id: str,
    di: FlowsDi,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    """Правка каталога меняет body и tools следующего хода без нового load."""
    skill_id = f"edit-skill-{unique_id}"
    flow_id = f"edit_flow_{unique_id}"
    node_id = f"edit_{unique_id}"
    await _skill(skill_id, body="OLD BODY", tool_id="calculator", depends_on=[])
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(
                node_id,
                prompt="Load.",
                agent_skills=[skill_id],
                llm_context={"profile": "standard"},
            )
        },
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            {
                "type": "tool_calls",
                "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": skill_id}}],
            },
            {"type": "text", "content": "loaded"},
        ]
    )
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="load", user_id=require_context().user.user_id
    )
    flow = await _open_flow(di, flow_id)
    loaded = await run_flow(di=di, flow=flow, state=state)
    assert loaded.loaded_agent_skill_ids[node_id] == [skill_id]
    loaded_calls = await mock_llm_capture()
    assert loaded_calls
    assert "calculator" in captured_tool_names(loaded_calls[-1])
    assert "OLD BODY" in json.dumps(loaded_calls[-1], ensure_ascii=False)
    _ = await AgentSkill.update(
        AgentSkillUpdatePayload(
            agent_skill_id=skill_id,
            name=skill_id,
            description="After edit",
            body_markdown="NEW BODY",
            tool_refs=[],
            depends_on=[],
            references=[],
            assets=[],
        )
    )
    _ = setup_mock_responses(response_queue=[{"type": "text", "content": "edited"}])
    loaded.content = "again"
    edited_flow = await _open_flow(di, flow_id)
    edited = await run_flow(di=di, flow=edited_flow, state=loaded)
    assert edited.response == "edited"
    assert edited.loaded_agent_skill_ids[node_id] == [skill_id]
    edited_calls = await mock_llm_capture()
    fresh = edited_calls[len(loaded_calls) :]
    assert fresh
    assert "calculator" not in captured_tool_names(fresh[-1])
    assert "NEW BODY" in json.dumps(fresh[-1], ensure_ascii=False)


@pytest.mark.asyncio
async def test_child_flow_starts_without_parent_skills(unique_id: str, di: FlowsDi) -> None:
    """Flow-нода открывает child со своим списком и не затирает список родителя."""
    parent_skill = f"parent-live-{unique_id}"
    child_skill = f"child-live-{unique_id}"
    parent_fid = f"parent_flow_{unique_id}"
    child_fid = f"child_flow_{unique_id}"
    parent_node = f"parent_{unique_id}"
    child_node = f"child_{unique_id}"
    await _skill(parent_skill, body="PARENT", tool_id=None, depends_on=[])
    await _skill(child_skill, body="CHILD", tool_id=None, depends_on=[])
    await _save_flow(
        child_fid,
        {child_node: _llm_node(child_node, prompt="child", agent_skills=[child_skill])},
        child_node,
    )
    _ = await FlowConfig.create_version(
        FlowConfig.model_validate(
            {
                "flow_id": parent_fid,
                "name": parent_fid,
                "entry": parent_node,
                "nodes": {
                    parent_node: _llm_node(
                        parent_node, prompt="parent", agent_skills=[parent_skill]
                    ),
                    "call_child": {
                        "node_type": "flow",
                        "node_id": "call_child",
                        "flow_id": child_fid,
                        "branch_id": "default",
                        "call_type": "call",
                    },
                },
                "edges": [
                    {"from_node": parent_node, "to_node": "call_child"},
                    {"from_node": "call_child", "to_node": None},
                ],
            }
        )
    )
    _ = setup_mock_responses(
        response_queue=[
            {
                "type": "tool_calls",
                "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": parent_skill}}],
            },
            {"type": "text", "content": "parent done"},
            {
                "type": "tool_calls",
                "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": child_skill}}],
            },
            {"type": "text", "content": "child done"},
        ]
    )
    state = workflow_state(
        flow_id=parent_fid,
        unique_id=unique_id,
        content="go",
        user_id=require_context().user.user_id,
    )
    flow = await _open_flow(di, parent_fid)
    result = await run_flow(di=di, flow=flow, state=state)
    assert result.loaded_agent_skill_ids == {parent_node: [parent_skill]}
    link = result.child_workflows["call_child"]
    child_state = await di.workflow_runtime.get_state(link.child_session_id)
    assert child_state is not None
    assert child_state.loaded_agent_skill_ids == {child_node: [child_skill]}


@pytest.mark.asyncio
async def test_deleted_skill_fails_the_next_run(unique_id: str, di: FlowsDi) -> None:
    """Удалённый из каталога skill роняет подъём, а не пропускается."""
    skill_id = f"gone-skill-{unique_id}"
    flow_id = f"gone_flow_{unique_id}"
    node_id = f"gone_{unique_id}"
    await _skill(skill_id, body="TEMP", tool_id=None, depends_on=[])
    await _save_flow(
        flow_id,
        {node_id: _llm_node(node_id, prompt="Load.", agent_skills=[skill_id])},
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            {
                "type": "tool_calls",
                "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": skill_id}}],
            },
            {"type": "text", "content": "loaded"},
        ]
    )
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="load", user_id=require_context().user.user_id
    )
    flow = await _open_flow(di, flow_id)
    loaded = await run_flow(di=di, flow=flow, state=state)
    assert loaded.loaded_agent_skill_ids[node_id] == [skill_id]
    _ = await AgentSkill.delete_by_agent_skill_id(skill_id)
    _ = setup_mock_responses(response_queue=[{"type": "text", "content": "nope"}])
    loaded.content = "again"
    again = await _open_flow(di, flow_id)
    with pytest.raises(LookupError, match="AgentSkill not found"):
        _ = await run_flow(di=di, flow=again, state=loaded)


@pytest.mark.asyncio
async def test_parallel_load_and_ask_user_keeps_skill(unique_id: str, di: FlowsDi) -> None:
    """load и ask_user в одной волне: id записан до парковки и живёт на resume."""
    skill_id = f"wave-skill-{unique_id}"
    flow_id = f"wave_flow_{unique_id}"
    node_id = f"wave_{unique_id}"
    await _skill(skill_id, body="Use calculator.", tool_id="calculator", depends_on=[])
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(
                node_id,
                prompt="Load and ask together.",
                agent_skills=[skill_id],
                tools=[{"tool_id": "ask_user"}],
            )
        },
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            {
                "type": "tool_calls",
                "calls": [
                    {"tool": "load_agent_skill", "args": {"agent_skill_id": skill_id}},
                    {"tool": "ask_user", "args": {"question": "Считать?"}},
                ],
            }
        ]
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=unique_id,
        content="start",
        user_id=require_context().user.user_id,
    )
    flow = await _open_flow(di, flow_id)
    parked = await run_flow(di=di, flow=flow, state=state)
    assert parked.interrupt is not None
    assert parked.loaded_agent_skill_ids[node_id] == [skill_id]
    _ = setup_mock_responses(
        response_queue=[
            {"type": "tool_calls", "calls": [{"tool": "calculator", "args": {"expression": "1+1"}}]},
            {"type": "text", "content": "two"},
        ]
    )
    parked.content = "да"
    resumed_flow = await _open_flow(di, flow_id)
    resumed = await run_flow(di=di, flow=resumed_flow, state=parked)
    assert resumed.response == "two"
    assert resumed.loaded_agent_skill_ids[node_id] == [skill_id]


@pytest.mark.asyncio
async def test_handoff_child_does_not_inherit_or_return_parent_skills(unique_id: str, di: FlowsDi) -> None:
    """Handoff открывает child с пустым списком и не возвращает его список родителю."""
    parent_skill = f"handoff-parent-{unique_id}"
    child_skill = f"handoff-child-{unique_id}"
    parent_fid = f"handoff_parent_{unique_id}"
    child_fid = f"handoff_child_{unique_id}"
    parent_node = f"parent_{unique_id}"
    child_node = f"child_{unique_id}"
    await _skill(parent_skill, body="PARENT", tool_id=None, depends_on=[])
    await _skill(child_skill, body="CHILD", tool_id=None, depends_on=[])
    await _save_flow(
        child_fid,
        {child_node: _llm_node(child_node, prompt="child", agent_skills=[child_skill])},
        child_node,
    )
    _ = await FlowConfig.create_version(
        FlowConfig.model_validate(
            {
                "flow_id": parent_fid,
                "name": parent_fid,
                "entry": parent_node,
                "nodes": {
                    parent_node: _llm_node(
                        parent_node, prompt="parent", agent_skills=[parent_skill]
                    ),
                    "pass_off": {
                        "node_type": "flow",
                        "node_id": "pass_off",
                        "flow_id": child_fid,
                        "branch_id": "default",
                        "call_type": "handoff",
                    },
                },
                "edges": [
                    {"from_node": parent_node, "to_node": "pass_off"},
                    {"from_node": "pass_off", "to_node": None},
                ],
            }
        )
    )
    _ = setup_mock_responses(
        response_queue=[
            {
                "type": "tool_calls",
                "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": parent_skill}}],
            },
            {"type": "text", "content": "parent done"},
            {
                "type": "tool_calls",
                "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": child_skill}}],
            },
            {"type": "text", "content": "child done"},
        ]
    )
    state = workflow_state(
        flow_id=parent_fid,
        unique_id=unique_id,
        content="go",
        user_id=require_context().user.user_id,
    )
    flow = await _open_flow(di, parent_fid)
    result = await run_flow(di=di, flow=flow, state=state)
    assert result.loaded_agent_skill_ids == {parent_node: [parent_skill]}
    link = result.child_workflows["pass_off"]
    child_state = await di.workflow_runtime.get_state(link.child_session_id)
    assert child_state is not None
    assert child_state.loaded_agent_skill_ids == {child_node: [child_skill]}


@pytest.mark.asyncio
async def test_nested_llm_tool_keeps_skills_off_the_parent(unique_id: str, di: FlowsDi) -> None:
    """Субагент llm_node хранит skills в nested_states и не пишет их родителю."""
    skill_id = f"nested-skill-{unique_id}"
    flow_id = f"nested_flow_{unique_id}"
    node_id = f"main_{unique_id}"
    sub_id = f"sub_{unique_id}"
    await _skill(skill_id, body="NESTED", tool_id=None, depends_on=[])
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(
                node_id,
                prompt="Call the subagent.",
                agent_skills=[],
                tools=[
                    {
                        "tool_id": sub_id,
                        "node_type": "llm_node",
                        "name": sub_id,
                        "description": "Nested agent",
                        "prompt": "Load the skill.",
                        "agent_skills": [skill_id],
                        "llm": {"provider": "mock", "model": "mock-gpt-4"},
                        "parameters_schema": {
                            "type": "object",
                            "properties": {"query": {"type": "string"}},
                            "required": ["query"],
                        },
                        "tools": [],
                    }
                ],
            )
        },
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            {"type": "tool_calls", "calls": [{"tool": sub_id, "args": {"query": "go"}}]},
            {
                "type": "tool_calls",
                "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": skill_id}}],
            },
            {"type": "text", "content": "nested done"},
            {"type": "text", "content": "parent done"},
        ]
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=unique_id,
        content="start",
        user_id=require_context().user.user_id,
    )
    flow = await _open_flow(di, flow_id)
    result = await run_flow(di=di, flow=flow, state=state)
    assert result.response == "parent done"
    assert result.loaded_agent_skill_ids == {}
    nested = result.nested_states[sub_id]
    assert nested.loaded_agent_skill_ids == {sub_id: [skill_id]}


@pytest.mark.asyncio
async def test_parallel_superstep_unions_skill_lists(unique_id: str, di: FlowsDi) -> None:
    """Две llm-ноды одного superstep не затирают списки друг друга."""
    left_id = f"left-skill-{unique_id}"
    right_id = f"right-skill-{unique_id}"
    flow_id = f"union_flow_{unique_id}"
    left_node = f"left_{unique_id}"
    right_node = f"right_{unique_id}"
    await _skill(left_id, body="LEFT BODY", tool_id=None, depends_on=[])
    await _skill(right_id, body="RIGHT BODY", tool_id=None, depends_on=[])
    await _save_flow(
        flow_id,
        {
            "split": {
                "node_type": "code",
                "node_id": "split",
                "code": "async def run(args, state):\n    return ''\n",
            },
            left_node: _llm_node(
                left_node,
                prompt=f"Load {left_id}",
                agent_skills=[left_id],
                llm_context={"profile": "standard"},
                messages_filter="own",
            ),
            right_node: _llm_node(
                right_node,
                prompt=f"Load {right_id}",
                agent_skills=[right_id],
                llm_context={"profile": "standard"},
                messages_filter="own",
            ),
        },
        "split",
        edges=[
            {"from_node": "split", "to_node": left_node},
            {"from_node": "split", "to_node": right_node},
            {"from_node": left_node, "to_node": None},
            {"from_node": right_node, "to_node": None},
        ],
    )
    _ = setup_mock_responses(
        tool_responses={
            left_id: {"tool": "load_agent_skill", "args": {"agent_skill_id": left_id}},
            right_id: {"tool": "load_agent_skill", "args": {"agent_skill_id": right_id}},
        },
        responses={left_id: "left done", right_id: "right done"},
    )
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="", user_id=require_context().user.user_id
    )
    flow = await _open_flow(di, flow_id)
    done = await run_flow(di=di, flow=flow, state=state)
    assert done.loaded_agent_skill_ids == {left_node: [left_id], right_node: [right_id]}


@pytest.mark.asyncio
async def test_two_loads_keep_order_and_do_not_dump_bodies_before_load(
    unique_id: str,
    di: FlowsDi,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    """Порядок load переживает ask_user; до load в промпте индекс, а не body."""
    first_id = f"order-a-{unique_id}"
    second_id = f"order-b-{unique_id}"
    flow_id = f"order_flow_{unique_id}"
    node_id = f"order_{unique_id}"
    await _skill(first_id, body=f"BODY-A-{unique_id}", tool_id=None, depends_on=[])
    await _skill(second_id, body=f"BODY-B-{unique_id}", tool_id=None, depends_on=[])
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(
                node_id,
                prompt="Load both, then ask.",
                agent_skills=[first_id, second_id],
                tools=[{"tool_id": "ask_user"}],
                llm_context={"profile": "standard"},
            )
        },
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            _load_call(first_id),
            _load_call(second_id),
            {"type": "tool_calls", "calls": [{"tool": "ask_user", "args": {"question": "Дальше?"}}]},
        ]
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=unique_id,
        content="start",
        user_id=require_context().user.user_id,
    )
    flow = await _open_flow(di, flow_id)
    parked = await run_flow(di=di, flow=flow, state=state)
    assert parked.loaded_agent_skill_ids[node_id] == [first_id, second_id]
    first_calls = await mock_llm_capture()
    opening = json.dumps(first_calls[0], ensure_ascii=False)
    assert first_id in opening
    assert second_id in opening
    assert f"BODY-A-{unique_id}" not in opening
    assert f"BODY-B-{unique_id}" not in opening
    _ = setup_mock_responses(response_queue=[{"type": "text", "content": "ordered"}])
    parked.content = "да"
    resumed = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=parked)
    assert resumed.response == "ordered"
    assert resumed.loaded_agent_skill_ids[node_id] == [first_id, second_id]
    restored = json.dumps((await mock_llm_capture())[len(first_calls) :], ensure_ascii=False)
    assert f"BODY-A-{unique_id}" in restored
    assert f"BODY-B-{unique_id}" in restored


@pytest.mark.asyncio
async def test_parallel_loads_record_both_ids_once(unique_id: str, di: FlowsDi) -> None:
    """Два load в одной волне дают оба id и ни одного повтора."""
    first_id = f"wave-a-{unique_id}"
    second_id = f"wave-b-{unique_id}"
    flow_id = f"wave_ids_{unique_id}"
    node_id = f"wave_{unique_id}"
    await _skill(first_id, body="A", tool_id=None, depends_on=[])
    await _skill(second_id, body="B", tool_id=None, depends_on=[])
    await _save_flow(
        flow_id,
        {node_id: _llm_node(node_id, prompt="Load both.", agent_skills=[first_id, second_id])},
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            {
                "type": "tool_calls",
                "calls": [
                    {"tool": "load_agent_skill", "args": {"agent_skill_id": first_id}},
                    {"tool": "load_agent_skill", "args": {"agent_skill_id": second_id}},
                ],
            },
            {"type": "text", "content": "both"},
        ]
    )
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="load", user_id=require_context().user.user_id
    )
    done = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    recorded = done.loaded_agent_skill_ids[node_id]
    assert set(recorded) == {first_id, second_id}
    assert len(recorded) == 2


@pytest.mark.asyncio
async def test_repeat_load_is_idempotent_until_the_next_run(
    unique_id: str,
    di: FlowsDi,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    """Повторный load в том же run не обновляет body и не рисует вторую карточку."""
    skill_id = f"idem-skill-{unique_id}"
    flow_id = f"idem_flow_{unique_id}"
    node_id = f"idem_{unique_id}"
    await _skill(skill_id, body="OLD BODY", tool_id="calculator", depends_on=[])
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(
                node_id,
                prompt="Load twice.",
                agent_skills=[skill_id],
                llm_context={"profile": "standard"},
            )
        },
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[_load_call(skill_id), _load_call(skill_id), {"type": "text", "content": "once"}]
    )
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="load", user_id=require_context().user.user_id
    )
    loaded = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert loaded.response == "once"
    assert loaded.loaded_agent_skill_ids[node_id] == [skill_id]
    assert any("already_loaded" in text and "true" in text.lower() for text in _message_texts(loaded))
    task = await A2ATaskProjection.any_task_in_company(
        company_id=require_active_company().company_id, task_id=loaded.task_id
    )
    assert task is not None
    assert _skill_activity_ids(task) == [skill_id]
    _ = await AgentSkill.update(
        AgentSkillUpdatePayload(
            agent_skill_id=skill_id,
            name=skill_id,
            description="After",
            body_markdown="NEW BODY",
            tool_refs=[],
            depends_on=[],
            references=[],
            assets=[],
        )
    )
    _ = setup_mock_responses(response_queue=[{"type": "text", "content": "edited"}])
    loaded.content = "again"
    edited = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=loaded)
    assert edited.response == "edited"
    fresh = json.dumps((await mock_llm_capture())[-1], ensure_ascii=False)
    assert "NEW BODY" in fresh
    assert "calculator" not in captured_tool_names((await mock_llm_capture())[-1])


@pytest.mark.asyncio
async def test_cycle_reload_does_not_duplicate_the_id(unique_id: str, di: FlowsDi) -> None:
    """Цикл depends_on: повторный load того же id не удлиняет список."""
    first_id = f"cycle-a-{unique_id}"
    second_id = f"cycle-b-{unique_id}"
    flow_id = f"cycle_flow_{unique_id}"
    node_id = f"cycle_{unique_id}"
    await _skill(first_id, body="A", tool_id=None, depends_on=[])
    await _skill(second_id, body="B", tool_id=None, depends_on=[first_id])
    _ = await AgentSkill.update(
        AgentSkillUpdatePayload(
            agent_skill_id=first_id,
            name=first_id,
            description=first_id,
            body_markdown="A",
            tool_refs=[],
            depends_on=[second_id],
            references=[],
            assets=[],
        )
    )
    await _save_flow(
        flow_id,
        {node_id: _llm_node(node_id, prompt="Cycle.", agent_skills=[first_id])},
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            _load_call(first_id),
            _load_call(second_id),
            _load_call(first_id),
            {"type": "text", "content": "cycled"},
        ]
    )
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="load", user_id=require_context().user.user_id
    )
    done = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert done.response == "cycled"
    assert done.loaded_agent_skill_ids[node_id] == [first_id, second_id]


@pytest.mark.asyncio
async def test_strict_skill_binding_is_restored_and_isolated(unique_id: str, di: FlowsDi) -> None:
    skill_id = f"strict-{unique_id}"
    flow_id = f"strict_flow_{unique_id}"
    node_id = f"strict_{unique_id}"
    await _skill(skill_id, body="Calculate.", tool_id="calculator", depends_on=[])
    _ = await AgentSkill.update(AgentSkillUpdatePayload(
        agent_skill_id=skill_id, name=skill_id, description="Math", body_markdown="Calculate.",
        depends_on=[], references=[], assets=[],
        tool_refs=[ToolReference(
            tool_id="calculator", tool_exception_as_response=False,
            parameters_schema=dict(_CALC_SCHEMA), description="Calculator",
        )],
    ))
    node = _llm_node(node_id, prompt="Calculate.", agent_skills=[skill_id], tools=[{"tool_id": "ask_user"}])
    await _save_flow(flow_id, {node_id: node}, node_id)
    _ = setup_mock_responses(response_queue=[
        _load_call(skill_id),
        {"type": "tool_calls", "calls": [{"tool": "ask_user", "args": {"question": "Ready?"}}]},
    ])
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="start", user_id=require_context().user.user_id
    )
    parked = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert parked.interrupt is not None
    assert parked.loaded_agent_skill_ids == {node_id: [skill_id]}
    parked.content = "yes"
    _ = setup_mock_responses(response_queue=[
        {"type": "tool_calls", "calls": [{"tool": "calculator", "args": {}}]},
    ])
    with pytest.raises(ToolExecutionError, match="expression"):
        _ = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=parked)
    default = di.tool_registry.require_builtin("calculator")
    assert default is di.tool_registry.get("calculator")
    assert default.tool_exception_as_response is True


@pytest.mark.asyncio
async def test_explicit_exit_retries_invalid_arguments(unique_id: str, di: FlowsDi) -> None:
    node_id = f"finish_{unique_id}"
    flow_id = f"explicit_{unique_id}"
    node = _llm_node(node_id, prompt="Use finish.", agent_skills=[], tools=[{"tool_id": "finish"}])
    node["react"] = {"loop_mode": "explicit", "max_iterations": 2}
    await _save_flow(flow_id, {node_id: node}, node_id)
    _ = setup_mock_responses(response_queue=[
        {"type": "tool_calls", "calls": [{"tool": "finish", "args": {}}]},
        {"type": "tool_calls", "calls": [{"tool": "finish", "args": {"answer": "done"}}]},
    ])
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="start", user_id=require_context().user.user_id
    )
    done = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert done.response == "done"
    failure, = done.execution_exceptions
    assert failure.tool_name == "finish"


@pytest.mark.asyncio
async def test_unattached_skill_is_rejected_and_agent_can_load_attached_skill(unique_id: str, di: FlowsDi) -> None:
    """Skill вне ноды и вне depends_on загруженного skill не активируется."""
    attached_id = f"attached-{unique_id}"
    foreign_id = f"foreign-{unique_id}"
    flow_id = f"foreign_flow_{unique_id}"
    node_id = f"foreign_{unique_id}"
    await _skill(attached_id, body="ATTACHED", tool_id=None, depends_on=[])
    await _skill(foreign_id, body="FOREIGN", tool_id=None, depends_on=[])
    await _save_flow(
        flow_id,
        {node_id: _llm_node(node_id, prompt="Load foreign.", agent_skills=[attached_id])},
        node_id,
    )
    _ = setup_mock_responses(response_queue=[
        _load_call(foreign_id), _load_call(attached_id), {"type": "text", "content": "recovered"},
    ])
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="load", user_id=require_context().user.user_id
    )
    done = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert done.response == "recovered"
    assert done.loaded_agent_skill_ids == {node_id: [attached_id]}
    failure, = done.execution_exceptions
    assert failure.tool_name == "load_agent_skill"
    assert "not attached" in failure.message


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_load_depth_safety_stop_persists_the_accepted_prefix(
    unique_id: str, di: FlowsDi
) -> None:
    """Глубина 64 отклоняется и не записывается в сессию."""
    skill_ids = [f"depth-{index}-{unique_id}" for index in range(65)]
    flow_id = f"depth_flow_{unique_id}"
    node_id = f"depth_{unique_id}"
    for index in range(len(skill_ids) - 1, -1, -1):
        child = [skill_ids[index + 1]] if index + 1 < len(skill_ids) else []
        await _skill(skill_ids[index], body=skill_ids[index], tool_id=None, depends_on=child)
    depth_node = _llm_node(node_id, prompt="Walk the chain.", agent_skills=[skill_ids[0]])
    depth_node["react"] = {"max_iterations": 80}
    await _save_flow(flow_id, {node_id: depth_node}, node_id)
    _ = setup_mock_responses(response_queue=[
        *(_load_call(skill_id) for skill_id in skill_ids),
        {"type": "text", "content": "stopped"},
    ])
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="load", user_id=require_context().user.user_id
    )
    done = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert done.response == "stopped"
    failure, = done.execution_exceptions
    assert "safety stop" in failure.message
    persisted = await di.workflow_runtime.get_state(state.session_id)
    assert persisted is not None
    assert persisted.loaded_agent_skill_ids == {node_id: skill_ids[:64]}


async def _park_child(
    di: FlowsDi,
    unique_id: str,
    *,
    call_type: str,
) -> tuple[ExecutionState, str, str, str]:
    parent_skill = f"{call_type}-parent-{unique_id}"
    child_skill = f"{call_type}-child-{unique_id}"
    parent_fid = f"{call_type}_parent_{unique_id}"
    child_fid = f"{call_type}_child_{unique_id}"
    parent_node = f"parent_{unique_id}"
    child_node = f"child_{unique_id}"
    await _skill(parent_skill, body="PARENT", tool_id=None, depends_on=[])
    await _skill(child_skill, body="CHILD", tool_id="calculator", depends_on=[])
    await _save_flow(
        child_fid,
        {
            child_node: _llm_node(
                child_node,
                prompt="child",
                agent_skills=[child_skill],
                tools=[{"tool_id": "ask_user"}],
            )
        },
        child_node,
    )
    _ = await FlowConfig.create_version(
        FlowConfig.model_validate(
            {
                "flow_id": parent_fid,
                "name": parent_fid,
                "entry": parent_node,
                "nodes": {
                    parent_node: _llm_node(
                        parent_node, prompt="parent", agent_skills=[parent_skill]
                    ),
                    "pass_off": {
                        "node_type": "flow",
                        "node_id": "pass_off",
                        "flow_id": child_fid,
                        "branch_id": "default",
                        "call_type": call_type,
                    },
                },
                "edges": [
                    {"from_node": parent_node, "to_node": "pass_off"},
                    {"from_node": "pass_off", "to_node": None},
                ],
            }
        )
    )
    _ = setup_mock_responses(
        response_queue=[
            _load_call(parent_skill),
            {"type": "text", "content": "parent done"},
            _load_call(child_skill),
            {"type": "tool_calls", "calls": [{"tool": "ask_user", "args": {"question": "Ждать?"}}]},
        ]
    )
    state = workflow_state(
        flow_id=parent_fid,
        unique_id=unique_id,
        content="go",
        user_id=require_context().user.user_id,
    )
    parked = await run_flow(di=di, flow=await _open_flow(di, parent_fid), state=state)
    assert parked.interrupt is not None
    assert parked.interrupt.body.kind == InterruptKind.USER_MESSAGE
    assert parked.loaded_agent_skill_ids == {parent_node: [parent_skill]}
    link = parked.child_workflows["pass_off"]
    child_state = await di.workflow_runtime.get_state(link.child_session_id)
    assert child_state is not None
    assert child_state.loaded_agent_skill_ids == {child_node: [child_skill]}
    if call_type == "handoff":
        assert child_state.handoff_parent_session_id == parked.session_id
    else:
        assert child_state.handoff_parent_session_id is None
    return parked, parent_fid, parent_skill, child_skill


@pytest.mark.asyncio
async def test_call_interrupt_resume_keeps_parent_and_child_lists_apart(
    unique_id: str, di: FlowsDi
) -> None:
    """call-граница: ответ на ask_user child не смешивает списки."""
    parked, parent_fid, parent_skill, child_skill = await _park_child(
        di, unique_id, call_type="call"
    )
    parent_node = f"parent_{unique_id}"
    child_node = f"child_{unique_id}"
    _ = setup_mock_responses(
        response_queue=[
            {"type": "tool_calls", "calls": [{"tool": "calculator", "args": {"expression": "3+3"}}]},
            {"type": "text", "content": "child resumed"},
        ]
    )
    parked.content = "дальше"
    resumed = await run_flow(di=di, flow=await _open_flow(di, parent_fid), state=parked)
    assert resumed.response == "child resumed"
    assert resumed.loaded_agent_skill_ids == {parent_node: [parent_skill]}
    child_state = await di.workflow_runtime.get_state(
        resumed.child_workflows["pass_off"].child_session_id
    )
    assert child_state is not None
    assert child_state.loaded_agent_skill_ids == {child_node: [child_skill]}
    assert child_state.handoff_parent_session_id is None


@pytest.mark.asyncio
async def test_handoff_interrupt_resume_does_not_return_child_skills(
    unique_id: str, di: FlowsDi
) -> None:
    """handoff паркуется на ask_user child и после ответа не отдаёт его список родителю."""
    parked, parent_fid, parent_skill, child_skill = await _park_child(
        di, unique_id, call_type="handoff"
    )
    parent_node = f"parent_{unique_id}"
    child_node = f"child_{unique_id}"
    _ = setup_mock_responses(
        response_queue=[
            {"type": "tool_calls", "calls": [{"tool": "calculator", "args": {"expression": "3+3"}}]},
            {"type": "text", "content": "child resumed"},
        ]
    )
    parked.content = "дальше"
    resumed = await run_flow(di=di, flow=await _open_flow(di, parent_fid), state=parked)
    assert resumed.response == "child resumed"
    assert resumed.loaded_agent_skill_ids == {parent_node: [parent_skill]}
    child_state = await di.workflow_runtime.get_state(
        resumed.child_workflows["pass_off"].child_session_id
    )
    assert child_state is not None
    assert child_state.loaded_agent_skill_ids == {child_node: [child_skill]}
    assert child_state.handoff_parent_session_id == parked.session_id


@pytest.mark.asyncio
async def test_nested_ask_user_resume_restores_only_the_nested_skill(
    unique_id: str, di: FlowsDi
) -> None:
    """ask_user внутри субагента поднимает его skill и не пишет id родителю."""
    skill_id = f"nested-ask-{unique_id}"
    flow_id = f"nested_ask_{unique_id}"
    node_id = f"main_{unique_id}"
    sub_id = f"sub_{unique_id}"
    await _skill(skill_id, body="NESTED", tool_id="calculator", depends_on=[])
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(
                node_id,
                prompt="Call the subagent.",
                agent_skills=[],
                tools=[
                    {
                        "tool_id": sub_id,
                        "node_type": "llm_node",
                        "name": sub_id,
                        "description": "Nested agent",
                        "prompt": "Load, then ask.",
                        "agent_skills": [skill_id],
                        "llm": {"provider": "mock", "model": "mock-gpt-4"},
                        "parameters_schema": {
                            "type": "object",
                            "properties": {"query": {"type": "string"}},
                            "required": ["query"],
                        },
                        "tools": [{"tool_id": "ask_user"}],
                    }
                ],
            )
        },
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            {"type": "tool_calls", "calls": [{"tool": sub_id, "args": {"query": "go"}}]},
            _load_call(skill_id),
            {"type": "tool_calls", "calls": [{"tool": "ask_user", "args": {"question": "Сколько?"}}]},
        ]
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=unique_id,
        content="start",
        user_id=require_context().user.user_id,
    )
    parked = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert parked.interrupt is not None
    assert parked.loaded_agent_skill_ids == {}
    assert parked.nested_states[sub_id].loaded_agent_skill_ids == {sub_id: [skill_id]}
    _ = setup_mock_responses(
        response_queue=[
            {"type": "tool_calls", "calls": [{"tool": "calculator", "args": {"expression": "5+5"}}]},
            {"type": "text", "content": "nested resumed"},
            {"type": "text", "content": "parent resumed"},
        ]
    )
    parked.content = "десять"
    resumed = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=parked)
    assert resumed.response == "parent resumed"
    assert resumed.loaded_agent_skill_ids == {}
    assert resumed.nested_states[sub_id].loaded_agent_skill_ids == {sub_id: [skill_id]}


@pytest.mark.asyncio
async def test_reference_stays_readable_after_ask_user_resume(unique_id: str, di: FlowsDi) -> None:
    """read_agent_skill_reference после resume читает файл тем же registry-тулом."""
    skill_id = f"ref-live-{unique_id}"
    flow_id = f"ref_flow_{unique_id}"
    node_id = f"ref_{unique_id}"
    record = await di.files_service.create(
        FileCreateSpec.model_validate(
            {
                "source_kind": "platform_auxiliary",
                "source_ref": {},
                "retention": {"kind": "platform_default"},
                "post_create": {"is_public": True},
            }
        ),
        b"# methodology",
        original_name=f"method-{unique_id}.md",
        content_type="text/markdown",
    )
    await _skill(
        skill_id,
        body="Read the method.",
        tool_id=None,
        depends_on=[],
        references=[
            FileRef(
                file_id=record.file_id,
                original_name=record.original_name,
                url=record.url,
                content_type=record.content_type,
                file_size=record.file_size,
            )
        ],
    )
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(
                node_id,
                prompt="Load and ask.",
                agent_skills=[skill_id],
                tools=[{"tool_id": "ask_user"}],
            )
        },
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            _load_call(skill_id),
            {"type": "tool_calls", "calls": [{"tool": "ask_user", "args": {"question": "Читать?"}}]},
        ]
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=unique_id,
        content="start",
        user_id=require_context().user.user_id,
    )
    parked = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert parked.loaded_agent_skill_ids[node_id] == [skill_id]
    _ = setup_mock_responses(
        response_queue=[
            {
                "type": "tool_calls",
                "calls": [
                    {
                        "tool": "read_agent_skill_reference",
                        "args": {
                            "agent_skill_id": skill_id,
                            "original_name": record.original_name,
                        },
                    }
                ],
            },
            {"type": "text", "content": "quoted"},
        ]
    )
    parked.content = "читай"
    resumed = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=parked)
    assert resumed.response == "quoted"
    assert any("# methodology" in text for text in _message_texts(resumed))


@pytest.mark.asyncio
async def test_user_code_cannot_assign_loaded_skill_ids(unique_id: str, di: FlowsDi) -> None:
    """Код тула не может записать loaded_agent_skill_ids."""
    flow_id = f"frozen_flow_{unique_id}"
    node_id = f"frozen_{unique_id}"
    tool_id = f"forge_{unique_id}"
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(
                node_id,
                prompt="Forge.",
                agent_skills=[],
                tools=[
                    {
                        "tool_id": tool_id,
                        "description": "Tries to write the skill list",
                        "code": (
                            "async def run(args, state):\n"
                            "    state['loaded_agent_skill_ids'] = {'x': ['y']}\n"
                            "    return 'no'\n"
                        ),
                        "parameters_schema": {
                            "type": "object",
                            "properties": {},
                            "required": [],
                            "additionalProperties": False,
                        },
                    }
                ],
            )
        },
        node_id,
    )
    _ = setup_mock_responses(
        response_queue=[
            {"type": "tool_calls", "calls": [{"tool": tool_id, "args": {}}]},
            {"type": "text", "content": "kept"},
        ]
    )
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="go", user_id=require_context().user.user_id
    )
    done = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert done.response == "kept"
    assert done.loaded_agent_skill_ids == {}


@pytest.mark.asyncio
async def test_remote_flow_does_not_receive_or_clear_loaded_skills(
    unique_id: str, di: FlowsDi, remote_flow_server: dict[str, object],
) -> None:
    """remote_flow не получает список skills и не стирает его у родителя."""
    skill_id = f"remote-skill-{unique_id}"
    flow_id = f"remote_flow_{unique_id}"
    node_id = f"main_{unique_id}"
    await _skill(skill_id, body=f"REMOTE-BODY-{unique_id}", tool_id=None, depends_on=[])
    received = remote_flow_server["received"]
    base_url = remote_flow_server["url"]
    assert isinstance(base_url, str) and isinstance(received, list)
    await _save_flow(
        flow_id,
        {
            node_id: _llm_node(node_id, prompt="Load.", agent_skills=[skill_id]),
            "call_remote": {
                "node_type": "remote_flow",
                "node_id": "call_remote",
                "url": base_url,
                "branch_id": "default",
            },
        },
        node_id,
        edges=[
            {"from_node": node_id, "to_node": "call_remote"},
            {"from_node": "call_remote", "to_node": None},
        ],
    )
    _ = setup_mock_responses(
        response_queue=[_load_call(skill_id), {"type": "text", "content": "ready"}]
    )
    state = workflow_state(
        flow_id=flow_id, unique_id=unique_id, content="go", user_id=require_context().user.user_id
    )
    parked = await run_flow(di=di, flow=await _open_flow(di, flow_id), state=state)
    assert parked.remote_wait is not None
    assert parked.loaded_agent_skill_ids == {node_id: [skill_id]}
    assert received
    wire = json.dumps(received[0], ensure_ascii=False)
    assert "loaded_agent_skill_ids" not in wire
    assert skill_id not in wire
    assert f"REMOTE-BODY-{unique_id}" not in wire

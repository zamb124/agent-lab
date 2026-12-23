"""Жёсткий runtime-контур Agent Skills: MockLLM + реальный ToolRegistry/builtins."""

from __future__ import annotations

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.agent_skill import AgentSkill, AgentSkillUpdatePayload
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.runtime.agent_skill_runtime import (
    AgentSkillRuntimeHost,
    agent_skill_runtime_host_scope,
)
from apps.flows.src.runtime.nodes import LlmNode
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from core.files.create_spec import FileCreateSpec
from core.files.file_ref import FileRef
from core.types import JsonObject
from tests.flows.agent_skills_harness import (
    call_skill_tool,
    company_scope,
    consume_runner,
    load_skill,
    mock_load_skill_then_calculator,
    skill_execution,
)
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.fixtures.nodes import runtime_node
from tests.flows.fixtures.state import workflow_state
from tests.flows.fixtures.tools import captured_tool_names

_EMPTY_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}

_CALC_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {
        "expression": {"type": "string"},
    },
    "required": ["expression"],
    "additionalProperties": False,
}


async def _calculator_skill(skill_id: str, description: str, body: str) -> None:
    _ = await AgentSkill.create(AgentSkill(
        agent_skill_id=skill_id, name=skill_id, description=description, body_markdown=body,
        tool_refs=[ToolReference(tool_id="calculator", description="calc", parameters_schema=dict(_CALC_SCHEMA))],
    ))


def _skill_config(
    unique_id: str, skills: list[str], *, name: str = "Skill runner", prompt: str = "Load the skill then calculate.",
) -> NodeConfig:
    return NodeConfig(
        node_id=f"node_{unique_id}", node_type=NodeType.LLM_NODE, name=name, description="",
        prompt=prompt, tools=[], agent_skills=skills, llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
    )


def _skill_node(di: FlowsDi, config: NodeConfig) -> LlmNode:
    return runtime_node(di, LlmNode, config.node_id, config.model_dump(mode="json", exclude={"node_type"}))


def _tool_names(runner: LlmNodeRunner) -> set[str]:
    return {tool.name for tool in runner.tools}


@pytest.mark.asyncio
async def test_llm_runner_load_skill_unlocks_and_runs_calculator(
    mock_llm_with_queue,
    unique_id: str,
    di: FlowsDi,
) -> None:
    skill_id = f"calc-skill-{unique_id}"
    flow_id = f"skill_flow_{unique_id}"
    async with skill_execution(di, unique_id, flow_id=flow_id, content="compute") as state:
        await _calculator_skill(skill_id, "Unlock calculator for math tasks", "## Math\n\nUse calculator after load.")
        mock_llm_with_queue(
            mock_load_skill_then_calculator(
                agent_skill_id=skill_id,
                expression="2+2",
                final_text="four",
            )
        )
        node_config = _skill_config(unique_id, [skill_id])
        await ensure_workflow_started(di=di, state=state, flow_id=flow_id, branch_id=state.branch_id)
        node = _skill_node(di, node_config)
        runner = await node.get_runner(state)
        assert "load_agent_skill" in _tool_names(runner)
        assert "calculator" not in _tool_names(runner)

        await consume_runner(runner, state, content="compute")

        assert "calculator" in _tool_names(runner)
        host = runner.agent_skill_host
        assert host is not None
        assert any(
            block.stable_key == f"agent_skills.body.{skill_id}" for block in host.context_blocks
        )
        tool_messages = [msg for msg in state.messages if getattr(msg, "role", None) is not None]
        joined = " ".join(
            str(part.root.text)
            for msg in tool_messages
            for part in getattr(msg, "parts", [])
            if hasattr(part, "root") and hasattr(part.root, "text")
        )
        assert "4" in joined or "four" in joined.lower() or state.response


@pytest.mark.asyncio
async def test_loaded_skill_stays_on_the_next_run(
    mock_llm_with_queue,
    unique_id: str,
    di: FlowsDi,
) -> None:
    """Новый экземпляр ноды поднимает tools из loaded_agent_skill_ids без повторного load."""
    skill_id = f"keep-skill-{unique_id}"
    flow_id = f"skill_keep_{unique_id}"
    async with skill_execution(di, unique_id, flow_id=flow_id, content="compute") as state:
        await _calculator_skill(skill_id, "Unlock calculator for the next run", "## Math\n\nUse calculator.")
        mock_llm_with_queue(
            mock_load_skill_then_calculator(
                agent_skill_id=skill_id,
                expression="2+2",
                final_text="four",
            )
        )
        node_config = _skill_config(unique_id, [skill_id])
        await ensure_workflow_started(di=di, state=state, flow_id=flow_id, branch_id=state.branch_id)

        first = _skill_node(di, node_config)

        first_runner = await first.get_runner(state)
        reference_tool = next(tool for tool in first_runner.tools if tool.name == "read_agent_skill_reference")
        assert reference_tool is di.tool_registry.get("read_agent_skill_reference")
        await consume_runner(first_runner, state, content="compute")
        assert state.loaded_agent_skill_ids[node_config.node_id] == [skill_id]

        mock_llm_with_queue(
            [
                {
                    "type": "tool_calls",
                    "calls": [{"tool": "calculator", "args": {"expression": "3+3"}}],
                },
                {"type": "text", "content": "six"},
            ]
        )
        second = _skill_node(di, node_config)
        second_runner = await second.get_runner(state)
        assert "calculator" not in _tool_names(second_runner)
        await consume_runner(second_runner, state, content="again")
        assert "calculator" in _tool_names(second_runner)
        host = second_runner.agent_skill_host
        assert host is not None
        assert any(
            block.stable_key == f"agent_skills.body.{skill_id}" and "Use calculator." in block.content
            for block in host.context_blocks
        )
        assert state.response == "six"


@pytest.mark.asyncio
async def test_llm_runner_rebuilds_tools_schema_after_skill_load(
    mock_llm_with_queue,
    mock_llm_capture,
    unique_id: str,
    di: FlowsDi,
) -> None:
    """Doctrine: call[0] без unlocked tool, call[1] с ним после load_agent_skill."""
    skill_id = f"schema-skill-{unique_id}"
    flow_id = f"skill_schema_{unique_id}"
    async with skill_execution(di, unique_id, flow_id=flow_id, content="compute") as state:
        await _calculator_skill(skill_id, "Unlock calculator for schema rebuild doctrine", "## Math\n\nUse calculator after load.")
        mock_llm_with_queue(
            mock_load_skill_then_calculator(
                agent_skill_id=skill_id,
                expression="2+2",
                final_text="four",
            )
        )
        node_config = _skill_config(unique_id, [skill_id], name="Skill schema rebuild")
        await ensure_workflow_started(di=di, state=state, flow_id=flow_id, branch_id=state.branch_id)
        node = _skill_node(di, node_config)
        runner = await node.get_runner(state)
        await consume_runner(runner, state, content="compute")

        calls = await mock_llm_capture()
        assert len(calls) >= 2
        first_tools = captured_tool_names(calls[0])
        second_tools = captured_tool_names(calls[1])
        assert "load_agent_skill" in first_tools
        assert "calculator" not in first_tools
        assert "calculator" in second_tools


@pytest.mark.asyncio
async def test_no_agent_skills_does_not_inject_meta_tools(
    di: FlowsDi,
    unique_id: str,
) -> None:
    flow_id = f"noskill_{unique_id}"
    node_config = _skill_config(unique_id, [], name="No skills", prompt="Hi")
    state = workflow_state(flow_id=flow_id, unique_id=unique_id, content="run")
    await ensure_workflow_started(di=di, state=state, flow_id=flow_id, branch_id=state.branch_id)
    node = _skill_node(di, node_config)
    tools = await node.get_tools(state)
    names = {tool.name for tool in tools}
    assert "load_agent_skill" not in names
    assert "read_agent_skill_reference" not in names


@pytest.mark.asyncio
async def test_load_agent_skill_without_host_raises(unique_id: str, di) -> None:
    async with skill_execution(di, unique_id) as state:
        with pytest.raises(RuntimeError, match="AgentSkillRuntimeHost is not active"):
            await load_skill(di, state, "document-workspace")


@pytest.mark.asyncio
async def test_depends_on_merge_unlocks_child_tool(
    mock_llm_with_queue,
    unique_id: str,
    di: FlowsDi,
) -> None:
    parent_id = f"parent-{unique_id}"
    child_id = f"child-{unique_id}"
    flow_id = f"dep_flow_{unique_id}"
    async with skill_execution(di, unique_id, flow_id=flow_id) as state:
        await _calculator_skill(child_id, "Child skill with calculator", "Child body")
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=parent_id,
                name=parent_id,
                description="Parent skill",
                body_markdown="Parent body",
                depends_on=[child_id],
            )
        )
        mock_llm_with_queue(
            [
                {
                    "type": "tool_calls",
                    "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": parent_id}}],
                },
                {
                    "type": "tool_calls",
                    "calls": [{"tool": "load_agent_skill", "args": {"agent_skill_id": child_id}}],
                },
                {"type": "text", "content": "loaded"},
            ]
        )
        node_config = _skill_config(unique_id, [parent_id], name="Depends", prompt="Load parent then child.")
        await ensure_workflow_started(di=di, state=state, flow_id=flow_id, branch_id=state.branch_id)
        node = _skill_node(di, node_config)
        runner = await node.get_runner(state)
        await consume_runner(runner, state)
        assert "calculator" in _tool_names(runner)
        host = runner.agent_skill_host
        assert host is not None
        assert host.loaded_depths[parent_id] == 0
        assert host.loaded_depths[child_id] == 1


@pytest.mark.asyncio
async def test_live_catalog_update_seen_on_next_load(
    di: FlowsDi,
    unique_id: str,
) -> None:
    skill_id = f"live-skill-{unique_id}"
    async with skill_execution(di, unique_id, flow_id=f"live_{unique_id}") as state:
        await _calculator_skill(skill_id, "Old description for live skill", "## Old body")
        host = AgentSkillRuntimeHost(
            attached_ids=frozenset({skill_id}),
            index_entries=tuple(await AgentSkill.resolve_index([skill_id])),
        )
        with agent_skill_runtime_host_scope(host):
            first = await load_skill(di, state, skill_id)
            assert first["tools_unlocked"] == ["calculator"]
            assert any("Old body" in b.content for b in host.context_blocks)

        await AgentSkill.update(
            AgentSkillUpdatePayload(
                agent_skill_id=skill_id,
                name=skill_id,
                description="New description for live skill",
                body_markdown="## New body after update",
                tool_refs=[
                    ToolReference(
                        tool_id="finish",
                        description="finish",
                        parameters_schema=dict(_EMPTY_SCHEMA),
                    )
                ],
                depends_on=[],
                references=[],
                assets=[],
            ),
        )
        host2 = AgentSkillRuntimeHost(
            attached_ids=frozenset({skill_id}),
            index_entries=tuple(await AgentSkill.resolve_index([skill_id])),
        )
        with agent_skill_runtime_host_scope(host2):
            second = await load_skill(di, state, skill_id)
            assert second["tools_unlocked"] == ["finish"]
            assert any("New body after update" in b.content for b in host2.context_blocks)


@pytest.mark.asyncio
async def test_company_isolation_skills(di, unique_id: str) -> None:
    skill_id = f"iso-skill-{unique_id}"
    company_a = f"company_a_{unique_id}"
    company_b = f"company_b_{unique_id}"
    async with company_scope(company_a, unique_id, di=di):
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=skill_id,
                name=skill_id,
                description="Skill only in company A",
                body_markdown="Body A",
            )
        )
        loaded = await AgentSkill.require_by_agent_skill_id(skill_id)
        assert loaded.agent_skill_id == skill_id
    async with company_scope(company_b, f"b{unique_id}", di=di):
        with pytest.raises(LookupError, match="not found"):
            await AgentSkill.require_by_agent_skill_id(skill_id)


@pytest.mark.asyncio
async def test_read_reference_requires_loaded_skill(di, unique_id: str) -> None:
    skill_id = f"ref-skill-{unique_id}"
    async with skill_execution(di, unique_id, flow_id=f"ref_{unique_id}") as state:
        record = await di.files_service.create(
            FileCreateSpec.model_validate(
                {
                    "source_kind": "platform_auxiliary",
                    "source_ref": {},
                    "retention": {"kind": "platform_default"},
                    "post_create": {"is_public": True},
                }
            ),
            b"# ref",
            original_name=f"ref-{unique_id}.md",
            content_type="text/markdown",
        )
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=skill_id,
                name=skill_id,
                description="Skill with reference",
                body_markdown="Body",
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
        )
        host = AgentSkillRuntimeHost(
            attached_ids=frozenset({skill_id}),
            index_entries=tuple(await AgentSkill.resolve_index([skill_id])),
        )
        with agent_skill_runtime_host_scope(host):
            with pytest.raises(ValueError, match="not loaded"):
                await call_skill_tool(
                di, "read_agent_skill_reference",
                    {"agent_skill_id": skill_id, "file_id": record.file_id},
                    state,
                )
            await load_skill(di, state, skill_id)
            by_id = await call_skill_tool(
                di, "read_agent_skill_reference",
                {"agent_skill_id": skill_id, "file_id": record.file_id},
                state,
            )
            assert by_id["content"] == "# ref"
            by_name = await call_skill_tool(
                di, "read_agent_skill_reference",
                {
                    "agent_skill_id": skill_id,
                    "original_name": record.original_name,
                },
                state,
            )
            assert by_name["content"] == "# ref"

# -*- coding: utf-8 -*-
"""Strict-цепь reflect-tool: agent_memory ресурс → networkle_memory_reflect в tools ноды.

MockLLM задаёт только ответ на финальный запрос Networkle.
(1) банк с reflect_enabled по умолчанию обязан дать tool в ноде;
(2) reflect_enabled=false обязан убрать tool;
(3) нода без memory-ресурса tool не получает;
(4) tool исполняется против реального NETWORKLE и доходит до reflect endpoint.
"""

from __future__ import annotations

import pytest

from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.models.resource import ResourceReference
from apps.flows.src.runtime.nodes import LlmNode
from core.types import require_json_object
from tests.flows.agent_skills_harness import company_scope
from tests.flows.fixtures.nodes import configured_node
from tests.flows.fixtures.state import workflow_state
from tests.networkle.memory_prompt import (
    CaptureModel,
    QueueModel,
    all_messages_text,
    queue_response,
    reflect_response,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


def _config_with_memory(unique_id: str, namespace: str, *, reflect_enabled: bool | None) -> NodeConfig:
    memory_config: dict[str, object] = {"namespace": namespace}
    if reflect_enabled is not None:
        memory_config["reflect_enabled"] = reflect_enabled
    return NodeConfig(
        node_id=f"node_{unique_id}",
        node_type=NodeType.LLM_NODE,
        name="Reflect runner",
        description="",
        prompt="Answer shortly.",
        tools=[],
        llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
        resources={
            "memory": ResourceReference.model_validate({
                "resource_type": "agent_memory",
                "config": memory_config,
            }),
        },
    )


@pytest.mark.real_taskiq
@pytest.mark.no_test_doubles(allow_mock_llm=True)
@pytest.mark.usefixtures("networkle_service")
async def test_reflect_tool_injected_by_default_removed_when_disabled(
    mock_llm_redis: QueueModel,
    mock_llm_capture: CaptureModel,
    unique_id: str,
    di,
    networkle_di,
) -> None:
    company_id = "system"
    flow_id = f"reflect_flow_{unique_id}"
    namespace = f"reflect-mem-{unique_id}"

    async with company_scope(company_id, unique_id, di=di) as actor:
        _ = await networkle_di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )
        state = workflow_state(flow_id=flow_id, unique_id=unique_id, user_id=actor.user_id, content="привет")

        # (1) дефолт: reflect_enabled не задан — tool обязан быть
        node_default = configured_node(di, LlmNode, _config_with_memory(unique_id, namespace, reflect_enabled=None))
        tools_default = await node_default.get_tools(state)
        names_default = {tool.name for tool in tools_default}
        assert "networkle_memory_reflect" in names_default, (
            f"networkle_memory_reflect отсутствует при дефолтном reflect_enabled; tools={sorted(names_default)}"
        )

        # (2) reflect_enabled=false — tool обязан исчезнуть
        node_off = configured_node(di, LlmNode, _config_with_memory(unique_id, namespace, reflect_enabled=False))
        tools_off = await node_off.get_tools(state)
        names_off = {tool.name for tool in tools_off}
        assert "networkle_memory_reflect" not in names_off, (
            f"networkle_memory_reflect НЕ исчез при reflect_enabled=false; tools={sorted(names_off)}"
        )

        # (3) нода без memory-ресурса — tool отсутствует
        bare_config = NodeConfig(
            node_id=f"bare_{unique_id}",
            node_type=NodeType.LLM_NODE,
            name="Bare",
            description="",
            prompt="Answer.",
            tools=[],
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
        )
        node_bare = configured_node(di, LlmNode, bare_config)
        tools_bare = await node_bare.get_tools(state)
        names_bare = {tool.name for tool in tools_bare}
        assert "networkle_memory_reflect" not in names_bare, (
            f"networkle_memory_reflect протёк в ноду без memory-ресурса; tools={sorted(names_bare)}"
        )

        query = f"Что известно о регламенте {unique_id}?"
        answer = f"В банке {unique_id} нет сведений."
        await queue_response(mock_llm_redis, reflect_response(answer, [], confidence=0.0, insufficient=True))
        tool = next(t for t in tools_default if t.name == "networkle_memory_reflect")
        result = require_json_object(await tool.run({"namespace": namespace, "query": query}, state))
        assert result["namespace"] == namespace
        assert result["answer"] == answer
        assert result["insufficient_evidence"] is True
        assert result["citations"] == []
        assert result["retrieved_count"] == 0
        calls = await mock_llm_capture()
        assert len(calls) == 1
        assert query in all_messages_text(dict(calls[0])).splitlines()


@pytest.mark.no_test_doubles
async def test_read_only_publication_does_not_enable_reflect(di) -> None:
    config = NodeConfig(
        node_id="published_memory",
        node_type=NodeType.LLM_NODE,
        name="Published memory",
        prompt="Answer.",
        tools=[],
        resources={
            "knowledge": ResourceReference.model_validate({
                "resource_type": "agent_memory",
                "config": {"publication_id": "handbook", "revision": 1},
            }),
        },
    )
    node = configured_node(di, LlmNode, config)
    assert "networkle_memory_reflect" not in {tool.name for tool in await node.get_tools()}

# -*- coding: utf-8 -*-
"""Strict-цепь reflect-tool: agent_memory ресурс → networkle_memory_reflect в tools ноды.

Без моков вовсе: инъекция — детерминированная резолюция ресурсов, LLM не нужен.
(1) банк с reflect_enabled по умолчанию обязан дать tool в ноде;
(2) reflect_enabled=false обязан убрать tool;
(3) нода без memory-ресурса tool не получает;
(4) tool исполняется против реального NETWORKLE и доходит до reflect endpoint.
"""

from __future__ import annotations

from typing import cast

import pytest
from fastapi import FastAPI

from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.nodes import LlmNode
from core.config import get_settings
from core.types import JsonObject
from tests.flows.agent_skills_harness import company_scope
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


def _build_node(node_config: NodeConfig, di) -> LlmNode:
    return LlmNode(
        node_id=node_config.node_id,
        config=cast(JsonObject, node_config.model_dump(mode="json")),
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
        emitter_factory=di.node_constructor.emitter_factory,
        llm_runtime=di.node_constructor.llm_runtime,
        llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen,
    )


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
            "memory": {
                "resource_type": "agent_memory",
                "config": memory_config,
            },
        },
    )


async def test_reflect_tool_injected_by_default_removed_when_disabled(
    app: FastAPI,
    unique_id: str,
    di,
    networkle_di,
) -> None:
    company_id = "system"
    flow_id = f"reflect_flow_{unique_id}"
    namespace = f"reflect-mem-{unique_id}"

    async with company_scope(company_id, unique_id, di=di):
        _ = await networkle_di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )
        state = workflow_state(flow_id=flow_id, unique_id=unique_id, content="привет")

        # (1) дефолт: reflect_enabled не задан — tool обязан быть
        node_default = _build_node(_config_with_memory(unique_id, namespace, reflect_enabled=None), di)
        tools_default = await node_default.get_tools(state)
        names_default = {tool.name for tool in tools_default}
        assert "networkle_memory_reflect" in names_default, (
            f"networkle_memory_reflect отсутствует при дефолтном reflect_enabled; tools={sorted(names_default)}"
        )

        # (2) reflect_enabled=false — tool обязан исчезнуть
        node_off = _build_node(_config_with_memory(unique_id, namespace, reflect_enabled=False), di)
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
        node_bare = _build_node(bare_config, di)
        tools_bare = await node_bare.get_tools(state)
        names_bare = {tool.name for tool in tools_bare}
        assert "networkle_memory_reflect" not in names_bare, (
            f"networkle_memory_reflect протёк в ноду без memory-ресурса; tools={sorted(names_bare)}"
        )

        # (4) strict исполнение: tool доходит до реального NETWORKLE reflect endpoint —
        # перехват метода класса клиента доказывает связку wrapper→client→REST
        from core.clients.networkle_client import NetworkleClient

        reflect_calls: list[dict] = []
        original_reflect = NetworkleClient.reflect_namespace

        async def spy_reflect(self, payload):
            reflect_calls.append(payload if isinstance(payload, dict) else payload.model_dump(mode="json"))
            raise RuntimeError("probe-stop-before-real-a2a")

        NetworkleClient.reflect_namespace = spy_reflect  # type: ignore[assignment]
        try:
            tool = next(t for t in tools_default if t.name == "networkle_memory_reflect")
            try:
                await tool.run(
                    {"namespace": namespace, "query": "что известно о регламенте?"},
                    state,
                )
            except RuntimeError as exc:
                assert "probe-stop-before-real-a2a" in str(exc), f"неожиданная ошибка tool: {exc}"
        finally:
            NetworkleClient.reflect_namespace = original_reflect  # type: ignore[assignment]

        assert len(reflect_calls) == 1, f"reflect не дошёл до клиента; calls={len(reflect_calls)}"
        assert reflect_calls[0]["namespace"] == namespace
        assert reflect_calls[0]["query"] == "что известно о регламенте?"


@pytest.mark.no_test_doubles
async def test_read_only_publication_does_not_enable_reflect(di) -> None:
    config = NodeConfig(
        node_id="published_memory",
        node_type=NodeType.LLM_NODE,
        name="Published memory",
        prompt="Answer.",
        tools=[],
        resources={
            "knowledge": {
                "resource_type": "agent_memory",
                "config": {"publication_id": "handbook", "revision": 1},
            },
        },
    )
    node = _build_node(config, di)
    assert "networkle_memory_reflect" not in {tool.name for tool in await node.get_tools()}

"""L3 wiring: llm_node registry gate and company/runtime policy."""

from __future__ import annotations

from typing import cast

import pytest
from fastapi import FastAPI

from apps.flows.di import FlowsDi
from apps.flows.src.durable_execution import RunStartedPayload, WorkflowEventType
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.nodes import LlmNode
from core.ai.company_settings import METADATA_KEY, CompanyAIProviders, LLMContextPatch
from core.config import get_settings
from core.context import clear_context, set_context
from core.di import require_di
from core.llm_context import LLMContextProfile
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject
from tests.flows.agent_skills_harness import make_skill_state
from tests.flows.durable_runtime_harness import ensure_workflow_started


def _flows_di(app: FastAPI) -> FlowsDi:
    return require_di(app, FlowsDi)


async def _persist_state(app: FastAPI, state) -> FlowsDi:
    di = _flows_di(app)
    _ = await di.workflow_runtime.record_state_event(
        state.session_id,
        state,
        event_type=WorkflowEventType.run_started,
        payload=RunStartedPayload(),
        snapshot=True,
    )
    return di


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("llm_context", "expect_registry"),
    [
        ({"profile": "off"}, False),
        ({"profile": "compact"}, False),
        ({"profile": "standard"}, False),
        ({"mode": "smart", "retrieval": {"mode": "off", "rerank": False}}, False),
    ],
)
async def test_llm_node_source_registry_respects_mode_and_retrieval(
    app: FastAPI,
    unique_id: str,
    llm_context: dict[str, object],
    expect_registry: bool,
) -> None:
    """Без ресурсов agent_memory/rag источников нет ни при одном профиле."""
    flow_id = f"ctx_registry_{unique_id}"
    node_config = NodeConfig(
        node_id=f"node_{unique_id}",
        node_type=NodeType.LLM_NODE,
        name="Registry gate",
        description="",
        prompt="Hi",
        tools=[],
        llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
        llm_context=LLMContextPatch.model_validate(llm_context),
    )
    state = make_skill_state(flow_id=flow_id, unique_id=unique_id)
    di = await _persist_state(app, state)
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=flow_id,
        branch_id=state.branch_id,
    )
    node = LlmNode(
        node_id=node_config.node_id,
        config=cast(JsonObject, node_config.model_dump(mode="json")),
        node_config=node_config,
        execution=execution_context_for(di.node_constructor.workflow_runtime),
        redis_client=di.node_constructor.redis_client,
        flow_factory=di.flow_factory,
        crm_client=di.node_constructor.crm_client,
        rag_client=di.node_constructor.rag_client,
        namespace_service=di.node_constructor.namespace_service,
        authz_service=di.node_constructor.authz_service,
        tool_registry=di.tool_registry,
        workflow_runtime=di.node_constructor.workflow_runtime,
        text_transform_service=di.node_constructor.text_transform_service,
        emitter_factory=di.node_constructor.emitter_factory,
        llm_runtime=di.node_constructor.llm_runtime,
        llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen,
    )
    runner = await node.get_runner(state)
    assert isinstance(runner.llm_context_policy, LLMContextProfile)
    if expect_registry:
        assert runner.llm_context_source_registry is not None
        assert runner.llm_context_source_registry.has_sources is True
    else:
        assert runner.llm_context_source_registry is None


@pytest.mark.asyncio
async def test_llm_node_memory_source_follows_agent_memory_resource(
    app: FastAPI,
    unique_id: str,
) -> None:
    """Memory source есть только когда у ноды склеенный agent_memory ресурс с именем пространства."""
    flow_id = f"ctx_memory_src_{unique_id}"
    node_config = NodeConfig(
        node_id=f"node_{unique_id}",
        node_type=NodeType.LLM_NODE,
        name="Memory source",
        description="",
        prompt="Hi",
        tools=[],
        llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
        llm_context=LLMContextPatch.model_validate(
            {"profile": "standard", "retrieval": {"mode": "off", "rerank": False}}
        ),
        resources={
            "mem": {"resource_type": "agent_memory", "config": {"namespace": f"mem-test-{unique_id}"}}
        },
    )
    state = make_skill_state(flow_id=flow_id, unique_id=unique_id)
    di = await _persist_state(app, state)
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=flow_id,
        branch_id=state.branch_id,
    )
    node = LlmNode(
        node_id=node_config.node_id,
        config=cast(JsonObject, node_config.model_dump(mode="json")),
        node_config=node_config,
        execution=execution_context_for(di.node_constructor.workflow_runtime),
        redis_client=di.node_constructor.redis_client,
        flow_factory=di.flow_factory,
        crm_client=di.node_constructor.crm_client,
        rag_client=di.node_constructor.rag_client,
        namespace_service=di.node_constructor.namespace_service,
        authz_service=di.node_constructor.authz_service,
        tool_registry=di.tool_registry,
        workflow_runtime=di.node_constructor.workflow_runtime,
        text_transform_service=di.node_constructor.text_transform_service,
        emitter_factory=di.node_constructor.emitter_factory,
        llm_runtime=di.node_constructor.llm_runtime,
        llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen,
    )
    runner = await node.get_runner(state)
    assert runner.llm_context_source_registry is not None
    assert runner.llm_context_source_registry.has_sources is True
    placement = runner.memory_capture_placement
    assert placement is not None
    assert placement.stamp["scope"] == "agent"
    assert placement.namespace == f"mem-test-{unique_id}"


@pytest.mark.asyncio
async def test_llm_node_applies_company_llm_context_patch(
    app: FastAPI,
    unique_id: str,
) -> None:
    """Company metadata.ai_providers.llm_context влияет на resolved policy ноды."""
    flow_id = f"ctx_company_{unique_id}"
    node_config = NodeConfig(
        node_id=f"node_{unique_id}",
        node_type=NodeType.LLM_NODE,
        name="Company patch",
        description="",
        prompt="Hi",
        tools=[],
        llm=NodeLLMConfig(provider="mock", model="mock-gpt-4"),
    )
    state = make_skill_state(flow_id=flow_id, unique_id=unique_id)
    di = await _persist_state(app, state)
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=flow_id,
        branch_id=state.branch_id,
    )
    clear_context()
    try:
        providers = CompanyAIProviders(llm_context=LLMContextPatch(profile="standard"))
        company = Company(
            company_id="system",
            name="System",
            metadata={METADATA_KEY: providers.to_metadata_dict()},
        )
        user = User(user_id="test_user", name="User", active_company_id="system")
        set_context(Context(user=user, active_company=company, channel="test"))
        node = LlmNode(
            node_id=node_config.node_id,
            config=cast(JsonObject, node_config.model_dump(mode="json")),
            node_config=node_config,
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        runner = await node.get_runner(state)
        assert runner.llm_context_policy is not None
        assert runner.llm_context_policy.mode == "smart"
        assert runner.llm_context_policy.retrieval.mode == "hybrid"
        assert runner.llm_context_source_registry is None
    finally:
        clear_context()

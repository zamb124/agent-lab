"""L3 wiring: llm_node registry gate and company/runtime policy."""

from __future__ import annotations

import pytest
from fastapi import FastAPI

from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.models.resource import ResourceReference
from apps.flows.src.runtime.nodes import LlmNode
from core.ai.company_settings import METADATA_KEY, CompanyAIProviders, LLMContextPatch
from core.context import clear_context, set_context
from core.llm_context import LLMContextProfile
from core.models.context_models import Context
from core.models.identity_models import Company, User
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.fixtures.durable import persist_runner_state
from tests.flows.fixtures.nodes import configured_node
from tests.flows.fixtures.state import workflow_state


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
    state = workflow_state(flow_id=flow_id, unique_id=unique_id, content="run")
    di = await persist_runner_state(app, state)
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=flow_id,
        branch_id=state.branch_id,
    )
    node = configured_node(di, LlmNode, node_config)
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
            "mem": ResourceReference.model_validate({"resource_type": "agent_memory", "config": {"namespace": f"mem-test-{unique_id}"}})
        },
    )
    state = workflow_state(flow_id=flow_id, unique_id=unique_id, content="run")
    di = await persist_runner_state(app, state)
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=flow_id,
        branch_id=state.branch_id,
    )
    node = configured_node(di, LlmNode, node_config)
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
    state = workflow_state(flow_id=flow_id, unique_id=unique_id, content="run")
    di = await persist_runner_state(app, state)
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
        node = configured_node(di, LlmNode, node_config)
        runner = await node.get_runner(state)
        assert runner.llm_context_policy is not None
        assert runner.llm_context_policy.mode == "smart"
        assert runner.llm_context_policy.retrieval.mode == "hybrid"
        assert runner.llm_context_source_registry is None
    finally:
        clear_context()

"""Flows → ranked Redis pool → signed Router request → one settlement."""

import httpx2
import pytest
from pydantic import SecretStr

from apps.flows.di import FlowsDi
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig
from apps.frontend.di import FrontendDi
from core.ai.free_pool import (
    PlatformFreeModelRecord,
    PlatformFreeModelsCache,
    serialize_platform_free_models,
)
from core.ai.platform_config import require_ai_platform
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import FlowPoolGrant, RouterDeployment
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.llm.runtime import LLMClientFactory
from core.clients.redis_client import RedisClient
from core.config import ProxyConfig, get_settings
from core.config.models import LLMConfig, OpenRouterProviderConfig
from core.models.billing_models import UsageRecord
from core.models.identity_models import Company
from core.utils.time import utcnow
from tests.fixtures.auth import seed_principal
from tests.fixtures.llm_runtime import production_llm_env
from tests.fixtures.messages import text_message
from tests.flows.durable_runtime_harness import ensure_workflow_started
from tests.flows.fixtures.llm_runner import make_llm_runner
from tests.flows.fixtures.state import workflow_state
from tests.router.client import SERVICE_TOKEN, Router


async def test_flow_auto_free_turn(
    di: FlowsDi,
    frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch, application_url: str,
    router_control_url: Router, control: RouterControl, platform_redis_client: RedisClient, unique_id: str,
) -> None:
    origin, sends, _ = router_control_url
    record = await seed_principal(frontend_di, unique_id=unique_id)
    company = await Company.get(record.company_id)
    assert company
    if company.balance:
        company = await Company.add_balance(record.company_id, -company.balance)
    assert company.balance == 0
    owner = record.user_id
    flow = "agent"
    pool = FlowPoolGrant(
        company_id=company.company_id, user_id=owner, flow_id=flow, project_id="support", egress="direct",
    )
    deployment = RouterDeployment(service_token=SecretStr(SERVICE_TOKEN), network="test", flow_pools=[pool])
    assert deployment.projects_for(company.company_id, owner) == []
    llm = LLMConfig(openrouter=OpenRouterProviderConfig(
        api_key="free-key", base_url=origin + "/v1", site_url="https://example.org", site_name="Test",
    ))
    platform = require_ai_platform()
    monkeypatch.setattr(platform, "llm", llm)
    monkeypatch.setattr(platform.server, "router_service_url", application_url.removesuffix("/v1"))
    cache_key = f"llm:platform:free_models:router:{unique_id}"
    monkeypatch.setattr("core.ai.free_pool.PLATFORM_FREE_MODELS_CACHE_KEY", cache_key)
    cache = PlatformFreeModelsCache(platform_redis_client, get_settings())
    free = PlatformFreeModelRecord(
        provider="openrouter", id="upstream", score=100, context_length=8192,
        supported_parameters=("tools",), input_modalities=("text",), output_modalities=("text",),
    )
    assert await platform_redis_client.set(cache_key, serialize_platform_free_models([free]), ttl=120)
    access = RouterApplicationAccess(frontend_di.authz_service, control, deployment, llm, ProxyConfig(), cache)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    factory = LLMClientFactory(
        control.billing, CandidateCooldownStore(platform_redis_client), cache, llm, platform.server,
    )
    with production_llm_env():
        client = factory.create(provider="linnex_llm", model_name="auto")
    assert isinstance(client, LLMClient)
    state = workflow_state(flow_id=flow, user_id=owner, unique_id=unique_id)
    state.attach_durable_node_context(execution_branch_id=None, node_schedule_sequence=1, superstep_sequence=1)
    runner = make_llm_runner(di=di, node_config=NodeConfig(node_id="step", node_type=NodeType.LLM_NODE, name="Chat"))
    messages = [text_message("Привет")]

    async def read(iteration: int):
        return [item async for item in runner.stream_turn(
            client, None, messages, None, state.context_id, state.task_id, None, state, iteration=iteration,
        )]

    since = utcnow()
    async with record.context():
        await ensure_workflow_started(di=di, state=state, flow_id=flow, branch_id=state.branch_id)
        first = await read(1)
        assert len(first) > 1
        assert await read(1) == [first[-1]]
        assert sends == ["Bearer free-key"]
        messages.append(text_message("Результат инструмента"))
        with pytest.raises(httpx2.HTTPStatusError) as conflict:
            _ = await read(1)
        assert conflict.value.response.status_code == 409
        assert len(await read(2)) > 1
        assert sends == ["Bearer free-key"] * 2
        assert await platform_redis_client.set(cache_key, serialize_platform_free_models([]), ttl=120)
        with pytest.raises(RuntimeError, match="free-pool"):
            _ = await read(3)
        assert sends == ["Bearer free-key"] * 2
    usage = await UsageRecord.list_unordered_since(company.company_id, since)
    assert len(usage) == 2 and len({row.span_id for row in usage}) == 2
    assert all(row.cost == 0 and row.rule_id == "router:inference" for row in usage)
    assert all(row.metadata["tariff"] == {"source": "platform_free"} for row in usage)
    current = await Company.get(company.company_id)
    assert current and current.balance == 0

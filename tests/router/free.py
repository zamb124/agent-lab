"""Shared emulated Free catalog, publishing context and real client factory."""

import asyncio

import httpx2
import pytest
from pydantic import SecretStr

from apps.frontend.di import FrontendDi
from core.ai.free_pool import (
    PLATFORM_FREE_MODEL_SOURCE,
    PlatformFreeModelRecord,
    PlatformFreeModelsCache,
    serialize_platform_free_models,
)
from core.ai.llm_config import router_connection_id
from core.ai.platform_config import require_ai_platform
from core.ai.providers import ZERO_PRICE_LLM_PROVIDER_SLUGS
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_flow import ProxyScope, ProxyTurn
from core.ai.router_routes import FlowPoolGrant, RouterDeployment
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.runtime import LLMClientFactory
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.config.models import LLMConfig
from core.models.router_operation import RouterOperation
from tests.fixtures.llm_runtime import confirm_emulated_free
from tests.fixtures.platform_redis_stores import FreeCatalog
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN


async def wait_free_window(provider: str) -> None:
    """A real server-side Retry-After also applies to the next test's tenant."""
    async with asyncio.timeout(4):
        while await RouterOperation.free_pauses([provider]):
            await asyncio.sleep(0.1)


async def setup_pool(
    pool: FlowPoolGrant, provider: str, origin: str, platform_free_cache_key: str, free_catalog: FreeCatalog, frontend_di: FrontendDi,
    control: RouterControl, platform_redis_client: RedisClient, application_url: str, monkeypatch: pytest.MonkeyPatch,
    *, additional: tuple[str, ...] = (), context_length: int = 8192,
) -> LLMClientFactory:
    deployment = RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", flow_pools=[pool])
    assert deployment.projects_for(pool.company_id, pool.user_id) == []
    # Every catalog provider must work with only its own credentials.
    providers = (provider, *additional)
    llm = LLMConfig.model_validate({p: {"api_key": "free-key", "base_url": origin + "/v1"} for p in providers})
    for name in providers:
        confirm_emulated_free(llm, name)
    platform = require_ai_platform()
    monkeypatch.setattr(platform, "llm", llm)
    monkeypatch.setattr(platform.server, "router_service_url", application_url.removesuffix("/v1"))
    # The resolver and the admitting replica read the same isolated catalog.
    settings = get_settings()
    monkeypatch.setattr(settings, "llm", llm)
    monkeypatch.setattr(settings.proxy, "router", control.egress.policy)
    cache = PlatformFreeModelsCache(platform_redis_client, settings)
    records = [PlatformFreeModelRecord(
        provider=name, id="upstream", score=100, context_length=context_length,
        supported_parameters=("tools", "structured_outputs"), input_modalities=("text",), output_modalities=("text",),
        free_reason="verified_zero_price" if name in ZERO_PRICE_LLM_PROVIDER_SLUGS else "account_free_tier",
    ) for name in providers]
    await free_catalog.seed(*records)
    assert await platform_redis_client.set(platform_free_cache_key, serialize_platform_free_models(records), ttl=120)
    access = RouterApplicationAccess(frontend_di.authz_service, control, deployment, llm, settings.proxy, cache)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    return LLMClientFactory(
        CandidateCooldownStore(platform_redis_client), cache, llm, platform.server,
    )


async def send_free_turn(
    client: httpx2.AsyncClient, url: str, *, company: str, user: str,
    scope: ProxyScope, request_id: str, provider: str, origin: str,
) -> httpx2.Response:
    turn = ProxyTurn.for_request(company_id=company, user_id=user, scope=scope, request_id=request_id)
    body, headers = turn.authorize(
        {"model": "upstream", "messages": [{"role": "user", "content": "test"}], "stream": True},
        model="upstream", provider=provider, source=PLATFORM_FREE_MODEL_SOURCE, cost_origin="platform",
        connection=router_connection_id(provider, "free-key"), attempt=0, endpoint=origin + "/v1",
    )
    return await client.post(url + "/chat/completions", headers=headers, content=body)

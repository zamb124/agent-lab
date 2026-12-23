"""LLM-компоненты для тестов без DI процесса: Redis тестового стека и подписанные вызовы Router."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager

import httpx2

from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.llm_models_service import LLMModelsService
from core.ai.router_flow import CapabilityJob, ProxyScope, ProxyTurn
from core.ai.runtime import LLMRuntime
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.mock import (
    MockLLMQueuedResponse,
    clear_mock_responses_redis,
    setup_mock_responses_redis,
)
from core.clients.llm.runtime import LLMClientFactory
from core.clients.redis_client import RedisClient
from core.clients.scheduler_client import SchedulerClient
from core.clients.service_client import ServiceClient
from core.config import get_settings
from core.config.llm_openai_compat import llm_provider_block

type SeedMockLLM = Callable[[Sequence[MockLLMQueuedResponse]], Awaitable[None]]


def provider_probe_model(provider: str) -> str | None:
    cfg = llm_provider_block(get_settings().llm, provider)
    if cfg is None:
        return None
    smoke_model = cfg.smoke_model
    if isinstance(smoke_model, str) and smoke_model.strip():
        return smoke_model.strip()
    return None


@asynccontextmanager
async def mock_llm_queue(client: RedisClient, scope: str) -> AsyncIterator[SeedMockLLM]:
    """Bind the scope before callbacks run and clean up even on a failed interaction."""
    async def seed(responses: Sequence[MockLLMQueuedResponse]) -> None:
        await setup_mock_responses_redis(client, list(responses), test_scope=scope)

    try:
        yield seed
    finally:
        await clear_mock_responses_redis(client, test_scope=scope)


def capability_turn(kind: CapabilityJob) -> ProxyTurn:
    return ProxyTurn.for_request(
        company_id="company", user_id="user", request_id="request",
        scope=ProxyScope(kind=kind, namespace="default", resource_id="flow"),
    )


def _test_redis_client() -> RedisClient:
    return RedisClient(get_settings().database.redis_url)


def make_test_cooldowns() -> CandidateCooldownStore:
    return CandidateCooldownStore(_test_redis_client())


def make_test_free_models() -> PlatformFreeModelsCache:
    return PlatformFreeModelsCache(_test_redis_client(), get_settings())


def make_test_llm_client_factory() -> LLMClientFactory:
    redis_client = _test_redis_client()
    settings = get_settings()
    return LLMClientFactory(
        CandidateCooldownStore(redis_client),
        PlatformFreeModelsCache(redis_client, settings),
        settings.llm,
        settings.server,
    )


def make_test_llm_runtime() -> LLMRuntime:
    return LLMRuntime(make_test_llm_client_factory())


def make_test_llm_models_service() -> LLMModelsService:
    return LLMModelsService(
        SchedulerClient(ServiceClient()), make_test_free_models(), get_settings()
    )


def is_live_api_key(value: str | None) -> bool:
    key = (value or "").strip()
    return bool(key) and key not in {"sk-test-key", "test-key", "placeholder"} and not key.startswith("YOUR_")


@contextmanager
def production_llm_env() -> Iterator[None]:
    previous = {name: os.environ.pop(name, None) for name in ("TESTING", "PYTEST_CURRENT_TEST", "_PYTEST_RAISE")}
    os.environ["TESTING"] = "false"
    try:
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                _ = os.environ.pop(name, None)
            else:
                os.environ[name] = value


def llm_http_error(status: int, body: str) -> httpx2.HTTPStatusError:
    request = httpx2.Request("POST", "https://example.test/v1/chat/completions")
    response = httpx2.Response(status, text=body, request=request)
    return httpx2.HTTPStatusError(f"HTTP {status}", request=request, response=response)

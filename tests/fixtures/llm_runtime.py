"""LLM-компоненты для тестов без DI процесса: Redis тестового стека и тестовый BillingService."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

import httpx2

from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.llm_models_service import LLMModelsService
from core.ai.runtime import LLMRuntime
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.runtime import LLMClientFactory
from core.clients.redis_client import RedisClient
from core.clients.scheduler_client import SchedulerClient
from core.clients.service_client import ServiceClient
from core.config import get_settings
from tests.fixtures.billing import make_test_billing_service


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
        make_test_billing_service(),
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


@contextmanager
def production_llm_env() -> Iterator[None]:
    saved_testing = os.environ.get("TESTING")
    saved_pytest_current_test = os.environ.pop("PYTEST_CURRENT_TEST", None)
    os.environ["TESTING"] = "false"
    try:
        yield
    finally:
        if saved_testing is None:
            os.environ.pop("TESTING", None)
        else:
            os.environ["TESTING"] = saved_testing
        if saved_pytest_current_test is not None:
            os.environ["PYTEST_CURRENT_TEST"] = saved_pytest_current_test


def llm_http_error(status: int, body: str) -> httpx2.HTTPStatusError:
    request = httpx2.Request("POST", "https://example.test/v1/chat/completions")
    response = httpx2.Response(status, text=body, request=request)
    return httpx2.HTTPStatusError(f"HTTP {status}", request=request, response=response)

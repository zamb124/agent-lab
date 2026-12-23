"""Runtime status free-pool провайдеров и smoke probe против локального сервера."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.responses import Response

from core.ai.platform_config import require_ai_platform
from core.ai.provider_error import AIProviderErrorClass
from core.ai.providers import PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
from core.clients.llm.candidate_cooldown import CandidateCooldownStore, cooldown_redis_key
from core.clients.llm.candidates import candidate_key
from core.clients.llm.platform_pool import llm_call_configs_for_provider_model
from core.clients.llm.provider_runtime_status import (
    PROVIDER_HEALTH_TTL_SECONDS,
    LLMModelAvailability,
    LLMRuntimeStatusService,
)
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.config.models import GroqProviderConfig, LLMConfig, PlatformFreePoolConfig
from core.models.identity_models import SYSTEM_COMPANY_ID
from tests.fixtures.llm_runtime import llm_http_error
from tests.fixtures.openai_emulator import OpenAIEmulator, json_reply, sse_text


def _groq_settings(*, api_key: str, base_url: str, smoke_model: str) -> LLMConfig:
    return LLMConfig(
        groq=GroqProviderConfig(
            api_key=api_key,
            base_url=base_url,
            smoke_model=smoke_model,
        ),
        platform_free_pool=PlatformFreePoolConfig(candidate_cooldown_seconds=30),
    )


@pytest.mark.asyncio
async def test_collect_free_pool_runtime_status_cooldown_and_chips(unique_id: str) -> None:
    blocked_model = f"blocked-{unique_id}"
    live_model = f"live-{unique_id}"
    settings = get_settings().model_copy(
        update={
            "llm": _groq_settings(
                api_key=f"key-{unique_id}",
                base_url="https://api.groq.com/openai/v1",
                smoke_model="llama-3.1-8b-instant",
            )
        }
    )
    blocked_candidates = llm_call_configs_for_provider_model(
        provider="groq",
        model_id=blocked_model,
        settings=settings,
    )
    if not blocked_candidates:
        pytest.fail("groq test settings must resolve at least one api_key")
    redis = RedisClient(get_settings().database.redis_url)
    cooldowns = CandidateCooldownStore(redis)
    status_service = LLMRuntimeStatusService(
        redis, cooldowns, settings.llm, settings.server
    )
    cooldown_keys = [cooldown_redis_key(candidate) for candidate in blocked_candidates]
    try:
        for candidate in blocked_candidates:
            await cooldowns.set_cooldown(
                candidate,
                50,
                error=llm_http_error(402, "Payment required"),
            )
        mixed_status, mixed_providers = await status_service.collect_free_pool_runtime_status(
            [
                ("groq", blocked_model, True),
                ("groq", live_model, True),
            ],
        )
        assert mixed_status[("groq", blocked_model)].availability == LLMModelAvailability.COOLDOWN
        assert mixed_status[("groq", blocked_model)].error_class == (
            AIProviderErrorClass.PAYMENT_REQUIRED
        )
        assert mixed_status[("groq", live_model)].availability == LLMModelAvailability.AVAILABLE
        groq_chip = next(row for row in mixed_providers if row.provider == "groq")
        assert groq_chip.configured is True
        assert groq_chip.availability == LLMModelAvailability.AVAILABLE
        assert groq_chip.model_count == 2
        assert groq_chip.blocked_model_count == 1
        assert [row.provider for row in mixed_providers] == list(
            PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
        )
        openrouter_chip = next(row for row in mixed_providers if row.provider == "openrouter")
        assert openrouter_chip.configured is False
        assert openrouter_chip.availability == LLMModelAvailability.NOT_CONFIGURED

        (
            all_blocked_status,
            all_blocked_providers,
        ) = await status_service.collect_free_pool_runtime_status(
            [("groq", blocked_model, True)],
        )
        assert all_blocked_status[("groq", blocked_model)].availability == (
            LLMModelAvailability.COOLDOWN
        )
        groq_blocked = next(row for row in all_blocked_providers if row.provider == "groq")
        assert groq_blocked.availability == LLMModelAvailability.COOLDOWN
        assert groq_blocked.http_status == 402

        disabled_status, _providers = await status_service.collect_free_pool_runtime_status(
            [("groq", blocked_model, False)],
        )
        assert disabled_status[("groq", blocked_model)].availability == (
            LLMModelAvailability.DISABLED
        )
        assert disabled_status[("groq", blocked_model)].error_class == (
            AIProviderErrorClass.PAYMENT_REQUIRED
        )
    finally:
        if cooldown_keys:
            _ = await redis.delete(*cooldown_keys)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 402, 403])
async def test_probe_platform_free_providers_via_router(
    openai_api: OpenAIEmulator,
    unique_id: str,
    monkeypatch: pytest.MonkeyPatch,
    status: int,
) -> None:
    smoke_model = f"smoke-{unique_id}"
    request_id = str(uuid4())

    def reply() -> Response:
        code = "provider_balance" if status == 402 else "access_denied"
        response = sse_text("pong")() if status == 200 else json_reply(
            status, {"request_id": request_id, "error": {"code": code, "message": "Request refused"}},
        )()
        response.headers["x-request-id"] = request_id
        return response

    openai_api.models[smoke_model] = reply
    health_key = f"llm:platform:provider_health:test:{unique_id}"
    monkeypatch.setattr("core.clients.llm.provider_runtime_status.PROVIDER_HEALTH_REDIS_KEY", health_key)
    llm = _groq_settings(
        api_key=f"key-{unique_id}", base_url="https://unused.example.org/v1", smoke_model=smoke_model,
    )
    platform = require_ai_platform()
    monkeypatch.setattr(platform, "llm", llm)
    monkeypatch.setattr(platform.server, "router_service_url", openai_api.base_url.removesuffix("/v1"))
    settings = get_settings().model_copy(update={"llm": llm})
    candidates = llm_call_configs_for_provider_model(
        provider="groq",
        model_id=smoke_model,
        settings=settings,
    )
    redis = RedisClient(get_settings().database.redis_url)
    cooldowns = CandidateCooldownStore(redis)
    status_service = LLMRuntimeStatusService(
        redis, cooldowns, settings.llm, settings.server
    )
    cooldown_keys = [cooldown_redis_key(candidate) for candidate in candidates]
    try:
        snapshot, = await status_service.probe_providers(
            company_id=SYSTEM_COMPANY_ID, user_id="probe-admin", namespace="test", request_id=request_id,
        )
        assert snapshot.provider == "groq" and snapshot.ok == (status == 200)
        assert snapshot.http_status == (None if status == 200 else status)
        request, = openai_api.requests
        assert request.model == smoke_model
        assert request.headers["authorization"].startswith("Bearer lnxf_proxy_")
        assert f"key-{unique_id}" not in str(request.headers)
        states = await cooldowns.state_map(candidates)
        if status == 402:
            assert snapshot.error_class == AIProviderErrorClass.PAYMENT_REQUIRED
            assert states[candidate_key(candidates[0])].record.error_class == AIProviderErrorClass.PAYMENT_REQUIRED
        else:
            assert not states
            if status == 200:
                assert snapshot.error_class is None
            else:
                assert snapshot.error_class == "probe_denied" and snapshot.error_text is None
        status_map, providers = await status_service.collect_free_pool_runtime_status([("groq", smoke_model, True)])
        groq_chip = next(row for row in providers if row.provider == "groq")
        assert groq_chip.last_probe == snapshot
        assert snapshot.probed_at is not None
        expected = LLMModelAvailability.COOLDOWN if status == 402 else LLMModelAvailability.AVAILABLE
        assert groq_chip.availability == status_map[("groq", smoke_model)].availability == expected
        health_ttl = await redis.ttl(health_key)
        assert 1 <= health_ttl <= PROVIDER_HEALTH_TTL_SECONDS
    finally:
        keys = [health_key, *cooldown_keys]
        _ = await redis.delete(*keys)

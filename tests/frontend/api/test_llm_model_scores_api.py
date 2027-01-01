from __future__ import annotations

import httpx2
import pytest
from httpx2 import AsyncClient

from core.ai.models import AIModelRecord, LLMModelScore
from core.ai.provider_error import AIProviderErrorClass
from core.ai.providers import PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER, AICapability
from core.clients.llm.candidate_cooldown import CandidateCooldownStore, cooldown_redis_key
from core.clients.llm.platform_pool import llm_call_configs_for_provider_model
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.utils.time import utcnow


@pytest.mark.asyncio
async def test_llm_model_scores_api_is_system_admin_only(
    frontend_client: AsyncClient,
    auth_headers_company2,
    auth_headers_system_user2,
) -> None:
    company_response = await frontend_client.get(
        "/frontend/api/platform/llm-model-scores",
        headers=auth_headers_company2,
    )
    assert company_response.status_code == 403

    probe_response = await frontend_client.post(
        "/frontend/api/platform/llm-model-scores/probe-providers",
        headers=auth_headers_company2,
        json={},
    )
    assert probe_response.status_code == 403

    member_response = await frontend_client.get(
        "/frontend/api/platform/llm-model-scores",
        headers=auth_headers_system_user2,
    )
    assert member_response.status_code == 403


@pytest.mark.asyncio
async def test_llm_model_scores_api_upserts_lists_and_deletes_real_shared_row(
    frontend_client: AsyncClient,
    auth_headers_system,
    unique_id: str,
) -> None:
    provider = "openrouter"
    model_id = f"unit/test-score-{unique_id}"
    await AIModelRecord.set(
        AIModelRecord(
            provider=provider,
            model_id=model_id,
            capabilities=(AICapability.LLM_CHAT,),
            input_modalities=("text",),
            output_modalities=("text",),
            context_length=262144,
            supported_parameters=("tools",),
            is_free=True,
            last_seen_at=utcnow(),
            free_reason="zero_price_catalog",
            payload={"name": "Unit Test 80B"},
        )
    )
    payload = {
        "provider": provider,
        "model_id": model_id,
        "capability": "llm_chat",
        "enabled": True,
        "editorial_prior": 1.5,
        "note": "unit test",
    }

    upsert_response = await frontend_client.put(
        "/frontend/api/platform/llm-model-scores",
        headers=auth_headers_system,
        json=payload,
    )

    assert upsert_response.status_code == 200
    body = upsert_response.json()
    assert body["item"]["provider"] == provider
    assert body["item"]["model_id"] == model_id
    assert body["item"]["capability"] == "llm_chat"
    assert body["item"]["score"] > 0.0
    assert body["item"]["editorial_prior"] == 1.5
    assert body["item"]["note"] == "unit test"
    assert body["item"]["enabled"] is True
    assert body["item"]["has_overlay_row"] is True
    assert body["item"]["score_breakdown"]
    assert "source" not in body["item"]
    assert "score_dimensions" not in body["item"]
    assert "cache_rescore" in body

    row = await LLMModelScore.by_provider_model_id_and_capability(
        provider=provider,
        model_id=model_id,
        capability="llm_chat",
    )
    assert row is not None
    assert row.editorial_prior == 1.5
    assert row.enabled is True
    assert row.note == "unit test"

    list_response = await frontend_client.get(
        "/frontend/api/platform/llm-model-scores",
        headers=auth_headers_system,
    )
    assert list_response.status_code == 200
    list_body = list_response.json()
    assert [row["provider"] for row in list_body["providers"]] == list(
        PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
    )
    for item in list_body["providers"]:
        diagnostics = item["diagnostics"]
        assert set(diagnostics) == {
            "route", "spend", "eligible", "expired", "privacy_blocked", "charge_review", "quota_wait_seconds", "daily_remaining",
            "managed", "key_count", "version", "valid_until", "quota", "quota_managed", "quota_required",
        }
        assert diagnostics["route"] in {"not_configured", "blocked", "no_proxy", "direct", "direct_then_proxy", "proxy_then_direct", "proxy"}
        assert diagnostics["eligible"] >= 0 and diagnostics["quota_wait_seconds"] >= 0
    route = next(item["diagnostics"] for item in list_body["providers"] if item["provider"] == provider)
    assert route["route"] == "no_proxy" and route["eligible"] == 0
    assert any(
        row["provider"] == provider and row["model_id"] == model_id and row["capability"] == "llm_chat"
        for row in list_body["items"]
    )
    scored = next(
        row
        for row in list_body["items"]
        if row["provider"] == provider and row["model_id"] == model_id
    )
    assert scored["availability"] in {"available", "cooldown", "disabled", "not_configured"}

    assert scored["access"]["context_length"] == 262144
    assert "route_no_proxy" in scored["access"]["restrictions"]
    assert scored["in_auto"] is False
    assert body["item"]["access"] == scored["access"]
    disabled = await frontend_client.put(
        "/frontend/api/platform/llm-model-scores", headers=auth_headers_system, json={**payload, "enabled": False},
    )
    assert disabled.status_code == 200
    assert disabled.json()["item"]["availability"] == "disabled"
    assert disabled.json()["item"]["in_auto"] is False

    delete_response = await frontend_client.delete(
        f"/frontend/api/platform/llm-model-scores/llm_chat/{provider}/{model_id}",
        headers=auth_headers_system,
    )
    assert delete_response.status_code == 200
    assert delete_response.json()["deleted"] is True
    assert await LLMModelScore.by_provider_model_id_and_capability(
        provider=provider,
        model_id=model_id,
        capability="llm_chat",
    ) is None
    response = await frontend_client.get("/frontend/api/platform/llm-model-scores", headers=auth_headers_system)
    [restored] = [item for item in response.json()["items"] if item["model_id"] == model_id]
    assert restored["enabled"] and not restored["has_overlay_row"]
    assert restored["access"] == scored["access"] and not restored["in_auto"]


@pytest.mark.asyncio
async def test_ranking_shows_unpublished_free_text_models_without_manual_scores(
    frontend_client: AsyncClient, auth_headers_system, unique_id: str,
) -> None:
    def model(name: str, *, free: bool = True, output: str = "text") -> AIModelRecord:
        return AIModelRecord(
            provider="openrouter", model_id=f"{name}/{unique_id}", capabilities=(AICapability.LLM_CHAT,),
            input_modalities=("text",), output_modalities=(output,), is_free=free, last_seen_at=None,
            context_length=None, supported_parameters=(),
        )

    base, paid, audio = model("unpublished"), model("paid", free=False), model("audio", output="audio")
    path = "/frontend/api/platform/llm-model-scores"
    try:
        for record in (base, paid, audio):
            await AIModelRecord.set(record)
        stored = await AIModelRecord.get_many([r.ai_model_id for r in (base, paid, audio)])
        assert len(stored) == 3 and stored[base.ai_model_id].is_free
        response = await frontend_client.get(path, headers=auth_headers_system)
        assert response.status_code == 200
        items = [item for item in response.json()["items"] if item["model_id"].endswith(f"/{unique_id}")]
        [item] = items
        assert item["model_id"] == base.model_id
        assert not item["has_overlay_row"] and not item["in_auto"]
        assert item["access"]["origin"] == "zero_price"
        assert item["access"]["context_length"] is None
        assert {"window_missing", "price_expired"} <= set(item["access"]["restrictions"])
        local = await frontend_client.put(path, headers=auth_headers_system, json={
            "provider": "inference", "model_id": base.model_id, "capability": "llm_chat",
            "enabled": False, "editorial_prior": 0.0,
        })
        assert local.status_code == 400
    finally:
        _ = await AIModelRecord.objects.filter(
            ai_model_id__in=[r.ai_model_id for r in (base, paid, audio)]
        ).delete()


@pytest.mark.asyncio
async def test_llm_model_score_upsert_requires_catalog(
    frontend_client: AsyncClient,
    auth_headers_system,
    unique_id: str,
) -> None:
    response = await frontend_client.put(
        "/frontend/api/platform/llm-model-scores",
        headers=auth_headers_system,
        json={
            "provider": "openrouter",
            "model_id": f"missing/catalog-{unique_id}",
            "capability": "llm_chat",
            "enabled": True,
            "editorial_prior": 0.0,
        },
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_llm_model_score_editorial_prior_outside_cap_is_422(
    frontend_client: AsyncClient,
    auth_headers_system,
    unique_id: str,
) -> None:
    response = await frontend_client.put(
        "/frontend/api/platform/llm-model-scores",
        headers=auth_headers_system,
        json={
            "provider": "openrouter",
            "model_id": f"cap-{unique_id}",
            "capability": "llm_chat",
            "enabled": True,
            "editorial_prior": 6,
        },
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_llm_model_score_overlay_upsert_updates_existing_row(
    unique_id: str,
) -> None:
    provider = "groq"
    model_id = f"unit/overlay-{unique_id}"

    created = await LLMModelScore.upsert_result_by_provider_model_id_and_capability(
        provider=provider,
        model_id=model_id,
        capability="llm_chat",
        enabled=True,
        editorial_prior=1.0,
        note="initial",
    )
    assert created.created is True
    assert created.row.editorial_prior == 1.0
    assert created.row.note == "initial"

    updated = await LLMModelScore.upsert_result_by_provider_model_id_and_capability(
        provider=provider,
        model_id=model_id,
        capability="llm_chat",
        enabled=False,
        editorial_prior=-1.0,
        note="forced",
    )
    row = await LLMModelScore.by_provider_model_id_and_capability(provider=provider, model_id=model_id, capability="llm_chat")
    assert updated.created is False
    assert row is not None
    assert row.editorial_prior == -1.0
    assert row.enabled is False
    assert row.note == "forced"

    _ = await LLMModelScore.delete_by_provider_model_id_and_capability(provider=provider, model_id=model_id, capability="llm_chat")


@pytest.mark.asyncio
async def test_llm_model_scores_list_reads_redis_cooldown(
    frontend_client: AsyncClient,
    auth_headers_system,
    unique_id: str,
) -> None:
    provider = "openrouter"
    model_id = f"unit/test-cooldown-{unique_id}"
    await AIModelRecord.set(
        AIModelRecord(
            provider=provider,
            model_id=model_id,
            capabilities=(AICapability.LLM_CHAT,),
            input_modalities=("text",),
            output_modalities=("text",),
            context_length=262144,
            supported_parameters=("tools",),
            is_free=True,
            last_seen_at=utcnow(),
            free_reason="zero_price_catalog",
            payload={"name": "Cooldown Unit"},
        )
    )
    upsert_response = await frontend_client.put(
        "/frontend/api/platform/llm-model-scores",
        headers=auth_headers_system,
        json={
            "provider": provider,
            "model_id": model_id,
            "capability": "llm_chat",
            "enabled": True,
            "editorial_prior": 0.0,
        },
    )
    assert upsert_response.status_code == 200

    settings = get_settings()
    configs = llm_call_configs_for_provider_model(
        provider=provider,
        model_id=model_id,
        settings=settings,
    )
    if not configs:
        pytest.fail("openrouter must be configured for free-pool in test settings")
    request = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    response = httpx2.Response(429, text="rate limited by provider", request=request)
    http_error = httpx2.HTTPStatusError("429", request=request, response=response)
    redis = RedisClient(settings.database.redis_url)
    cooldowns = CandidateCooldownStore(redis)
    for candidate in configs:
        await cooldowns.set_cooldown(candidate, 40, error=http_error)
    try:
        list_response = await frontend_client.get(
            "/frontend/api/platform/llm-model-scores",
            headers=auth_headers_system,
        )
        assert list_response.status_code == 200
        list_body = list_response.json()
        scored = next(
            row
            for row in list_body["items"]
            if row["provider"] == provider and row["model_id"] == model_id
        )
        assert scored["availability"] == "cooldown"
        assert scored["error_class"] == AIProviderErrorClass.RATE_LIMITED.value
        assert scored["http_status"] == 429
        assert "rate limited by provider" in scored["error_text"]
        assert scored["cooldown_seconds"] is not None
        assert scored["cooldown_seconds"] > 0
        provider_chip = next(row for row in list_body["providers"] if row["provider"] == provider)
        assert provider_chip["availability"] in {"available", "cooldown"}
    finally:
        _ = await redis.delete(*(cooldown_redis_key(candidate) for candidate in configs))
        _ = await LLMModelScore.delete_by_provider_model_id_and_capability(
            provider=provider,
            model_id=model_id,
            capability="llm_chat",
        )

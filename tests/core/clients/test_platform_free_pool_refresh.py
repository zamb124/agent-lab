from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import pytest
from fastapi import FastAPI, Request
from oxyde import atomic

from core.ai.free_pool import (
    PlatformFreeModelRecord,
    PlatformFreeModelsCache,
    compute_platform_free_record_scores,
    fetch_artificial_analysis_indices,
    fetch_platform_free_pool,
    parse_platform_free_models,
    serialize_platform_free_models,
)
from core.ai.free_spend import (
    FreeSpendConfirmation,
    FreeSpendDecision,
    change_free_spend,
    free_spend_policies,
    lock_free_spend_policy,
)
from core.ai.models import AIModelRecord, FreeProviderApproval
from core.ai.providers import PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER, AICapability
from core.ai.scoring import PlatformModelScoreOverlay
from core.clients.redis_client import RedisClient
from core.config import BaseSettings, get_settings
from core.config.models import (
    FreeProviderQuota,
    GroqProviderConfig,
    LLMConfig,
    OpenRouterProviderConfig,
)
from core.db.advisory_lock import session_advisory_lock
from core.utils.time import utcnow
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.llm_runtime import confirm_emulated_free, emulated_model_policy


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER)
async def test_operator_decision_at_admission(
    provider: str, unique_id: str, platform_redis_client: RedisClient,
) -> None:
    """The selecting process and Router must agree, including after a revocation."""
    settings = get_settings()
    llm = LLMConfig.model_validate({provider: {"api_key": unique_id, "api_keys": [unique_id + "-second"]}})
    replica = llm.model_copy(deep=True)
    async with session_advisory_lock(settings.database.shared_url, "tests:free_spend", provider, wait_timeout=60):
        assert await FreeProviderApproval.get(provider) is None
        initial = (await free_spend_policies(llm, platform_redis_client))[provider]
        assert initial.spend == "unconfirmed" and initial.key_count == 2
        quota = FreeProviderQuota(
            requests_per_minute=8, requests_per_day=50, project_requests_per_minute=4,
        ) if initial.quota_required else None
        decision = FreeSpendDecision(
            provider=provider, version=initial.version,
            confirmation=FreeSpendConfirmation(
                hard_limit_verified=True, valid_until=utcnow() + timedelta(hours=1), quota=quota,
            ),
        )
        try:
            await change_free_spend(llm, decision, actor_id=unique_id)
            selected = (await free_spend_policies(llm, platform_redis_client))[provider]
            assert selected.spend == "confirmed" and selected.quota == quota
            async with atomic(using="shared"):
                assert await lock_free_spend_policy(replica, provider, redis=platform_redis_client) == selected
            single_key = LLMConfig.model_validate({provider: {"api_key": unique_id}})
            async with atomic(using="shared"):
                assert (await lock_free_spend_policy(single_key, provider, redis=platform_redis_client)).spend == "changed"
            revoke = FreeSpendDecision(provider=provider, version=selected.version, confirmation=None)
            await change_free_spend(llm, revoke, actor_id=unique_id)
            async with atomic(using="shared"):
                assert (await lock_free_spend_policy(replica, provider, redis=platform_redis_client)).spend == "unconfirmed"
        finally:
            _ = await FreeProviderApproval.delete_by_id(provider)


def _free_record(*, unique_id: str) -> PlatformFreeModelRecord:
    return PlatformFreeModelRecord(
        provider="groq",
        id=f"keep-{unique_id}",
        score=12.0,
        context_length=8192,
        supported_parameters=("tools",),
        input_modalities=("text",),
        output_modalities=("text",),
        free_reason="account_free_tier",
    )


def _llm_update_without_free_pool_keys(**provider_overrides: object) -> dict[str, object]:
    update: dict[str, object] = {provider: None for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER}
    update.update(provider_overrides)
    return update


def _settings_without_free_pool_keys():
    live = get_settings()
    return live.model_copy(
        update={"llm": live.llm.model_copy(update=_llm_update_without_free_pool_keys())}
    )


@dataclass(frozen=True, slots=True)
class SeededPool:
    client: RedisClient
    key: str
    snapshot: str

    async def assert_unchanged(self) -> None:
        assert await self.client.get(self.key) == self.snapshot


@pytest.fixture
async def seeded_pool(
    unique_id: str, platform_free_cache_key: str, platform_redis_client: RedisClient,
) -> SeededPool:
    key = platform_free_cache_key
    snapshot = serialize_platform_free_models([_free_record(unique_id=unique_id)])
    assert await platform_redis_client.set(key, snapshot, ttl=120) is True
    return SeededPool(platform_redis_client, key, snapshot)


@pytest.mark.asyncio
async def test_blocked_providers_drop_out_before_refresh(seeded_pool: SeededPool, catalog_router: BaseSettings) -> None:
    catalog_router.llm.groq = GroqProviderConfig(api_key="sk-test", smoke_model="test")
    confirm_emulated_free(catalog_router.llm, "groq")
    catalog_router.llm.platform_free_pool.enabled = True
    cache = PlatformFreeModelsCache(seeded_pool.client, catalog_router)
    item, = parse_platform_free_models(seeded_pool.snapshot)
    assert await cache.read_records(catalog_router.llm) == []
    record = AIModelRecord(provider=item.provider, model_id=item.id, capabilities=(AICapability.LLM_CHAT,))
    try:
        _ = await AIModelRecord.set(record)
        assert await cache.read_records(catalog_router.llm) == []
        record.context_length = 4096
        record.payload = {"max_input_tokens": 2000, "max_completion_tokens": 500}
        _ = await AIModelRecord.set(record)
        assert await cache.read_records(catalog_router.llm) == []
        record.last_seen_at = utcnow()
        _ = await AIModelRecord.set(record)
        updated, = await cache.read_records(catalog_router.llm)
        assert (updated.context_length, updated.input_token_limit, updated.max_tokens) == (4096, 2000, 500)
        record.context_length = item.context_length
        record.payload = {}
        _ = await AIModelRecord.set(record)
        assert await cache.read_records(catalog_router.llm) == [item]
        catalog_router.llm.platform_free_pool.allow_training = False
        assert await cache.read_records(catalog_router.llm) == []
        catalog_router.llm.platform_free_pool.allow_training = True
        catalog_router.proxy.router.providers["groq"] = "proxy"
        catalog_router.proxy.enabled = False
        assert await cache.read_records(catalog_router.llm) == []
        catalog_router.proxy.enabled = True
        catalog_router.proxy.proxies = ["https://proxy.test"]
        assert await cache.read_records(catalog_router.llm) == [item]
        record.is_free = False
        _ = await AIModelRecord.set(record)
        assert await cache.read_records(catalog_router.llm) == []
        record.is_free = None
        _ = await AIModelRecord.set(record)
        assert await cache.read_records(catalog_router.llm) == [item]
        catalog_router.proxy.router.providers["groq"] = "blocked"
        assert await cache.read_records(catalog_router.llm) == []
    finally:
        _ = await AIModelRecord.delete_by_id(record.ai_model_id)
    catalog_router.llm.openrouter = OpenRouterProviderConfig(api_key="sk-test", base_url="http://127.0.0.1:1")
    catalog_router.proxy.router.providers["openrouter"] = "blocked"
    assert await fetch_artificial_analysis_indices(catalog_router) == {}
    await seeded_pool.assert_unchanged()


@pytest.mark.asyncio
async def test_refresh_publishes_authoritative_empty_pool(seeded_pool: SeededPool) -> None:
    result = await PlatformFreeModelsCache(seeded_pool.client, _settings_without_free_pool_keys()).refresh()
    assert result["count"] == 0
    payload = await seeded_pool.client.get(seeded_pool.key)
    assert payload and parse_platform_free_models(payload) == []


@pytest.mark.asyncio
async def test_refresh_aa_http_500_still_publishes_healthy_provider(
    seeded_pool: SeededPool,
    emulator_server: EmulatorServer,
    catalog_router: BaseSettings,
) -> None:
    app = FastAPI()
    queries: list[str] = []

    @app.get("/benchmarks", status_code=500)
    async def failed_benchmarks(request: Request) -> dict[str, str]:
        assert request.headers["authorization"] == "Bearer sk-test"
        assert request.headers["x-title"] == "Platform Test"
        queries.append(request.query_params["source"])
        return {"error": "aa fail"}

    with emulator_server.serve(app) as url:
        catalog_router.llm.openrouter = OpenRouterProviderConfig(
            api_key="sk-test", base_url=url, site_url="https://platform.example", site_name="Platform Test",
        )
        catalog_router.llm.groq = GroqProviderConfig(api_key="sk-test", smoke_model="test")
        confirm_emulated_free(catalog_router.llm, "groq")
        item, = parse_platform_free_models(seeded_pool.snapshot)
        record = AIModelRecord(
            context_length=8192,
            provider="groq", model_id=f"new-{item.id}", capabilities=(AICapability.LLM_CHAT,), last_seen_at=utcnow(),
            input_modalities=("text",), output_modalities=("text",),
        )
        try:
            _ = await AIModelRecord.set(record)
            result = await PlatformFreeModelsCache(seeded_pool.client, catalog_router).refresh()
            assert queries == ["artificial-analysis"]
            assert result["redis_ok"] is True
            records = parse_platform_free_models(await seeded_pool.client.get(seeded_pool.key))
            assert record.model_id in {row.id for row in records}
            assert item.id not in {row.id for row in records}
        finally:
            _ = await AIModelRecord.delete_by_id(record.ai_model_id)


async def test_slow_refresh_cannot_overwrite_a_newer_publication(seeded_pool: SeededPool) -> None:
    cache = PlatformFreeModelsCache(seeded_pool.client, _settings_without_free_pool_keys())
    _ = await cache.refresh()
    records = parse_platform_free_models(seeded_pool.snapshot)
    with pytest.raises(RuntimeError, match="changed during publication"):
        await cache._write(records, expected=seeded_pool.snapshot)
    current = await seeded_pool.client.get(seeded_pool.key)
    assert current and parse_platform_free_models(current) == []


async def test_free_candidates_have_no_implicit_provider_cutoff(
    seeded_pool: SeededPool, unique_id: str, catalog_router: BaseSettings,
) -> None:
    llm = catalog_router.llm
    llm.openrouter = OpenRouterProviderConfig(api_key="test-key")
    confirm_emulated_free(llm, "openrouter")
    cache = PlatformFreeModelsCache(seeded_pool.client, catalog_router)
    rows = [
        AIModelRecord(
            provider="openrouter", model_id=f"vendor/{unique_id}-{index}:free",
            capabilities=(AICapability.LLM_CHAT,), input_modalities=("text",), output_modalities=("text",),
            is_free=True, context_length=8192,
        )
        for index in range(60)
    ]
    try:
        _ = await AIModelRecord.publish_catalog("openrouter", rows, authoritative=False)
        _ = await cache.rescore()
        assert {row.model_id for row in rows} <= {record.id for record in await cache.available_records(llm)}
        _ = await AIModelRecord.objects.filter(ai_model_id=rows[-1].ai_model_id).update(last_seen_at=None)
        assert "openrouter" not in await AIModelRecord.fresh_chat_catalogs(
            frozenset({"openrouter"}), utcnow() - timedelta(seconds=30),
        )
        assert rows[-1].model_id not in {record.id for record in await cache.read_records(llm)}
    finally:
        _ = await AIModelRecord.objects.filter(ai_model_id__in=[row.ai_model_id for row in rows]).delete()


async def test_refresh_cannot_renew_expired_prices(
    seeded_pool: SeededPool, unique_id: str, catalog_router: BaseSettings,
) -> None:
    catalog_router.llm.openrouter = OpenRouterProviderConfig(api_key="sk-test")
    llm = catalog_router.llm
    confirm_emulated_free(llm, "openrouter")
    llm.platform_free_pool.enabled = True
    cache = PlatformFreeModelsCache(seeded_pool.client, catalog_router)
    model = AIModelRecord(
        context_length=8192,
        provider="openrouter", model_id=unique_id, is_free=True, capabilities=(AICapability.LLM_CHAT,),
        input_modalities=("text",), output_modalities=("text",),
    )
    try:
        _ = await AIModelRecord.publish_catalog("openrouter", [model], authoritative=False)
        _ = await cache.rescore()
        assert unique_id in {row.id for row in await cache.read_records(llm)}
        model.last_seen_at = utcnow() - timedelta(seconds=llm.platform_free_pool.cache_ttl_seconds + 1)
        _ = await AIModelRecord.set(model)
        _ = await cache.rescore()
        assert unique_id not in {row.id for row in await cache.read_records(llm)}
        snapshot = parse_platform_free_models(await seeded_pool.client.get(seeded_pool.key))
        assert unique_id not in {row.id for row in snapshot}
    finally:
        _ = await AIModelRecord.delete_by_id(model.ai_model_id)


def test_rescore_pool_record_without_catalog_raises() -> None:
    record = PlatformFreeModelRecord(
        provider="groq",
        id="missing-from-catalog",
        score=1.0,
        context_length=None,
        supported_parameters=(),
        input_modalities=("text",),
        output_modalities=("text",),
        free_reason="account_free_tier",
    )
    with pytest.raises(ValueError, match="is missing from the catalog"):
        _ = compute_platform_free_record_scores(
            [record],
            catalog_records=[],
            overlays=None,
        )


@pytest.mark.asyncio
async def test_rescore_removes_last_disabled_candidate(
    seeded_pool: SeededPool,
    unique_id: str,
) -> None:
    groq_model = AIModelRecord(
        context_length=8192,
        provider="groq",
        model_id=f"disabled-{unique_id}",
        capabilities=(AICapability.LLM_CHAT,),
        input_modalities=("text",),
        output_modalities=("text",),
    )
    _ = await AIModelRecord.set(groq_model)
    existing = await AIModelRecord.list_unordered_by_provider_and_capability("groq", AICapability.LLM_CHAT)
    live = get_settings()
    settings = live.model_copy(
        update={
            "proxy": live.proxy.model_copy(update={"router": emulated_model_policy()}),
            "llm": live.llm.model_copy(
                update=_llm_update_without_free_pool_keys(
                    groq=GroqProviderConfig(
                        api_key="sk-test",
                        smoke_model="llama-3.1-8b-instant",
                    ),
                )
            )
        }
    )
    confirm_emulated_free(settings.llm, "groq")
    overlays = {
        (row.provider, row.model_id): PlatformModelScoreOverlay(
            enabled=False,
            editorial_prior=0.0,
            note=None,
        )
        for row in existing
    }
    try:
        result = await PlatformFreeModelsCache(seeded_pool.client, settings).rescore(overlays=overlays)
        assert result["count"] == 0
        payload = await seeded_pool.client.get(seeded_pool.key)
        assert payload and parse_platform_free_models(payload) == []
    finally:
        stored_row = await AIModelRecord.by_provider_and_model_id("groq", groq_model.model_id)
        if stored_row is not None:
            _ = await stored_row.delete()


@pytest.mark.asyncio
async def test_fetch_skips_unconfigured_provider_and_keeps_configured(
    unique_id: str, platform_redis_client: RedisClient,
) -> None:
    groq_model = AIModelRecord(
        context_length=8192,
        provider="groq",
        model_id=f"live-{unique_id}",
        last_seen_at=utcnow(),
        capabilities=(AICapability.LLM_CHAT,),
        input_modalities=("text",),
        output_modalities=("text",),
    )
    openrouter_model = AIModelRecord(
        context_length=8192,
        provider="openrouter",
        model_id=f"ignored-{unique_id}:free",
        capabilities=(AICapability.LLM_CHAT,),
        input_modalities=("text",),
        output_modalities=("text",),
        is_free=True,
        free_reason="zero_price_catalog",
    )
    _ = await AIModelRecord.set(groq_model)
    _ = await AIModelRecord.set(openrouter_model)
    live = get_settings()
    settings = live.model_copy(
        update={
            "proxy": live.proxy.model_copy(update={"router": emulated_model_policy()}),
            "llm": live.llm.model_copy(
                update=_llm_update_without_free_pool_keys(
                    groq=GroqProviderConfig(
                        api_key="sk-test",
                        smoke_model="llama-3.1-8b-instant",
                    ),
                )
            )
        }
    )
    confirm_emulated_free(settings.llm, "groq")
    try:
        snapshot = await fetch_platform_free_pool(settings, redis=platform_redis_client)
        ids = [(row.provider, row.id) for row in snapshot.records]
        assert set(ids) <= snapshot.catalog.keys()
        assert ("openrouter", openrouter_model.model_id) not in snapshot.catalog
        assert ("groq", groq_model.model_id) in ids
        assert ("openrouter", openrouter_model.model_id) not in ids
    finally:
        for provider, model_id in (
            ("groq", groq_model.model_id),
            ("openrouter", openrouter_model.model_id),
        ):
            stored_row = await AIModelRecord.by_provider_and_model_id(provider, model_id)
            if stored_row is not None:
                _ = await stored_row.delete()

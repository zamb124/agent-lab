from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from fastapi import FastAPI

from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.free_pool import (
    PlatformFreeModelRecord,
    PlatformFreeModelsCache,
    compute_platform_free_record_scores,
    fetch_platform_free_pool,
    parse_platform_free_models,
    serialize_platform_free_models,
)
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from core.ai.scoring import PlatformModelScoreOverlay
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.config.models import (
    BothubProviderConfig,
    CerebrasProviderConfig,
    GitHubModelsProviderConfig,
    GoogleLLMProviderConfig,
    GroqProviderConfig,
    HuggingFaceProviderConfig,
    MistralProviderConfig,
    NvidiaProviderConfig,
    OpenRouterProviderConfig,
    SambaNovaProviderConfig,
    ZAIProviderConfig,
)
from tests.fixtures.emulators import EmulatorServer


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
    update: dict[str, object] = {
        "openrouter": OpenRouterProviderConfig(api_key=None),
        "bothub": BothubProviderConfig(api_key=None),
        "groq": GroqProviderConfig(api_key=None),
        "cerebras": CerebrasProviderConfig(api_key=None),
        "google": GoogleLLMProviderConfig(api_key=None),
        "github": GitHubModelsProviderConfig(api_key=None),
        "huggingface": HuggingFaceProviderConfig(api_key=None),
        "nvidia": NvidiaProviderConfig(api_key=None),
        "mistral": MistralProviderConfig(api_key=None),
        "zai": ZAIProviderConfig(api_key=None),
        "sambanova": SambaNovaProviderConfig(api_key=None),
    }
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
    unique_id: str, monkeypatch: pytest.MonkeyPatch, platform_redis_client: RedisClient,
) -> AsyncIterator[SeededPool]:
    key = f"llm:platform:free_models:test:{unique_id}"
    monkeypatch.setattr("core.ai.free_pool.PLATFORM_FREE_MODELS_CACHE_KEY", key)
    snapshot = serialize_platform_free_models([_free_record(unique_id=unique_id)])
    assert await platform_redis_client.set(key, snapshot, ttl=120) is True
    try:
        yield SeededPool(platform_redis_client, key, snapshot)
    finally:
        _ = await platform_redis_client.delete(key)


@pytest.mark.asyncio
async def test_refresh_empty_records_keeps_existing_redis(
    seeded_pool: SeededPool,
    unique_id: str,
) -> None:
    with pytest.raises(RuntimeError, match="empty records"):
        await PlatformFreeModelsCache(seeded_pool.client, _settings_without_free_pool_keys()).refresh()
    await seeded_pool.assert_unchanged()
    parsed = parse_platform_free_models(seeded_pool.snapshot)
    assert parsed[0].id == f"keep-{unique_id}"


@pytest.mark.asyncio
async def test_refresh_aa_http_500_does_not_change_redis(
    seeded_pool: SeededPool,
    emulator_server: EmulatorServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = FastAPI()

    @app.get("/benchmarks", status_code=500)
    async def failed_benchmarks() -> dict[str, str]:
        return {"error": "aa fail"}

    live = get_settings()
    settings = live.model_copy(
        update={
            "llm": live.llm.model_copy(
                update={
                    "openrouter": OpenRouterProviderConfig(
                        api_key="sk-test",
                        site_url="https://platform.example",
                        site_name="Platform Test",
                    )
                }
            )
        }
    )
    with emulator_server.serve(app) as url:
        monkeypatch.setattr(
            "core.ai.adapters.openrouter._OPENROUTER_BENCHMARKS_URL", f"{url}/benchmarks",
        )
        with pytest.raises(AIProviderAdapterError):
            await PlatformFreeModelsCache(seeded_pool.client, settings).refresh()
        await seeded_pool.assert_unchanged()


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
        compute_platform_free_record_scores(
            [record],
            catalog_records=[],
            overlays=None,
        )


@pytest.mark.asyncio
async def test_rescore_empty_records_does_not_write_redis(
    seeded_pool: SeededPool,
    unique_id: str,
) -> None:
    groq_model = AIModelRecord(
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
    overlays = {
        (row.provider, row.model_id): PlatformModelScoreOverlay(
            enabled=False,
            editorial_prior=0.0,
            note=None,
        )
        for row in existing
    }
    try:
        with pytest.raises(RuntimeError, match="empty records"):
            await PlatformFreeModelsCache(seeded_pool.client, settings).rescore(overlays=overlays)
        await seeded_pool.assert_unchanged()
    finally:
        stored_row = await AIModelRecord.by_provider_and_model_id("groq", groq_model.model_id)
        if stored_row is not None:
            _ = await stored_row.delete()


@pytest.mark.asyncio
async def test_fetch_skips_unconfigured_provider_and_keeps_configured(
    unique_id: str,
) -> None:
    groq_model = AIModelRecord(
        provider="groq",
        model_id=f"live-{unique_id}",
        capabilities=(AICapability.LLM_CHAT,),
        input_modalities=("text",),
        output_modalities=("text",),
    )
    openrouter_model = AIModelRecord(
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
    try:
        snapshot = await fetch_platform_free_pool(settings)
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

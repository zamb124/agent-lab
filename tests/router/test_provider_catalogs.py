"""System discovery through the compiled gateway, without an upstream account."""

import pytest
from fastapi import FastAPI, HTTPException, Request

from core.ai.adapters import create_model_catalog_adapter_registry
from core.clients.redis_client import RedisClient
from core.config import BaseSettings
from core.types import JsonObject
from core.utils.time import utcnow
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.llm_runtime import confirm_emulated_free


async def test_public_discovery_does_not_send_credentials_or_probe_models(
    catalog_router: BaseSettings, emulator_server: EmulatorServer,
) -> None:
    from core.ai.providers import PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS, AICapability
    from core.config.models import AITunnelProviderConfig, CloudRuFoundationConfig

    supplier = FastAPI()
    calls: list[str] = []

    @supplier.api_route("/{section:path}", methods=["GET", "POST"])
    async def read(section: str, request: Request) -> JsonObject:
        calls.append(section)
        assert request.method == "GET" and not request.query_params
        assert "authorization" not in request.headers and "x-linnex-service" not in request.headers
        if section == "cloud":
            if len(calls) == 1:
                raise HTTPException(status_code=503)
            return {"data": [
                {"id": "auto", "metadata": {"type": "llm", "endpoints": []}},
                {"id": "vendor/embedding-chat", "function_calling": True, "structure_output": True,
                 "context_length": 8192, "metadata": {
                    "type": "llm", "is_billable": True, "prompt_tokens_cost": 0, "generated_tokens_cost": 0,
                    "input_modalities": ["text", "image"], "output_modalities": ["text"],
                    "endpoints": [{"path": "/v1/chat/completions", "method": "POST"}],
                }},
            ]}
        return {
            "chat": {
                "hidden": {"hidden": True, "modalities": {"input": ["text"], "output": ["text"]}},
                "visible": {"modalities": {"input": ["text"], "output": ["text"]},
                            "prompt_cost": 30, "completion_cost": 120, "cache_discount": 0.5,
                            "price_tiers": [{"min_prompt_tokens": 25000, "prompt_cost": 60}]},
            },
            "images": {
                name: {"supports_generation": flag, "modalities": {"input": ["text", "image"], "output": ["image"]}}
                for name, flag in (("draw", True), ("edit-only", False))
            },
            "embeddings": {"vector": {"modalities": {"input": ["text"], "output": ["embedding"]}}},
            "rerank": {"rank": {"modalities": {"input": ["text"], "output": ["rerank"]}}},
            "videos": {"movie": {}},
        }

    with emulator_server.serve(supplier) as origin:
        catalog_router.llm.cloud_ru = CloudRuFoundationConfig(models_url=origin + "/cloud")
        catalog_router.llm.aitunnel = AITunnelProviderConfig(
            models_url=origin + "/tunnel", base_url=origin, api_key="private-test-key",
        )
        registry = create_model_catalog_adapter_registry(catalog_router)
        cloud = registry.get("cloud_ru")
        assert cloud.can_discover() and not cloud.is_configured()
        assert not {"cloud_ru", "aitunnel"} & PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS
        [record] = await cloud.list_models()
        assert record.model_id == "vendor/embedding-chat" and record.is_free is None
        assert record.supports_tools and record.supports_json_schema and record.context_length == 8192
        assert AICapability.LLM_VISION in record.capabilities and AICapability.EMBEDDING not in record.capabilities
        models = {m.model_id: m for m in await registry.get("aitunnel").list_models()}
        assert set(models) == {"hidden", "visible", "draw", "edit-only", "vector", "rank"}
        assert not models["hidden"].capabilities and not models["edit-only"].capabilities
        assert models["draw"].capabilities == (AICapability.IMAGE_GEN,)
        assert models["vector"].capabilities == (AICapability.EMBEDDING,)
        assert models["rank"].capabilities == (AICapability.RERANK,)
        assert "pricing" not in models["visible"].payload
        assert models["visible"].pricing == {
            "currency": "RUB", "input_per_million": 30, "output_per_million": 120, "cache_read_discount": 0.5,
            "tiers": [{"currency": "RUB", "min_input_tokens": 25000, "input_per_million": 60}],
        }
        assert calls == ["cloud", "cloud", "tunnel"]


@pytest.mark.usefixtures("free_catalog")
@pytest.mark.catalog_writer
async def test_requesty_key_scoped_free_pool(
    catalog_router: BaseSettings, emulator_server: EmulatorServer,
    platform_redis_client: RedisClient, platform_free_cache_key: str, unique_id: str,
) -> None:
    """Compiled gateway → authenticated catalog → SQL → ranked Redis pool → Flow pins."""
    from core.ai.adapters.catalog_base import AIProviderAdapterError
    from core.ai.free_pool import PlatformFreeModelsCache
    from core.ai.llm_models_service import LLMModelsService
    from core.ai.models import AIModelRecord
    from core.ai.providers import AICapability
    from core.clients.scheduler_client import SchedulerClient
    from core.clients.service_client import ServiceClient
    from core.config.models import OpenRouterProviderConfig, RequestyProviderConfig

    app = FastAPI()
    calls: list[str] = []
    zero: JsonObject = {"input_price": 0, "output_price": 0, "cached_price": 0}
    base: JsonObject = {"api": "chat", "supports_output_text": True, **zero}
    free_id = f"vendor/embedding-{unique_id}"
    free: JsonObject = {
        **base, "id": free_id, "context_window": 262144, "max_output_tokens": 8192,
        "supports_tool_calling": True, "supports_output_json_schema": True, "supports_vision": True,
        "supports_reasoning": True, "reasoning": {"supported_efforts": ["none", "low"]},
        "pricing": [{"prompt_tokens_threshold": 0, **zero}], "data_used_for_training": False,
        "data_retention": True, "data_retention_days": 30,
    }
    conflicts: list[JsonObject] = [
        {"input_price": 1e-9}, {"output_price": 1}, {"output_price": False}, {"input_price": "0"},
        {"cached_price": 1}, {"other_price": 0.01}, {"pricing": []}, {"pricing": None},
        {"pricing": [zero, {**zero, "output_price": 1}]}, {"pricing": [{"input_price": 0}]},
        {"pricing_adjustments": [{"multiplier": 1}]}, {"discount_percentage": 100},
        {"supports_output_text": False}, {"api": "embedding"}, {"retires": 1},
    ]
    rows: list[JsonObject] = [free, {"id": f"{unique_id}:free", "api": "chat", "supports_output_text": True}]
    rows.extend({**base, "id": f"{unique_id}-{idx}", **change} for idx, change in enumerate(conflicts))
    ids = [f"requesty:{row['id']}" for row in rows]

    @app.get("/v1/models")
    async def catalog(request: Request) -> JsonObject:
        calls.append(request.method)
        assert request.headers["authorization"] == "Bearer test-requesty"
        assert not request.query_params and "x-linnex-service" not in request.headers
        return {"object": "list", "data": rows}

    with emulator_server.serve(app) as origin:
        llm = catalog_router.llm
        llm.openrouter = OpenRouterProviderConfig(api_key="")
        llm.requesty = RequestyProviderConfig(api_key="YOUR_REQUESTY_API_KEY", models_url=origin + "/v1/models")
        cache = PlatformFreeModelsCache(platform_redis_client, catalog_router)
        service = LLMModelsService(SchedulerClient(ServiceClient()), cache, catalog_router)
        assert "requesty" not in service.get_configured_providers()
        llm.requesty.api_key = "test-requesty"
        assert "requesty" in service.get_configured_providers()
        assert "openrouter" not in service.get_configured_providers()
        try:
            assert (await service.refresh_free_pool())["providers"] == []
            assert calls == ["GET"]
            chat = await AIModelRecord.get_many(ids)
            assert ids[0] in chat and ids[-2] not in chat
            assert all(AICapability.LLM_CHAT in row.capabilities for row in chat.values())
            assert (await service.refresh_free_pool(scheduled=True))["providers"] == []
            assert calls == ["GET"]
            assert await service.sync_models_by_provider("requesty") == len(rows)
            stored = await AIModelRecord.get_many(ids)
            assert set(stored) == set(ids)
            assert [k for k, row in stored.items() if row.is_free] == [ids[0]]
            candidate = stored[ids[0]]
            assert AICapability.EMBEDDING not in candidate.capabilities
            assert candidate.supports_json_schema and candidate.supports_tools
            assert candidate.payload["provider_metadata"] == free
            assert candidate.payload["reasoning"] == free["reasoning"]

            async def restrictions(*, spend: str = "confirmed") -> list[str]:
                ranking = await cache.ranking({})
                assert ranking.providers["requesty"].spend == spend
                [row] = [item for item in ranking.models if (item.catalog.provider, item.catalog.model_id) == ("requesty", free_id)]
                assert row.access.origin == "zero_price"
                assert row.access.context_length == 262144
                return list(row.access.restrictions)

            assert await restrictions(spend="unconfirmed") == ["spend_unconfirmed"]
            confirm_emulated_free(llm, "requesty")
            assert await restrictions() == ["awaiting_refresh"]
            assert (await cache.refresh())["providers"] == ["requesty"]
            assert await restrictions() == []
            _ = await AIModelRecord.objects.filter(ai_model_id=ids[0]).update(last_seen_at=None)
            assert await restrictions() == ["price_expired"]
            assert await cache.read_records(llm) == []
            assert (await service.refresh_free_pool(scheduled=True))["providers"] == ["requesty"]
            assert await restrictions() == []
            assert calls == ["GET"] * 3
            # The targeted refresh must preserve non-chat rows published by full discovery.
            after = await AIModelRecord.get_many(ids)
            assert after[ids[-2]] == stored[ids[-2]]
            [selected] = await cache.read_records(llm)
            assert selected.id == free_id and selected.free_reason == "verified_zero_price"
            assert selected.context_length == 262144 and selected.max_tokens == 8192
            assert "image" in selected.input_modalities and "tools" in selected.supported_parameters
            assert [item["value"] for item in await cache.read_linnex_llms_model_options()] == [ids[0]]
            assert await platform_redis_client.get(platform_free_cache_key)
            llm.platform_free_pool.allow_training = False
            llm.platform_free_pool.max_retention_days = 29
            assert await restrictions() == ["privacy_blocked"]
            assert await cache.read_records(llm) == []
            llm.platform_free_pool.max_retention_days = 30
            assert await cache.read_records(llm) == [selected]
            llm.requesty.api_key = "test-rotated"
            assert await restrictions(spend="changed") == ["spend_changed"]
            assert await cache.read_records(llm) == []
            llm.requesty.api_key = None
            assert await cache.read_records(llm) == []
            llm.requesty.api_key = "test-requesty"
            llm.platform_free_pool.zero_spend["requesty"].valid_until = utcnow()
            assert await restrictions(spend="expired") == ["spend_expired"]
            assert await cache.read_records(llm) == []
            confirm_emulated_free(llm, "requesty")
            assert await cache.read_records(llm) == [selected]
            rows[:] = [free, {**free, "output_price": 1}]
            with pytest.raises(AIProviderAdapterError):
                _ = await service.sync_models_by_provider("requesty")
            failed = await service.refresh_free_pool()
            assert failed["catalog_failures"] == ["requesty"]
            assert "test-requesty" not in str(failed)
            assert await cache.read_records(llm) == []
            rows[:] = [{**free, "output_price": 1}]
            assert await service.sync_models_by_provider("requesty") == 1
            assert await cache.read_records(llm) == []
            rows[:] = [free]
            assert await service.sync_models_by_provider("requesty") == 1
            assert (await cache.rescore())["providers"] == ["requesty"]
            assert await cache.read_records(llm) == [selected]
            rows.clear()
            assert await service.sync_models_by_provider("requesty") == 0
            assert await cache.read_records(llm) == []
            assert calls == ["GET"] * 8
        finally:
            _ = await AIModelRecord.objects.filter(ai_model_id__in=ids).delete()

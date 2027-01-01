from __future__ import annotations

from typing import final, override

import pytest
from fastapi import FastAPI, Request

from apps.flows.di import FlowsDi
from core.ai.adapters.catalog_base import (
    AIProviderAdapterError,
    BaseModelCatalogAdapter,
    catalog_error_fields,
)
from core.ai.adapters.openai_compatible import OpenAICompatibleModelCatalogAdapter
from core.ai.adapters.openrouter import OpenRouterModelCatalogAdapter
from core.ai.free_pool import PlatformFreeModelsCache, persist_catalog_artificial_analysis
from core.ai.llm_models_service import LLMModelsService
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from core.clients.scheduler_client import SchedulerClient
from core.config import BaseSettings
from core.config.models import (
    GroqProviderConfig,
    LLMConfig,
    NvidiaProviderConfig,
    OpenRouterProviderConfig,
)
from core.types import JsonObject, JsonValue
from core.utils.time import utcnow
from tests.fixtures.emulators import EmulatorServer


@final
class _UnknownProviderAdapter(BaseModelCatalogAdapter):
    provider = "not-a-real-provider"

    @override
    async def list_models(self, *, probe_embeddings: bool = True) -> list[AIModelRecord]:
        raise RuntimeError("list_models must not run")


def _catalog_service(di: FlowsDi, settings: BaseSettings) -> LLMModelsService:
    return LLMModelsService(
        SchedulerClient(di.service_client), PlatformFreeModelsCache(di.redis_client, settings), settings,
    )


def _unconfigured_settings() -> BaseSettings:
    return BaseSettings(
        testing=False,
        llm=LLMConfig(
            openrouter=OpenRouterProviderConfig(api_key=None),
            groq=GroqProviderConfig(api_key=None),
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider",
    ["openrouter", "requesty", "bothub", "groq", "cerebras", "nvidia", "mistral", "zai", "sambanova"],
)
async def test_list_models_unconfigured_raises(provider: str) -> None:
    settings = _unconfigured_settings()
    if provider == "openrouter":
        adapter = OpenRouterModelCatalogAdapter(settings)
    else:
        adapter = OpenAICompatibleModelCatalogAdapter(provider, settings)
    assert adapter.is_configured() is False
    with pytest.raises(ValueError, match="model provider is not configured"):
        _ = await adapter.list_models(probe_embeddings=False)


def test_groq_adapter_is_configured_with_api_keys_only() -> None:
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            groq=GroqProviderConfig(
                api_keys=["sk-extra"],
                smoke_model="openai/gpt-oss-20b",
            ),
        ),
    )
    adapter = OpenAICompatibleModelCatalogAdapter("groq", settings)
    assert adapter.is_configured() is True


def test_nvidia_adapter_is_configured_with_api_keys_only() -> None:
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            nvidia=NvidiaProviderConfig(
                api_keys=["nvapi-extra"],
                smoke_model="openai/gpt-oss-20b",
            ),
        ),
    )
    adapter = OpenAICompatibleModelCatalogAdapter("nvidia", settings)
    assert adapter.is_configured() is True


def test_configured_llm_provider_unknown_raises() -> None:
    adapter = _UnknownProviderAdapter(_unconfigured_settings())
    with pytest.raises(ValueError, match="is not supported for the OpenAI-compatible API"):
        _ = adapter.is_configured()


@pytest.fixture
def groq_catalog(catalog_router: BaseSettings, emulator_server: EmulatorServer, status: int):
    app = FastAPI()
    calls: list[str] = []

    @app.get("/models", status_code=status)
    async def models(request: Request) -> JsonObject:
        assert request.headers["authorization"] == "Bearer sk-test"
        assert not await request.body()
        calls.append(request.method)
        return {"data": []} if status == 200 else {"error": "fail"}

    with emulator_server.serve(app) as url:
        catalog_router.llm.groq = GroqProviderConfig(api_key="sk-test", models_url=f"{url}/models")
        yield catalog_router
        assert calls == ["GET"]


@pytest.mark.parametrize("status", [200, 410, 500])
async def test_catalog_preserves_empty_results_and_http_errors(status: int, groq_catalog: BaseSettings) -> None:
    adapter = OpenAICompatibleModelCatalogAdapter("groq", groq_catalog)
    if status == 200:
        assert await adapter.list_models(probe_embeddings=False) == []
    else:
        with pytest.raises(AIProviderAdapterError, match=f"HTTP {status}") as exc:
            _ = await adapter.list_models(probe_embeddings=False)
        assert exc.value.status_code == status


@pytest.mark.parametrize("status", [200, 500])
@pytest.mark.catalog_writer
async def test_failed_catalog_sync_preserves_existing_records(
    di: FlowsDi, unique_id: str, status: int, groq_catalog: BaseSettings,
) -> None:
    existing = AIModelRecord(
        provider="groq", model_id=f"keep-{unique_id}", capabilities=(AICapability.LLM_CHAT,),
        last_seen_at=utcnow(), context_length=8192, free_policy="charge_review",
    )
    try:
        _ = await AIModelRecord.set(existing)
        service = _catalog_service(di, groq_catalog)
        with pytest.raises(
            RuntimeError if status == 200 else AIProviderAdapterError,
            match="did not return models" if status == 200 else "HTTP 500",
        ):
            _ = await service.sync_models_by_provider("groq")
        retained = await AIModelRecord.get(existing.ai_model_id)
        assert retained is not None and retained.last_seen_at is None
        assert retained.context_length == 8192 and retained.free_policy == "charge_review"
    finally:
        _ = await AIModelRecord.delete_by_id(existing.ai_model_id)


@pytest.mark.asyncio
@pytest.mark.usefixtures("di")
async def test_catalog_sync_keeps_analysis_and_uses_last_provider_record(unique_id: str) -> None:
    from core.ai.models.contracts import ArtificialAnalysisIndices

    analysis = ArtificialAnalysisIndices(intelligence_index=42, model_permaslug=unique_id)
    original = AIModelRecord(provider="groq", model_id=unique_id, artificial_analysis=analysis, availability_status="disabled")
    updated = AIModelRecord(provider="groq", model_id=unique_id, context_length=8192)
    other = AIModelRecord(provider="groq", model_id=f"other-{unique_id}")
    try:
        assert await AIModelRecord.sync_catalog([original, other]) == 2
        assert await AIModelRecord.sync_catalog([original, updated]) == 1
        assert await AIModelRecord.sync_catalog([updated]) == 1
        stored = await AIModelRecord.get(original.ai_model_id)
        assert stored is not None
        assert stored.context_length == 8192
        assert stored.artificial_analysis == analysis
        assert stored.availability_status == "disabled"
        refreshed = analysis.model_copy(update={"intelligence_index": 51})
        stale = updated.model_copy(update={"artificial_analysis": refreshed, "context_length": 32})
        await persist_catalog_artificial_analysis([stale])
        current = await AIModelRecord.get(original.ai_model_id)
        assert current and current.availability_status == "disabled"
        assert current.context_length == 8192 and current.artificial_analysis == refreshed
        recovering = other.model_copy(update={"availability_status": "unavailable"})
        assert await AIModelRecord.sync_catalog([recovering, other]) == 1
        ids = {original.ai_model_id, other.ai_model_id}
        catalog = await AIModelRecord.catalog_entries_by_id_unordered(ids)
        assert catalog[original.ai_model_id].availability_status == "disabled"
        assert catalog[other.ai_model_id].availability_status == "unavailable"
        assert await AIModelRecord.sync_catalog([
            row.model_copy(update={"availability_status": "available"}) for row in (updated, other)
        ]) == 2
        catalog = await AIModelRecord.catalog_entries_by_id_unordered(ids)
        assert catalog[original.ai_model_id].availability_status == "disabled"
        assert catalog[other.ai_model_id].availability_status == "available"
        assert updated.availability_status == "unknown"
        assert updated.artificial_analysis is None
        assert await AIModelRecord.get(other.ai_model_id) is not None
    finally:
        for row in (original, other):
            _ = await AIModelRecord.delete_by_id(row.ai_model_id)


@pytest.mark.parametrize(("inputs", "outputs", "expected"), [
    (("text",), ("image",), {AICapability.IMAGE_GEN}),
    (("image",), ("image",), {AICapability.IMAGE_EDIT}),
    (("image", "text"), ("image",), {AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT}),
    (("image", "text"), ("text",), {AICapability.LLM_VISION}),
    (("text",), ("video",), set()),
    (("text",), ("unknown",), set()),
])
def test_only_advertised_image_capabilities(
    inputs: tuple[str, ...], outputs: tuple[str, ...], expected: set[AICapability],
) -> None:
    result = BaseModelCatalogAdapter._capabilities_from_model_item(
        model_id="vendor/test", input_modalities=inputs, output_modalities=outputs, supported_generation_methods=(),
    )
    media = {AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT, AICapability.LLM_VISION}
    assert set(result) & media == expected
    if not expected:
        assert not result


@pytest.mark.parametrize("price", ["0.0000001", "1e-400", None, {"tier": 1}, True, "unknown"])
def test_paid_image_output_never_free(price: JsonValue) -> None:
    item: JsonObject = {"pricing": {"prompt": "0", "completion": "0", "image_output": price}}
    assert BaseModelCatalogAdapter._pricing_is_free(item) is False


def test_merge_preserves_paid_evidence_and_clears_free_reason() -> None:
    adapter = OpenRouterModelCatalogAdapter(_unconfigured_settings())
    free = AIModelRecord(provider="openrouter", model_id="same", is_free=True, free_reason="zero_price_catalog")
    paid = free.model_copy(update={"is_free": False, "free_reason": None})
    unknown = free.model_copy(update={"is_free": None, "free_reason": None})
    for records in ([free, paid], [paid, free], [unknown, paid, free], [free, paid, unknown]):
        merged, = adapter._merge_model_records(records)
        assert merged.is_free is False and merged.free_reason is None
    for records in ([unknown, free], [free, unknown]):
        merged, = adapter._merge_model_records(records)
        assert merged.is_free is True and merged.free_reason == "zero_price_catalog"


@pytest.fixture
def image_catalog() -> tuple[JsonObject, JsonObject]:
    general: JsonObject = {"data": [
        {"id": model, "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["image"]},
         "pricing": {"prompt": "0", "image_output": "0.2"},
         "endpoints": ["/api/v1/batches" if model == "batch" else "/api/v1/images"]}
        for model in ("draw", "edit", "batch", "unknown")
    ]}
    images: JsonObject = {"data": [
        {"id": model, "supported_parameters": {"input_references": {"min": minimum, "max": 4}}}
        for model, minimum in (("draw", 0), ("edit", 1))
    ]}
    return general, images


async def test_discovery_only_lists_invocable_models(
    image_catalog: tuple[JsonObject, JsonObject], catalog_router: BaseSettings, emulator_server: EmulatorServer, di: FlowsDi,
) -> None:
    supplier = FastAPI()
    general, images = image_catalog

    @supplier.get("/{section:path}")
    async def models(section: str, request: Request) -> JsonObject:
        if section == "images/models":
            return images
        if section == "models" and request.query_params.get("output_modalities") == "text,image":
            return general
        return {"data": []}

    with emulator_server.serve(supplier) as url:
        catalog_router.llm.openrouter = OpenRouterProviderConfig(api_key="sk-test", base_url=url, models_url=f"{url}/models")
        service = _catalog_service(di, catalog_router)
        discovered = await service.discover_model_records_by_provider("openrouter")
        assert sorted(row.model_id for row in discovered) == ["draw", "edit"]
        full = await service.fetch_model_records_by_provider("openrouter")
        assert sorted(row.model_id for row in full) == ["batch", "draw", "edit", "unknown"]


def test_interactive_image_catalog(image_catalog: tuple[JsonObject, JsonObject]) -> None:
    general, images = image_catalog
    adapter = OpenRouterModelCatalogAdapter(_unconfigured_settings())
    records = {item.model_id: item for item in adapter._interactive_records(general, images)}
    assert set(records["draw"].capabilities) == {AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT}
    assert records["edit"].capabilities == (AICapability.IMAGE_EDIT,)
    assert records["edit"].payload["image_parameters"] == {"input_references": {"min": 1, "max": 4}}
    assert not records["unknown"].capabilities and not records["batch"].capabilities
    assert all(item.is_free is False for item in records.values())
    with pytest.raises(ValueError, match="reference bounds"):
        _ = adapter._interactive_records(general, {"data": [
            {"id": "draw", "supported_parameters": {"input_references": {"min": True, "max": 4}}},
        ]})


def test_catalog_error_fields_exclude_response_and_connection_details() -> None:
    error = AIProviderAdapterError("private response", status_code=503)
    error.__cause__ = TimeoutError("private URL")
    assert catalog_error_fields(error) == {
        "error_type": "AIProviderAdapterError", "status_code": 503, "cause_type": "TimeoutError",
    }
    assert catalog_error_fields(ValueError("private payload")) == {"error_type": "ValueError"}

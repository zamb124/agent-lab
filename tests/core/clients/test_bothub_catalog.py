"""BotHub catalog contracts without credentials, network access or paid probes."""

import pytest

from core.ai.adapters.bothub import BotHubModelCatalogAdapter
from core.ai.adapters.model_catalog import create_model_catalog_adapter_registry
from core.ai.providers import AICapability, LLM_PROVIDER_DEFAULT_MODELS_URLS
from core.config import BaseSettings
from core.config.models import BothubProviderConfig
from core.types import JsonArray


def _adapter() -> BotHubModelCatalogAdapter:
    adapter = create_model_catalog_adapter_registry(BaseSettings(testing=True)).get("bothub")
    assert isinstance(adapter, BotHubModelCatalogAdapter)
    return adapter


def test_only_enabled_leaves_declare_their_own_capabilities() -> None:
    data: JsonArray = [
        {"id": "family", "features": ["TEXT_TO_TEXT", "TOOLS"], "contextLength": 32, "children": [
            {"id": "paint", "features": ["TEXT_TO_IMAGE", "IMAGE_TO_IMAGE"], "apiParams": [{"code": "seed"}]},
            {"id": "edit", "features": ["TEXT_TO_IMAGE", "IMAGE_REQUIRED", "IMAGE_TO_IMAGE"]},
            {"id": "movie", "features": ["TEXT_TO_VIDEO", "IMAGE_TO_VIDEO"]},
            {"id": "voice", "features": ["TEXT_TO_AUDIO"], "apiParams": None},
            {"id": "disabled", "features": ["TEXT_TO_TEXT"], "disabledApi": True},
        ]},
        {"id": "inactive", "disabled": True, "children": [{"id": "grouped", "features": ["TEXT_TO_TEXT"]}]},
        {"id": "archived", "deletedAt": "2026-01-01", "features": ["TEXT_TO_TEXT"]},
        {"id": "describe", "features": ["TEXT_TO_TEXT", "IMAGE_TO_TEXT", "DOCUMENT_TO_TEXT", "TOOLS"],
         "contextLength": 8192, "maxTokens": 2048, "children": []},
        {"id": "asr", "features": ["AUDIO_TO_TEXT"]},
        {"id": "rank", "features": ["RERANKER"]},
        {"id": "vector", "features": ["EMBEDDING"], "vectorDimensions": 768},
    ]
    models = {m.model_id: m for m in _adapter()._extract_provider_model_records(data)}
    assert set(models) == {"paint", "edit", "voice", "describe", "asr", "rank", "vector"}
    paint = models["paint"]
    assert paint.capabilities == (AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT)
    assert paint.supported_parameters == ("seed",) and not paint.supports_tools and paint.context_length is None
    assert models["edit"].capabilities == (AICapability.IMAGE_EDIT,)
    assert models["voice"].capabilities == (AICapability.VOICE_TTS,)
    assert models["asr"].capabilities == (AICapability.VOICE_STT,)
    assert models["rank"].capabilities == (AICapability.RERANK,)
    assert models["vector"].capabilities == (AICapability.EMBEDDING,) and models["vector"].native_dimension == 768
    vision = models["describe"]
    assert vision.supports_tools and vision.context_length == 8192 and vision.payload["maxTokens"] == 2048
    assert vision.input_modalities == ("file", "image", "text") and AICapability.LLM_VISION in vision.capabilities


def test_invalid_family_or_duplicate_model_cannot_replace_catalog() -> None:
    adapter = _adapter()
    with pytest.raises(ValueError, match="children"):
        _ = adapter._extract_provider_model_records([{"id": "invalid", "children": {}}])
    with pytest.raises(ValueError, match="duplicate"):
        _ = adapter._extract_provider_model_records([{"id": "duplicate", "features": ["TEXT_TO_TEXT"]}] * 2)


def test_only_exact_chat_offers_without_conflicting_prices_enter_free() -> None:
    adapter = _adapter()
    records = adapter._extract_provider_model_records([
        {"id": "model", "children": [
            {"id": "model:free", "features": ["TEXT_TO_TEXT"]},
            {"id": "model:free-old", "features": ["TEXT_TO_TEXT"]},
            {"id": "conflict:free", "features": ["TEXT_TO_TEXT"], "pricing": {"input": 0, "output": 1}},
            {"id": "embed:free", "features": ["EMBEDDING"]},
        ]},
    ])
    adapter._apply_chat_tariff(records, {"data": [
        {"id": "model:free", "free_chat": True},
        {"id": "conflict:free", "free_chat": True},
        {"id": "embed:free", "free_chat": True},
    ]})
    assert [r.model_id for r in records if r.is_free] == ["model:free"]
    assert records[0].free_reason == "zero_price_catalog"
    adapter._apply_chat_tariff(records, {"data": [{"id": "model:free", "free_chat": False}]})
    assert all(not r.is_free and r.free_reason is None for r in records)


async def test_family_sync_uses_metadata_without_inference() -> None:
    settings = BaseSettings(testing=True)
    settings.llm.bothub = BothubProviderConfig(
        api_key="fixture", models_url=LLM_PROVIDER_DEFAULT_MODELS_URLS["bothub"],
    )
    registry = create_model_catalog_adapter_registry(settings)
    adapter = registry.get("bothub")
    assert not adapter.probe_embeddings_on_sync()
    settings.llm.bothub.models_url = "https://supplier.test/v1/models"
    assert adapter.probe_embeddings_on_sync()
    assert registry.get("inference").probe_embeddings_on_sync()
    yandex = registry.get("yandex")
    assert not yandex.probe_embeddings_on_sync()
    assert await yandex.probe_embedding_dimension("emb://fixture/test") is None

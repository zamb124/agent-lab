"""Loopback catalogs, dimension probes and rerank for the compiled test Router."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI, Request

from core.ai import inference_admission
from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.llm_models_service import LLMModelsService
from core.ai.platform_config import require_ai_platform
from core.ai.providers import (
    EMBEDDING_PROVIDER_SLUGS,
    LLM_PROVIDER_DEFAULT_BASE_URLS,
    OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
)
from core.clients.redis_client import RedisClient
from core.clients.scheduler_client import SchedulerClient
from core.clients.service_client import ServiceClient
from core.config import BaseSettings, get_settings
from core.config.models import LLMConfig
from core.types import JsonObject, JsonValue
from tests.fixtures.emulators import EmulatorServer


def _chat(model: str) -> JsonObject:
    return {
        "id": model,
        "context_length": 32768,
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "supported_parameters": ["tools", "json_schema"],
        "features": ["TEXT_TO_TEXT", "TOOLS"],
        "pricing": {"prompt": "0", "completion": "0"},
    }


def _model_id(provider: str) -> str:
    if provider == "openai":
        return "gpt-4o-mini"
    return f"gpt-fixture-{provider}:free" if provider == "bothub" else f"gpt-fixture-{provider}"


def _catalog(provider: str, section: str, request: Request) -> JsonValue:
    chat = _model_id(provider)
    vector = "text-embedding-fixture"
    if provider == "openai":
        return {"object": "list", "data": [{"id": name} for name in (
            chat, "gpt-4.1", "gpt-4o-mini-tts", "gpt-4o-transcribe", "gpt-5.2-pro",
            "gpt-image-2", "text-embedding-3-small", "gpt-unknown",
        )]}
    if provider == "requesty":
        return {
            "object": "list",
            "data": [
                {
                    "id": chat,
                    "api": "chat",
                    "context_window": 32768,
                    "supports_output_text": True,
                    "input_price": 0,
                    "output_price": 0,
                    "cached_price": 0,
                    "data_used_for_training": False,
                    "data_retention": False,
                }
            ],
        }
    if provider == "aitunnel":
        return {
            "chat": {chat: {"modalities": {"input": ["text"], "output": ["text"]}}},
            "embeddings": {vector: {"modalities": {"input": ["text"], "output": ["embedding"]}}},
        }
    if provider == "cloud_ru":
        return {
            "data": [
                {
                    "id": model,
                    "metadata": {
                        "type": role,
                        "input_modalities": ["text"],
                        "output_modalities": [output],
                        "endpoints": [{"path": f"/v1/{method}", "method": "POST"}],
                    },
                }
                for model, role, output, method in (
                    (chat, "llm", "text", "chat/completions"),
                    (vector, "embedder", "embedding", "embeddings"),
                )
            ]
        }
    embedding: JsonObject = {"id": vector, "features": ["EMBEDDING"], "dimensions": 3}
    if provider == "huggingface" and section == "features":
        return [embedding]
    if provider == "openrouter":
        if section == "benchmarks":
            return {
                "data": [
                    {"model_permaslug": "tencent/hy3", "intelligence_index": 61},
                    {"model_permaslug": "qwen/qwen3-coder", "intelligence_index": 54},
                ]
            }
        if section == "images/models":
            return {"data": []}
        if section == "embeddings/models":
            return {"data": [embedding]}
        if request.query_params.get("output_modalities") == "rerank":
            return {"data": [{"id": "fixture-rerank"}]}
        return {
            "data": [
                _chat(name)
                for name in (chat, "tencent/hy3:free", "qwen/qwen3-coder:free", "openrouter/free")
            ]
        }
    rows: list[JsonValue] = [_chat(chat)]
    if provider in EMBEDDING_PROVIDER_SLUGS and provider != "huggingface":
        rows.append(embedding)
    return rows if provider == "bothub" else {"data": rows}


@pytest.fixture
def local_providers(
    catalog_router: BaseSettings,
    emulator_server: EmulatorServer,
    platform_redis_client: RedisClient,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[LLMModelsService]:
    app = FastAPI()

    @app.get("/{provider}/v1/{section:path}", response_model=None)
    async def models(provider: str, section: str, request: Request) -> JsonValue:
        return _catalog(provider, section, request)

    @app.post("/{provider}/{section:path}", response_model=None)
    async def retrieval(provider: str, section: str) -> JsonValue:
        if section.endswith("/feature-extraction"):
            return [0.25, 0.5, 0.75]
        if section.endswith("/rerank"):
            return {
                "results": [
                    {"index": 0, "relevance_score": 0.95},
                    {"index": 1, "relevance_score": 0.05},
                ]
            }
        assert provider in EMBEDDING_PROVIDER_SLUGS and section.endswith("/embeddings")
        vector = [0.25, 0.5, 0.75] * (512 if provider == "openai" else 1)
        return {"data": [{"index": 0, "embedding": vector}]}

    with emulator_server.serve(app) as origin:
        # Both HF discovery and the probe have a separate, fixed upstream.
        hf = origin + "/huggingface/v1"
        monkeypatch.setattr(inference_admission, "HUGGINGFACE_HUB_MODELS_URL", hf + "/features")
        monkeypatch.setitem(LLM_PROVIDER_DEFAULT_BASE_URLS, "huggingface", hf)
        providers = {
            provider: {
                "api_key": "catalog-fixture",
                "smoke_model": _model_id(provider),
                "base_url": f"{origin}/{provider}/v1",
                "models_url": f"{origin}/{provider}/v1/models",
            }
            for provider in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER
        }
        providers["yandex"]["folder_id"] = "test-folder"
        llm = LLMConfig.model_validate(providers)
        # Router control holds a reference to the per-test configuration.
        for provider in providers:
            setattr(catalog_router.llm, provider, getattr(llm, provider))
        catalog_router.llm.provider = "openrouter"
        monkeypatch.setattr(get_settings(), "llm", catalog_router.llm)
        monkeypatch.setattr(get_settings(), "proxy", catalog_router.proxy)
        monkeypatch.setattr(require_ai_platform(), "llm", catalog_router.llm)
        yield LLMModelsService(
            SchedulerClient(ServiceClient()),
            PlatformFreeModelsCache(platform_redis_client, catalog_router),
            catalog_router,
        )

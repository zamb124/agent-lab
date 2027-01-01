"""One OpenAI discovery through the Rust gateway, SQL and company selectors."""

import pytest
from fastapi import FastAPI, HTTPException, Request

from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.llm_models_service import LLMModelsService
from core.ai.model_limits import ModelTokenLimits
from core.ai.models import AIModelRecord
from core.ai.providers import PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS, AICapability
from core.ai.requirements import AIRequestRequirements, requirement_rejection_reasons
from core.ai.router_catalog import RouterModelCatalog
from core.ai.router_routes import RouterTarget
from core.clients.redis_client import RedisClient
from core.clients.scheduler_client import SchedulerClient
from core.clients.service_client import ServiceClient
from core.config import BaseSettings
from core.config.models import ModelConfig, OpenAIProviderConfig
from core.types import JsonObject
from tests.fixtures.emulators import EmulatorServer


@pytest.mark.catalog_writer
async def test_openai_key_visibility_operations_and_atomic_withdrawal(
    catalog_router: BaseSettings, emulator_server: EmulatorServer, platform_redis_client: RedisClient,
) -> None:
    supplier = FastAPI()
    calls: list[tuple[str, str | None]] = []
    cursor = "ft:gpt-4o-mini:lab&other=1"
    first: JsonObject = {
        "object": "list", "has_more": True, "last_id": cursor,
        "data": [
            {"id": "gpt-4o-mini", "object": "model", "created": 123, "context_length": 1,
             "pricing": {"prompt": 0, "completion": 0}},
            {"id": cursor, "capabilities": ["llm_chat"], "endpoints": ["chat/completions"],
             "supported_parameters": ["tools"], "owner": "secret"},
        ],
    }
    remaining = [
        "gpt-4o-mini-tts", "gpt-4o-transcribe", "gpt-image-2", "gpt-4.1-2025-04-14", "gpt-5.2-pro",
        "gpt-4o-mini-2099-12-31", "text-embedding-3-small", "text-embedding-3-large", "text-embedding-ada-002",
        "omni-moderation-latest", "gpt-realtime", "gpt-4o-search-preview",
    ]
    ids = ["gpt-4o-mini", cursor, *remaining]
    second: JsonObject = {"object": "list", "has_more": False, "data": [{"id": name} for name in remaining]}
    status = 200

    @supplier.api_route("/{path:path}", methods=["GET", "POST"])
    async def catalog(path: str, request: Request) -> JsonObject:
        after = request.query_params.get("after")
        calls.append((request.method, after))
        assert path == "v1/models" and request.method == "GET"
        assert request.headers.get("authorization") == "Bearer catalog-test"
        assert "x-linnex-service" not in request.headers
        if after is None:
            assert not request.query_params
            return first
        assert request.query_params.multi_items() == [("after", cursor)]
        if status != 200:
            raise HTTPException(status_code=status)
        return second

    with emulator_server.serve(supplier) as origin:
        llm = catalog_router.llm
        llm.openai = OpenAIProviderConfig(api_key="catalog-test", base_url=origin + "/v1", models_url=origin + "/v1/models")
        llm.models["openai:gpt-4.1-2025-04-14"] = ModelConfig(context_length=4096)
        cache = PlatformFreeModelsCache(platform_redis_client, catalog_router)
        service = LLMModelsService(SchedulerClient(ServiceClient()), cache, catalog_router)
        assert "openai" not in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS

        async def choices(capability: AICapability) -> list[str | JsonObject]:
            return await service.get_company_model_ids_by_capability(capability, "openai")

        async def allows(model: str, method: str) -> bool:
            target = RouterTarget(
                provider="openai", provider_model=model, company_id="acme", user_id="agent", project_id="app",
                endpoint=origin + "/v1", revision="first", model_id="test/model", egress="direct",
                methods=["chat/completions", "responses"], byok_task=AICapability.LLM_CHAT,
            )
            catalog = await RouterModelCatalog.load([target])
            return catalog.supports(target, method)

        chat = AICapability.LLM_CHAT
        previous = await AIModelRecord.list_unordered_by_provider("openai")
        try:
            assert await service.sync_models_by_provider("openai") == len(ids)
            assert calls == [("GET", None), ("GET", cursor)]
            models = {row.model_id: row for row in await AIModelRecord.list_unordered_by_provider("openai")}
            mini = models["gpt-4o-mini"]
            assert mini.created == 123 and mini.supports_tools and mini.supports_json_schema
            assert mini.supports_vision and mini.is_free is None and mini.pricing is None
            assert ModelTokenLimits.from_catalog(mini.payload) == ModelTokenLimits(128_000, None, 16_384)
            assert models["gpt-4.1-2025-04-14"].context_length == 4096
            assert not models[cursor].capabilities and not models[cursor].supports_tools
            assert "owner" not in models[cursor].payload
            assert models["gpt-4o-mini-tts"].capabilities == (AICapability.VOICE_TTS,)
            assert models["gpt-4o-transcribe"].capabilities == (AICapability.VOICE_STT,)
            assert await choices(AICapability.IMAGE_GEN) == await choices(AICapability.IMAGE_EDIT) == ["gpt-image-2"]
            storage = catalog_router.rag.embedding.api.dimension
            for name, native in (("text-embedding-3-small", 1536), ("text-embedding-3-large", 3072)):
                assert models[name].mrl_output_dimension == (storage if storage < native else None)
            assert models["text-embedding-ada-002"].mrl_output_dimension is None
            assert await choices(AICapability.EMBEDDING) == sorted(
                name for name, eligible in (
                    ("text-embedding-3-small", storage <= 1536),
                    ("text-embedding-3-large", storage <= 3072),
                    ("text-embedding-ada-002", storage == 1536),
                ) if eligible
            )
            assert models["text-embedding-3-large"].native_dimension == 3072
            assert models["text-embedding-3-small"].native_dimension == 1536
            expected = ["gpt-4.1-2025-04-14", "gpt-4o-mini", "gpt-4o-search-preview"]
            for capability in (chat, AICapability.LLM_SUMMARIZE, AICapability.LLM_FORMAT_MARKDOWN, AICapability.LLM_CODEGEN):
                assert await choices(capability) == expected
            assert await choices(AICapability.LLM_VISION) == expected[:2]
            needs_tools = AIRequestRequirements(tools_required=True, vision_required=True, structured_output=True)
            assert not requirement_rejection_reasons(mini, chat, needs_tools)
            assert "tools" in requirement_rejection_reasons(models["gpt-4o-search-preview"], chat, needs_tools)
            assert await allows("gpt-4o-mini", "chat/completions")
            assert await allows("gpt-5.2-pro", "responses")
            assert not await allows("gpt-5.2-pro", "chat/completions")
            assert not await allows("gpt-4o-search-preview", "responses")
            assert not await allows("gpt-4o-transcribe", "chat/completions")
            assert not await allows("missing", "chat/completions")
            incomplete: list[tuple[int, JsonObject]] = [
                (403, {}),
                (200, {"object": "list", "data": [{"id": "gpt-4o-mini"}], "has_more": False}),
                (200, {"object": "list", "data": [{"id": "gpt-4.1"}]}),
                (200, {"object": "list", "data": [{"id": cursor}], "has_more": True, "last_id": cursor}),
            ]
            for status, second in incomplete:
                with pytest.raises(AIProviderAdapterError):
                    _ = await service.sync_models_by_provider("openai")
                assert await choices(chat) == expected
                assert calls[-2:] == [("GET", None), ("GET", cursor)]
            first = {"object": "list", "data": [{"id": "gpt-4o-mini"}]}
            assert await service.sync_models_by_provider("openai") == 1
            assert await choices(chat) == ["gpt-4o-mini"]
            assert not await allows("gpt-5.2-pro", "responses")
            first = {"object": "list", "data": []}
            assert await service.sync_models_by_provider("openai") == 0
            assert not await choices(chat)
            assert not await allows("gpt-4o-mini", "responses")
            assert len(calls) == 2 * (1 + len(incomplete)) + 2
        finally:
            # A complete publication can withdraw models outside this test's ID set.
            _ = await AIModelRecord.objects.filter(provider="openai", model_id__in=ids).delete()
            if previous:
                _ = await AIModelRecord.sync_catalog(previous)

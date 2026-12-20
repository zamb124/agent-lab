"""
Тесты Registry API.

Реальный сервис, flows загружаются из agents/.
"""

import pytest
from httpx2 import AsyncClient, Response

from apps.flows.di import FlowsDi
from apps.flows.realtime.registry_operations import registry_provider_options
from core.ai.company_settings import (
    METADATA_KEY,
    CompanyAIProviders,
    CompanyCustomOpenAICompatibleProvider,
)
from core.ai.free_pool import (
    PLATFORM_FREE_MODELS_CACHE_KEY,
    PlatformFreeModelRecord,
    PlatformFreeModelsCache,
    serialize_platform_free_models,
)
from core.ai.llm_models_service import LLMModelsService
from core.ai.models import AIModelRecord
from core.ai.providers import (
    LINNEX_LLM_AUTO_MODEL,
    LINNEX_LLM_PROVIDER,
    LINNEX_LLMS_DISPLAY_LABEL,
    OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
    PROVIDER_LITSERVE,
    AICapability,
)
from core.clients.redis_client import RedisClient
from core.clients.scheduler_client import SchedulerClient
from core.clients.service_client import ServiceClient
from core.config import get_settings
from core.config.models import (
    BothubProviderConfig,
    CailaProviderConfig,
    CerebrasProviderConfig,
    DeepInfraProviderConfig,
    GitHubModelsProviderConfig,
    GoogleLLMProviderConfig,
    GroqProviderConfig,
    HuggingFaceProviderConfig,
    LLMConfig,
    MistralProviderConfig,
    NvidiaProviderConfig,
    OpenAIProviderConfig,
    OpenRouterProviderConfig,
    PlatformFreePoolConfig,
    SambaNovaProviderConfig,
    YandexLLMProviderConfig,
    ZAIProviderConfig,
)
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonArray, parse_json_object, require_json_array, require_json_object


@pytest.mark.asyncio
async def test_registry_custom_provider_catalog_uses_label_ref_and_capability_model(
    di: FlowsDi,
    unique_id: str,
) -> None:
    """Custom-провайдер компании: опция с label и ссылкой custom:<id>, модель — model_by_capability."""
    company = Company(
        company_id=f"registry-custom-{unique_id}",
        name="Registry custom",
        metadata={
            METADATA_KEY: CompanyAIProviders(
                custom_providers=[
                    CompanyCustomOpenAICompatibleProvider(
                        id="corp",
                        label="Corp LLM",
                        base_url="https://llm.example.test/v1",
                        api_key_encrypted="encrypted",
                        capabilities=["llm_chat"],
                        model_by_capability={"llm_chat": "chat-model"},
                    )
                ]
            ).to_metadata_dict()
        },
    )
    user = User(user_id=f"registry-user-{unique_id}", name="User", active_company_id=company.company_id)
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        catalog = di.llm_models_service
        custom, = registry_provider_options(
            [], catalog.get_company_custom_providers_by_capability(AICapability.LLM_CHAT),
            llms_display_label=LINNEX_LLMS_DISPLAY_LABEL,
        )
        assert not isinstance(custom, str)
        assert custom.model_dump(mode="json", exclude_none=True) == {
            "value": "custom:corp", "label": "Corp LLM", "kind": "custom", "custom_id": "corp",
        }
        assert catalog.get_company_custom_providers_by_capability(AICapability.LLM_VISION) == []
        assert await catalog.get_company_model_ids_by_capability(
            AICapability.LLM_CHAT, "custom:corp"
        ) == ["chat-model"]
        assert await catalog.company_model_groups(AICapability.LLM_CHAT, ["custom:corp"]) == {"custom:corp": ["chat-model"]}
        assert await catalog.company_model_groups(AICapability.LLM_VISION, ["custom:corp"]) == {"custom:corp": []}
        with pytest.raises(ValueError, match="Unknown custom provider"):
            _ = await catalog.company_model_groups(AICapability.LLM_CHAT, ["custom:missing"])
    finally:
        reset_context(token)


def test_registry_platform_provider_options_labels_linnex_llm():
    options = registry_provider_options(
        ["openrouter", LINNEX_LLM_PROVIDER], [],
        llms_display_label=LINNEX_LLMS_DISPLAY_LABEL,
    )
    assert options[0] == "openrouter"
    assert not isinstance(options[1], str)
    assert options[1].model_dump(mode="json", exclude_none=True) == {
        "value": LINNEX_LLM_PROVIDER,
        "label": LINNEX_LLMS_DISPLAY_LABEL,
        "kind": "virtual",
    }


@pytest.mark.asyncio
async def test_linnex_llm_models_are_virtual_and_not_read_from_repository(
    di: FlowsDi,
) -> None:
    payload = serialize_platform_free_models(
        [
            PlatformFreeModelRecord(
                provider="openrouter",
                id="qwen/qwen3-coder:free",
                score=96,
                context_length=262144,
                supported_parameters=("tools", "response_format"),
                input_modalities=("text",),
                output_modalities=("text",),
            )
        ]
    )
    previous = await di.redis_client.get(PLATFORM_FREE_MODELS_CACHE_KEY)
    ttl = get_settings().llm.platform_free_pool.cache_ttl_seconds
    written = await di.redis_client.set(PLATFORM_FREE_MODELS_CACHE_KEY, payload, ttl=ttl)
    assert written is True
    try:
        assert await di.llm_models_service.get_model_ids_by_provider_capability(
            LINNEX_LLM_PROVIDER,
            AICapability.LLM_CHAT,
        ) == [
            {
                "value": LINNEX_LLM_AUTO_MODEL,
                "label": LINNEX_LLM_AUTO_MODEL,
                "kind": "auto",
            },
            {
                "value": "openrouter:qwen/qwen3-coder:free",
                "label": "openrouter / qwen/qwen3-coder:free",
                "kind": "free_model",
                "provider": "openrouter",
                "model_id": "qwen/qwen3-coder:free",
                "score": 96,
                "context_length": 262144,
                "max_tokens": None,
                "supported_parameters": ["tools", "response_format"],
                "input_modalities": ["text"],
                "output_modalities": ["text"],
                "free_reason": "verified_zero_price",
            },
        ]
    finally:
        if previous is None:
            _ = await di.redis_client.delete(PLATFORM_FREE_MODELS_CACHE_KEY)
        else:
            restored = await di.redis_client.set(
                PLATFORM_FREE_MODELS_CACHE_KEY,
                previous,
                ttl=ttl,
            )
            assert restored is True


def _models_service(llm: LLMConfig) -> LLMModelsService:
    live = get_settings()
    settings = live.model_copy(update={"llm": llm})
    return LLMModelsService(
        SchedulerClient(ServiceClient()),
        PlatformFreeModelsCache(RedisClient(live.database.redis_url), settings),
        settings,
    )


def test_configured_providers_follow_canonical_provider_order():
    service = _models_service(LLMConfig(
            openrouter=OpenRouterProviderConfig(api_key="test-key"),
            bothub=BothubProviderConfig(api_key="test-key"),
            groq=GroqProviderConfig(api_key="test-key"),
            cerebras=CerebrasProviderConfig(api_key="test-key"),
            google=GoogleLLMProviderConfig(api_key="test-key"),
            github=GitHubModelsProviderConfig(api_key="test-key"),
            huggingface=HuggingFaceProviderConfig(api_key="test-key"),
            nvidia=NvidiaProviderConfig(api_key="test-key"),
            mistral=MistralProviderConfig(api_key="test-key"),
            zai=ZAIProviderConfig(api_key="test-key"),
            sambanova=SambaNovaProviderConfig(api_key="test-key"),
            deepinfra=DeepInfraProviderConfig(api_key="test-key"),
            caila=CailaProviderConfig(api_key="test-key"),
            openai=OpenAIProviderConfig(api_key="test-key"),
            yandex=YandexLLMProviderConfig(api_key="test-key", folder_id="folder"),
            platform_free_pool=PlatformFreePoolConfig(enabled=True),
        )
    )
    assert service.get_configured_providers() == [
        LINNEX_LLM_PROVIDER,
        *OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
        PROVIDER_LITSERVE,
    ]


def test_linnex_llm_available_with_account_free_tier_provider():
    service = _models_service(
        LLMConfig(
            groq=GroqProviderConfig(api_key="test-key"),
            platform_free_pool=PlatformFreePoolConfig(enabled=True),
        )
    )
    assert service.get_configured_providers() == [
        LINNEX_LLM_PROVIDER,
        "groq",
        PROVIDER_LITSERVE,
    ]


def _items(response: Response) -> JsonArray:
    assert response.status_code == 200
    return require_json_array(parse_json_object(response.content)["items"])


class TestRegistryModels:
    @pytest.mark.asyncio
    async def test_default_models_are_strings(self, client: AsyncClient) -> None:
        models = _items(await client.get("/flows/api/v1/registry/models/values"))
        assert all(isinstance(model_id, str) for model_id in models)

    @pytest.mark.asyncio
    async def test_unknown_capability_is_400(self, client: AsyncClient) -> None:
        response = await client.get(
            "/flows/api/v1/registry/models/values",
            params={"capability": "not_a_capability"},
        )
        assert response.status_code == 400


@pytest.mark.asyncio
async def test_registry_providers_values_linnex_llms_label(client: AsyncClient) -> None:
    response = await client.get(
        "/flows/api/v1/registry/providers/values",
        headers={"Host": "linnex.io"},
    )
    items = _items(response)
    linnex_llm = next(
        item for item in items
        if isinstance(item, dict) and item.get("value") == LINNEX_LLM_PROVIDER
    )
    assert linnex_llm["label"] == "Linnex LLMs"


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.parametrize("capability", ["llm_chat", "image_gen"])
async def test_grouped_catalog_matches_every_provider(client: AsyncClient, capability: str) -> None:
    root = "/flows/api/v1/registry"
    params = {"capability": capability}
    providers = await client.get(f"{root}/providers/values", params=params)
    grouped = await client.get(f"{root}/providers/values", params={**params, "include_models": "true"})
    groups = [require_json_object(item) for item in _items(grouped)]
    assert [group["provider"] for group in groups] == _items(providers)
    if capability == "llm_chat":
        assert len(groups) > 1
    for group in groups:
        assert set(group) == {"provider", "models"}
        option = group["provider"]
        key = option if isinstance(option, str) else require_json_object(option)["value"]
        assert isinstance(key, str)
        models = await client.get(f"{root}/models/values", params={**params, "provider": key})
        assert group["models"] == _items(models)
    rejected = await client.get(f"{root}/providers/values", params={"include_models": "true", "capability": "invalid"})
    assert rejected.status_code == 400


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
async def test_model_projection_is_scoped_and_capability_filtered(unique_id: str) -> None:
    first, second, absent = (f"registry-{i}-{unique_id}" for i in range(3))
    chat, image = AICapability.LLM_CHAT, AICapability.IMAGE_GEN
    records = [
        AIModelRecord(provider=first, model_id="shared", capabilities=(chat, image)),
        AIModelRecord(provider=first, model_id="image-only", capabilities=(image,)),
        AIModelRecord(provider=second, model_id="shared", capabilities=(chat,)),
        AIModelRecord(provider=first, model_id="alpha", capabilities=(chat,)),
    ]
    try:
        for record in records:
            _ = await AIModelRecord.set(record)
        assert await AIModelRecord.model_ids_by_providers_asc([], chat) == {}
        grouped = await AIModelRecord.model_ids_by_providers_asc([second, first, absent], chat)
        assert list(grouped) == [second, first, absent]
        assert grouped == {first: ["alpha", "shared"], second: ["shared"], absent: []}
        assert await AIModelRecord.model_ids_by_providers_asc([first], chat) == {first: grouped[first]}
        assert await AIModelRecord.model_ids_by_providers_asc([second], image) == {second: []}
        results = await AIModelRecord.model_ids_by_providers_asc([first], image)
        assert results[first] == ["image-only", "shared"]
    finally:
        for record in records:
            _ = await AIModelRecord.objects.filter(ai_model_id=record.ai_model_id).delete()

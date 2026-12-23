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
    PROVIDER_INFERENCE,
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
from core.types import (
    JsonArray,
    JsonObject,
    parse_json_object,
    require_json_array,
    require_json_object,
)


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
        assert custom.model_dump(mode="json", exclude_none=True) == {
            "value": "custom:corp", "label": "Corp LLM", "kind": "custom", "custom_id": "corp",
        }
        assert catalog.get_company_custom_providers_by_capability(AICapability.LLM_VISION) == []
        assert await catalog.get_company_model_ids_by_capability(
            AICapability.LLM_CHAT, "custom:corp"
        ) == ["chat-model"]
        assert await catalog.company_model_groups(AICapability.LLM_CHAT, ["custom:corp"]) == {"custom:corp": ["chat-model"]}
        assert await catalog.company_model_groups(AICapability.LLM_VISION, ["custom:corp"]) == {"custom:corp": []}
        for ref in ("custom:missing", "custom: corp", "custom:corp ", "custom:"):
            with pytest.raises(ValueError, match="Unknown custom provider"):
                _ = await catalog.company_model_groups(AICapability.LLM_CHAT, [ref])
    finally:
        reset_context(token)


def test_registry_platform_provider_options_labels_linnex_llm():
    options = registry_provider_options(
        ["openrouter", LINNEX_LLM_PROVIDER], [],
        llms_display_label=LINNEX_LLMS_DISPLAY_LABEL,
    )
    assert options[0].model_dump(mode="json", exclude_none=True) == {
        "value": "openrouter", "label": "OpenRouter", "kind": "platform",
    }
    assert options[1].model_dump(mode="json", exclude_none=True) == {
        "value": LINNEX_LLM_PROVIDER,
        "label": LINNEX_LLMS_DISPLAY_LABEL,
        "kind": "virtual",
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("di")
async def test_linnex_llm_snapshot_respects_disablement_before_refresh(
    platform_free_cache_key: str, platform_redis_client: RedisClient, unique_id: str,
) -> None:
    model_id = f"qwen/{unique_id}:free"
    payload = serialize_platform_free_models(
        [
            PlatformFreeModelRecord(
                provider="openrouter",
                id=model_id,
                score=96,
                context_length=262144,
                supported_parameters=("tools", "response_format"),
                input_modalities=("text",),
                output_modalities=("text",),
            )
        ]
    )
    llm = LLMConfig(openrouter=OpenRouterProviderConfig(api_key="test-key"))
    service = _models_service(llm, redis=platform_redis_client)
    assert await platform_redis_client.set(platform_free_cache_key, payload, ttl=120)
    assert await service.get_model_ids_by_provider_capability(
        LINNEX_LLM_PROVIDER,
        AICapability.LLM_CHAT,
    ) == [
        {
            "value": LINNEX_LLM_AUTO_MODEL,
            "label": LINNEX_LLM_AUTO_MODEL,
            "kind": "auto",
        },
        {
            "value": f"openrouter:{model_id}",
            "label": f"OpenRouter / {model_id}",
            "kind": "free_model",
            "provider": "openrouter",
            "model_id": model_id,
            "score": 96,
            "context_length": 262144,
            "max_tokens": None,
            "supported_parameters": ["tools", "response_format"],
            "input_modalities": ["text"],
            "output_modalities": ["text"],
            "free_reason": "verified_zero_price",
        },
    ]
    vision = await service.company_model_groups(AICapability.LLM_VISION, [LINNEX_LLM_PROVIDER])
    assert vision[LINNEX_LLM_PROVIDER] == []

    async def free_option() -> JsonObject:
        groups = await service.company_model_groups(AICapability.LLM_CHAT, [LINNEX_LLM_PROVIDER])
        assert all(
            isinstance(entry, dict) and entry.get("value") != "auto" for entry in groups[LINNEX_LLM_PROVIDER]
        )
        option = groups[LINNEX_LLM_PROVIDER][0]
        assert isinstance(option, dict) and option["value"] == "free"
        return option

    assert "unavailable_reason" not in await free_option()
    blocked = AIModelRecord(provider="openrouter", model_id=model_id, availability_status="disabled")
    try:
        _ = await AIModelRecord.set(blocked)
        assert (await free_option())["unavailable_reason"] == "no_models"
        assert await service.get_model_ids_by_provider_capability(LINNEX_LLM_PROVIDER, AICapability.LLM_CHAT) == [
            {"value": LINNEX_LLM_AUTO_MODEL, "label": LINNEX_LLM_AUTO_MODEL, "kind": "auto"},
        ]
    finally:
        _ = await AIModelRecord.delete_by_id(blocked.ai_model_id)
    llm.platform_free_pool.enabled = False
    assert await service.get_model_ids_by_provider_capability(LINNEX_LLM_PROVIDER, AICapability.LLM_CHAT) == [
        {"value": LINNEX_LLM_AUTO_MODEL, "label": LINNEX_LLM_AUTO_MODEL, "kind": "auto"},
    ]


def _models_service(llm: LLMConfig, *, redis: RedisClient | None = None) -> LLMModelsService:
    live = get_settings()
    settings = live.model_copy(update={"llm": llm})
    return LLMModelsService(
        SchedulerClient(ServiceClient()),
        PlatformFreeModelsCache(redis or RedisClient(live.database.redis_url), settings),
        settings,
    )


def test_configured_providers_follow_canonical_provider_order():
    service = _models_service(LLMConfig(
            openrouter=OpenRouterProviderConfig(api_key="test-key"),
            bothub=BothubProviderConfig(api_key="test-key"),
            groq=GroqProviderConfig(api_key="test-key"),
            cerebras=CerebrasProviderConfig(api_key="test-key"),
            google=GoogleLLMProviderConfig(api_key="test-key"),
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
        PROVIDER_INFERENCE,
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
        PROVIDER_INFERENCE,
    ]


def _items(response: Response) -> JsonArray:
    assert response.status_code == 200
    return require_json_array(parse_json_object(response.content)["items"])


class TestRegistryModels:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("params", [{}, {"provider": ""}, {"provider": " openai"}])
    async def test_models_require_explicit_provider(self, client: AsyncClient, params: dict[str, str]) -> None:
        response = await client.get("/flows/api/v1/registry/models/values", params=params)
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_unknown_capability_is_400(self, client: AsyncClient) -> None:
        response = await client.get(
            "/flows/api/v1/registry/models/values",
            params={"capability": "not_a_capability", "provider": "openai"},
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
        option = require_json_object(group["provider"])
        assert option["kind"] in ("platform", "virtual", "custom")
        assert option["label"]
        key = option["value"]
        assert isinstance(key, str)
        models = await client.get(f"{root}/models/values", params={**params, "provider": key})
        assert group["models"] == _items(models)
        if option.get("unavailable_reason") == "not_connected":
            assert option["kind"] == "platform" and group["models"] == []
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
        for status in ("disabled", "unavailable"):
            _ = await AIModelRecord.objects.filter(ai_model_id=records[0].ai_model_id).update(availability_status=status)
            page = await AIModelRecord.model_ids_by_providers_asc([first, second], chat)
            assert page[first] == ["alpha", {"value": "shared", "label": "shared", "unavailable_reason": status}]
            assert page[second] == ["shared"]
            catalog = await AIModelRecord.catalog_entries_by_id_unordered({r.ai_model_id for r in records})
            assert {key for key, row in catalog.items() if row.usable_for(chat)} == {r.ai_model_id for r in records[2:]}
    finally:
        for record in records:
            _ = await AIModelRecord.objects.filter(ai_model_id=record.ai_model_id).delete()

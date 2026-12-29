"""Provider-neutral free model catalog: filtering, ranking and cache."""

import pytest

from core.ai.free_pool import (
    PlatformFreeModelRecord,
    compute_platform_free_record_scores,
    free_options_for_capability,
    linnex_llms_model_options_from_records,
    parse_platform_free_models,
    platform_free_model_policy_for_provider,
    platform_free_records_from_model_records,
    serialize_platform_free_models,
    sort_platform_free_records,
)
from core.ai.models import AIModelRecord, ArtificialAnalysisIndices
from core.ai.providers import OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER, AICapability
from core.ai.scoring import PlatformModelScoreOverlay
from core.config import get_settings
from core.config.base import BaseSettings
from core.config.models import (
    CerebrasProviderConfig,
    GoogleLLMProviderConfig,
    GroqProviderConfig,
    HuggingFaceProviderConfig,
    LLMConfig,
    MistralProviderConfig,
    NvidiaProviderConfig,
    SambaNovaProviderConfig,
    ZAIProviderConfig,
)
from core.types import JsonObject


def _settings_stub() -> BaseSettings:
    llm = LLMConfig(
        groq=GroqProviderConfig(api_key="test-key"),
        cerebras=CerebrasProviderConfig(api_key="test-key"),
        google=GoogleLLMProviderConfig(api_key="test-key"),
        huggingface=HuggingFaceProviderConfig(api_key="test-key"),
        nvidia=NvidiaProviderConfig(api_key="test-key"),
        mistral=MistralProviderConfig(api_key="test-key"),
        zai=ZAIProviderConfig(api_key="test-key"),
        sambanova=SambaNovaProviderConfig(api_key="test-key"),
    )
    return get_settings().model_copy(update={"llm": llm})


def test_catalog_free_records_prefers_larger_models_and_keeps_router_last_by_score() -> None:
    catalog = [
        AIModelRecord(
            provider="openrouter",
            model_id="small/model-8b:free",
            capabilities=(AICapability.LLM_CHAT,),
            input_modalities=("text",),
            output_modalities=("text",),
            context_length=32768,
            supported_parameters=("temperature",),
            created=1,
            is_free=True,
            free_reason="zero_price_catalog",
            payload={"name": "Small 8B"},
        ),
        AIModelRecord(
            provider="openrouter",
            model_id="large/model-120b:free",
            capabilities=(AICapability.LLM_CHAT,),
            input_modalities=("text",),
            output_modalities=("text",),
            context_length=8192,
            supported_parameters=("response_format",),
            created=1,
            is_free=True,
            free_reason="zero_price_catalog",
            payload={"name": "Large 120B"},
        ),
        AIModelRecord(
            context_length=8192,
            provider="openrouter",
            model_id="paid/model-405b",
            capabilities=(AICapability.LLM_CHAT,),
            input_modalities=("text",),
            output_modalities=("text",),
            is_free=False,
        ),
        AIModelRecord(
            context_length=8192,
            provider="openrouter",
            model_id="openrouter/free",
            capabilities=(AICapability.LLM_CHAT,),
            input_modalities=("text",),
            output_modalities=("text",),
            is_free=True,
            free_reason="zero_price_catalog",
            payload={"name": "Free Router"},
        ),
    ]
    records = sort_platform_free_records(
        compute_platform_free_record_scores(
            platform_free_records_from_model_records(catalog, settings=_settings_stub()),
            catalog_records=catalog,
            overlays=None,
        ),
        max_candidates=10,
    )

    assert [(record.provider, record.id, record.free_reason) for record in records] == [
        ("openrouter", "large/model-120b:free", "verified_zero_price"),
        ("openrouter", "small/model-8b:free", "verified_zero_price"),
        ("openrouter", "openrouter/free", "verified_zero_price"),
    ]


def test_catalog_free_records_reject_paid_non_text_or_non_chat_models() -> None:
    records = platform_free_records_from_model_records(
        [
            AIModelRecord(
                context_length=8192,
                provider="openrouter",
                model_id="vendor/model-80b:free",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
                is_free=True,
            ),
            AIModelRecord(
                context_length=8192,
                provider="openrouter",
                model_id="paid/model",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
                is_free=False,
            ),
            AIModelRecord(
                context_length=8192,
                provider="openrouter",
                model_id="vision-only-free",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("image",),
                output_modalities=("text",),
                is_free=True,
            ),
            AIModelRecord(
                context_length=8192,
                provider="openrouter",
                model_id="embedding-free",
                capabilities=(AICapability.EMBEDDING,),
                input_modalities=("text",),
                output_modalities=("embeddings",),
                is_free=True,
            ),
        ],
        settings=_settings_stub(),
    )

    assert [(record.provider, record.id) for record in records] == [
        ("openrouter", "vendor/model-80b:free")
    ]


def test_catalog_bothub_record_preserves_capability_metadata_from_adapter_sync() -> None:
    records = platform_free_records_from_model_records(
        [
            AIModelRecord(
                provider="bothub",
                model_id="llama-3.3-70b-instruct:free",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("file", "text"),
                output_modalities=("text",),
                supported_parameters=("tool_choice", "tools"),
                context_length=131072,
                is_free=True,
                free_reason="zero_price_catalog",
                payload={"label": "llama-3.3-70B Instruct Free", "maxTokens": 8192},
            )
        ],
        settings=_settings_stub(),
    )

    assert len(records) == 1
    record = records[0]
    assert record.provider == "bothub"
    assert record.id == "llama-3.3-70b-instruct:free"
    assert record.context_length == 131072
    assert record.max_tokens == 8192
    assert record.supported_parameters == ("tool_choice", "tools")
    assert record.input_modalities == ("file", "text")
    assert record.output_modalities == ("text",)


def test_platform_free_model_cache_roundtrips_provider_and_capability_metadata() -> None:
    records = platform_free_records_from_model_records(
        [
            AIModelRecord(
                provider="openrouter",
                model_id="vendor/model-70B:free",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("image", "text"),
                output_modalities=("text",),
                context_length=131072,
                supported_parameters=("response_format", "tools"),
                created=42,
                is_free=True,
                free_reason="zero_price_catalog",
                payload={
                    "name": "Vendor 70B", "max_output_tokens": 8192,
                    "top_provider": {"max_prompt_tokens": 32768, "max_completion_tokens": 2048},
                },
            )
        ],
        settings=_settings_stub(),
    )

    parsed = parse_platform_free_models(serialize_platform_free_models(records))

    assert len(parsed) == 1
    assert parsed[0].provider == "openrouter"
    assert parsed[0].id == "vendor/model-70B:free"
    assert parsed[0].score == 0.0
    assert parsed[0].context_length == 131072
    assert parsed[0].input_token_limit == 32768
    assert parsed[0].max_tokens == 2048
    assert parsed[0].supported_parameters == ("response_format", "tools")
    assert parsed[0].input_modalities == ("image", "text")
    assert parsed[0].output_modalities == ("text",)
    assert parsed[0].created == 42


def test_platform_free_model_sort_is_power_first_then_capabilities_then_confidence() -> None:
    records = sort_platform_free_records(
        [
            PlatformFreeModelRecord(
                provider="openrouter",
                id="verified-unknown",
                score=0,
                context_length=1_048_576,
                supported_parameters=("tools",),
                input_modalities=("text",),
                output_modalities=("text",),
                free_reason="verified_zero_price",
            ),
            PlatformFreeModelRecord(
                provider="groq",
                id="llama-3.1-8b-instant",
                score=8,
                context_length=4096,
                supported_parameters=(),
                input_modalities=("text",),
                output_modalities=("text",),
                free_reason="account_free_tier",
            ),
            PlatformFreeModelRecord(
                provider="bothub",
                id="verified-8b",
                score=8,
                context_length=4096,
                supported_parameters=(),
                input_modalities=("text",),
                output_modalities=("text",),
                free_reason="verified_zero_price",
            ),
        ],
        max_candidates=10,
    )

    assert [(record.provider, record.id) for record in records] == [
        ("bothub", "verified-8b"),
        ("groq", "llama-3.1-8b-instant"),
        ("openrouter", "verified-unknown"),
    ]


def test_compute_platform_free_record_scores_uses_aa_and_overlay() -> None:
    catalog_record = AIModelRecord(
        provider="openrouter",
        model_id="tencent/hy3:free",
        capabilities=(AICapability.LLM_CHAT,),
        input_modalities=("text",),
        output_modalities=("text",),
        context_length=262144,
        supported_parameters=("tools",),
        is_free=True,
        free_reason="zero_price_catalog",
        payload={"name": "Hy3 295B"},
        artificial_analysis=ArtificialAnalysisIndices(
            intelligence_index=71.0,
            model_permaslug="tencent/hy3",
        ),
    )
    records = compute_platform_free_record_scores(
        platform_free_records_from_model_records([catalog_record], settings=_settings_stub()),
        catalog_records=[catalog_record],
        overlays={
            ("openrouter", "tencent/hy3:free"): PlatformModelScoreOverlay(
                editorial_prior=1.0,
                enabled=True,
                note=None,
            )
        },
    )
    assert len(records) == 1
    assert records[0].score == 72.0


def test_compute_platform_free_record_scores_skips_disabled_overlay() -> None:
    catalog_record = AIModelRecord(
        context_length=8192,
        provider="openrouter",
        model_id="vendor/disabled:free",
        capabilities=(AICapability.LLM_CHAT,),
        input_modalities=("text",),
        output_modalities=("text",),
        is_free=True,
    )
    records = compute_platform_free_record_scores(
        platform_free_records_from_model_records([catalog_record], settings=_settings_stub()),
        catalog_records=[catalog_record],
        overlays={
            ("openrouter", "vendor/disabled:free"): PlatformModelScoreOverlay(
                editorial_prior=0.0,
                enabled=False,
                note=None,
            )
        },
    )
    assert records == []


def test_compute_platform_free_record_scores_requires_catalog() -> None:
    with pytest.raises(ValueError, match="is missing from the catalog"):
        _ = compute_platform_free_record_scores(
            [
                PlatformFreeModelRecord(
                    provider="openrouter",
                    id="missing:free",
                    score=0.0,
                    context_length=None,
                    supported_parameters=(),
                    input_modalities=("text",),
                    output_modalities=("text",),
                )
            ],
            catalog_records=[],
            overlays=None,
        )


def test_linnex_llms_model_options_contain_only_provider_prefixed_pins() -> None:
    options = linnex_llms_model_options_from_records(
        [
            PlatformFreeModelRecord(
                provider="openrouter",
                id="qwen/qwen3-coder:free",
                score=96,
                context_length=262144,
                max_tokens=8192,
                supported_parameters=("tools", "response_format"),
                input_modalities=("text",),
                output_modalities=("text",),
            ),
            PlatformFreeModelRecord(
                provider="groq",
                id="llama-3.1-8b-instant",
                score=8,
                context_length=8192,
                max_tokens=None,
                supported_parameters=(),
                input_modalities=("text",),
                output_modalities=("text",),
                free_reason="account_free_tier",
            ),
        ]
    )

    first, second = options
    assert first["value"] == "openrouter:qwen/qwen3-coder:free"
    assert first["provider"] == "openrouter"
    assert first["model_id"] == "qwen/qwen3-coder:free"
    assert first["supported_parameters"] == ["tools", "response_format"]
    assert second["value"] == "groq:llama-3.1-8b-instant"
    assert second["free_reason"] == "account_free_tier"


def test_free_pool_projects_only_eligible_pins_before_adding_the_selector() -> None:
    vision: JsonObject = {"value": "vision", "context_length": 8192, "input_modalities": ["image", "text"]}
    pins: list[JsonObject] = [{"value": "unknown"}, {"value": "plain", "context_length": 8192, "input_modalities": ["text"]}, vision]
    free: JsonObject = {"value": "free", "label": "Free", "kind": "free"}
    assert free_options_for_capability(pins, AICapability.LLM_VISION, surface="company") == [free, vision]
    assert free_options_for_capability(pins, AICapability.LLM_VISION, surface="node") == [vision]
    assert free_options_for_capability(pins[:-1], AICapability.LLM_VISION, surface="company") == [
        {**free, "unavailable_reason": "no_models"},
    ]
    assert free_options_for_capability(pins, AICapability.LLM_CHAT, surface="company") == [free, *pins[1:]]
    for blocked in ([], [{**vision, "unavailable_reason": "disabled"}]):
        for surface in ("node", "company"):
            options = free_options_for_capability(blocked, AICapability.LLM_CHAT, surface=surface)
            assert options[0]["unavailable_reason"] == "no_models"
            assert options[0] == {**free, "unavailable_reason": "no_models"}
    for task in (AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT):
        assert free_options_for_capability(pins, task, surface="company") == []
    assert len(pins) == 3


def test_parse_platform_free_models_empty_cache_is_empty() -> None:
    assert parse_platform_free_models(None) == []


def test_pool_skips_retired_provider_in_existing_snapshot() -> None:
    records = parse_platform_free_models(
        '{"version":1,"models":['
        + '{"provider":"retired","id":"old","score":100,"free_reason":"account_free_tier"},'
        + '{"provider":"openrouter","id":"wrong-policy","score":97,"free_reason":"account_free_tier"},'
        + '{"provider":"openai","id":"ineligible","score":96,"free_reason":"verified_zero_price"},'
        + '{"provider":"groq","id":"current","context_length":4096,"score":90,"free_reason":"account_free_tier"}]}'
    )
    assert [(item.provider, item.id) for item in records] == [("groq", "current")]


def test_parse_platform_free_models_rejects_corrupt_cache() -> None:
    with pytest.raises(ValueError):
        _ = parse_platform_free_models("{bad-json")
    with pytest.raises(ValueError):
        _ = parse_platform_free_models('{"version":999,"models":[]}')
    with pytest.raises(ValueError):
        _ = parse_platform_free_models('{"version":1,"models":"bad"}')


def test_every_platform_provider_has_explicit_free_model_policy() -> None:
    policies = {
        provider: platform_free_model_policy_for_provider(provider)
        for provider in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER
    }

    assert set(policies) == set(OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER)


def test_account_free_tier_includes_only_text_chat_models_with_known_window() -> None:
    records = platform_free_records_from_model_records(
        [
            AIModelRecord(
                provider="groq",
                model_id="llama-3.1-8b-instant",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
                context_length=131072,
                supported_parameters=("tools",),
                payload={"name": "llama-3.1-8b-instant"},
            ),
            AIModelRecord(
                provider="groq",
                model_id="other-free-tier-model",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
            ),
            AIModelRecord(
                context_length=8192,
                provider="cerebras",
                model_id="gpt-oss-120b",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
            ),
        ],
        settings=_settings_stub(),
    )

    assert {(record.provider, record.id) for record in records} == {
        ("groq", "llama-3.1-8b-instant"),
        ("cerebras", "gpt-oss-120b"),
    }
    assert all(record.free_reason == "account_free_tier" for record in records)


def test_account_free_tier_includes_non_smoke_google_text_chat() -> None:
    records = platform_free_records_from_model_records(
        [
            AIModelRecord(
                context_length=8192,
                provider="google",
                model_id="gemini-2.5-pro",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
            )
        ],
        settings=_settings_stub(),
    )

    assert len(records) == 1
    assert records[0].id == "gemini-2.5-pro"
    assert records[0].free_reason == "account_free_tier"


def test_account_free_tier_includes_new_openai_compat_providers() -> None:
    records = platform_free_records_from_model_records(
        [
            AIModelRecord(
                context_length=8192,
                provider="nvidia",
                model_id="openai/gpt-oss-20b",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
            ),
            AIModelRecord(
                context_length=8192,
                provider="mistral",
                model_id="mistral-small-latest",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
            ),
            AIModelRecord(
                context_length=8192,
                provider="zai",
                model_id="glm-5.3",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
            ),
            AIModelRecord(
                context_length=8192,
                provider="sambanova",
                model_id="gpt-oss-120b",
                capabilities=(AICapability.LLM_CHAT,),
                input_modalities=("text",),
                output_modalities=("text",),
            ),
        ],
        settings=_settings_stub(),
    )
    assert {(record.provider, record.id) for record in records} == {
        ("nvidia", "openai/gpt-oss-20b"),
        ("mistral", "mistral-small-latest"),
        ("zai", "glm-5.3"),
        ("sambanova", "gpt-oss-120b"),
    }
    assert all(record.free_reason == "account_free_tier" for record in records)


def test_sort_platform_free_records_max_candidates_zero_keeps_full_list() -> None:
    records = [
        PlatformFreeModelRecord(
            provider="openrouter",
            id=f"m-{index}",
            score=float(index),
            context_length=4096,
            supported_parameters=(),
            input_modalities=("text",),
            output_modalities=("text",),
            free_reason="verified_zero_price",
        )
        for index in range(60)
    ]
    ranked = sort_platform_free_records(records, max_candidates=0)
    assert len(ranked) == 60
    assert ranked[0].id == "m-59"
    assert ranked[-1].id == "m-0"

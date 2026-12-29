"""Deployment, discovery and authoring must agree about context limits."""

import json

import pytest
from pydantic import ValidationError

from core.ai.adapters.openai_compatible import OpenAICompatibleModelCatalogAdapter
from core.ai.free_pool import free_options_for_capability, parse_platform_free_models
from core.ai.llm_config import LLMCallConfig
from core.ai.model_limits import ModelTokenLimits, custom_model_eligible, deployment_window
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from core.ai.requirements import AIRequestRequirements, requirement_rejection_reasons
from core.config.base import BaseSettings
from core.config.models import LLMConfig, ModelConfig
from core.types import JsonObject, JsonValue
from tests.fixtures.platform_redis_stores import FreeCatalog


@pytest.mark.parametrize("raw", [None, False, True, 0, -1, 1.5, "12k", "0", "999999999999999", 2**31, {}, []])
def test_bad_windows_cannot_enter_pool_even_from_cache_or_selector(raw: JsonValue) -> None:
    pin: JsonObject = {
        "provider": "groq", "id": "test", "score": 3, "free_reason": "account_free_tier",
        "context_length": raw, "max_tokens": 8192, "max_prompt_tokens": 2048,
    }
    limits = ModelTokenLimits.from_catalog(pin)
    assert limits == ModelTokenLimits(None, 2048, 8192)
    assert parse_platform_free_models(json.dumps({"version": 1, "models": [pin]})) == []
    assert free_options_for_capability([pin], AICapability.LLM_SUMMARIZE, surface="node") == []
    assert free_options_for_capability([pin], AICapability.LLM_CHAT, surface="company") == [
        {"value": "free", "label": "Free", "kind": "free", "unavailable_reason": "no_models"},
    ]


@pytest.mark.parametrize("raw", [True, False, 0, -1, 0.1, "4096", "12k", 2**31])
def test_bad_deployment_values_are_not_coerced_to_verified_limits(raw: JsonValue) -> None:
    with pytest.raises(ValidationError):
        _ = ModelConfig.model_validate({"context_length": raw})
    for key in ("context_length", "input_token_limit", "output_token_limit"):
        with pytest.raises(ValidationError):
            _ = LLMCallConfig.model_validate({key: raw})


@pytest.mark.parametrize("field", ["context_length", "contextLength", "context_window", "contextWindow", "max_context_length"])
def test_strictest_provider_and_deployment_limits_win(field: str) -> None:
    row: JsonObject = {
        field: "65536", "max_input_tokens": 28000, "maxTokens": 2048,
        "top_provider": {"context_length": 32000, "max_completion_tokens": "512"},
    }
    assert ModelTokenLimits.from_catalog({field: "65536"}).window == 65536
    assert ModelTokenLimits.from_catalog(row) == ModelTokenLimits(32000, 28000, 512)
    assert ModelTokenLimits.from_catalog(row, window=8192).window == 8192
    merged: JsonObject = {"sources": [row, {"context_length": 30000, "max_input_tokens": 1000}]}
    assert ModelTokenLimits.from_catalog(merged) == ModelTokenLimits(30000, 1000, 512)


def test_separate_prompt_and_generation_are_not_interchangeable() -> None:
    assert ModelTokenLimits.from_catalog({"inputTokenLimit": 8192, "outputTokenLimit": 512}) == (
        ModelTokenLimits(8704, 8192, 512)
    )
    for payload in ({"inputTokenLimit": 512}, {"outputTokenLimit": 512}, {"max_tokens": 65536}):
        assert ModelTokenLimits.from_catalog(dict(payload)).window is None


def test_window_is_bound_to_provider_and_custom_endpoint() -> None:
    llm = LLMConfig(provider="openrouter", models={
        "same": ModelConfig(context_length=65536), "groq:same": ModelConfig(context_length=4096),
        "https://first.example/v1:same": ModelConfig(context_length=8192),
    })
    assert deployment_window(llm, "openrouter", "same") == 65536
    assert deployment_window(llm, "groq", "same") == 4096
    assert deployment_window(llm, "openai", "same") is None
    assert custom_model_eligible(llm, AICapability.LLM_SUMMARIZE, "https://first.example/v1/", "same")
    assert not custom_model_eligible(llm, AICapability.LLM_SUMMARIZE, "https://other.example/v1", "same")


@pytest.mark.asyncio
async def test_catalog_lists_known_summarizers_and_preserves_chat(free_catalog: FreeCatalog, unique_id: str) -> None:
    provider = "groq"
    chat, summary, markdown = AICapability.LLM_CHAT, AICapability.LLM_SUMMARIZE, AICapability.LLM_FORMAT_MARKDOWN
    row = AIModelRecord(provider=provider, model_id=unique_id, capabilities=(chat, summary, markdown))
    for window in (None, 4096, None):
        row.context_length = window
        await free_catalog.put(row)
        for capability in (chat, summary, markdown):
            allowed = capability == chat or window is not None
            reasons = requirement_rejection_reasons(row, capability, AIRequestRequirements())
            assert reasons == (() if allowed else ("context_length",))
            choices = await AIModelRecord.model_ids_by_providers_asc([provider], capability)
            assert (unique_id in choices[provider]) is allowed


def test_provider_specific_metadata_and_all_broker_backends_are_required() -> None:
    data: JsonObject = {"metadata": {"context_length": 6000, "max_tokens": 123}}
    assert ModelTokenLimits.from_catalog(data, provider="deepinfra") == ModelTokenLimits(6000, None, 123)
    assert ModelTokenLimits.from_catalog(data, provider="openai").window is None
    backends: list[JsonValue] = [
        {"context_length": 64000, "max_completion_tokens": 1000},
        {"context_length": 4096, "max_completion_tokens": 768},
    ]
    broker: JsonObject = {"providers": backends}
    assert ModelTokenLimits.from_catalog(broker, provider="huggingface") == ModelTokenLimits(4096, None, 768)
    backends.reverse()
    assert ModelTokenLimits.from_catalog(broker, provider="huggingface").window == 4096
    backends.append({"max_tokens": 1024})
    assert ModelTokenLimits.from_catalog(broker, provider="huggingface").window is None


@pytest.mark.parametrize(("provider", "metadata", "expected"), [
    ("deepinfra", {"metadata": {"context_length": 6000}}, 6000),
    ("huggingface", {"providers": [{"context_length": 64000}, {"context_length": "4096"}]}, 4096),
    ("huggingface", {"providers": [{"context_length": 64000}, {}]}, None),
    ("mistral", {"max_context_length": 128000}, 128000),
    ("google", {"inputTokenLimit": 8192, "outputTokenLimit": 1024}, 9216),
    ("openai", {"max_tokens": 100000}, None),
])
def test_discovery_persists_only_verified_windows(provider: str, metadata: JsonObject, expected: int | None) -> None:
    settings = BaseSettings(testing=True)
    adapter = OpenAICompatibleModelCatalogAdapter(provider, settings)
    item: JsonObject = {"id": "test-provider-chat", **metadata}
    row, = adapter._extract_provider_model_records({"data": [item]})
    assert row.context_length == expected
    settings.llm.models[f"{provider}:test-provider-chat"] = ModelConfig(context_length=8192)
    narrower, = adapter._extract_provider_model_records({"data": [item]})
    assert narrower.context_length == min(expected or 8192, 8192)

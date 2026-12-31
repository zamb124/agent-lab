from __future__ import annotations

import pytest
from pydantic import ValidationError

from core.ai.company_settings import (
    CompanyAIProviders,
    CompanyEmbeddingOverride,
    CompanyLLMOverride,
    CompanyRerankOverride,
    CompanyVoiceOverride,
    override_cost_origin,
)
from core.ai.company_settings.resolver import CompanyResolvedLLM
from core.ai.providers import (
    AICapability,
    platform_provider_specs_for_capability,
    provider_supports_capability,
)


def test_saved_override_payer_is_independent_of_key_mask_and_plaintext() -> None:
    assert override_cost_origin(CompanyLLMOverride(provider="openai")) == "platform"
    assert override_cost_origin(CompanyLLMOverride(provider="openai", api_key_encrypted="opaque")) == "company"
    assert override_cost_origin(CompanyLLMOverride(provider="openai", base_url="https://models.example/v1")) == "company"
    assert override_cost_origin(CompanyEmbeddingOverride(
        provider="custom:lab", model="vectors", dimension=256,
    )) == "company"
    assert override_cost_origin(CompanyRerankOverride(enabled=False)) == "platform"
    assert override_cost_origin(CompanyVoiceOverride(provider="custom:lab")) == "company"


def test_embedding_catalog_is_provider_capability_registry_not_model_source() -> None:
    providers = {
        spec.provider
        for spec in platform_provider_specs_for_capability(AICapability.EMBEDDING)
    }
    assert "openrouter" in providers
    assert "bothub" in providers
    assert "huggingface" in providers
    assert "deepinfra" in providers
    assert "inference" in providers
    assert "groq" not in providers
    assert "cerebras" not in providers


def test_inference_is_embedding_and_rerank_provider_not_llm() -> None:
    assert provider_supports_capability("inference", AICapability.EMBEDDING)
    assert provider_supports_capability("inference", AICapability.RERANK)
    assert not provider_supports_capability("inference", AICapability.LLM_CHAT)


def test_internal_inference_providers_have_linnex_public_labels() -> None:
    embedding_specs = platform_provider_specs_for_capability(AICapability.EMBEDDING)
    embedding_spec = next(spec for spec in embedding_specs if spec.provider == "inference")
    assert embedding_spec.label == "Linnex"

    voice_specs = platform_provider_specs_for_capability(AICapability.VOICE_STT)
    voice_spec = next(spec for spec in voice_specs if spec.provider == "inference")
    assert voice_spec.label == "Linnex Voice"


def test_voice_vad_catalog_exposes_linnex_voice_not_internal_backends() -> None:
    providers = {
        spec.provider
        for spec in platform_provider_specs_for_capability(AICapability.VOICE_VAD)
    }
    assert providers == {"inference"}


def test_openrouter_is_rerank_provider() -> None:
    providers = {
        spec.provider
        for spec in platform_provider_specs_for_capability(AICapability.RERANK)
    }
    assert "openrouter" in providers
    assert "inference" in providers


def test_company_embedding_override_requires_explicit_model_and_dimension() -> None:
    with pytest.raises(ValidationError):
        _ = CompanyAIProviders.model_validate({"embedding": {"provider": "openrouter"}})

    aip = CompanyAIProviders.model_validate(
        {
            "embedding": {
                "provider": "inference",
                "model": "qwen/qwen3-embedding-0.6b",
                "dimension": 1024,
            }
        },
    )

    assert aip.embedding is not None
    assert aip.embedding.provider == "inference"
    assert aip.embedding.model == "qwen/qwen3-embedding-0.6b"
    assert aip.embedding.dimension == 1024


def test_company_rerank_override_requires_model_for_enabled_provider() -> None:
    with pytest.raises(ValidationError):
        _ = CompanyAIProviders.model_validate({"rerank": {"provider": "openrouter"}})

    aip = CompanyAIProviders.model_validate(
        {
            "rerank": {
                "provider": "openrouter",
                "model": "openrouter/rerank-test",
            }
        },
    )

    assert aip.rerank is not None
    assert aip.rerank.provider == "openrouter"
    assert aip.rerank.model == "openrouter/rerank-test"


def test_company_llm_override_rejects_api_key_encrypted_extra() -> None:
    with pytest.raises(ValidationError):
        _ = CompanyAIProviders.model_validate(
            {
                "llm_chat": {
                    "provider": "openrouter",
                    "api_key_encrypted": "enc-main",
                    "api_key_encrypted_extra": ["enc-extra-1"],
                }
            },
        )


def test_company_llm_override_rejects_api_key_encrypted_extra_on_custom_provider() -> None:
    from core.ai.company_settings.schema import (
        CompanyCustomOpenAICompatibleProvider,
    )

    with pytest.raises(ValidationError):
        _ = CompanyAIProviders.model_validate(
            {
                "custom_providers": [
                    CompanyCustomOpenAICompatibleProvider(
                        id="custom1",
                        label="My Custom",
                        base_url="https://my.llm/v1",
                        api_key_encrypted="enc-custom",
                        capabilities=["llm_chat"],
                        model_by_capability={"llm_chat": "model-a"},
                    ).model_dump(mode="json")
                ],
                "llm_chat": {
                    "provider": "custom:custom1",
                    "api_key_encrypted_extra": ["should-fail"],
                },
            }
        )


def test_company_llm_override_rejects_api_key_encrypted_extra_on_linnex_llm() -> None:
    with pytest.raises(ValidationError):
        _ = CompanyAIProviders.model_validate(
            {
                "llm_chat": {
                    "provider": "linnex_llm",
                    "api_key_encrypted_extra": ["should-fail"],
                }
            }
        )


@pytest.mark.parametrize("task", [AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT])
def test_free_chat_pool_cannot_be_used_as_an_image_provider(task: AICapability) -> None:
    assert not provider_supports_capability("linnex_llm", task)
    assert provider_supports_capability("linnex_llm", AICapability.LLM_VISION)
    assert provider_supports_capability("openrouter", task)
    with pytest.raises(ValidationError, match="does not support capability"):
        _ = CompanyAIProviders.model_validate({task.value: {"provider": "linnex_llm", "model": "free"}})


def test_llm_chat_catalog_includes_google() -> None:
    providers = {
        spec.provider
        for spec in platform_provider_specs_for_capability(AICapability.LLM_CHAT)
    }
    assert "google" in providers
    assert "groq" in providers
    assert "nvidia" in providers
    assert "mistral" in providers
    assert "zai" in providers
    assert "sambanova" in providers
    assert "linnex_llm" in providers


def test_company_resolved_llm_carries_only_connection_reference() -> None:
    assert "connection_id" in CompanyResolvedLLM.model_fields
    assert "api_key" not in CompanyResolvedLLM.model_fields
    assert "api_keys" not in CompanyResolvedLLM.model_fields


def test_connections_round_trip_without_combining_independent_keys() -> None:
    raw = {
        "llm_chat": {"provider": "openai", "api_key_encrypted": "chat-sealed", "model": "one"},
        "llm_codegen": {"provider": "openai", "api_key_encrypted": "code-sealed", "model": "two",
                        "base_url": "https://private.example/v1"},
    }
    first = CompanyAIProviders.model_validate(raw)
    assert first.llm_chat and first.llm_codegen
    assert first.llm_chat.connection_ref != first.llm_codegen.connection_ref
    assert len({key.label for key in first.connections.values()}) == 2
    assert first.connections == CompanyAIProviders.model_validate(raw).connections
    metadata = first.to_metadata_dict()
    for task in raw:
        section = metadata[task]
        assert isinstance(section, dict) and "connection_ref" in section and "api_key_encrypted" not in section
    reloaded = CompanyAIProviders.model_validate(metadata)
    assert reloaded == first
    assert reloaded.llm_chat and reloaded.llm_chat.api_key_encrypted == "chat-sealed"
    assert reloaded.llm_codegen and reloaded.llm_codegen.api_key_encrypted == "code-sealed"
    assert reloaded.llm_chat.connection_id(AICapability.LLM_CHAT) == first.llm_chat.connection_id(AICapability.LLM_CHAT)
    with pytest.raises(ValidationError, match="address mismatch"):
        _ = CompanyAIProviders.model_validate({
            **metadata, "llm_chat": {"provider": "openai", "connection_ref": reloaded.llm_codegen.connection_ref},
        })


def test_speech_edit_retains_the_shared_company_key() -> None:
    profile = CompanyAIProviders.model_validate({
        "connections": {"shared": {"label": "Office", "provider": "cloud_ru", "api_key_encrypted": "sealed"}},
        "voice_stt": {"provider": "cloud_ru", "connection_ref": "shared"},
        "llm_chat": {"provider": "cloud_ru", "connection_ref": "shared"},
    })
    updated = profile.with_speech_profile(
        "stt", CompanyVoiceOverride(provider="cloud_ru", api_key_encrypted="sealed", language="ru"),
    )
    assert updated.connections == profile.connections
    assert set(updated.connection_tasks("shared")) == {"llm_chat", "voice_stt"}
    assert updated.voice_stt and updated.voice_stt.language == "ru"

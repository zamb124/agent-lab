"""Canonical AI provider/capability catalog for the whole platform.

The catalog is independent from company settings and runtime clients. It is the
single source of truth for provider visibility in settings UI, model discovery
and capability validation.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from typing import Literal

from core.ai.providers.specs import (
    ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS,
    BOTHUB_PRICING_URL,
    HUGGINGFACE_HUB_MODELS_URL,
    KEY_SCOPED_MODEL_CATALOGS,
    LINNEX_LLM_FREE_MODEL,
    LINNEX_LLM_PROVIDER,
    LINNEX_LLMS_DISPLAY_LABEL,
    LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER,
    LLM_PROVIDER_DEFAULT_BASE_URLS,
    LLM_PROVIDER_DEFAULT_MODELS_URLS,
    LLM_PROVIDER_SMOKE_MODELS,
    LLM_ROUTING_PROVIDER_SLUGS,
    OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
    OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS,
    PLATFORM_LLM_PROVIDER_ORDER,
    PLATFORM_LLM_PROVIDER_SLUGS,
    PROVIDER_INFERENCE,
    PUBLIC_MODEL_CATALOGS,
    ROUTER_CATALOG_METHODS,
    ZERO_PRICE_LLM_PROVIDER_SLUGS,
    InferenceProvider,
    linnex_llms_model_ref,
    split_linnex_llms_model_ref,
    split_provider_prefixed_model,
)


class AICapability(str, Enum):
    """Capability is the functional AI role, not the transport provider."""

    LLM_CHAT = "llm_chat"
    LLM_SUMMARIZE = "llm_summarize"
    LLM_FORMAT_MARKDOWN = "llm_format_markdown"
    LLM_CODEGEN = "llm_codegen"
    LLM_VISION = "llm_vision"
    EMBEDDING = "embedding"
    RERANK = "rerank"
    IMAGE_GEN = "image_gen"
    IMAGE_EDIT = "image_edit"
    VOICE_STT = "voice_stt"
    VOICE_TTS = "voice_tts"
    VOICE_VAD = "voice_vad"


AIProviderKind = Literal["virtual", "platform"]

InferenceUnitProvider = Literal[InferenceProvider, "cloud_ru", "external"]
LINNEX_LOCAL_MODELS_DISPLAY_LABEL = "Linnex"
LINNEX_VOICE_DISPLAY_LABEL = "Linnex Voice"

FREE_POOL_CAPABILITIES: tuple[AICapability, ...] = (
    AICapability.LLM_CHAT,
    AICapability.LLM_SUMMARIZE,
    AICapability.LLM_FORMAT_MARKDOWN,
    AICapability.LLM_CODEGEN,
    AICapability.LLM_VISION,
)
IMAGE_CAPABILITIES: tuple[AICapability, ...] = (
    AICapability.IMAGE_GEN,
    AICapability.IMAGE_EDIT,
)
LLM_CAPABILITIES = FREE_POOL_CAPABILITIES + IMAGE_CAPABILITIES
LLM_CAPABILITY_VALUES: frozenset[str] = frozenset(cap.value for cap in LLM_CAPABILITIES)

VOICE_CAPABILITIES: tuple[AICapability, ...] = (
    AICapability.VOICE_STT,
    AICapability.VOICE_TTS,
    AICapability.VOICE_VAD,
)
VOICE_CAPABILITY_VALUES: frozenset[str] = frozenset(cap.value for cap in VOICE_CAPABILITIES)

EMBEDDING_PROVIDER_ORDER: tuple[str, ...] = (
    "openrouter",
    "openai",
    "bothub",
    "google",
    "huggingface",
    "deepinfra",
    "aitunnel",
    "cloud_ru",
)
EMBEDDING_PROVIDER_SLUGS: frozenset[str] = frozenset(EMBEDDING_PROVIDER_ORDER)

RERANK_PROVIDER_ORDER: tuple[str, ...] = (
    "openrouter",
    "aitunnel",
    "cloud_ru",
)
RERANK_PROVIDER_SLUGS: frozenset[str] = frozenset(RERANK_PROVIDER_ORDER)


@dataclass(frozen=True)
class PlatformProviderSpec:
    provider: str
    label: str
    kind: AIProviderKind
    capabilities: frozenset[AICapability]
    byok_allowed: bool = True


_PROVIDER_LABELS = {
    "bothub": "BotHub",
    "caila": "Caila",
    "cerebras": "Cerebras",
    "deepinfra": "DeepInfra",
    "google": "Google LLM",
    "groq": "Groq",
    "huggingface": "Hugging Face",
    "nvidia": "NVIDIA NIM",
    "mistral": "Mistral",
    "zai": "Z.AI",
    "sambanova": "SambaNova",
    "openai": "OpenAI",
    "openrouter": "OpenRouter",
    "requesty": "Requesty",
    "yandex": "Yandex LLM",
    "cloud_ru": "Cloud.ru",
    "aitunnel": "AITUNNEL",
}


def provider_display_name(provider: str) -> str:
    return _PROVIDER_LABELS.get(provider, provider)


def _openai_compatible_provider_capabilities(provider: str) -> frozenset[AICapability]:
    capabilities: set[AICapability] = set(LLM_CAPABILITIES)
    if provider == "requesty":
        return frozenset(FREE_POOL_CAPABILITIES)
    if provider == "cloud_ru":
        capabilities.difference_update(IMAGE_CAPABILITIES)
        capabilities.update((AICapability.VOICE_STT, AICapability.VOICE_TTS))
    elif provider == "aitunnel":
        capabilities.discard(AICapability.IMAGE_EDIT)
    if provider in EMBEDDING_PROVIDER_SLUGS:
        capabilities.add(AICapability.EMBEDDING)
    if provider in RERANK_PROVIDER_SLUGS:
        capabilities.add(AICapability.RERANK)
    return frozenset(capabilities)


PLATFORM_PROVIDER_SPECS: tuple[PlatformProviderSpec, ...] = (
    PlatformProviderSpec(
        provider=LINNEX_LLM_PROVIDER,
        label=LINNEX_LLMS_DISPLAY_LABEL,
        kind="virtual",
        capabilities=frozenset(FREE_POOL_CAPABILITIES),
        byok_allowed=False,
    ),
    *(
        PlatformProviderSpec(
            provider=provider,
            label=provider_display_name(provider),
            kind="platform",
            capabilities=_openai_compatible_provider_capabilities(provider),
        )
        for provider in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER
    ),
    PlatformProviderSpec(
        provider=PROVIDER_INFERENCE,
        label=LINNEX_LOCAL_MODELS_DISPLAY_LABEL,
        kind="platform",
        capabilities=frozenset({AICapability.EMBEDDING, AICapability.RERANK, *VOICE_CAPABILITIES}),
        byok_allowed=False,
    ),
)

_PLATFORM_PROVIDER_BY_SLUG: dict[str, PlatformProviderSpec] = {
    spec.provider: spec for spec in PLATFORM_PROVIDER_SPECS
}
PLATFORM_AI_PROVIDER_ORDER: tuple[str, ...] = tuple(spec.provider for spec in PLATFORM_PROVIDER_SPECS)
PLATFORM_AI_PROVIDER_SLUGS: frozenset[str] = frozenset(PLATFORM_AI_PROVIDER_ORDER)


def normalize_capability(capability: AICapability | str) -> AICapability:
    if isinstance(capability, AICapability):
        return capability
    return AICapability(capability)


def platform_provider_spec(provider: str) -> PlatformProviderSpec | None:
    return _PLATFORM_PROVIDER_BY_SLUG.get(provider.strip())


def provider_supports_capability(provider: str, capability: AICapability | str) -> bool:
    spec = platform_provider_spec(provider)
    if spec is None:
        return False
    cap = normalize_capability(capability)
    return cap in spec.capabilities


def platform_provider_specs_for_capability(
    capability: AICapability | str,
) -> list[PlatformProviderSpec]:
    cap = normalize_capability(capability)
    return [
        replace(spec, label=LINNEX_VOICE_DISPLAY_LABEL)
        if spec.provider == PROVIDER_INFERENCE and cap in VOICE_CAPABILITIES else spec
        for spec in PLATFORM_PROVIDER_SPECS if cap in spec.capabilities
    ]


def validate_platform_provider_for_capability(provider: str, capability: AICapability | str) -> str:
    slug = provider.strip()
    cap = normalize_capability(capability)
    if not provider_supports_capability(slug, cap):
        allowed = ", ".join(spec.provider for spec in platform_provider_specs_for_capability(cap))
        raise ValueError(
            f"provider {slug!r} does not support capability {cap.value!r}; allowed: {allowed}"
        )
    return slug


__all__ = [
    "provider_display_name",
    "ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS",
    "AICapability",
    "AIProviderKind",
    "EMBEDDING_PROVIDER_ORDER",
    "EMBEDDING_PROVIDER_SLUGS",
    "LINNEX_LLM_FREE_MODEL",
    "LINNEX_LLM_PROVIDER",
    "LINNEX_LLMS_DISPLAY_LABEL",
    "LINNEX_LOCAL_MODELS_DISPLAY_LABEL",
    "LINNEX_VOICE_DISPLAY_LABEL",
    "FREE_POOL_CAPABILITIES",
    "IMAGE_CAPABILITIES",
    "LLM_CAPABILITIES",
    "LLM_CAPABILITY_VALUES",
    "LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER",
    "LLM_PROVIDER_DEFAULT_BASE_URLS",
    "BOTHUB_PRICING_URL",
    "HUGGINGFACE_HUB_MODELS_URL",
    "LLM_PROVIDER_DEFAULT_MODELS_URLS",
    "LLM_PROVIDER_SMOKE_MODELS",
    "LLM_ROUTING_PROVIDER_SLUGS",
    "OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER",
    "OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS",
    "PLATFORM_AI_PROVIDER_ORDER",
    "PLATFORM_AI_PROVIDER_SLUGS",
    "PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS",
    "PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER",
    "PLATFORM_LLM_PROVIDER_ORDER",
    "PLATFORM_LLM_PROVIDER_SLUGS",
    "KEY_SCOPED_MODEL_CATALOGS",
    "PUBLIC_MODEL_CATALOGS",
    "ROUTER_CATALOG_METHODS",
    "PLATFORM_PROVIDER_SPECS",
    "InferenceProvider",
    "InferenceUnitProvider",
    "PROVIDER_INFERENCE",
    "PlatformProviderSpec",
    "RERANK_PROVIDER_ORDER",
    "RERANK_PROVIDER_SLUGS",
    "VOICE_CAPABILITIES",
    "VOICE_CAPABILITY_VALUES",
    "ZERO_PRICE_LLM_PROVIDER_SLUGS",
    "linnex_llms_model_ref",
    "normalize_capability",
    "platform_provider_spec",
    "platform_provider_specs_for_capability",
    "provider_supports_capability",
    "split_linnex_llms_model_ref",
    "split_provider_prefixed_model",
    "validate_platform_provider_for_capability",
]

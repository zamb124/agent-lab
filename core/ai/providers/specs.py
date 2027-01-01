"""Provider routing specs for the canonical AI layer.

This module is intentionally free from runtime clients and settings imports.
Config models, UI DTO builders and provider adapters can import it without
initializing LLM transports.
"""

from __future__ import annotations

from typing import Literal

InferenceProvider = Literal["inference"]
PROVIDER_INFERENCE: InferenceProvider = "inference"
CUSTOM_PROVIDER_REF_PREFIX = "custom:"
PROVIDER_OPENROUTER = "openrouter"
LINNEX_LLM_PROVIDER = "linnex_llm"
LINNEX_LLM_FREE_MODEL = "free"
LINNEX_LLMS_DISPLAY_LABEL = "Linnex LLMs"

LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER: dict[str, str] = {
    PROVIDER_OPENROUTER: "zero_price_catalog",
    "requesty": "zero_price_catalog",
    "bothub": "zero_price_catalog",
    "groq": "account_free_tier",
    "cerebras": "account_free_tier",
    "google": "account_free_tier",
    "huggingface": "account_free_tier",
    "nvidia": "account_free_tier",
    "mistral": "account_free_tier",
    "zai": "account_free_tier",
    "sambanova": "account_free_tier",
    "deepinfra": "no_verified_free_policy",
    "caila": "no_verified_free_policy",
    "openai": "no_verified_free_policy",
    "yandex": "no_verified_free_policy",
    "aitunnel": "no_verified_free_policy",
    "cloud_ru": "no_verified_free_policy",
}

# Public discovery never implies execution. Only these wire methods are mapped.
PUBLIC_MODEL_CATALOGS = {
    "cloud_ru": frozenset({"chat/completions", "embeddings", "rerank"}),
    "aitunnel": frozenset({"chat/completions", "responses", "embeddings", "rerank", "images/generations"}),
}
# Only a validated, complete key-scoped list can withdraw missing models.
KEY_SCOPED_MODEL_CATALOGS = {
    "openai": frozenset({
        "chat/completions", "responses", "embeddings", "images/generations", "images/edits",
        "audio/transcriptions", "audio/speech",
    }),
    "requesty": frozenset({"chat/completions"}),
}
ROUTER_CATALOG_METHODS = {**PUBLIC_MODEL_CATALOGS, **KEY_SCOPED_MODEL_CATALOGS}
OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER = tuple(LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER)
OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS = frozenset(OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER)
ZERO_PRICE_LLM_PROVIDER_SLUGS = frozenset(
    provider for provider, policy in LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER.items()
    if policy == "zero_price_catalog"
)
ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS = frozenset(
    provider for provider, policy in LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER.items()
    if policy == "account_free_tier"
)
PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS = ZERO_PRICE_LLM_PROVIDER_SLUGS | ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS
_FREE_MODEL_REFERENCES = PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS | {PROVIDER_INFERENCE}
PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER: tuple[str, ...] = tuple(
    provider
    for provider in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER
    if provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS
)

PLATFORM_LLM_PROVIDER_ORDER: tuple[str, ...] = (
    LINNEX_LLM_PROVIDER,
    *OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
)
PLATFORM_LLM_PROVIDER_SLUGS = frozenset(PLATFORM_LLM_PROVIDER_ORDER)

LLM_ROUTING_PROVIDER_SLUGS = frozenset(
    {
        *PLATFORM_LLM_PROVIDER_SLUGS,
        "custom_openai_compatible",
        "inference",
    }
)

LLM_PROVIDER_DEFAULT_BASE_URLS: dict[str, str] = {
    PROVIDER_OPENROUTER: "https://openrouter.ai/api/v1",
    "requesty": "https://router.requesty.ai/v1",
    "openai": "https://api.openai.com/v1",
    "bothub": "https://openai.bothub.chat/v1",
    "yandex": "https://llm.api.cloud.yandex.net/v1",
    "groq": "https://api.groq.com/openai/v1",
    "cerebras": "https://api.cerebras.ai/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
    "huggingface": "https://router.huggingface.co/v1",
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "mistral": "https://api.mistral.ai/v1",
    "zai": "https://api.z.ai/api/paas/v4",
    "sambanova": "https://api.sambanova.ai/v1",
    "deepinfra": "https://api.deepinfra.com/v1/openai",
    "caila": "https://caila.io/api/adapters/openai/v1",
    "aitunnel": "https://api.aitunnel.ru/v1",
    "cloud_ru": "https://foundation-models.api.cloud.ru/v1",
}

BALANCE_ENDPOINTS = {
    "openrouter": f"{LLM_PROVIDER_DEFAULT_BASE_URLS['openrouter']}/credits",
    "aitunnel": f"{LLM_PROVIDER_DEFAULT_BASE_URLS['aitunnel']}/aitunnel/balance",
    "requesty": "https://api-v2.requesty.ai/v1/manage/org",
    "bothub": "https://bothub.chat/api/v2/auth/me",
    "huggingface": "https://huggingface.co/api/settings/billing/credits",
    "mistral": f"{LLM_PROVIDER_DEFAULT_BASE_URLS['mistral']}/billing/budget",
    "zai": "https://api.z.ai/api/biz/account/query-customer-account-report",
    "caila": "https://caila.io/api/mlpbilling/account",
    "deepinfra": "https://api.deepinfra.com/payment/checklist",
    "yandex": "https://billing.api.cloud.yandex.net/billing/v1/billingAccounts",
}

# Providers with public catalogs and an account read using the same bearer token.
KEY_CHECK_ACCOUNTS = frozenset({"aitunnel", "bothub", PROVIDER_OPENROUTER, "deepinfra"})

BOTHUB_PRICING_URL = "https://bothub.chat/api/v2/pricing/models"
HUGGINGFACE_HUB_MODELS_URL = "https://huggingface.co/api/models"

LLM_PROVIDER_DEFAULT_MODELS_URLS: dict[str, str] = {
    PROVIDER_OPENROUTER: "https://openrouter.ai/api/v1/models",
    "requesty": "https://router.requesty.ai/v1/models",
    "bothub": "https://bothub.chat/api/v2/model/list?children=1",
    "openai": "https://api.openai.com/v1/models",
    "yandex": "https://llm.api.cloud.yandex.net/v1/models",
    "groq": "https://api.groq.com/openai/v1/models",
    "cerebras": "https://api.cerebras.ai/v1/models",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai/models",
    "huggingface": "https://router.huggingface.co/v1/models",
    "nvidia": "https://integrate.api.nvidia.com/v1/models",
    "mistral": "https://api.mistral.ai/v1/models",
    "zai": "https://api.z.ai/api/paas/v4/models",
    "sambanova": "https://api.sambanova.ai/v1/models",
    "deepinfra": "https://api.deepinfra.com/v1/openai/models",
    "caila": f"{LLM_PROVIDER_DEFAULT_BASE_URLS['caila']}/models",
    "aitunnel": "https://api.aitunnel.ru/public/aitunnel/models",
    "cloud_ru": "https://foundation-models.api.cloud.ru/v1/models",
}

LLM_PROVIDER_SMOKE_MODELS: dict[str, str] = {
    PROVIDER_OPENROUTER: "openrouter/free",
    "bothub": "gemma-4-31b-it:free",
    "openai": "gpt-4o-mini",
    "groq": "openai/gpt-oss-20b",
    "cerebras": "gpt-oss-120b",
    "google": "gemini-2.5-flash-lite",
    "huggingface": "meta-llama/Llama-3.2-1B-Instruct:fastest",
    "nvidia": "openai/gpt-oss-20b",
    "mistral": "mistral-small-latest",
    "zai": "glm-5.3",
    "sambanova": "gpt-oss-120b",
    "deepinfra": "deepseek-ai/DeepSeek-V3",
    "caila": "just-ai/openai-proxy/gpt-4o-mini",
    "aitunnel": "gpt-4o-mini",
    "cloud_ru": "ai-sage/GigaChat3-10B-A1.8B",
}


def _registered_pair(provider: str, model: str, allowed: frozenset[str]) -> tuple[str, str] | None:
    if provider not in allowed or not model or model != model.strip():
        return None
    return provider, model


def split_provider_prefixed_model(
    provider: str | None, model: str | None
) -> tuple[str | None, str | None]:
    """Separate fields preserve opaque IDs. Single-field inputs require a registered prefix."""
    if provider is not None:
        if not provider or provider != provider.strip():
            raise ValueError("Invalid LLM provider")
        if not model or model != model.strip():
            raise ValueError("Explicit LLM provider requires a model")
        return provider, model
    if model is None:
        return None, None
    prefix, _, identifier = model.partition(":")
    pair = _registered_pair(prefix, identifier, LLM_ROUTING_PROVIDER_SLUGS)
    if pair is None:
        raise ValueError("Expected a registered provider:model reference")
    return pair


def linnex_llms_model_ref(provider: str, model_id: str) -> str:
    if _registered_pair(provider, model_id, _FREE_MODEL_REFERENCES) is None:
        raise ValueError("Expected a registered free-pool provider and an exact model ID")
    return f"{provider}:{model_id}"


def split_linnex_llms_model_ref(model: str | None) -> tuple[str, str] | None:
    if model is None:
        return None
    provider, _, model_id = model.partition(":")
    return _registered_pair(provider, model_id, _FREE_MODEL_REFERENCES)


def validate_provider_ref(
    value: str,
    *,
    allow_custom: bool = True,
    allowed_platform: tuple[str, ...] = PLATFORM_LLM_PROVIDER_ORDER,
) -> str:
    v = value.strip()
    if not v:
        raise ValueError('provider cannot be empty')
    if v.startswith(CUSTOM_PROVIDER_REF_PREFIX):
        if not allow_custom:
            raise ValueError(f"custom provider is not allowed for this capability: {v!r}")
        slug = v[len(CUSTOM_PROVIDER_REF_PREFIX) :]
        if not slug or not all(c.isalnum() or c in ("-", "_") for c in slug) or len(slug) > 32:
            raise ValueError(f"custom provider id is invalid: {slug!r} (a-z 0-9 _ -, length 1..32)")
        return v
    if v not in allowed_platform:
        raise ValueError(
            f"provider {v!r} is not in whitelist {sorted(allowed_platform)} and is not custom:<id>"
        )
    return v


__all__ = [
    "ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS",
    "CUSTOM_PROVIDER_REF_PREFIX",
    "PROVIDER_OPENROUTER",
    "LINNEX_LLM_FREE_MODEL",
    "LINNEX_LLM_PROVIDER",
    "LINNEX_LLMS_DISPLAY_LABEL",
    "LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER",
    "LLM_PROVIDER_DEFAULT_BASE_URLS",
    "KEY_CHECK_ACCOUNTS",
    "BOTHUB_PRICING_URL",
    "HUGGINGFACE_HUB_MODELS_URL",
    "LLM_PROVIDER_DEFAULT_MODELS_URLS",
    "LLM_PROVIDER_SMOKE_MODELS",
    "LLM_ROUTING_PROVIDER_SLUGS",
    "OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER",
    "OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS",
    "PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS",
    "PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER",
    "PLATFORM_LLM_PROVIDER_ORDER",
    "KEY_SCOPED_MODEL_CATALOGS",
    "PUBLIC_MODEL_CATALOGS",
    "ROUTER_CATALOG_METHODS",
    "PLATFORM_LLM_PROVIDER_SLUGS",
    "ZERO_PRICE_LLM_PROVIDER_SLUGS",
    "linnex_llms_model_ref",
    "split_linnex_llms_model_ref",
    "split_provider_prefixed_model",
    "validate_provider_ref",
]

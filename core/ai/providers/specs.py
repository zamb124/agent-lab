"""Provider routing specs for the canonical AI layer.

This module is intentionally free from runtime clients and settings imports.
Config models, UI DTO builders and provider adapters can import it without
initializing LLM transports.
"""

from __future__ import annotations

PROVIDER_OPENROUTER = "openrouter"
LINNEX_LLM_PROVIDER = "linnex_llm"
LINNEX_LLM_AUTO_MODEL = "auto"
LINNEX_LLMS_DISPLAY_LABEL = "Linnex LLMs"

OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER: tuple[str, ...] = (
    PROVIDER_OPENROUTER,
    "bothub",
    "groq",
    "cerebras",
    "google",
    "github",
    "huggingface",
    "nvidia",
    "mistral",
    "zai",
    "sambanova",
    "deepinfra",
    "caila",
    "openai",
    "yandex",
)
OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS = frozenset(OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER)

ZERO_PRICE_LLM_PROVIDER_SLUGS = frozenset({PROVIDER_OPENROUTER, "bothub"})
ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS = frozenset(
    {
        "groq",
        "cerebras",
        "google",
        "github",
        "huggingface",
        "nvidia",
        "mistral",
        "zai",
        "sambanova",
    }
)
PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS = frozenset(
    {
        *ZERO_PRICE_LLM_PROVIDER_SLUGS,
        *ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS,
    }
)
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
        "provider_litserve",
    }
)

LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER: dict[str, str] = {
    PROVIDER_OPENROUTER: "zero_price_catalog",
    "bothub": "zero_price_catalog",
    "groq": "account_free_tier",
    "cerebras": "account_free_tier",
    "google": "account_free_tier",
    "github": "account_free_tier",
    "huggingface": "account_free_tier",
    "nvidia": "account_free_tier",
    "mistral": "account_free_tier",
    "zai": "account_free_tier",
    "sambanova": "account_free_tier",
    "deepinfra": "no_verified_free_policy",
    "caila": "no_verified_free_policy",
    "openai": "no_verified_free_policy",
    "yandex": "no_verified_free_policy",
}

LLM_PROVIDER_DEFAULT_BASE_URLS: dict[str, str] = {
    PROVIDER_OPENROUTER: "https://openrouter.ai/api/v1",
    "openai": "https://api.openai.com/v1",
    "bothub": "https://openai.bothub.chat/v1",
    "yandex": "https://llm.api.cloud.yandex.net/v1",
    "groq": "https://api.groq.com/openai/v1",
    "cerebras": "https://api.cerebras.ai/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
    "github": "https://models.github.ai/inference",
    "huggingface": "https://router.huggingface.co/v1",
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "mistral": "https://api.mistral.ai/v1",
    "zai": "https://api.z.ai/api/paas/v4",
    "sambanova": "https://api.sambanova.ai/v1",
    "deepinfra": "https://api.deepinfra.com/v1/openai",
    "caila": "https://caila.io/api/openai/v1",
}

LLM_PROVIDER_DEFAULT_MODELS_URLS: dict[str, str] = {
    PROVIDER_OPENROUTER: "https://openrouter.ai/api/v1/models",
    "bothub": "https://bothub.chat/api/v2/model/list?children=1",
    "openai": "https://api.openai.com/v1/models",
    "yandex": "https://llm.api.cloud.yandex.net/v1/models",
    "groq": "https://api.groq.com/openai/v1/models",
    "cerebras": "https://api.cerebras.ai/v1/models",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai/models",
    "github": "https://models.github.ai/catalog/models",
    "huggingface": "https://router.huggingface.co/v1/models",
    "nvidia": "https://integrate.api.nvidia.com/v1/models",
    "mistral": "https://api.mistral.ai/v1/models",
    "zai": "https://api.z.ai/api/paas/v4/models",
    "sambanova": "https://api.sambanova.ai/v1/models",
    "deepinfra": "https://api.deepinfra.com/v1/openai/models",
    "caila": "https://caila.io/api/openai/v1/models",
}

LLM_PROVIDER_SMOKE_MODELS: dict[str, str] = {
    PROVIDER_OPENROUTER: "openrouter/free",
    "bothub": "gpt-4o-mini",
    "openai": "gpt-4o-mini",
    "groq": "openai/gpt-oss-20b",
    "cerebras": "gpt-oss-120b",
    "google": "gemini-2.5-flash-lite",
    "github": "openai/gpt-4o-mini",
    "huggingface": "meta-llama/Llama-3.2-1B-Instruct:fastest",
    "nvidia": "openai/gpt-oss-20b",
    "mistral": "mistral-small-latest",
    "zai": "glm-5.3",
    "sambanova": "gpt-oss-120b",
    "deepinfra": "deepseek-ai/DeepSeek-V3",
    "caila": "gpt-4o-mini",
}

LLM_PROVIDER_DETECTION_HOSTS: dict[str, tuple[str, ...]] = {
    PROVIDER_OPENROUTER: ("openrouter.ai",),
    "bothub": ("bothub.chat", "openai.bothub.chat"),
    "openai": ("api.openai.com",),
    "yandex": ("llm.api.cloud.yandex.net",),
    "groq": ("api.groq.com",),
    "cerebras": ("api.cerebras.ai",),
    "google": ("generativelanguage.googleapis.com",),
    "github": ("models.github.ai",),
    "huggingface": ("router.huggingface.co",),
    "nvidia": ("integrate.api.nvidia.com",),
    "mistral": ("api.mistral.ai",),
    "zai": ("api.z.ai",),
    "sambanova": ("api.sambanova.ai",),
    "deepinfra": ("api.deepinfra.com",),
    "caila": ("caila.io",),
}

GITHUB_MODELS_API_VERSION = "2026-03-10"


def _provider_field_set(provider: str | None) -> bool:
    return provider is not None and str(provider).strip() != ""


def split_provider_prefixed_model(
    provider: str | None, model: str | None
) -> tuple[str | None, str | None]:
    if _provider_field_set(provider):
        return provider, model
    if not model:
        return None, model
    if ":" not in model:
        return None, model
    provider_prefix, _, model_without_provider_prefix = model.partition(":")
    if not provider_prefix or not model_without_provider_prefix:
        return None, model
    if provider_prefix not in LLM_ROUTING_PROVIDER_SLUGS:
        return None, model
    return provider_prefix, model_without_provider_prefix


def linnex_llms_model_ref(provider: str, model_id: str) -> str:
    resolved_provider = provider.strip()
    resolved_model_id = model_id.strip()
    if not resolved_provider or not resolved_model_id:
        raise ValueError("Linnex LLMs model ref requires provider and model_id")
    if resolved_provider not in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS:
        raise ValueError(f"Linnex LLMs model provider is not a free-pool provider: {provider!r}")
    return f"{resolved_provider}:{resolved_model_id}"


def split_linnex_llms_model_ref(model: str | None) -> tuple[str, str] | None:
    if model is None:
        return None
    raw_model = str(model).strip()
    if not raw_model or raw_model == LINNEX_LLM_AUTO_MODEL:
        return None
    provider, separator, model_id = raw_model.partition(":")
    if not separator or not provider.strip() or not model_id.strip():
        return None
    provider = provider.strip()
    if provider not in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS:
        return None
    return provider, model_id.strip()


__all__ = [
    "ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS",
    "GITHUB_MODELS_API_VERSION",
    "LINNEX_LLM_AUTO_MODEL",
    "LINNEX_LLM_PROVIDER",
    "LINNEX_LLMS_DISPLAY_LABEL",
    "LLM_FREE_MODEL_DISCOVERY_POLICY_BY_PROVIDER",
    "LLM_PROVIDER_DEFAULT_BASE_URLS",
    "LLM_PROVIDER_DEFAULT_MODELS_URLS",
    "LLM_PROVIDER_DETECTION_HOSTS",
    "LLM_PROVIDER_SMOKE_MODELS",
    "LLM_ROUTING_PROVIDER_SLUGS",
    "OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER",
    "OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS",
    "PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS",
    "PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER",
    "PLATFORM_LLM_PROVIDER_ORDER",
    "PLATFORM_LLM_PROVIDER_SLUGS",
    "ZERO_PRICE_LLM_PROVIDER_SLUGS",
    "linnex_llms_model_ref",
    "split_linnex_llms_model_ref",
    "split_provider_prefixed_model",
]

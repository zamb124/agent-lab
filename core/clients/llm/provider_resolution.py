"""Разрешение провайдера и runtime config для LLM-попыток."""

from __future__ import annotations

from collections.abc import Sequence

from core.ai.inference import router_root
from core.ai.llm_config import LLMCallConfig, router_connection_id
from core.ai.providers import (
    LLM_PROVIDER_DEFAULT_BASE_URLS,
    LLM_ROUTING_PROVIDER_SLUGS,
    OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER,
    PROVIDER_INFERENCE,
    provider_display_name,
)
from core.clients.llm.deployment import LlmDeployment
from core.config.llm_openai_compat import (
    collect_provider_api_keys,
    llm_provider_block,
    normalize_openai_v1_base_url,
    provider_is_configured_for_free_pool,
    yandex_llm_openai_root_from_provider_cfg,
)
from core.config.models import (
    BothubProviderConfig,
    CailaProviderConfig,
    CerebrasProviderConfig,
    DeepInfraProviderConfig,
    GoogleLLMProviderConfig,
    GroqProviderConfig,
    HuggingFaceProviderConfig,
    MistralProviderConfig,
    NvidiaProviderConfig,
    OpenAIProviderConfig,
    OpenRouterProviderConfig,
    SambaNovaProviderConfig,
    YandexLLMProviderConfig,
    ZAIProviderConfig,
)

_YANDEX_MODEL_URI_PREFIXES = ("gpt://", "emb://")
_OpenAICompatibleProviderConfig = (
    OpenAIProviderConfig
    | OpenRouterProviderConfig
    | BothubProviderConfig
    | YandexLLMProviderConfig
    | GroqProviderConfig
    | CerebrasProviderConfig
    | GoogleLLMProviderConfig
    | HuggingFaceProviderConfig
    | NvidiaProviderConfig
    | MistralProviderConfig
    | ZAIProviderConfig
    | SambaNovaProviderConfig
    | DeepInfraProviderConfig
    | CailaProviderConfig
)


def _configured_provider_config(
    settings: LlmDeployment,
    provider: str,
) -> _OpenAICompatibleProviderConfig | None:
    if provider not in OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS:
        return None
    return llm_provider_block(settings.llm, provider)


def _yandex_openai_root(settings: LlmDeployment) -> str:
    yandex_config = settings.llm.yandex
    if yandex_config is None:
        return normalize_openai_v1_base_url("https://llm.api.cloud.yandex.net/v1")
    return yandex_llm_openai_root_from_provider_cfg(yandex_config)


def normalize_yandex_resource_model_uri(model: str, folder_id: str) -> str:
    """Заменяет сегмент каталога в gpt:// и emb:// на folder_id."""
    resolved_folder_id = folder_id.strip()
    if not resolved_folder_id:
        return model
    for prefix in _YANDEX_MODEL_URI_PREFIXES:
        if not model.startswith(prefix):
            continue
        rest = model[len(prefix) :]
        if "/" not in rest:
            return model
        existing_folder_id, model_path = rest.split("/", 1)
        if existing_folder_id == resolved_folder_id:
            return model
        return f"{prefix}{resolved_folder_id}/{model_path}"
    return model


def _ensure_known_provider(provider: str) -> None:
    if provider not in LLM_ROUTING_PROVIDER_SLUGS:
        raise ValueError(f"Unknown LLM provider: {provider}")


def _get_default_base_url(provider: str, settings: LlmDeployment) -> str:
    """Возвращает base_url по умолчанию для провайдера."""
    if provider == "yandex":
        return _yandex_openai_root(settings)
    if provider in LLM_PROVIDER_DEFAULT_BASE_URLS:
        provider_config = _configured_provider_config(settings, provider)
        configured_base_url = provider_config.base_url if provider_config is not None else None
        if isinstance(configured_base_url, str) and configured_base_url.strip():
            return configured_base_url.strip().rstrip("/")
        return LLM_PROVIDER_DEFAULT_BASE_URLS[provider]
    if provider == "custom_openai_compatible":
        raise ValueError("custom_openai_compatible LLM requires an explicit base_url")
    if provider == PROVIDER_INFERENCE:
        return router_root()
    raise ValueError(f"Unknown LLM provider: {provider}")


def _configured_openai_compatible_provider(
    settings: LlmDeployment,
    provider: str,
) -> _OpenAICompatibleProviderConfig:
    provider_config = _configured_provider_config(settings, provider)
    if provider_config is None:
        raise ValueError(f"{provider_display_name(provider)} config is not set")
    if not collect_provider_api_keys(provider_config):
        raise ValueError(f"{provider_display_name(provider)} API key is not configured")
    return provider_config


def _resolve_llm_call_config(
    config: LLMCallConfig,
    *,
    settings: LlmDeployment,
    source: str | None = None,
) -> LLMCallConfig:
    """Разрешает один LLM config в конкретную runtime-попытку."""
    if not config.model or not str(config.model).strip():
        raise ValueError("LLM model is required")

    resolved_provider = config.provider
    if not resolved_provider:
        raise ValueError("LLM provider is required")
    _ensure_known_provider(resolved_provider)
    resolved_base_url = config.base_url or _get_default_base_url(resolved_provider, settings)
    folder_id = config.folder_id
    candidate_model = str(config.model).strip()
    resolved_source = source or config.source
    configured_model = settings.llm.models.get(candidate_model)
    resolved_context_length = (
        config.context_length
        if config.context_length is not None
        else (configured_model.context_length if configured_model else None)
    )

    connection_id = config.connection_id
    if connection_id:
        if resolved_provider != "custom_openai_compatible" and resolved_provider not in OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS:
            raise ValueError("Unsupported Router connection")
        if resolved_provider == "yandex":
            if not folder_id or not folder_id.strip():
                raise ValueError("Yandex LLM: a company connection requires its own folder_id")
            folder_id = folder_id.strip()
            candidate_model = normalize_yandex_resource_model_uri(candidate_model, folder_id)
            resolved_base_url = normalize_openai_v1_base_url(resolved_base_url)
    elif resolved_provider in OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS:
        if resolved_base_url.rstrip("/") != _get_default_base_url(
            resolved_provider, settings
        ).rstrip("/"):
            raise ValueError("A custom LLM endpoint requires its own API key")
        provider_config = _configured_openai_compatible_provider(settings, resolved_provider)
        if isinstance(provider_config, YandexLLMProviderConfig):
            if not provider_config.folder_id or not str(provider_config.folder_id).strip():
                raise ValueError("Yandex LLM folder_id is not configured")
            folder_id = str(provider_config.folder_id).strip()
            candidate_model = normalize_yandex_resource_model_uri(candidate_model, folder_id)
        connection_id = router_connection_id(resolved_provider, collect_provider_api_keys(provider_config)[0])
    elif resolved_provider == "custom_openai_compatible":
        raise ValueError("A custom LLM requires a bound Router connection")
    return config.model_copy(
        update={
            "provider": resolved_provider,
            "model": candidate_model,
            "source": resolved_source,
            "context_length": resolved_context_length,
            "extra_request_body": (
                dict(config.extra_request_body) if config.extra_request_body else None
            ),
        }
    ).with_connection(connection_id, base_url=resolved_base_url, folder_id=folder_id)


def _resolved_llm_configs(
    primary_config: LLMCallConfig,
    fallback_models: Sequence[LLMCallConfig] | None,
    *,
    settings: LlmDeployment,
) -> list[LLMCallConfig]:
    return [
        _resolve_llm_call_config(
            config, settings=settings,
            source="fallback" if slot else config.source,
        )
        for slot, config in enumerate((primary_config, *(fallback_models or ())))
    ]


def _platform_default_pool_is_configured(settings: LlmDeployment) -> bool:
    free_pool_config = settings.llm.platform_free_pool
    return free_pool_config.enabled and any(
        provider_is_configured_for_free_pool(settings.llm, provider)
        for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
    )


__all__ = [
    "_get_default_base_url",
    "_platform_default_pool_is_configured",
    "_resolve_llm_call_config",
    "_resolved_llm_configs",
    "normalize_yandex_resource_model_uri",
]

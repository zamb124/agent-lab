"""
API-ключ и корень ``.../v1`` OpenAI-совместимого HTTP API для вызовов из RAG (эмбеддинги pgvector).

Источник — блок ``llm`` (активный ``llm.provider`` и соответствующий подблок).
"""

from __future__ import annotations

from core.ai.providers import (
    ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS,
    LINNEX_LLM_PROVIDER,
    LLM_PROVIDER_DEFAULT_BASE_URLS,
    LLM_PROVIDER_DEFAULT_MODELS_URLS,
    OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS,
)
from core.config.models import (
    BothubProviderConfig,
    CatalogProviderConfig,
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
    SambaNovaProviderConfig,
    YandexLLMProviderConfig,
    ZAIProviderConfig,
)

ConfiguredLLMProvider = (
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
    | CatalogProviderConfig
)

_LLM_KEY_PLACEHOLDERS: frozenset[str] = frozenset(
    {
        "YOUR_EMBEDDING_API_KEY",
        "YOUR_OPENROUTER_API_KEY",
        "YOUR_OPENAI_API_KEY",
        "YOUR_REQUESTY_API_KEY",
        "YOUR_BOTHUB_API_KEY",
        "YOUR_YANDEX_API_KEY",
        "YOUR_GROQ_API_KEY",
        "YOUR_CEREBRAS_API_KEY",
        "YOUR_GOOGLE_LLM_API_KEY",
        "YOUR_HUGGINGFACE_API_KEY",
        "YOUR_NVIDIA_API_KEY",
        "YOUR_MISTRAL_API_KEY",
        "YOUR_ZAI_API_KEY",
        "YOUR_SAMBANOVA_API_KEY",
        "YOUR_DEEPINFRA_API_KEY",
        "YOUR_CAILA_API_KEY",
        "YOUR_CLOUD_RU_API_KEY",
        "YOUR_AITUNNEL_API_KEY",
    }
)


def _norm_api_key(raw: str | None) -> str:
    if raw is None:
        return ""
    s = raw.strip()
    if not s or s in _LLM_KEY_PLACEHOLDERS:
        return ""
    return s


def normalize_llm_api_key(raw: str | None) -> str:
    """Пустая строка, если ключ отсутствует или это conf-placeholder ``YOUR_*_API_KEY``."""
    return _norm_api_key(raw)


def openai_compat_http_root(raw: str) -> str:
    """Корень HTTP API без пробелов и завершающих слешей, с сохранением версии поставщика."""
    cleaned = raw.strip().rstrip("/")
    if not cleaned:
        raise ValueError('Non-empty base_url is required')
    return cleaned


def normalize_openai_v1_base_url(url: str) -> str:
    """Корень API для поставщиков, которым необходим суффикс /v1."""
    root = openai_compat_http_root(url)
    if not root.endswith("/v1"):
        raise ValueError("OpenAI-compatible base_url must end with /v1")
    return root


def _active_llm_provider_block(
    llm: LLMConfig,
) -> tuple[str, ConfiguredLLMProvider | None]:
    p = (llm.provider or "").strip().lower()
    if p == LINNEX_LLM_PROVIDER:
        raise ValueError(
            f"llm.provider={p!r} is not supported for the OpenAI-compatible API."
        )
    return p, llm_provider_block(llm, p)


def llm_provider_block(
    llm: LLMConfig,
    provider: str,
) -> ConfiguredLLMProvider | None:
    """Provider sub-config by explicit slug, independent of active ``llm.provider``."""
    p = provider.strip().lower()
    if p not in OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS:
        raise ValueError(f"provider={p!r} is not supported for the OpenAI-compatible API.")
    blocks: dict[str, ConfiguredLLMProvider | None] = {
        "openai": llm.openai,
        "openrouter": llm.openrouter,
        "requesty": llm.requesty,
        "bothub": llm.bothub,
        "yandex": llm.yandex,
        "groq": llm.groq,
        "cerebras": llm.cerebras,
        "google": llm.google,
        "huggingface": llm.huggingface,
        "nvidia": llm.nvidia,
        "mistral": llm.mistral,
        "zai": llm.zai,
        "sambanova": llm.sambanova,
        "deepinfra": llm.deepinfra,
        "caila": llm.caila,
        "cloud_ru": llm.cloud_ru,
        "aitunnel": llm.aitunnel,
    }
    if p not in blocks:
        raise ValueError(f"provider={p!r} has no field in LLMConfig")
    return blocks[p]


def collect_provider_api_keys(cfg: ConfiguredLLMProvider) -> list[str]:
    """Все нормализованные API ключи из provider config блока (может быть пустым).

    Единая точка нормализации для всей платформы: ``api_key`` становится первым
    элементом, затем добавляются ``api_keys`` без дубликатов. Placeholder'ы и
    пустые строки фильтруются.
    """
    keys: list[str] = []
    main_key = _norm_api_key(cfg.api_key)
    if main_key:
        keys.append(main_key)
    if cfg.api_keys:
        for k in cfg.api_keys:
            nk = _norm_api_key(k)
            if nk and nk not in keys:
                keys.append(nk)
    return keys


def first_provider_api_key(cfg: ConfiguredLLMProvider) -> str:
    """Первый usable ключ блока. Нет ключей — ошибка, не пустая строка."""
    keys = collect_provider_api_keys(cfg)
    if not keys:
        raise ValueError('At least one api_key is required in the provider config')
    return keys[0]


def provider_is_configured_for_free_pool(llm: LLMConfig, provider: str) -> bool:
    """Провайдер входит в free-pool и имеет ключи (api_key и/или api_keys).

    Для account-free-tier дополнительно нужен непустой ``smoke_model``.
    """
    p = provider.strip().lower()
    if p not in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS:
        return False
    cfg = llm_provider_block(llm, p)
    if cfg is None:
        return False
    if not collect_provider_api_keys(cfg):
        return False
    if p in ACCOUNT_FREE_TIER_LLM_PROVIDER_SLUGS:
        return bool(cfg.smoke_model and cfg.smoke_model.strip())
    return True


def provider_smoke_model(llm: LLMConfig, provider: str) -> str | None:
    """Only a configured Free provider with an explicit probe model can be checked."""
    if provider not in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS or not provider_is_configured_for_free_pool(llm, provider):
        return None
    cfg = llm_provider_block(llm, provider)
    if cfg is None or not cfg.smoke_model:
        return None
    return cfg.smoke_model.strip() or None


def resolve_provider_api_keys(llm: LLMConfig, provider: str) -> list[str]:
    """Все активные API ключи провайдера (основной api_key + дополнительные api_keys)."""
    cfg = llm_provider_block(llm, provider)
    if cfg is None:
        raise ValueError(f"Provider config is not set for provider={provider!r}")
    keys = collect_provider_api_keys(cfg)
    if not keys:
        raise ValueError(f"At least one api_key is required for provider={provider!r}.")
    return keys


def resolve_provider_api_key_for_openai_compatible_calls(llm: LLMConfig, provider: str) -> str:
    """API key for an explicit OpenAI-compatible provider slug."""
    return resolve_provider_api_keys(llm, provider)[0]


def yandex_provider_http_headers(cfg: YandexLLMProviderConfig) -> dict[str, str]:
    """Заголовки Yandex по подблоку ``llm.yandex`` (без требования ``llm.provider``)."""
    keys = collect_provider_api_keys(cfg)
    if not keys:
        raise ValueError('Non-empty api_key is required in the Yandex LLM config')
    fid = cfg.folder_id
    if fid is None or not fid.strip():
        raise ValueError('Non-empty folder_id is required in the Yandex LLM config')
    return {
        "Authorization": f"Api-Key {keys[0]}",
        "x-folder-id": fid.strip(),
    }


def yandex_llm_openai_root_from_provider_cfg(cfg: YandexLLMProviderConfig) -> str:
    """Корень ``.../v1`` для Yandex из подблока ``llm.yandex``."""
    raw = cfg.base_url.strip()
    if not raw:
        raw = "https://llm.api.cloud.yandex.net/v1"
    return normalize_openai_v1_base_url(raw)


def provider_catalog_urls(provider: str, cfg: ConfiguredLLMProvider) -> tuple[str, str]:
    """The API base and discovery URL used by both scheduling and Router admission."""
    base = (yandex_llm_openai_root_from_provider_cfg(cfg) if isinstance(cfg, YandexLLMProviderConfig)
            else (cfg.base_url or "").strip().rstrip("/"))
    models = (cfg.models_url or "").strip() or (
        f"{base}/models" if base else LLM_PROVIDER_DEFAULT_MODELS_URLS[provider]
    )
    return base, models


def yandex_llm_http_headers(llm: LLMConfig) -> dict[str, str]:
    """Заголовки ``Authorization: Api-Key`` и ``x-folder-id`` для Yandex OpenAI-compatible API."""
    p = (llm.provider or "").strip().lower()
    if p != "yandex":
        raise ValueError(f"yandex_llm_http_headers: expected yandex, got {p!r}")
    cfg = llm.yandex
    if cfg is None:
        raise ValueError('llm.yandex is not set')
    return yandex_provider_http_headers(cfg)


def resolve_llm_openai_v1_base_url(llm: LLMConfig) -> str:
    """Корень OpenAI-совместимого API (суффикс ``/v1``) для эмбеддингов."""
    p, cfg = _active_llm_provider_block(llm)
    return _provider_openai_v1_base_url(p, cfg)


def _provider_openai_v1_base_url(
    provider: str,
    cfg: ConfiguredLLMProvider | None,
) -> str:
    if cfg is None:
        default_base_url = LLM_PROVIDER_DEFAULT_BASE_URLS.get(provider)
        if default_base_url is not None and provider != "yandex":
            return openai_compat_http_root(default_base_url)
        raise ValueError(f"Provider config is not set for provider={provider!r}")
    if provider == "openai":
        raw = cfg.base_url
        if raw is None or not raw.strip():
            return openai_compat_http_root("https://api.openai.com/v1")
        return openai_compat_http_root(raw.strip())
    if provider == "yandex":
        if not isinstance(cfg, YandexLLMProviderConfig):
            raise ValueError('llm.yandex is not set')
        return yandex_llm_openai_root_from_provider_cfg(cfg)
    raw = cfg.base_url
    if raw is None or not str(raw).strip():
        raise ValueError(f"Non-empty base_url is required for provider={provider!r}")
    return openai_compat_http_root(str(raw).strip())


def resolve_provider_openai_v1_base_url(llm: LLMConfig, provider: str) -> str:
    """OpenAI-compatible ``.../v1`` root for an explicit provider slug."""
    p = provider.strip().lower()
    return _provider_openai_v1_base_url(p, llm_provider_block(llm, p))


def embedding_probe_base_url(llm: LLMConfig, provider: str) -> str:
    """Shared origin for scheduled probe routing and Router admission."""
    if provider == "huggingface":
        return LLM_PROVIDER_DEFAULT_BASE_URLS[provider].removesuffix("/v1")
    return resolve_provider_openai_v1_base_url(llm, provider).rstrip("/")

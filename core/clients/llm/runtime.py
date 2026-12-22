"""
Корневая композиция runtime LLM-клиента.

Stream-first: all internal transport calls create ``LLMClient`` and use ``LLMClient.stream``.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.ai.free_pool import (
    PLATFORM_FREE_MODEL_SOURCE,
    PLATFORM_PAID_FALLBACK_SOURCE,
    PlatformFreeModelsCache,
)
from core.ai.llm_config import LLMCallConfig, ReasoningEffort
from core.ai.providers import (
    LINNEX_LLM_AUTO_MODEL,
    LINNEX_LLM_PROVIDER,
    split_provider_prefixed_model,
)
from core.billing.service import BillingService
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.llm.deployment import LlmDeployment
from core.clients.llm.errors import LLMStreamIdleTimeoutError, LLMStreamUserCancelledError
from core.clients.llm.messages import (
    MessageInput,
    StreamEvent,
)
from core.clients.llm.messages import (
    message_to_openai as _message_to_openai,
)
from core.clients.llm.messages import (
    messages_to_openai as _messages_to_openai,
)
from core.clients.llm.mock import (
    MockLLM,
    MockLLMQueuedResponse,
    get_global_mock_llm,
    get_or_create_global_mock_llm,
)
from core.clients.llm.openai_compat import (
    merge_openai_compatible_usage_into_usage_data as _merge_openai_compatible_usage_into_usage_data,
)
from core.clients.llm.platform_pool import (
    _first_non_linnex_fallback,
    _make_linnex_llms_candidate_chain_resolver,
    _make_platform_default_candidate_resolver,
    bootstrap_linnex_llms_config,
    candidate_chain_uses_linnex_llms,
)
from core.clients.llm.provider_resolution import (
    _detect_provider,
    _get_default_base_url,
    _is_linnex_llm_provider,
    _platform_default_pool_is_configured,
    _resolve_headers_vars,
    _resolve_llm_call_config,
    _resolve_var,
    _resolved_llm_configs,
    _should_use_platform_default_pool,
)
from core.config.models import LLMConfig, ServerConfig
from core.config.testing import is_testing as _is_testing
from core.logging import get_logger
from core.test_scope import live_test_model
from core.types import JsonObject

logger = get_logger(__name__)


def should_use_platform_default_free_pool(
    *,
    model: str | None,
    provider: str | None,
    api_key: str | None,
    base_url: str | None,
    folder_id: str | None,
    settings: LlmDeployment,
) -> bool:
    """Публичный предикат для call-site, которым нужно решить биллинг до создания клиента."""
    return _should_use_platform_default_pool(
        model=model,
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        folder_id=folder_id,
        settings=settings,
    )


class LLMClientFactory:
    """Собирает LLMClient: биллинг, cooldown кандидатов и free-pool из DI процесса."""

    def __init__(
        self,
        billing_service: BillingService,
        cooldowns: CandidateCooldownStore,
        free_models: PlatformFreeModelsCache,
        llm: LLMConfig,
        server: ServerConfig,
    ) -> None:
        self._billing_service: BillingService = billing_service
        self._cooldowns: CandidateCooldownStore = cooldowns
        self._free_models: PlatformFreeModelsCache = free_models
        self.llm: LLMConfig = llm
        self.server: ServerConfig = server

    def create(
        self,
        model_name: str | None = None,
        temperature: float | None = None,
        provider: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        folder_id: str | None = None,
        max_tokens: int | None = None,
        variables: JsonObject | None = None,
        fallback_models: Sequence[LLMCallConfig | JsonObject] | None = None,
        allow_platform_paid_fallback: bool = True,
        top_p: float | None = None,
        top_k: int | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
        seed: int | None = None,
        reasoning_effort: ReasoningEffort | None = None,
        extra_request_body: JsonObject | None = None,
        extra_request_headers: dict[str, str] | None = None,
    ) -> LLMClient | MockLLM:
        """
        Создает LLM клиент.

        Аргументы:
            model_name: Имя модели
            temperature: Температура
            provider: Провайдер (openai, openrouter, bothub, yandex, groq, cerebras, google,
                github, huggingface, nvidia, mistral, zai, sambanova, deepinfra, caila,
                linnex_llm)
            api_key: API ключ (напрямую или @var:my_key)
            base_url: Base URL провайдера (напрямую или @var:my_url)
            folder_id: Каталог Yandex Cloud (yandex); иначе из llm.yandex.folder_id
            max_tokens: Лимит токенов ответа (если None — из настроек модели / глобальных)
            variables: JsonObject для резолюции @var: (обычно ExecutionState.variables)
            fallback_models: Упорядоченный список полных конфигов fallback (LLMCallConfig).
            allow_platform_paid_fallback: Для платформенного default-route через free-pool
                разрешает последний платный fallback. Рантайм flows выключает его при
                неположительном балансе, чтобы бесплатные модели не блокировались pre-flight биллингом.
        """
        settings = self
        testing = _is_testing()
        if testing and (selection := live_test_model()):
            provider, model_name = selection
            if provider == LINNEX_LLM_PROVIDER:
                if not _platform_default_pool_is_configured(settings):
                    raise RuntimeError("TEST_LIVE_MODEL=auto requires a configured platform free pool")
                allow_platform_paid_fallback = False
            api_key = base_url = folder_id = None
            fallback_models = None
            extra_request_headers = extra_request_body = None
            logger.info("llm.test_live", provider=provider, model=model_name)
            testing = False

        split_provider, split_model = split_provider_prefixed_model(provider, model_name)
        if split_provider is not None:
            provider = split_provider
        model = split_model if split_model is not None else model_name
        if provider is None and model is None and _is_linnex_llm_provider(settings.llm.provider):
            provider = LINNEX_LLM_PROVIDER
            model = settings.llm.default_model or LINNEX_LLM_AUTO_MODEL
        if _is_linnex_llm_provider(provider):
            linnex_model = model or settings.llm.default_model or LINNEX_LLM_AUTO_MODEL
            model = str(linnex_model).strip() or LINNEX_LLM_AUTO_MODEL

        if _should_use_platform_default_pool(
            model=model,
            provider=provider,
            api_key=api_key,
            base_url=base_url,
            folder_id=folder_id,
            settings=settings,
        ) and not testing:
            free_pool_config = settings.llm.platform_free_pool
            paid_fallback = free_pool_config.paid_fallback
            resolved_temperature = temperature if temperature is not None else settings.llm.temperature
            resolved_max_tokens = max_tokens if max_tokens is not None else settings.llm.max_tokens
            primary_config = LLMCallConfig(
                provider=LINNEX_LLM_PROVIDER if _is_linnex_llm_provider(provider) else None,
                model=LINNEX_LLM_AUTO_MODEL,
                temperature=resolved_temperature,
                max_tokens=resolved_max_tokens,
                top_p=top_p,
                top_k=top_k,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                seed=seed,
                reasoning_effort=reasoning_effort,
                extra_request_body=extra_request_body,
                extra_request_headers=extra_request_headers,
                source=PLATFORM_PAID_FALLBACK_SOURCE,
            )
            primary_candidate = _resolve_llm_call_config(
                LLMCallConfig(
                    provider=paid_fallback.provider,
                    model=paid_fallback.model,
                    temperature=resolved_temperature,
                    max_tokens=resolved_max_tokens,
                    top_p=top_p,
                    top_k=top_k,
                    frequency_penalty=frequency_penalty,
                    presence_penalty=presence_penalty,
                    seed=seed,
                    reasoning_effort=reasoning_effort,
                    extra_request_body=extra_request_body,
                    extra_request_headers=extra_request_headers,
                    source=PLATFORM_PAID_FALLBACK_SOURCE,
                ),
                settings=settings,
                variables=variables,
                source=PLATFORM_PAID_FALLBACK_SOURCE,
            )
            candidate_resolver = (
                _make_linnex_llms_candidate_chain_resolver(
                    primary_config,
                    fallback_models,
                    free_models=self._free_models,
                    settings=settings,
                    variables=variables,
                    include_paid_fallback=allow_platform_paid_fallback,
                )
                if _is_linnex_llm_provider(provider)
                else _make_platform_default_candidate_resolver(
                    settings,
                    free_models=self._free_models,
                    include_paid_fallback=allow_platform_paid_fallback,
                )
            )
            return LLMClient(
                model=str(primary_candidate.model),
                api_key=str(primary_candidate.api_key),
                base_url=primary_candidate.base_url,
                temperature=resolved_temperature,
                max_tokens=resolved_max_tokens,
                timeout=settings.llm.timeout,
                default_headers=dict(primary_candidate.default_headers),
                llm_provider=primary_candidate.provider,
                candidates=[primary_candidate] if allow_platform_paid_fallback else [],
                candidate_resolver=candidate_resolver,
                first_token_timeout=free_pool_config.first_token_timeout_seconds,
                candidate_cooldown_seconds=free_pool_config.candidate_cooldown_seconds,
                max_candidates_total=free_pool_config.max_candidates_total,
                platform_default_free_pool=True,
                platform_paid_fallback_enabled=allow_platform_paid_fallback,
                top_p=top_p,
                top_k=top_k,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                seed=seed,
                reasoning_effort=reasoning_effort,
                extra_request_body=extra_request_body,
                extra_request_headers=_resolve_headers_vars(extra_request_headers, variables),
                context_length=primary_candidate.context_length,
                billing_service=self._billing_service,
                cooldowns=self._cooldowns,
            )

        if testing and _is_linnex_llm_provider(provider):
            logger.warning(
                "llm.testing_linnex_replaced",
                original_provider=LINNEX_LLM_PROVIDER,
                original_model=model,
                replacement_model="mock-gpt-4",
            )
            provider = None
            model = "mock-gpt-4"

        if _is_linnex_llm_provider(provider):
            if any(
                value is not None and str(value).strip()
                for value in (api_key, base_url, folder_id)
            ):
                raise ValueError(
                    "linnex_llm: api_key/base_url/folder_id are not set — this is a virtual "
                    + "platform provider"
                )
            pool_configured = _platform_default_pool_is_configured(settings)
            authored_fallback = _first_non_linnex_fallback(fallback_models)
            resolved_temperature = temperature if temperature is not None else settings.llm.temperature
            resolved_max_tokens = max_tokens if max_tokens is not None else settings.llm.max_tokens
            primary_config = LLMCallConfig(
                provider=LINNEX_LLM_PROVIDER,
                model=model,
                temperature=resolved_temperature,
                max_tokens=resolved_max_tokens,
                top_p=top_p,
                top_k=top_k,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                seed=seed,
                reasoning_effort=reasoning_effort,
                extra_request_body=extra_request_body,
                extra_request_headers=extra_request_headers,
                source=PLATFORM_FREE_MODEL_SOURCE,
            )
            if pool_configured:
                primary_candidate = bootstrap_linnex_llms_config(
                    primary_config,
                    settings=settings,
                    variables=variables,
                )
            elif authored_fallback is None:
                raise ValueError(
                    "linnex_llm is unavailable: enable llm.platform_free_pool and configure "
                    + "credentials for at least one free-pool provider from core.ai.providers"
                )
            else:
                primary_candidate = _resolve_llm_call_config(
                    authored_fallback,
                    settings=settings,
                    variables=variables,
                    source="fallback",
                )
            return LLMClient(
                model=str(primary_candidate.model),
                api_key=str(primary_candidate.api_key),
                base_url=primary_candidate.base_url,
                temperature=resolved_temperature,
                max_tokens=resolved_max_tokens,
                timeout=settings.llm.timeout,
                default_headers=dict(primary_candidate.default_headers),
                llm_provider=primary_candidate.provider,
                candidates=[primary_candidate],
                candidate_resolver=_make_linnex_llms_candidate_chain_resolver(
                    primary_config,
                    fallback_models,
                    free_models=self._free_models,
                    settings=settings,
                    variables=variables,
                    include_paid_fallback=allow_platform_paid_fallback,
                ),
                first_token_timeout=settings.llm.platform_free_pool.first_token_timeout_seconds,
                candidate_cooldown_seconds=settings.llm.platform_free_pool.candidate_cooldown_seconds,
                max_candidates_total=settings.llm.platform_free_pool.max_candidates_total,
                platform_default_free_pool=True,
                platform_paid_fallback_enabled=allow_platform_paid_fallback,
                top_p=top_p,
                top_k=top_k,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                seed=seed,
                reasoning_effort=reasoning_effort,
                extra_request_body=extra_request_body,
                extra_request_headers=_resolve_headers_vars(extra_request_headers, variables),
                context_length=primary_candidate.context_length,
                billing_service=self._billing_service,
                cooldowns=self._cooldowns,
            )

        model = model or settings.llm.default_model
        if testing and model and not model.startswith("mock-"):
            logger.warning("llm.testing_model_replaced", original_model=model, replacement_model="mock-gpt-4")
            model = "mock-gpt-4"

        if model.startswith("mock-"):
            logger.warning(
                "llm.mock_client_selected",
                model=model,
                provider=provider,
                testing=testing,
            )
            return get_or_create_global_mock_llm(model)

        model_config = settings.llm.models.get(model)
        resolved_temperature = (
            temperature
            if temperature is not None
            else (model_config.temperature if model_config else settings.llm.temperature)
        )
        resolved_max_tokens = (
            max_tokens
            if max_tokens is not None
            else (model_config.max_tokens if model_config else settings.llm.max_tokens)
        )
        timeout = settings.llm.timeout

        primary_config = LLMCallConfig(
            provider=provider,
            model=model,
            temperature=resolved_temperature,
            max_tokens=resolved_max_tokens,
            api_key=api_key,
            folder_id=folder_id,
            base_url=base_url,
            top_p=top_p,
            top_k=top_k,
            frequency_penalty=frequency_penalty,
            presence_penalty=presence_penalty,
            seed=seed,
            reasoning_effort=reasoning_effort,
            extra_request_body=extra_request_body,
            extra_request_headers=extra_request_headers,
            context_length=model_config.context_length if model_config else None,
            source="explicit",
        )
        if candidate_chain_uses_linnex_llms(primary_config, fallback_models):
            candidates = [
                _resolve_llm_call_config(
                    primary_config,
                    settings=settings,
                    variables=variables,
                    source=primary_config.source,
                )
            ]
            candidate_resolver = _make_linnex_llms_candidate_chain_resolver(
                primary_config,
                fallback_models,
                free_models=self._free_models,
                settings=settings,
                variables=variables,
                include_paid_fallback=allow_platform_paid_fallback,
            )
        else:
            candidates = _resolved_llm_configs(
                primary_config,
                fallback_models,
                settings=settings,
                variables=variables,
            )
            candidate_resolver = None
        primary_candidate = candidates[0]

        if primary_config.api_key:
            logger.info(
                "llm.custom_api_key_configured",
                provider=primary_candidate.provider,
                base_url=primary_candidate.base_url,
            )

        return LLMClient(
            model=str(primary_candidate.model),
            api_key=str(primary_candidate.api_key),
            base_url=primary_candidate.base_url,
            temperature=resolved_temperature,
            max_tokens=resolved_max_tokens,
            timeout=timeout,
            default_headers=dict(primary_candidate.default_headers),
            llm_provider=primary_candidate.provider,
            candidates=candidates,
            candidate_resolver=candidate_resolver,
            first_token_timeout=settings.llm.platform_free_pool.first_token_timeout_seconds,
            candidate_cooldown_seconds=settings.llm.platform_free_pool.candidate_cooldown_seconds,
            max_candidates_total=settings.llm.platform_free_pool.max_candidates_total,
            top_p=top_p,
            top_k=top_k,
            frequency_penalty=frequency_penalty,
            presence_penalty=presence_penalty,
            seed=seed,
            reasoning_effort=reasoning_effort,
            extra_request_body=extra_request_body,
            extra_request_headers=_resolve_headers_vars(extra_request_headers, variables),
            context_length=primary_candidate.context_length,
            billing_service=self._billing_service,
            cooldowns=self._cooldowns,
        )


def setup_mock_responses(
    responses: dict[str, str] | None = None,
    tool_responses: dict[str, JsonObject] | None = None,
    default_response: str | None = None,
    response_queue: list[MockLLMQueuedResponse] | None = None,
    model_name: str = "mock-gpt-4",
) -> MockLLM:
    """Настройка mock ответов для тестов (локальная очередь)."""
    _ = get_or_create_global_mock_llm(model_name)
    mock_llm = get_global_mock_llm(model_name)
    if mock_llm is None:
        raise RuntimeError(f"Mock LLM is not registered: {model_name}")

    mock_llm.reset()
    _ = mock_llm.configure(
        response_queue=response_queue,
        tool_responses=tool_responses,
        responses=responses,
        default_response=default_response,
    )

    return mock_llm


__all__ = [
    "LLMClient",
    "LLMClientFactory",
    "LLMStreamIdleTimeoutError",
    "LLMStreamUserCancelledError",
    "MessageInput",
    "MockLLM",
    "StreamEvent",
    "setup_mock_responses",
    "should_use_platform_default_free_pool",
    "_detect_provider",
    "_get_default_base_url",
    "_merge_openai_compatible_usage_into_usage_data",
    "_message_to_openai",
    "_messages_to_openai",
    "_resolve_var",
]

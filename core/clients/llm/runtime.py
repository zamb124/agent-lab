"""
Корневая композиция runtime LLM-клиента.

Stream-first: all internal transport calls create ``LLMClient`` and use ``LLMClient.stream``.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.ai.free_pool import (
    PLATFORM_FREE_MODEL_SOURCE,
    PlatformFreeModelsCache,
)
from core.ai.llm_config import LLMCallConfig, ReasoningEffort, validate_fallback_model_configs
from core.ai.providers import (
    LINNEX_LLM_AUTO_MODEL,
    LINNEX_LLM_PROVIDER,
)
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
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
    bootstrap_linnex_llms_config,
    candidate_chain_uses_linnex_llms,
)
from core.clients.llm.provider_resolution import (
    _get_default_base_url,
    _platform_default_pool_is_configured,
    _resolve_llm_call_config,
    _resolved_llm_configs,
)
from core.config.models import LLMConfig, ServerConfig
from core.config.testing import is_testing as _is_testing
from core.logging import get_logger
from core.test_scope import live_test_model
from core.types import JsonObject

logger = get_logger(__name__)


class LLMClientFactory:
    """Собирает LLMClient: биллинг, cooldown кандидатов и free-pool из DI процесса."""

    def __init__(
        self,
        cooldowns: CandidateCooldownStore,
        free_models: PlatformFreeModelsCache,
        llm: LLMConfig,
        server: ServerConfig,
    ) -> None:
        self._cooldowns: CandidateCooldownStore = cooldowns
        self._free_models: PlatformFreeModelsCache = free_models
        self.llm: LLMConfig = llm
        self.server: ServerConfig = server

    def create(
        self,
        model_name: str | None = None,
        temperature: float | None = None,
        provider: str | None = None,
        connection_id: str | None = None,
        base_url: str | None = None,
        folder_id: str | None = None,
        max_tokens: int | None = None,
        fallback_models: Sequence[LLMCallConfig | JsonObject] | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
        seed: int | None = None,
        reasoning_effort: ReasoningEffort | None = None,
        extra_request_body: JsonObject | None = None,
    ) -> LLMClient | MockLLM:
        """
        Создает LLM клиент.

        Аргументы:
            model_name: Имя модели
            temperature: Температура
            provider: Провайдер (openai, openrouter, bothub, yandex, groq, cerebras, google,
                huggingface, nvidia, mistral, zai, sambanova, deepinfra, caila,
                linnex_llm)
            folder_id: Каталог Yandex Cloud. Для собственного ключа обязателен.
            max_tokens: Лимит токенов ответа (если None — из настроек модели / глобальных)
            fallback_models: Упорядоченный список полных конфигов fallback (LLMCallConfig).
        """
        settings = self
        testing = _is_testing()
        if testing and (selection := live_test_model()):
            provider, model_name = selection
            if provider == LINNEX_LLM_PROVIDER:
                if not _platform_default_pool_is_configured(settings):
                    raise RuntimeError("TEST_LIVE_MODEL=auto requires a configured platform free pool")
            connection_id = base_url = folder_id = None
            fallback_models = None
            extra_request_body = None
            logger.info("llm.test_live", provider=provider, model=model_name)
            testing = False

        if (provider is None) != (model_name is None):
            raise ValueError("LLM provider and model must be specified together")
        if provider is None and any(value is not None for value in (connection_id, base_url, folder_id)):
            raise ValueError("LLM connection requires an explicit provider and model")
        fallback_models = validate_fallback_model_configs([
            item if isinstance(item, LLMCallConfig) else LLMCallConfig.model_validate(item)
            for item in fallback_models or ()
        ])
        model = model_name
        if (
            provider is None and not testing and settings.llm.default_strategy == "platform_free_pool"
            and _platform_default_pool_is_configured(settings)
        ):
            provider = LINNEX_LLM_PROVIDER
            model = LINNEX_LLM_AUTO_MODEL

        elif provider is None:
            provider = settings.llm.provider
            model = settings.llm.default_model

        if testing and provider == LINNEX_LLM_PROVIDER:
            logger.warning(
                "llm.testing_linnex_replaced",
                original_provider=LINNEX_LLM_PROVIDER,
                original_model=model,
                replacement_model="mock-gpt-4",
            )
            provider = None
            model = "mock-gpt-4"

        if provider == LINNEX_LLM_PROVIDER:
            if any(
                value is not None and str(value).strip()
                for value in (connection_id, base_url, folder_id)
            ):
                raise ValueError(
                    "linnex_llm: connection_id/base_url/folder_id are not set — this is a virtual "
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
                source=PLATFORM_FREE_MODEL_SOURCE,
            )
            if pool_configured:
                primary_candidate = bootstrap_linnex_llms_config(primary_config, settings=settings)
            elif authored_fallback is None:
                raise ValueError(
                    "linnex_llm is unavailable: enable llm.platform_free_pool and configure "
                    + "credentials for at least one free-pool provider from core.ai.providers"
                )
            else:
                primary_candidate = _resolve_llm_call_config(
                    authored_fallback,
                    settings=settings,
                    source="fallback",
                )
            return LLMClient(
                model=str(primary_candidate.model),
                connection_id=primary_candidate.connection_id,
                base_url=primary_candidate.base_url,
                temperature=resolved_temperature,
                max_tokens=resolved_max_tokens,
                timeout=settings.llm.timeout,
                llm_provider=primary_candidate.provider,
                candidates=[primary_candidate] if primary_candidate.connection_id else [],
                candidate_resolver=_make_linnex_llms_candidate_chain_resolver(
                    primary_config,
                    fallback_models,
                    free_models=self._free_models,
                    settings=settings,
                ),
                first_token_timeout=settings.llm.platform_free_pool.first_token_timeout_seconds,
                candidate_cooldown_seconds=settings.llm.platform_free_pool.candidate_cooldown_seconds,
                max_candidates_total=settings.llm.platform_free_pool.max_candidates_total,
                platform_default_free_pool=True,
                top_p=top_p,
                top_k=top_k,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                seed=seed,
                reasoning_effort=reasoning_effort,
                extra_request_body=extra_request_body,
                context_length=primary_candidate.context_length,
                cooldowns=self._cooldowns,
            )

        if not model:
            raise ValueError("LLM model is required")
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
            top_p=top_p,
            top_k=top_k,
            frequency_penalty=frequency_penalty,
            presence_penalty=presence_penalty,
            seed=seed,
            reasoning_effort=reasoning_effort,
            extra_request_body=extra_request_body,
            context_length=model_config.context_length if model_config else None,
            source="explicit",
        ).with_connection(connection_id, base_url=base_url, folder_id=folder_id)
        if candidate_chain_uses_linnex_llms(primary_config, fallback_models):
            candidates = [
                _resolve_llm_call_config(
                    primary_config,
                    settings=settings,
                    source=primary_config.source,
                )
            ]
            candidate_resolver = _make_linnex_llms_candidate_chain_resolver(
                primary_config,
                fallback_models,
                free_models=self._free_models,
                settings=settings,
            )
        else:
            candidates = _resolved_llm_configs(
                primary_config,
                fallback_models,
                settings=settings,
            )
            candidate_resolver = None
        primary_candidate = candidates[0]

        return LLMClient(
            model=str(primary_candidate.model),
            connection_id=primary_candidate.connection_id,
            base_url=primary_candidate.base_url,
            temperature=resolved_temperature,
            max_tokens=resolved_max_tokens,
            timeout=timeout,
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
            context_length=primary_candidate.context_length,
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
    "_get_default_base_url",
    "_merge_openai_compatible_usage_into_usage_data",
    "_message_to_openai",
    "_messages_to_openai",
]

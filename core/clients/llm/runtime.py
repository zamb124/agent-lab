"""
Корневая композиция runtime LLM-клиента.

Stream-first: all internal transport calls create ``LLMClient`` and use ``LLMClient.stream``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

from core.ai.free_pool import (
    PLATFORM_FREE_MODEL_SOURCE,
    PlatformFreeModelsCache,
)
from core.ai.llm_config import (
    LLMCallConfig,
    ReasoningEffort,
    model_choice,
    validate_fallback_model_configs,
)
from core.ai.providers import (
    LINNEX_LLM_FREE_MODEL,
    LINNEX_LLM_PROVIDER,
)
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.llm.mock import (
    MockLLM,
    MockLLMQueuedResponse,
    get_or_create_global_mock_llm,
)
from core.clients.llm.platform_pool import (
    _make_linnex_llms_candidate_chain_resolver,
    bootstrap_linnex_llms_config,
    candidate_chain_uses_linnex_llms,
)
from core.clients.llm.provider_resolution import (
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
                    raise RuntimeError("TEST_LIVE_MODEL=free requires a configured platform free pool")
            connection_id = base_url = folder_id = None
            fallback_models = None
            extra_request_body = None
            logger.info("llm.test_live", provider=provider, model=model_name)
            testing = False

        if model_choice(provider, model_name) == "incomplete":
            raise ValueError("LLM provider and model must be specified together")
        if provider is None and any(value is not None for value in (connection_id, base_url, folder_id)):
            raise ValueError("LLM connection requires an explicit provider and model")
        fallback_models = validate_fallback_model_configs([
            item if isinstance(item, LLMCallConfig) else LLMCallConfig.model_validate(item)
            for item in fallback_models or ()
        ])
        model = model_name
        if provider is None:
            if settings.llm.default_strategy == "platform_free_pool":
                provider, model = LINNEX_LLM_PROVIDER, LINNEX_LLM_FREE_MODEL
            else:
                provider, model = settings.llm.provider, settings.llm.default_model

        if not model:
            raise ValueError("LLM model is required")
        if testing:
            return get_or_create_global_mock_llm(model if model.startswith("mock-") else "mock-gpt-4")

        free_primary = provider == LINNEX_LLM_PROVIDER
        if free_primary and any(value is not None for value in (connection_id, base_url, folder_id)):
            raise ValueError("linnex_llm: connection_id/base_url/folder_id are not set — this is a virtual platform provider")
        model_config = None if free_primary else settings.llm.models.get(model)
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
            source=PLATFORM_FREE_MODEL_SOURCE if free_primary else "explicit",
        ).with_connection(connection_id, base_url=base_url, folder_id=folder_id)
        if candidate_chain_uses_linnex_llms(primary_config, fallback_models):
            if free_primary:
                primary_candidate = bootstrap_linnex_llms_config(primary_config, settings=settings)
            else:
                primary_candidate = _resolve_llm_call_config(primary_config, settings=settings, source=primary_config.source)
            candidates = [primary_candidate] if primary_candidate.connection_id else []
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

        return client_for_route(
            primary_candidate, candidates=candidates, defaults=primary_config, candidate_resolver=candidate_resolver,
            cooldowns=self._cooldowns, llm=settings.llm,
        )


def client_for_route(
    primary: LLMCallConfig, *, candidates: list[LLMCallConfig] | None = None, defaults: LLMCallConfig | None = None,
    llm: LLMConfig, cooldowns: CandidateCooldownStore,
    candidate_resolver: Callable[[], Awaitable[list[LLMCallConfig]]] | None = None,
    timeout: float | None = None,
) -> LLMClient:
    """Bind a resolved route for both user traffic and signed provider probes."""
    if defaults is None:
        defaults = primary
    if not primary.model or defaults.temperature is None:
        raise ValueError("A resolved route requires a model and temperature")
    pool = llm.platform_free_pool
    return LLMClient(
        model=primary.model, llm_provider=primary.provider,
        connection_id=primary.connection_id, base_url=primary.base_url,
        candidates=[primary] if candidates is None else candidates, candidate_resolver=candidate_resolver,
        platform_default_free_pool=defaults.provider == LINNEX_LLM_PROVIDER,
        timeout=llm.timeout if timeout is None else timeout,
        first_token_timeout=pool.first_token_timeout_seconds if timeout is None else timeout,
        candidate_cooldown_seconds=pool.candidate_cooldown_seconds,
        max_candidates_total=pool.max_candidates_total, cooldowns=cooldowns,
        temperature=defaults.temperature, max_tokens=defaults.max_tokens,
        top_p=defaults.top_p, top_k=defaults.top_k, frequency_penalty=defaults.frequency_penalty,
        presence_penalty=defaults.presence_penalty, seed=defaults.seed, reasoning_effort=defaults.reasoning_effort,
        extra_request_body=defaults.extra_request_body, context_length=primary.context_length,
    )


def setup_mock_responses(
    responses: dict[str, str] | None = None,
    tool_responses: dict[str, JsonObject] | None = None,
    default_response: str | None = None,
    response_queue: list[MockLLMQueuedResponse] | None = None,
    model_name: str = "mock-gpt-4",
) -> MockLLM:
    """Настройка mock ответов для тестов (локальная очередь)."""
    mock_llm = get_or_create_global_mock_llm(model_name)
    mock_llm.reset()
    _ = mock_llm.configure(
        response_queue=response_queue,
        tool_responses=tool_responses,
        responses=responses,
        default_response=default_response,
    )

    return mock_llm


__all__ = ["LLMClientFactory", "client_for_route", "setup_mock_responses"]

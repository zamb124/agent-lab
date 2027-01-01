"""Runtime candidate resolver for the provider-neutral platform free pool."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

from pydantic import Field

from core.ai.free_pool import (
    LOCAL_CHAT_ENDPOINT,
    PLATFORM_FREE_MODEL_SOURCE,
    PlatformFreeModelRecord,
    PlatformFreeModelsCache,
)
from core.ai.llm_config import LLMCallConfig, router_connection_id, validate_free_fallbacks
from core.ai.model_limits import positive_tokens
from core.ai.providers import (
    LINNEX_LLM_FREE_MODEL,
    LINNEX_LLM_PROVIDER,
    PROVIDER_INFERENCE,
    split_linnex_llms_model_ref,
)
from core.clients.llm.candidates import FreeCandidate
from core.clients.llm.deployment import LlmDeployment
from core.clients.llm.provider_resolution import (
    _platform_default_pool_is_configured,
    _resolve_llm_call_config,
)
from core.config.llm_openai_compat import (
    collect_provider_api_keys,
    llm_provider_block,
    resolve_provider_openai_v1_base_url,
)


def _bind_pool_connections(candidate: FreeCandidate, settings: LlmDeployment) -> list[LLMCallConfig]:
    """Probes and model calls share the connection order and identity."""
    provider = candidate.provider
    if not provider:
        raise ValueError("Free candidate requires a provider")
    if provider == PROVIDER_INFERENCE:
        if not isinstance(candidate, PoolCandidate) or not candidate.record.local_connection:
            return []
        return [candidate.with_connection(candidate.record.local_connection, base_url=LOCAL_CHAT_ENDPOINT)]
    cfg = llm_provider_block(settings.llm, provider)
    if cfg is None or not (keys := collect_provider_api_keys(cfg)):
        return []
    url = resolve_provider_openai_v1_base_url(settings.llm, provider)
    return [candidate.with_connection(router_connection_id(provider, key), base_url=url) for key in keys]


def llm_call_configs_for_provider_model(
    *,
    provider: str,
    model_id: str,
    settings: LlmDeployment,
    local: PlatformFreeModelRecord | None = None,
) -> list[LLMCallConfig]:
    if local and (provider, model_id) == (PROVIDER_INFERENCE, local.id):
        return _bind_pool_connections(_candidate_from_platform_free_record(local, pool_slot=0, automatic=True), settings)
    return _bind_pool_connections(FreeCandidate(provider=provider, model=model_id), settings)


class PoolCandidate(FreeCandidate):
    """Runtime-only identity of an authored pool selection. Never part of the public config."""

    pool_slot: int = Field(exclude=True)
    record: PlatformFreeModelRecord = Field(exclude=True)
    automatic: bool = Field(exclude=True)
    profile: int = Field(default=0, exclude=True)

    def fits_output(self, requested: int | None) -> bool:
        limit = requested if requested is not None else self.max_tokens
        return limit is None or all(
            bound is None or limit <= bound for bound in (self.record.max_tokens, self.record.context_length)
        )


def _candidate_from_platform_free_record(
    record: PlatformFreeModelRecord,
    *,
    pool_slot: int,
    automatic: bool,
) -> PoolCandidate:
    return PoolCandidate(
        pool_slot=pool_slot, record=record, automatic=automatic,
        provider=record.provider, model=record.id,
        supported_parameters=frozenset(record.supported_parameters),
        input_modalities=frozenset(record.input_modalities),
        output_modalities=frozenset(record.output_modalities),
        context_length=record.context_length,
        input_token_limit=record.input_token_limit, output_token_limit=record.max_tokens,
        capability_metadata_verified=True,
    )


def _find_platform_free_record(
    records: Sequence[PlatformFreeModelRecord],
    *,
    provider: str,
    model_id: str,
) -> PlatformFreeModelRecord | None:
    for record in records:
        if record.provider == provider and record.id == model_id:
            return record
    return None


def _authoring_overrides(config: LLMCallConfig) -> dict[str, object]:
    if config.has_connection_overrides:
        raise ValueError("Free routing does not accept connection overrides")
    return config.model_dump(exclude_none=True, include={
        "temperature", "max_tokens", "top_p", "top_k", "frequency_penalty", "presence_penalty",
        "seed", "reasoning_effort",
    })


def _pool_pin(config: LLMCallConfig) -> tuple[str, str] | None:
    if not config.model:
        raise ValueError("linnex_llm requires an explicit model")
    if config.model == LINNEX_LLM_FREE_MODEL:
        return None
    parsed = split_linnex_llms_model_ref(config.model)
    if parsed is None:
        raise ValueError(
            "linnex_llm model must be 'free' or a provider-prefixed "
            + "free-pool model '<provider>:<model_id>'"
        )
    return parsed


def bootstrap_linnex_llms_config(
    config: LLMCallConfig, *, settings: LlmDeployment,
) -> LLMCallConfig:
    pin = _pool_pin(config)
    if not _platform_default_pool_is_configured(settings):
        raise ValueError(
            "linnex_llm is unavailable: enable llm.platform_free_pool and configure a free-pool provider"
        )
    if pin is None:
        return config
    provider, model_id = pin
    return config.model_copy(update={"provider": provider, "model": model_id}).with_connection(
        None, base_url=LOCAL_CHAT_ENDPOINT if provider == PROVIDER_INFERENCE else resolve_provider_openai_v1_base_url(settings.llm, provider),
    )


def candidate_chain_uses_linnex_llms(
    primary_config: LLMCallConfig,
    fallback_models: Sequence[LLMCallConfig] | None,
) -> bool:
    return any(item.provider == LINNEX_LLM_PROVIDER for item in (primary_config, *(fallback_models or ())))


def _expand_linnex_llms_config(
    config: LLMCallConfig,
    slot: int,
    *,
    settings: LlmDeployment,
    records: Sequence[PlatformFreeModelRecord],
) -> list[LLMCallConfig]:
    overrides = _authoring_overrides(config)
    pin = _pool_pin(config)
    if not settings.llm.platform_free_pool.enabled:
        return []
    automatic = pin is None
    if pin is not None:
        provider, model_id = pin
        pinned = _find_platform_free_record(records, provider=provider, model_id=model_id)
        if pinned is None:
            return []
        records = [pinned]
    candidates: list[LLMCallConfig] = []
    for record in records:
        if positive_tokens(record.context_length) is None:
            continue
        if automatic and record.provider == PROVIDER_INFERENCE:
            # Append once, after authored choices, outside provider ranking.
            continue
        if automatic and config.reasoning_effort == "none" and record.reasoning_mandatory:
            continue
        candidate = _candidate_from_platform_free_record(record, pool_slot=slot, automatic=automatic)
        candidates.extend(_bind_pool_connections(candidate.model_copy(update=overrides), settings))
    return candidates


def _linnex_empty_chain_error(
    primary_config: LLMCallConfig,
    *,
    had_fallback_models: bool,
) -> RuntimeError:
    if had_fallback_models:
        return RuntimeError(
            "linnex_llm: нет кандидатов после primary и fallback_models — "
            + "пустой free-pool cache и fallbacks не дали конфигов."
        )
    if primary_config.provider == LINNEX_LLM_PROVIDER and (pin := _pool_pin(primary_config)) is not None:
        provider, model_id = pin
        return RuntimeError(
            "linnex_llm model не найден в verified free-pool cache: "
            + f"{provider}:{model_id}. Обновите llm.platform_free_pool cache."
        )
    return RuntimeError(
        "linnex_llm free: нет кандидатов в free-pool. Проверьте актуальность "
        + "каталога, требования к модели и доступность ключей провайдеров."
    )


def _make_linnex_llms_candidate_chain_resolver(
    primary_config: LLMCallConfig,
    fallback_models: Sequence[LLMCallConfig] | None,
    *,
    free_models: PlatformFreeModelsCache,
    settings: LlmDeployment,
) -> Callable[[], Awaitable[list[LLMCallConfig]]]:
    validate_free_fallbacks(primary_config.provider, fallback_models)
    configs = (primary_config, *(fallback_models or ()))

    async def _resolve() -> list[LLMCallConfig]:
        records = await free_models.available_records(settings.llm)
        candidates: list[LLMCallConfig] = []
        for slot, config in enumerate(configs):
            if config.provider == LINNEX_LLM_PROVIDER:
                candidates.extend(_expand_linnex_llms_config(
                    config, slot, settings=settings, records=records,
                ))
            else:
                candidates.append(_resolve_llm_call_config(
                    config, settings=settings,
                    source="fallback" if slot else config.source,
                ))
        if (primary_config.provider == LINNEX_LLM_PROVIDER and _pool_pin(primary_config) is None
                and not any(c.provider == PROVIDER_INFERENCE for c in candidates)):
            for record in records:
                if record.local_connection and positive_tokens(record.context_length) is not None:
                    local = _candidate_from_platform_free_record(record, pool_slot=len(configs), automatic=True)
                    candidates.extend(_bind_pool_connections(
                        local.model_copy(update=_authoring_overrides(primary_config)), settings,
                    ))
        if not candidates:
            raise _linnex_empty_chain_error(
                primary_config,
                had_fallback_models=bool(fallback_models),
            )
        return candidates

    return _resolve


def select_flow_models(
    candidates: list[LLMCallConfig], *, max_free: int | None = None, preflight: bool = False,
) -> list[LLMCallConfig]:
    """Count authored slots, not the models that can satisfy one slot before delivery."""
    selected: set[int] = set()
    result: list[LLMCallConfig] = []
    free = 0
    for candidate in candidates:
        if isinstance(candidate, PoolCandidate) and candidate.pool_slot in selected:
            if preflight:
                result.append(candidate)
            continue
        if candidate.source == PLATFORM_FREE_MODEL_SOURCE:
            if max_free is not None and free >= max_free:
                continue
            free += 1
        if isinstance(candidate, PoolCandidate):
            selected.add(candidate.pool_slot)
        result.append(candidate)
    return result


__all__ = [
    "PoolCandidate",
    "select_flow_models",
    "_make_linnex_llms_candidate_chain_resolver",
    "bootstrap_linnex_llms_config",
    "candidate_chain_uses_linnex_llms",
    "llm_call_configs_for_provider_model",
]

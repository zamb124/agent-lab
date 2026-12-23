"""Runtime candidate resolver for the provider-neutral platform free pool."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

from pydantic import Field

from core.ai.free_pool import (
    PlatformFreeModelRecord,
    PlatformFreeModelsCache,
)
from core.ai.llm_config import LLMCallConfig, router_connection_id
from core.ai.providers import (
    LINNEX_LLM_AUTO_MODEL,
    LINNEX_LLM_PROVIDER,
    split_linnex_llms_model_ref,
)
from core.clients.llm.candidates import FreeCandidate
from core.clients.llm.deployment import LlmDeployment
from core.clients.llm.provider_resolution import _resolve_llm_call_config
from core.config.llm_openai_compat import (
    collect_provider_api_keys,
    llm_provider_block,
    resolve_provider_openai_v1_base_url,
)


def _api_keys_for_free_pool_provider(settings: LlmDeployment, provider: str) -> list[str]:
    """Ключи для кандидата free-pool; пустой список = провайдер недоступен локально."""
    cfg = llm_provider_block(settings.llm, provider)
    if cfg is None:
        return []
    return collect_provider_api_keys(cfg)


def llm_call_configs_for_provider_model(
    *,
    provider: str,
    model_id: str,
    settings: LlmDeployment,
) -> list[LLMCallConfig]:
    """Use the same connection identity as the signed turn and cooldown store."""
    return [
        FreeCandidate(provider=provider, model=model_id).with_connection(
            router_connection_id(provider, key), base_url=resolve_provider_openai_v1_base_url(settings.llm, provider),
        )
        for key in _api_keys_for_free_pool_provider(settings, provider)
    ]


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
    settings: LlmDeployment,
    api_key: str,
    pool_slot: int,
    automatic: bool,
) -> LLMCallConfig:
    return PoolCandidate(
        pool_slot=pool_slot, record=record, automatic=automatic,
        provider=record.provider, model=record.id,
        supported_parameters=frozenset(record.supported_parameters),
        input_modalities=frozenset(record.input_modalities),
        output_modalities=frozenset(record.output_modalities),
        context_length=record.context_length,
        capability_metadata_verified=True,
    ).with_connection(
        router_connection_id(record.provider, api_key),
        base_url=resolve_provider_openai_v1_base_url(settings.llm, record.provider),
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
    if config.connection_id or config.folder_id or config.base_url:
        raise ValueError("Free routing does not accept connection overrides")
    return config.model_dump(exclude_none=True, include={
        "temperature", "max_tokens", "top_p", "top_k", "frequency_penalty", "presence_penalty",
        "seed", "reasoning_effort", "extra_request_body",
    })


def _linnex_llms_model(config: LLMCallConfig) -> str:
    if not config.model:
        raise ValueError("linnex_llm requires an explicit model")
    return config.model


def _linnex_llms_ref_or_raise(model: str) -> tuple[str, str]:
    parsed = split_linnex_llms_model_ref(model)
    if parsed is None:
        raise ValueError(
            "linnex_llm model must be 'auto' or a provider-prefixed "
            + "free-pool model '<provider>:<model_id>'"
        )
    return parsed


def bootstrap_linnex_llms_config(config: LLMCallConfig, *, settings: LlmDeployment) -> LLMCallConfig:
    model = _linnex_llms_model(config)
    if model == LINNEX_LLM_AUTO_MODEL:
        return config
    provider, model_id = _linnex_llms_ref_or_raise(model)
    return config.model_copy(update={"provider": provider, "model": model_id}).with_connection(
        None, base_url=resolve_provider_openai_v1_base_url(settings.llm, provider),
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
    if not settings.llm.platform_free_pool.enabled:
        return []
    model = _linnex_llms_model(config)
    automatic = model == LINNEX_LLM_AUTO_MODEL
    if not automatic:
        provider, model_id = _linnex_llms_ref_or_raise(model)
        pinned = _find_platform_free_record(records, provider=provider, model_id=model_id)
        if pinned is None:
            return []
        records = [pinned]
    return [
        _candidate_from_platform_free_record(
            record, settings=settings, api_key=key, pool_slot=slot, automatic=automatic,
        ).model_copy(update=overrides)
        for record in records
        if not (automatic and config.reasoning_effort == "none" and record.reasoning_mandatory)
        for key in _api_keys_for_free_pool_provider(settings, record.provider)
    ]


def _first_non_linnex_fallback(
    fallback_models: Sequence[LLMCallConfig] | None,
) -> LLMCallConfig | None:
    for fallback in fallback_models or ():
        if fallback.provider != LINNEX_LLM_PROVIDER:
            return fallback
    return None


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
    if primary_config.provider == LINNEX_LLM_PROVIDER:
        model = _linnex_llms_model(primary_config)
        if model != LINNEX_LLM_AUTO_MODEL:
            parsed = split_linnex_llms_model_ref(model)
            if parsed is not None:
                provider, model_id = parsed
                return RuntimeError(
                    "linnex_llm model не найден в verified free-pool cache: "
                    + f"{provider}:{model_id}. Обновите llm.platform_free_pool cache."
                )
    return RuntimeError(
        "linnex_llm auto: нет кандидатов в free-pool. Проверьте актуальность "
        + "каталога, требования к модели и доступность ключей провайдеров."
    )


def _make_linnex_llms_candidate_chain_resolver(
    primary_config: LLMCallConfig,
    fallback_models: Sequence[LLMCallConfig] | None,
    *,
    free_models: PlatformFreeModelsCache,
    settings: LlmDeployment,
) -> Callable[[], Awaitable[list[LLMCallConfig]]]:
    async def _resolve() -> list[LLMCallConfig]:
        records = await free_models.read_records(settings.llm)
        candidates: list[LLMCallConfig] = []
        configs = [primary_config, *(fallback_models or ())]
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
        if not candidates:
            raise _linnex_empty_chain_error(
                primary_config,
                had_fallback_models=bool(fallback_models),
            )
        return candidates

    return _resolve


def select_flow_models(candidates: list[LLMCallConfig]) -> list[LLMCallConfig]:
    """Bind one eligible connection per authored slot before signing the first POST."""
    selected: set[int] = set()
    result: list[LLMCallConfig] = []
    for candidate in candidates:
        if isinstance(candidate, PoolCandidate):
            if candidate.pool_slot in selected:
                continue
            selected.add(candidate.pool_slot)
        result.append(candidate)
    return result


__all__ = [
    "PoolCandidate",
    "select_flow_models",
    "_first_non_linnex_fallback",
    "_make_linnex_llms_candidate_chain_resolver",
    "bootstrap_linnex_llms_config",
    "candidate_chain_uses_linnex_llms",
    "llm_call_configs_for_provider_model",
]

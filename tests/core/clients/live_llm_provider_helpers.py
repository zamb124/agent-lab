"""Catalog replay, MockLLM probes and provider report formatting."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

import httpx2
import pytest
from a2a.helpers.proto_helpers import get_message_text

from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.free_pool import (
    PlatformFreeModelRecord,
    compute_platform_free_record_scores,
    platform_free_records_from_model_records,
    sort_platform_free_records,
    sort_provider_free_records,
)
from core.ai.llm_models_service import LLMModelsService
from core.ai.models import AIModelRecord
from core.ai.provider_error import (
    AIProviderErrorClass,
    classify_ai_provider_error,
    classify_ai_provider_http,
    truncate_llm_provider_error_text,
)
from core.ai.providers import (
    OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS,
    ZERO_PRICE_LLM_PROVIDER_SLUGS,
    AICapability,
)
from core.ai.scoring import (
    OPENROUTER_ROUTER_MODEL_ID,
    PlatformModelScoreOverlay,
)
from core.clients.llm.mock import MockLLM
from core.config import get_settings
from core.config.base import BaseSettings
from core.config.llm_openai_compat import (
    collect_provider_api_keys,
    llm_provider_block,
    provider_is_configured_for_free_pool,
)
from tests.fixtures.llm_runtime import (
    LiveCatalog,
    is_live_api_key,
    provider_probe_model,
)
from tests.fixtures.messages import text_message

EXPECTED_CHAT_MARKER = "PONG42"
SMOKE_MAX_TOKENS = 32
_REASONING_SMOKE_MAX_TOKENS = 512

LIVE_LLM_PROVIDERS = OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER


_CATALOG_GONE_HTTP_STATUS = 410

_SOFT_PROVIDER_ERROR_CLASSES = frozenset(
    {
        AIProviderErrorClass.RATE_LIMITED,
        AIProviderErrorClass.PAYMENT_REQUIRED,
        AIProviderErrorClass.CONTENT_FILTER,
        AIProviderErrorClass.TRANSIENT,
    }
)
_SOFT_CATALOG_ERROR_CLASSES = frozenset(
    {
        AIProviderErrorClass.RATE_LIMITED,
        AIProviderErrorClass.PAYMENT_REQUIRED,
        AIProviderErrorClass.TRANSIENT,
    }
)


def classify_http_status_error(provider: str, exc: httpx2.HTTPStatusError) -> AIProviderErrorClass:
    return classify_ai_provider_http(provider, exc.response.status_code, exc.response.text)


def skip_catalog_http_error(provider: str, exc: AIProviderAdapterError) -> None:
    if exc.status_code == _CATALOG_GONE_HTTP_STATUS:
        pytest.skip(f"{provider}: catalog endpoint gone ({exc.status_code})")
    if exc.status_code is None:
        return
    error_class = classify_ai_provider_http(provider, exc.status_code, str(exc))
    if error_class == AIProviderErrorClass.AUTH_REJECTED:
        pytest.skip(f"{provider}: catalog API rejected credentials ({exc.status_code})")
    if error_class == AIProviderErrorClass.RATE_LIMITED:
        pytest.skip(f"{provider}: provider rate limit")
    if error_class == AIProviderErrorClass.TRANSIENT:
        pytest.skip(f"{provider}: catalog temporarily unavailable ({exc.status_code})")


def live_chat_smoke_prompt(marker: str) -> str:
    return (
        f"Platform API connectivity check. "
        f"Write one short sentence that includes the token {marker}."
    )


def provider_api_key_configured(provider: str) -> bool:
    settings = get_settings()
    if settings.proxy.router.mode_for(provider) == "blocked":
        return False
    llm = settings.llm
    if provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS:
        if not provider_is_configured_for_free_pool(llm, provider):
            return False
    cfg = llm_provider_block(llm, provider)
    if cfg is None:
        return False
    keys = collect_provider_api_keys(cfg)
    return bool(keys) and all(map(is_live_api_key, keys))


def configured_provider(provider: str) -> object:
    if not provider_api_key_configured(provider):
        pytest.fail(f"{provider}: отсутствует конфигурация локального эмулятора")
    cfg = llm_provider_block(get_settings().llm, provider)
    if cfg is None:
        pytest.fail(f"{provider}: provider config missing")
    return cfg


def configured_free_pool_providers() -> tuple[str, ...]:
    configured: list[str] = []
    for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER:
        if provider_api_key_configured(provider):
            configured.append(provider)
    return tuple(configured)


def configured_smoke_model(provider: str) -> str | None:
    _ = configured_provider(provider)
    return provider_probe_model(provider)


def build_scored_free_pool(
    records_by_provider: Mapping[str, Sequence[AIModelRecord]],
    settings: BaseSettings | None = None,
    *,
    overlays: Mapping[tuple[str, str], PlatformModelScoreOverlay] | None = None,
    providers: Sequence[str] | None = None,
) -> list[PlatformFreeModelRecord]:
    resolved_settings = settings or get_settings()
    pool_config = resolved_settings.llm.platform_free_pool
    provider_order = providers or PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER

    all_records: list[PlatformFreeModelRecord] = []
    for provider_slug in provider_order:
        catalog_records = list(records_by_provider.get(provider_slug, ()))
        if not catalog_records:
            continue
        provider_records = platform_free_records_from_model_records(
            catalog_records,
            settings=resolved_settings,
        )
        provider_records = compute_platform_free_record_scores(
            provider_records,
            catalog_records=catalog_records,
            overlays=overlays,
        )
        provider_records = sort_provider_free_records(
            provider_records,
            max_candidates=pool_config.max_candidates_per_provider,
            include_provider_router_as_last=pool_config.include_provider_router_as_last_free_fallback,
        )
        all_records.extend(provider_records)

    return sort_platform_free_records(
        all_records,
        max_candidates=0,
    )


def _catalog_smoke_models(provider: str, configured: str | None, records: Sequence[AIModelRecord]) -> tuple[str, ...]:
    if provider == "yandex" and configured is None:
        return tuple(row.model_id for row in records if AICapability.LLM_CHAT in row.capabilities)[:1]
    if provider not in ZERO_PRICE_LLM_PROVIDER_SLUGS:
        return (configured,) if configured else ()
    verified = [
        row.model_id for row in records
        if row.is_free is True and row.model_id != OPENROUTER_ROUTER_MODEL_ID
        and AICapability.LLM_CHAT in row.capabilities
        and "text" in row.input_modalities and "text" in row.output_modalities
    ]
    if configured in verified:
        return (configured,)
    return tuple(verified[:8])


async def live_smoke_model_candidates(
    provider: str, discover: LiveCatalog, *, records: list[AIModelRecord] | None = None,
) -> tuple[str, ...]:
    configured = configured_smoke_model(provider)
    if records is None and (provider in ZERO_PRICE_LLM_PROVIDER_SLUGS or configured is None):
        records = await discover(provider)
    candidates = _catalog_smoke_models(provider, configured, records or [])
    if not candidates:
        pytest.fail(f"{provider}: нет доступной модели для проверки чата")
    return candidates


def catalog_id_candidates_for_runtime_model(provider: str, runtime_model: str) -> tuple[str, ...]:
    candidates = [runtime_model]
    if provider == "huggingface":
        model_without_router_suffix, separator, router_suffix = runtime_model.rpartition(":")
        if separator and router_suffix in {"fastest", "auto"} and model_without_router_suffix:
            candidates.append(model_without_router_suffix)
    return tuple(dict.fromkeys(candidates))


def catalog_id_for_runtime_model(
    provider: str,
    runtime_model: str,
    catalog_model_ids: list[str],
) -> str:
    for candidate in catalog_id_candidates_for_runtime_model(provider, runtime_model):
        if candidate in catalog_model_ids:
            return candidate
    tried = catalog_id_candidates_for_runtime_model(provider, runtime_model)
    pytest.fail(
        f"{provider}: smoke_model={runtime_model!r} отсутствует в live catalog; tried={tried!r}"
    )


class LiveProbePhaseResult(StrEnum):
    OK = "ok"
    SKIPPED = "skipped"
    NOT_CONFIGURED = "not_configured"
    CATALOG_EMPTY = "catalog_empty"
    CATALOG_FAILED = "catalog_failed"
    CHAT_FAILED = "chat_failed"
    CHAT_NO_MARKER = "chat_no_marker"


@dataclass(frozen=True)
class ProviderLiveProbe:
    provider: str
    configured: bool
    catalog_result: LiveProbePhaseResult
    catalog_detail: str
    catalog_model_count: int
    catalog_error_class: AIProviderErrorClass | None
    chat_result: LiveProbePhaseResult
    chat_detail: str
    chat_error_class: AIProviderErrorClass | None
    smoke_model: str | None


def _http_error_detail(exc: httpx2.HTTPStatusError) -> str:
    return truncate_llm_provider_error_text(f"HTTP {exc.response.status_code}: {exc.response.text}")


def _catalog_failure(
    provider: str,
    *,
    status_code: int | None,
    detail: str,
) -> tuple[LiveProbePhaseResult, AIProviderErrorClass | None, str]:
    if status_code is None:
        return LiveProbePhaseResult.CATALOG_FAILED, None, truncate_llm_provider_error_text(detail)
    if status_code == _CATALOG_GONE_HTTP_STATUS:
        return LiveProbePhaseResult.SKIPPED, None, truncate_llm_provider_error_text(detail)
    error_class = classify_ai_provider_http(provider, status_code, detail)
    return LiveProbePhaseResult.CATALOG_FAILED, error_class, truncate_llm_provider_error_text(detail)


def provider_live_probe_is_hard_failure(probe: ProviderLiveProbe) -> bool:
    if not probe.configured:
        return False
    if probe.catalog_result in {
        LiveProbePhaseResult.NOT_CONFIGURED,
        LiveProbePhaseResult.SKIPPED,
    }:
        return False
    if probe.catalog_result == LiveProbePhaseResult.OK:
        if probe.chat_result in {
            LiveProbePhaseResult.OK,
            LiveProbePhaseResult.SKIPPED,
            LiveProbePhaseResult.NOT_CONFIGURED,
            LiveProbePhaseResult.CHAT_NO_MARKER,
        }:
            return False
        return probe.chat_error_class not in _SOFT_PROVIDER_ERROR_CLASSES
    if (
        probe.catalog_result == LiveProbePhaseResult.CATALOG_FAILED
        and probe.catalog_error_class in _SOFT_CATALOG_ERROR_CLASSES
    ):
        return False
    return True


def provider_live_probe_is_revoked_key(probe: ProviderLiveProbe) -> bool:
    if not probe.configured:
        return False
    return (
        probe.catalog_error_class == AIProviderErrorClass.AUTH_REJECTED
        or probe.chat_error_class == AIProviderErrorClass.AUTH_REJECTED
    )


def _phase_report_label(
    result: LiveProbePhaseResult,
    error_class: AIProviderErrorClass | None,
) -> str:
    if error_class is not None:
        return error_class.value
    return result.value


def format_provider_live_report(probes: Sequence[ProviderLiveProbe]) -> str:
    lines = [
        "LLM providers live report",
        f"{'provider':<14} {'cfg':<5} {'catalog':<18} {'chat':<18} detail",
    ]
    for probe in probes:
        configured_label = "yes" if probe.configured else "no"
        catalog_label = _phase_report_label(probe.catalog_result, probe.catalog_error_class)
        if probe.catalog_result == LiveProbePhaseResult.OK:
            catalog_label = f"ok n={probe.catalog_model_count}"
        chat_label = _phase_report_label(probe.chat_result, probe.chat_error_class)
        if probe.chat_result == LiveProbePhaseResult.OK and probe.smoke_model is not None:
            chat_label = f"ok {probe.smoke_model}"
        if probe.chat_result in {LiveProbePhaseResult.SKIPPED, LiveProbePhaseResult.NOT_CONFIGURED}:
            detail = probe.catalog_detail
        elif probe.chat_result == LiveProbePhaseResult.OK:
            detail = probe.smoke_model or probe.catalog_detail
        else:
            detail = probe.chat_detail
        lines.append(
            f"{probe.provider:<14} {configured_label:<5} {catalog_label:<18} {chat_label:<18} {detail}"
        )

    ok_count = sum(
        1 for probe in probes if probe.configured and probe.chat_result == LiveProbePhaseResult.OK
    )
    configured_count = sum(1 for probe in probes if probe.configured)
    hard_failures = [probe.provider for probe in probes if provider_live_probe_is_hard_failure(probe)]
    lines.append("")
    lines.append(
        f"configured={configured_count}/{len(probes)} chat_ok={ok_count} hard_fail={len(hard_failures)}"
    )
    if hard_failures:
        lines.append("hard_fail: " + ", ".join(hard_failures))
    return "\n".join(lines)


class MockProviderChat:
    """A dedicated queue for each concurrent model probe."""

    def __init__(self, service: LLMModelsService) -> None:
        self.service: LLMModelsService = service

    async def __call__(
        self, provider: str, model: str, prompt: str, records: Sequence[AIModelRecord], max_tokens: int,
    ) -> str:
        ids = catalog_id_candidates_for_runtime_model(provider, model)
        assert any(row.provider == provider and row.model_id in ids and AICapability.LLM_CHAT in row.capabilities
                   for row in records), (provider, model)
        llm = MockLLM(model_name=model).configure(response_queue=[f"{provider} {EXPECTED_CHAT_MARKER}"])
        return get_message_text(await llm.chat([text_message(prompt)], max_tokens=max_tokens))


async def probe_openai_compat_provider(provider: str, provider_chat: MockProviderChat) -> ProviderLiveProbe:
    if not provider_api_key_configured(provider):
        return ProviderLiveProbe(
            provider=provider,
            configured=False,
            catalog_result=LiveProbePhaseResult.NOT_CONFIGURED,
            catalog_detail="api_key отсутствует или placeholder",
            catalog_model_count=0,
            catalog_error_class=None,
            chat_result=LiveProbePhaseResult.NOT_CONFIGURED,
            chat_detail="api_key отсутствует или placeholder",
            chat_error_class=None,
            smoke_model=None,
        )

    service = provider_chat.service
    smoke_model = provider_probe_model(provider)
    try:
        records = await service.discover_model_records_by_provider(provider)
    except httpx2.HTTPStatusError as exc:
        if exc.response.status_code == _CATALOG_GONE_HTTP_STATUS:
            return ProviderLiveProbe(
                provider=provider,
                configured=True,
                catalog_result=LiveProbePhaseResult.SKIPPED,
                catalog_detail=_http_error_detail(exc),
                catalog_model_count=0,
                catalog_error_class=None,
                chat_result=LiveProbePhaseResult.SKIPPED,
                chat_detail="chat не вызван: catalog endpoint gone",
                chat_error_class=None,
                smoke_model=smoke_model,
            )
        return ProviderLiveProbe(
            provider=provider,
            configured=True,
            catalog_result=LiveProbePhaseResult.CATALOG_FAILED,
            catalog_detail=_http_error_detail(exc),
            catalog_model_count=0,
            catalog_error_class=classify_http_status_error(provider, exc),
            chat_result=LiveProbePhaseResult.SKIPPED,
            chat_detail="chat не вызван: catalog недоступен",
            chat_error_class=None,
            smoke_model=smoke_model,
        )
    except AIProviderAdapterError as exc:
        _catalog_result, catalog_error_class, catalog_detail = _catalog_failure(
            provider,
            status_code=exc.status_code,
            detail=str(exc),
        )
        return ProviderLiveProbe(
            provider=provider,
            configured=True,
            catalog_result=_catalog_result,
            catalog_detail=catalog_detail,
            catalog_model_count=0,
            catalog_error_class=catalog_error_class,
            chat_result=LiveProbePhaseResult.SKIPPED,
            chat_detail="chat не вызван: catalog недоступен",
            chat_error_class=None,
            smoke_model=smoke_model,
        )
    except httpx2.RequestError as exc:
        record = classify_ai_provider_error(provider, exc)
        return ProviderLiveProbe(
            provider=provider,
            configured=True,
            catalog_result=LiveProbePhaseResult.CATALOG_FAILED,
            catalog_detail=record.error_text,
            catalog_model_count=0,
            catalog_error_class=record.error_class,
            chat_result=LiveProbePhaseResult.SKIPPED,
            chat_detail="chat не вызван: catalog недоступен",
            chat_error_class=None,
            smoke_model=smoke_model,
        )

    if not records:
        return ProviderLiveProbe(
            provider=provider,
            configured=True,
            catalog_result=LiveProbePhaseResult.CATALOG_EMPTY,
            catalog_detail="GET /models вернул пустой список",
            catalog_model_count=0,
            catalog_error_class=None,
            chat_result=LiveProbePhaseResult.SKIPPED,
            chat_detail="chat не вызван: пустой catalog",
            chat_error_class=None,
            smoke_model=smoke_model,
        )

    catalog_ids = [record.model_id for record in records]
    candidate_models = _catalog_smoke_models(provider, smoke_model, records)
    if not candidate_models:
        return ProviderLiveProbe(
            provider=provider,
            configured=True,
            catalog_result=LiveProbePhaseResult.OK,
            catalog_detail=f"n={len(records)}",
            catalog_model_count=len(records),
            catalog_error_class=None,
            chat_result=LiveProbePhaseResult.CHAT_FAILED,
            chat_detail=f"{provider}: нет доступной модели для проверки чата",
            chat_error_class=None,
            smoke_model=smoke_model,
        )
    smoke_model = candidate_models[0]
    catalog_detail = f"n={len(records)}"
    if smoke_model not in catalog_ids and not any(
        candidate in catalog_ids
        for candidate in catalog_id_candidates_for_runtime_model(provider, smoke_model)
    ):
        catalog_detail = f"n={len(records)}; smoke {smoke_model!r} нет в catalog"

    prompt = live_chat_smoke_prompt(EXPECTED_CHAT_MARKER)
    last_soft: ProviderLiveProbe | None = None
    last_hard_detail = ""
    last_hard_error_class: AIProviderErrorClass | None = None
    last_tried_model = smoke_model

    for model in candidate_models:
        last_tried_model = model
        try:
            completion = await provider_chat(provider, model, prompt, records, 128)
        except httpx2.HTTPStatusError as exc:
            error_class = classify_http_status_error(provider, exc)
            detail = _http_error_detail(exc)
            if error_class in _SOFT_PROVIDER_ERROR_CLASSES:
                last_soft = ProviderLiveProbe(
                    provider=provider,
                    configured=True,
                    catalog_result=LiveProbePhaseResult.OK,
                    catalog_detail=catalog_detail,
                    catalog_model_count=len(records),
                    catalog_error_class=None,
                    chat_result=LiveProbePhaseResult.CHAT_FAILED,
                    chat_detail=detail,
                    chat_error_class=error_class,
                    smoke_model=model,
                )
                continue
            last_hard_error_class = error_class
            last_hard_detail = detail
            continue
        except httpx2.RequestError as exc:
            record = classify_ai_provider_error(provider, exc)
            last_hard_error_class = record.error_class
            last_hard_detail = record.error_text
            continue

        if EXPECTED_CHAT_MARKER not in completion.strip():
            last_soft = ProviderLiveProbe(
                provider=provider,
                configured=True,
                catalog_result=LiveProbePhaseResult.OK,
                catalog_detail=catalog_detail,
                catalog_model_count=len(records),
                catalog_error_class=None,
                chat_result=LiveProbePhaseResult.CHAT_NO_MARKER,
                chat_detail=truncate_llm_provider_error_text(
                    f"HTTP 200, marker {EXPECTED_CHAT_MARKER!r} отсутствует в {completion!r}"
                ),
                chat_error_class=None,
                smoke_model=model,
            )
            continue

        return ProviderLiveProbe(
            provider=provider,
            configured=True,
            catalog_result=LiveProbePhaseResult.OK,
            catalog_detail=catalog_detail,
            catalog_model_count=len(records),
            catalog_error_class=None,
            chat_result=LiveProbePhaseResult.OK,
            chat_detail=model,
            chat_error_class=None,
            smoke_model=model,
        )

    if last_soft is not None:
        return last_soft
    return ProviderLiveProbe(
        provider=provider,
        configured=True,
        catalog_result=LiveProbePhaseResult.OK,
        catalog_detail=catalog_detail,
        catalog_model_count=len(records),
        catalog_error_class=None,
        chat_result=LiveProbePhaseResult.CHAT_FAILED,
        chat_detail=last_hard_detail or f"нет доступной smoke модели среди {candidate_models!r}",
        chat_error_class=last_hard_error_class,
        smoke_model=last_tried_model,
    )


async def probe_all_openai_compat_providers(
    probe: Callable[[str], Awaitable[ProviderLiveProbe]],
) -> tuple[ProviderLiveProbe, ...]:
    """Drain all requests before the Router fixture exits, retaining every unexpected exception."""
    outcomes = await asyncio.gather(*(probe(name) for name in LIVE_LLM_PROVIDERS), return_exceptions=True)
    probes: list[ProviderLiveProbe] = []
    errors: list[Exception] = []
    for name, outcome in zip(LIVE_LLM_PROVIDERS, outcomes, strict=True):
        if isinstance(outcome, Exception):
            outcome.add_note(f"Provider: {name}")
            errors.append(outcome)
        elif isinstance(outcome, BaseException):
            raise outcome
        else:
            probes.append(outcome)
    if errors:
        raise ExceptionGroup(format_provider_live_report(probes), errors)
    return tuple(probes)

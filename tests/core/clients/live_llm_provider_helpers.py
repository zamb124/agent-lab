"""Shared helpers for live OpenAI-compatible LLM provider tests."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Protocol, final
from uuid import uuid4

import httpx2
import pytest
from a2a.helpers.proto_helpers import get_message_text
from pydantic import TypeAdapter

from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.free_pool import (
    PlatformFreeModelRecord,
    compute_platform_free_record_scores,
    platform_free_records_from_model_records,
    serialize_platform_free_models,
    sort_platform_free_records,
    sort_provider_free_records,
)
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
    AICapability,
)
from core.ai.router_flow import ProxyScope, ProxyTurn
from core.ai.scoring import (
    OPENROUTER_ROUTER_MODEL_ID,
    PlatformModelScoreOverlay,
)
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.llm.platform_pool import llm_call_configs_for_provider_model
from core.clients.llm.runtime import client_for_route
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.config.base import BaseSettings
from core.config.llm_openai_compat import (
    collect_provider_api_keys,
    llm_provider_block,
    provider_is_configured_for_free_pool,
)
from core.models.identity_models import SYSTEM_COMPANY_ID
from tests.fixtures.llm_runtime import (
    is_live_api_key,
    make_test_llm_client_factory,
    make_test_llm_models_service,
    production_llm_env,
    provider_probe_model,
)
from tests.fixtures.messages import text_message
from tests.fixtures.shared_setup import SharedSetup

EXPECTED_CHAT_MARKER = "PONG42"
SMOKE_MAX_TOKENS = 32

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


def skip_provider_rate_limit(provider: str, exc: httpx2.HTTPStatusError) -> None:
    if classify_http_status_error(provider, exc) != AIProviderErrorClass.RATE_LIMITED:
        return
    retry_after = exc.response.headers.get("retry-after")
    suffix = f"; retry-after={retry_after}" if retry_after else ""
    pytest.skip(f"{provider}: provider rate limit{suffix}")


def skip_provider_auth_error(provider: str, exc: httpx2.HTTPStatusError) -> None:
    if classify_http_status_error(provider, exc) != AIProviderErrorClass.AUTH_REJECTED:
        return
    pytest.skip(f"{provider}: catalog API rejected credentials ({exc.response.status_code})")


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


def skip_provider_transient_unavailable(provider: str, exc: httpx2.HTTPStatusError) -> None:
    if classify_http_status_error(provider, exc) != AIProviderErrorClass.TRANSIENT:
        return
    pytest.skip(f"{provider}: provider temporarily unavailable ({exc.response.status_code})")


def skip_provider_content_filter(provider: str, exc: httpx2.HTTPStatusError) -> None:
    if classify_http_status_error(provider, exc) != AIProviderErrorClass.CONTENT_FILTER:
        return
    pytest.skip(f"{provider}: smoke prompt rejected by provider content policy")


def live_chat_smoke_prompt(marker: str) -> str:
    return (
        f"Platform API connectivity check. "
        f"Write one short sentence that includes the token {marker}."
    )


def provider_api_key_configured(provider: str) -> bool:
    llm = get_settings().llm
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
        pytest.skip(f"{provider}: api_key не настроен или placeholder")
    cfg = llm_provider_block(get_settings().llm, provider)
    if cfg is None:
        pytest.skip(f"{provider}: provider config missing")
    return cfg


def configured_free_pool_providers() -> tuple[str, ...]:
    configured: list[str] = []
    for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER:
        if provider_api_key_configured(provider):
            configured.append(provider)
    return tuple(configured)


async def live_catalog[T](provider: str, load: Callable[[str], Awaitable[T]]) -> T:
    try:
        return await load(provider)
    except httpx2.HTTPStatusError as exc:
        skip_provider_rate_limit(provider, exc)
        skip_provider_auth_error(provider, exc)
        raise
    except AIProviderAdapterError as exc:
        skip_catalog_http_error(provider, exc)
        raise


type LiveCatalog = Callable[[str], Awaitable[list[AIModelRecord]]]


class CatalogReader(Protocol):
    async def __call__(
        self, provider: str, *, setup: SharedSetup = ..., load: LiveCatalog = ...,
    ) -> list[AIModelRecord]: ...


@dataclass(frozen=True, slots=True)
class _CatalogSkip:
    reason: str


_CATALOG = TypeAdapter(list[AIModelRecord] | _CatalogSkip)


async def catalog_snapshot(provider: str, load: LiveCatalog) -> str:
    """Publish explicit provider skips. Other failures must fail startup."""
    try:
        records = await live_catalog(provider, load)
    except pytest.skip.Exception as exc:
        return _CATALOG.dump_json(_CatalogSkip(str(exc))).decode()
    return _CATALOG.dump_json(records).decode()


def read_catalog_snapshot(snapshot: str) -> list[AIModelRecord]:
    outcome = _CATALOG.validate_json(snapshot, strict=True)
    if isinstance(outcome, _CatalogSkip):
        pytest.skip(outcome.reason)
    return outcome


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


async def live_smoke_model_candidates(
    provider: str, discover: LiveCatalog, *, records: list[AIModelRecord] | None = None,
) -> tuple[str, ...]:
    configured = configured_smoke_model(provider)
    router = provider == "openrouter" and configured == OPENROUTER_ROUTER_MODEL_ID
    if configured is not None and not router:
        return (configured,)
    if not router and provider != "yandex":
        pytest.fail(f"{provider}: llm.{provider}.smoke_model должен быть непустой строкой")
    if records is None:
        records = await discover(provider)
    if provider == "yandex":
        for record in records:
            if AICapability.LLM_CHAT in record.capabilities:
                return (record.model_id,)
        pytest.fail("yandex: live catalog не содержит LLM_CHAT модели")
    text_records = [
        record
        for record in records
        if record.model_id != OPENROUTER_ROUTER_MODEL_ID
        and AICapability.LLM_CHAT in record.capabilities
        and record.is_free is True
        and "text" in record.input_modalities
        and "text" in record.output_modalities
    ]
    if not text_records:
        pytest.fail("openrouter: live free-pool catalog не содержит конкретной text модели")
    return tuple(record.model_id for record in text_records[:8])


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


def live_scope(provider: str) -> ProxyScope:
    return ProxyScope(kind="evaluation", namespace="default", resource_id=f"live-{provider}")


@final
class LiveRouterChat:
    def __init__(self, user_id: str, url: str, redis: RedisClient, cache_key: str) -> None:
        self.user_id = user_id
        self.url = url
        self.redis = redis
        self.cache_key = cache_key
        self._records: dict[tuple[str, str], PlatformFreeModelRecord] = {}
        self._publish = asyncio.Lock()

    async def __call__(
        self, provider: str, model: str, prompt: str, records: Sequence[AIModelRecord], max_tokens: int,
    ) -> str:
        settings = get_settings()
        turn = ProxyTurn.for_request(
            company_id=SYSTEM_COMPANY_ID, user_id=self.user_id, request_id=str(uuid4()), scope=live_scope(provider),
        )
        verified = platform_free_records_from_model_records(
            (record for record in records if record.provider == provider and record.model_id == model),
            settings=settings,
        )
        if verified:
            # A report probes providers concurrently. Publish a single, isolated snapshot.
            async with self._publish:
                self._records[provider, model] = verified[0]
                assert await self.redis.set(
                    self.cache_key, serialize_platform_free_models(list(self._records.values())), ttl=600,
                )
            candidates = llm_call_configs_for_provider_model(provider=provider, model_id=model, settings=settings)
            assert candidates, (provider, model)
            primary = candidates[0].model_copy(update={"temperature": 0.0, "max_tokens": max_tokens})
            with production_llm_env():
                llm = client_for_route(primary, llm=settings.llm, cooldowns=CandidateCooldownStore(self.redis))
            turn = replace(turn, url=self.url)
        else:
            # A paid request still requires the configured deployment's exact grant and spending cap.
            with production_llm_env():
                llm = make_test_llm_client_factory().create(
                    model_name=model, provider=provider, temperature=0.0, max_tokens=max_tokens,
                )
        assert isinstance(llm, LLMClient) and llm.llm_provider == provider
        return get_message_text(await llm.chat([text_message(prompt)], max_tokens=max_tokens, flow_turn=turn))


async def probe_openai_compat_provider(provider: str, live_router_chat: LiveRouterChat) -> ProviderLiveProbe:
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

    service = make_test_llm_models_service()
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
    if smoke_model is None and provider == "yandex":
        for record in records:
            if AICapability.LLM_CHAT in record.capabilities:
                smoke_model = record.model_id
                break
    if smoke_model is None:
        return ProviderLiveProbe(
            provider=provider,
            configured=True,
            catalog_result=LiveProbePhaseResult.OK,
            catalog_detail=f"n={len(records)}",
            catalog_model_count=len(records),
            catalog_error_class=None,
            chat_result=LiveProbePhaseResult.CHAT_FAILED,
            chat_detail=f"llm.{provider}.smoke_model пустой",
            chat_error_class=None,
            smoke_model=None,
        )

    candidate_models: tuple[str, ...]
    if provider == "openrouter" and smoke_model == OPENROUTER_ROUTER_MODEL_ID:
        text_records = [
            record
            for record in records
            if record.model_id != OPENROUTER_ROUTER_MODEL_ID
            and AICapability.LLM_CHAT in record.capabilities
            and record.is_free is True
            and "text" in record.input_modalities
            and "text" in record.output_modalities
        ]
        candidate_models = tuple(record.model_id for record in text_records[:8])
        if not candidate_models:
            return ProviderLiveProbe(
                provider=provider,
                configured=True,
                catalog_result=LiveProbePhaseResult.OK,
                catalog_detail=f"n={len(records)}",
                catalog_model_count=len(records),
                catalog_error_class=None,
                chat_result=LiveProbePhaseResult.CHAT_FAILED,
                chat_detail="openrouter: нет конкретной free text модели для smoke",
                chat_error_class=None,
                smoke_model=smoke_model,
            )
    else:
        candidate_models = (smoke_model,)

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
            completion = await live_router_chat(provider, model, prompt, records, 128)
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

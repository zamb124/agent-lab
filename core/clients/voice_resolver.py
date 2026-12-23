"""Речь для core.ai.runtime. Приоритет — вызов, профиль ИИ компании, настройки процесса.

Профиль загружается на каждый новый клиент. Локальный кэш используется только
для скомпилированных правил произношения. Явное назначение модели имеет
приоритет перед подбором по языку.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from core.ai.company_settings import CompanyAIProviders, CompanyVoiceOverride
from core.ai.providers import PROVIDER_INFERENCE
from core.clients.process_store import ProcessStore
from core.clients.speech_override import SpeechOverride, speech_provider_changed
from core.clients.speech_provider_catalog import TTS_MIME_BY_FORMAT, validate_synthesis_output
from core.clients.stt_client import (
    BaseSTTClient,
    STTClientFactory,
)
from core.clients.tts_client import (
    BaseTTSClient,
    PronunciationAwareTTSClient,
    TTSClientFactory,
)
from core.clients.tts_pronunciation.models import (
    CompiledPronunciation,
    NormalizationConfig,
    PronunciationRule,
    PronunciationRuleSet,
)
from core.clients.tts_streaming import BaseTTSStreamer, BatchBackedTTSStreamer
from core.clients.vad_client import (
    BaseVADClient,
    VADClientFactory,
)
from core.clients.voice_observability import ObservedSTTClient, ObservedTTSClient
from core.config.models import DatabaseConfig, InferenceTTSModelEntry, SpeechProvidersConfig
from core.logging import get_logger
from core.models.identity_models import Company
from core.models.inference_model import (
    InferenceCatalogEntry,
    inference_catalog_entries,
)

logger = get_logger(__name__)


class VoiceResolver:
    """Deployment-default речи и URL shared-базы для правил произношения."""

    def __init__(self, voice: SpeechProvidersConfig, database: DatabaseConfig) -> None:
        self.voice: SpeechProvidersConfig = voice
        self.database: DatabaseConfig = database


_voice_resolver_store: ProcessStore[VoiceResolver] = ProcessStore("voice resolver")


def install_voice_resolver(resolver: VoiceResolver) -> None:
    _voice_resolver_store.install(resolver)


def reset_voice_resolver() -> None:
    _voice_resolver_store.reset()


def voice_resolver_is_installed() -> bool:
    return _voice_resolver_store.installed()


def require_voice_resolver() -> VoiceResolver:
    return _voice_resolver_store.require()


_PRONUNCIATION_CACHE_TTL_S: float = 300.0
_pronunciation_platform_cache: tuple[float, CompiledPronunciation] | None = None
_pronunciation_company_cache: dict[str, tuple[float, CompiledPronunciation]] = {}


@dataclass(frozen=True)
class ResolvedSttSettings:
    """Финальный результат tier-резолва STT (`override → company → settings`).

    """

    provider: str
    model: str | None
    language: str
    source_provider: Literal["override", "company", "settings"]
    source_language: Literal["override", "company", "settings"]


def _value_source(
    *,
    override_value: str | None,
    company_value: str | None,
) -> Literal["override", "company", "settings"]:
    if override_value is not None and override_value != "":
        return "override"
    if company_value is not None and company_value != "":
        return "company"
    return "settings"


async def _load_company_override(
    *, company_id: str, kind: Literal["stt", "tts", "vad"], provider: str | None
) -> CompanyVoiceOverride | None:
    company = await Company.get(company_id)
    if company is None:
        return None
    providers = CompanyAIProviders.from_metadata(company.metadata)
    record = providers.speech_profile(kind)
    if record is None or speech_provider_changed(record.provider, provider):
        return None
    if record.provider.startswith("custom:") and not record.model:
        connection = providers.find_custom(record.provider.removeprefix("custom:"))
        model = connection.model_by_capability.get(f"voice_{kind}")
        if not model:
            raise ValueError("Select a speech model for the custom connection")
        return record.model_copy(update={"model": model})
    return record


async def company_speech_language(company_id: str, override: SpeechOverride) -> str | None:
    if override.language:
        return override.language
    profile = await _load_company_override(company_id=company_id, kind="tts", provider=override.provider)
    return profile.language if profile else None


def invalidate_company_pronunciation_cache(company_id: str) -> None:
    _validate_company_id(company_id)
    _ = _pronunciation_company_cache.pop(company_id, None)


def invalidate_platform_pronunciation_cache() -> None:
    """Сбросить кэш платформенных правил произношения (после их изменения суперадмином)."""
    global _pronunciation_platform_cache
    _pronunciation_platform_cache = None


def reset_voice_resolver_for_tests() -> None:
    """Полная очистка in-memory кэша и singleton-репозиториев. Только для тестов."""
    _pronunciation_company_cache.clear()
    invalidate_platform_pronunciation_cache()


def _validate_company_id(company_id: str) -> None:
    if company_id == "":
        raise ValueError("voice_resolver: company_id cannot be empty.")


def _validate_override(override: SpeechOverride | None) -> SpeechOverride:
    if override is None:
        return SpeechOverride()
    return override


def _fallback_inference_api_model_id(
    *,
    resolved: str | None,
    entries: Sequence[InferenceCatalogEntry],
) -> str | None:
    """Если ``voice.<kind>.default_model`` и override/company пусты — единственная доступная модель."""
    if resolved is not None and resolved != "":
        return resolved
    if len(entries) > 1:
        raise ValueError("Select an explicit speech model")
    return entries[0].api_model_id if entries else None


def _normalize_iso639_1_session_locale(value: str | None) -> str | None:
    if value is None:
        return None
    s = value.strip().lower()
    if s == "":
        return None
    dash = s.find("-")
    under = s.find("_")
    cut = len(s)
    if dash >= 0:
        cut = min(cut, dash)
    if under >= 0:
        cut = min(cut, under)
    base = s[:cut]
    if len(base) < 2:
        return None
    return base[:2]


def _pick_tts_api_model_for_synthesis_locale(
    *,
    tts_models: Sequence[InferenceTTSModelEntry],
    session_locale: str,
    tier_model: str,
) -> str:
    norm = _normalize_iso639_1_session_locale(session_locale)
    if norm is None:
        return tier_model
    matches = [entry.api_model_id for entry in tts_models if entry.synthesis_locale == norm]
    if not matches or tier_model in matches:
        return tier_model
    if len(matches) > 1:
        raise ValueError("Select an explicit speech model")
    return matches[0]


def _resolve_str(
    *,
    override_value: str | None,
    company_value: str | None,
    default_value: str,
) -> str:
    if override_value is not None and override_value != "":
        return override_value
    if company_value is not None and company_value != "":
        return company_value
    return default_value


def _resolve_optional_str(
    *,
    override_value: str | None,
    company_value: str | None,
    default_value: str | None,
) -> str | None:
    if override_value is not None and override_value != "":
        return override_value
    if company_value is not None and company_value != "":
        return company_value
    return default_value


def _resolve_int(
    *,
    override_value: int | None,
    company_value: int | None,
    default_value: int,
) -> int:
    if override_value is not None:
        return override_value
    if company_value is not None:
        return company_value
    return default_value


def _resolve_float(
    *,
    override_value: float | None,
    company_value: float | None,
    default_value: float,
) -> float:
    if override_value is not None:
        return override_value
    if company_value is not None:
        return company_value
    return default_value


def _tts_voice(override: SpeechOverride, company: CompanyVoiceOverride | None) -> str | None:
    cfg = require_voice_resolver().voice.tts
    provider = override.provider or (company.provider if company else None) or cfg.provider
    if override.voice and override.voice.strip():
        return override.voice.strip()
    if company and company.voice and (not override.model or override.model == company.model):
        return company.voice
    model = override.model or (company.model if company else None)
    if provider == PROVIDER_INFERENCE and model and model != cfg.default_model:
        return None
    if speech_provider_changed(cfg.provider, provider):
        return cfg.cloud_ru.voice if provider == "cloud_ru" else None
    return cfg.default_voice


async def resolve_effective_tts_voice_for_ws(
    *,
    company_id: str | None,
    flow_tts: SpeechOverride,
) -> str | None:
    """Итоговый ``voice`` для URL WebSocket (те же шаги 1–3, что в ``get_tts_client``).

    Сначала нормализованное ``flow_tts.voice`` (профиль flow/ветки), затем запись
    ``ai_providers.voice_tts``, затем ``settings.voice.tts.default_voice``.
    Пустая строка в профиле трактуется как отсутствие override (как на WS после
    нормализации query).
    """
    tts = _validate_override(flow_tts)
    company_row = None
    if company_id is not None and company_id.strip() != "":
        company_row = await _load_company_override(
            company_id=company_id, kind="tts", provider=tts.provider
        )
    return _tts_voice(tts, company_row)


async def resolve_stt_settings(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> ResolvedSttSettings:
    """Tier-резолв STT (`override → company → settings`) без создания клиента.

    """
    _validate_company_id(company_id)
    selected = _validate_override(override)
    row = await _load_company_override(company_id=company_id, kind="stt", provider=selected.provider)
    return await _stt_settings(selected, row)


async def _stt_settings(override: SpeechOverride, company_row: CompanyVoiceOverride | None) -> ResolvedSttSettings:
    settings_voice_stt = require_voice_resolver().voice.stt
    company_provider = company_row.provider if company_row else None
    company_model = company_row.model if company_row else None
    company_language = company_row.language if company_row else None

    provider_name = _resolve_str(
        override_value=override.provider,
        company_value=company_provider,
        default_value=settings_voice_stt.provider,
    )
    default_model = settings_voice_stt.default_model
    if speech_provider_changed(settings_voice_stt.provider, provider_name):
        default_model = settings_voice_stt.cloud_ru.model if provider_name == "cloud_ru" else None
    model = _resolve_optional_str(
        override_value=override.model,
        company_value=company_model,
        default_value=default_model,
    )
    if provider_name == PROVIDER_INFERENCE and not model:
        entries = await inference_catalog_entries()
        model = _fallback_inference_api_model_id(resolved=model, entries=entries.stt)
    language = _resolve_str(
        override_value=override.language,
        company_value=company_language,
        default_value=settings_voice_stt.default_language,
    )
    return ResolvedSttSettings(
        provider=provider_name,
        model=model,
        language=language,
        source_provider=_value_source(
            override_value=override.provider, company_value=company_provider
        ),
        source_language=_value_source(
            override_value=override.language, company_value=company_language
        ),
    )


async def get_stt_client(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> BaseSTTClient:
    """Получить STT-клиента с применённым tier-резолвом.

    Для `inference` допускается финальный api id модели из каталога Inference
    (см. модульный докстринг), если `voice.stt.default_model` и override/company
    пусты. Если итоговый провайдер не реализован или ключи отсутствуют —
    `raise ValueError`.
    """
    _validate_company_id(company_id)
    settings_voice_stt = require_voice_resolver().voice.stt
    override_obj = _validate_override(override)
    company_row = await _load_company_override(
        company_id=company_id, kind="stt", provider=override_obj.provider
    )
    resolved = await _stt_settings(override_obj, company_row)
    timeout_s = override_obj.timeout_s

    logger.info(
        "voice_resolver.stt_resolved",
        company_id=company_id,
        provider=resolved.provider,
        model=resolved.model,
        language=resolved.language,
        source_provider=resolved.source_provider,
        source_language=resolved.source_language,
    )

    return ObservedSTTClient(
        STTClientFactory.create_for_voice(
            cfg=settings_voice_stt,
            provider_name=resolved.provider,
            model=resolved.model,
            default_language=resolved.language,
            timeout_s=timeout_s,
            byok=company_row.uses_company_key if company_row else False,
        ),
        provider=resolved.provider,
        model=resolved.model,
        mode="batch",
    )


def _require_pronunciation_database() -> None:
    if require_voice_resolver().database.shared_url == "":
        raise ValueError(
            "voice_resolver: settings.database.shared_url is not set — cannot read pronunciation_rules."
        )


async def _load_platform_pronunciation() -> CompiledPronunciation:
    """Загрузить платформенные правила произношения с TTL-кэшем."""
    global _pronunciation_platform_cache
    now = time.monotonic()
    if _pronunciation_platform_cache is not None:
        ts, cached = _pronunciation_platform_cache
        if (now - ts) < _PRONUNCIATION_CACHE_TTL_S:
            return cached

    _require_pronunciation_database()
    rows = await PronunciationRule.list_enabled_for_company_scope_by_created_at_asc(company_id=None)
    rule_set = PronunciationRuleSet(rules=rows, normalization=NormalizationConfig())
    compiled = CompiledPronunciation.from_rule_set(
        rule_set,
        ssml_subset_enabled=require_voice_resolver().voice.tts.pronunciation.ssml_subset_enabled,
    )
    _pronunciation_platform_cache = (now, compiled)
    return compiled


async def _load_company_pronunciation(company_id: str) -> CompiledPronunciation:
    """Загрузить per-company правила произношения с TTL-кэшем."""
    now = time.monotonic()
    cached = _pronunciation_company_cache.get(company_id)
    if cached is not None and (now - cached[0]) < _PRONUNCIATION_CACHE_TTL_S:
        return cached[1]

    _require_pronunciation_database()
    rows = await PronunciationRule.list_enabled_for_company_scope_by_created_at_asc(company_id=company_id)
    rule_set = PronunciationRuleSet(rules=rows, normalization=NormalizationConfig())
    compiled = CompiledPronunciation.from_rule_set(rule_set)
    _pronunciation_company_cache[company_id] = (now, compiled)
    return compiled


async def resolve_tts_pronunciation(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> CompiledPronunciation:
    """Каскадный резолв правил произношения TTS для данной компании и call-override.

    Порядок: platform → company → per-call (SpeechOverride.pronunciation_rules).
    Если ``override.pronunciation_replace=True`` — per-call заменяет все предыдущие.
    """
    _validate_company_id(company_id)
    override = _validate_override(override)

    platform_compiled = await _load_platform_pronunciation()
    company_compiled = await _load_company_pronunciation(company_id)

    if override.pronunciation_rules is not None and override.pronunciation_replace:
        per_call_rule_set = PronunciationRuleSet(
            rules=override.pronunciation_rules,
            normalization=NormalizationConfig(),
        )
        return CompiledPronunciation.from_rule_set(per_call_rule_set)

    base = platform_compiled.merge(company_compiled)

    if override.pronunciation_rules:
        per_call_rule_set = PronunciationRuleSet(
            rules=override.pronunciation_rules,
            normalization=NormalizationConfig(),
        )
        per_call_compiled = CompiledPronunciation.from_rule_set(per_call_rule_set)
        return base.merge(per_call_compiled)

    return base


@dataclass(frozen=True, slots=True)
class _Synthesis:
    client: BaseTTSClient
    provider: str
    sample_rate: int
    content_type: str


async def get_tts_client(*, company_id: str, override: SpeechOverride | None = None) -> BaseTTSClient:
    return (await _resolve_synthesis(company_id=company_id, override=override)).client


async def _resolve_synthesis(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> _Synthesis:
    """Получить TTS-клиента с применённым tier-резолвом."""
    _validate_company_id(company_id)
    override = _validate_override(override)
    cfg = require_voice_resolver().voice.tts
    company_row = await _load_company_override(
        company_id=company_id, kind="tts", provider=override.provider
    )

    provider_name = _resolve_str(
        override_value=override.provider,
        company_value=company_row.provider if company_row else None,
        default_value=cfg.provider,
    )
    default_model = cfg.default_model
    if speech_provider_changed(cfg.provider, provider_name):
        default_model = cfg.cloud_ru.model if provider_name == "cloud_ru" else None
    model = _resolve_optional_str(
        override_value=override.model,
        company_value=company_row.model if company_row else None,
        default_value=default_model,
    )
    locale_for_tts = _resolve_optional_str(
        override_value=override.language,
        company_value=company_row.language if company_row else None,
        default_value=None,
    )
    pinned_model = override.model or (company_row.model if company_row else None)
    if provider_name == PROVIDER_INFERENCE and not pinned_model and (locale_for_tts or not model):
        entries = await inference_catalog_entries()
        if locale_for_tts:
            model = _pick_tts_api_model_for_synthesis_locale(
                tts_models=entries.tts,
                session_locale=locale_for_tts,
                tier_model=model or "",
            )
        model = _fallback_inference_api_model_id(resolved=model, entries=entries.tts)
    voice = _tts_voice(override, company_row)
    default_format, default_rate = cfg.default_response_format, cfg.default_sample_rate
    if speech_provider_changed(cfg.provider, provider_name):
        if provider_name == "cloud_ru":
            default_format, default_rate = cfg.cloud_ru.response_format, cfg.cloud_ru.sample_rate
        elif provider_name == PROVIDER_INFERENCE:
            default_format = "wav"
    response_format = _resolve_str(
        override_value=override.response_format,
        company_value=company_row.response_format if company_row else None,
        default_value=default_format,
    )
    sample_rate = _resolve_int(
        override_value=override.sample_rate,
        company_value=company_row.sample_rate if company_row else None,
        default_value=default_rate,
    )
    timeout_s = override.timeout_s

    validate_synthesis_output(provider_name, response_format, sample_rate)

    logger.info(
        "voice_resolver.tts_resolved",
        company_id=company_id,
        provider=provider_name,
        model=model,
        synthesis_locale_hint=_normalize_iso639_1_session_locale(locale_for_tts)
        if locale_for_tts
        else None,
        voice=voice,
        response_format=response_format,
        sample_rate=sample_rate,
        source_provider=_value_source(
            override_value=override.provider,
            company_value=company_row.provider if company_row else None,
        ),
    )

    base_client = TTSClientFactory.create_for_voice(
        cfg=cfg,
        provider_name=provider_name,
        model=model,
        default_voice=voice,
        default_response_format=response_format,
        default_sample_rate=sample_rate,
        timeout_s=timeout_s,
        byok=company_row.uses_company_key if company_row else False,
    )

    pronunciation = await resolve_tts_pronunciation(
        company_id=company_id,
        override=override,
    )

    client = ObservedTTSClient(
        PronunciationAwareTTSClient(
            base_client,
            pronunciation,
            provider_name=provider_name,
            default_voice=voice,
            default_language=locale_for_tts,
        ),
        provider=provider_name,
        voice=voice,
        language=locale_for_tts,
    )
    return _Synthesis(client, provider_name, sample_rate, TTS_MIME_BY_FORMAT[response_format])


async def get_vad_client(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> BaseVADClient:
    """Модель и частота VAD принадлежат профилю, порог — сеансу."""
    _validate_company_id(company_id)
    override = _validate_override(override)
    cfg = require_voice_resolver().voice.vad
    profile = await _load_company_override(company_id=company_id, kind="vad", provider=override.provider)

    provider_name = _resolve_str(
        override_value=override.provider,
        company_value=profile.provider if profile else None,
        default_value=cfg.provider,
    )
    model = _resolve_optional_str(
        override_value=override.model,
        company_value=profile.model if profile else None,
        default_value=cfg.default_model,
    )
    if provider_name == PROVIDER_INFERENCE and not model:
        entries = await inference_catalog_entries()
        model = _fallback_inference_api_model_id(resolved=model, entries=entries.vad)
    sample_rate = _resolve_int(
        override_value=override.sample_rate,
        company_value=profile.sample_rate if profile else None,
        default_value=cfg.default_sample_rate,
    )
    threshold = _resolve_float(
        override_value=override.threshold,
        company_value=None,
        default_value=cfg.default_threshold,
    )
    timeout_s = override.timeout_s

    logger.info(
        "voice_resolver.vad_resolved",
        company_id=company_id,
        provider=provider_name,
        model=model,
        sample_rate=sample_rate,
        threshold=threshold,
        source_provider=_value_source(
            override_value=override.provider,
            company_value=profile.provider if profile else None,
        ),
    )

    return VADClientFactory.create_for_voice(
        cfg=cfg,
        provider_name=provider_name,
        model=model,
        threshold=threshold,
        timeout_s=timeout_s,
    )


async def get_tts_streamer(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> BaseTTSStreamer:
    """Получить streaming TTS-клиента (tier-резолв как у ``get_tts_client``).

    Возвращает ``BaseTTSStreamer``. Для провайдеров без native streaming
    — ``BatchBackedTTSStreamer`` поверх batch-клиента + ``VoiceChunker``.
    """
    synthesis = await _resolve_synthesis(company_id=company_id, override=override)
    return BatchBackedTTSStreamer(
        tts_client=synthesis.client,
        sample_rate=synthesis.sample_rate,
        provider_name=synthesis.provider,
        content_type=synthesis.content_type,
        chunk_max_chars=require_voice_resolver().voice.tts.chunk_max_chars,
    )


__all__ = [
    "ResolvedSttSettings",
    "resolve_effective_tts_voice_for_ws",
    "resolve_stt_settings",
    "resolve_tts_pronunciation",
    "company_speech_language",
    "get_stt_client",
    "get_tts_client",
    "get_vad_client",
    "get_tts_streamer",
    "invalidate_company_pronunciation_cache",
    "invalidate_platform_pronunciation_cache",
    "reset_voice_resolver_for_tests",
]

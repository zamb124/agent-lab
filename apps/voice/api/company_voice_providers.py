"""Речевая часть профиля ИИ компании. Открытый ключ принимается только при записи."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from apps.voice.di import Di
from core.ai.company_settings import (
    CUSTOM_PROVIDER_REF_PREFIX,
    CompanyAIProviders,
    CompanyVoiceOverride,
    encrypt_secret,
)
from core.ai.company_settings.speech import validate_speech_selection
from core.ai.providers import AICapability
from core.authz.models import AuthzObject
from core.context import require_context
from core.logging import get_logger
from core.models.identity_models import Company
from core.models.voice_models import VoiceKind
from core.platform_brand.resolver import resolve_brand_or_primary
from core.websocket import WsCommandError, raise_invalid

if TYPE_CHECKING:
    from core.models.identity_models import User

logger = get_logger(__name__)
router = APIRouter(
    prefix="/api/v1/companies/{company_id}/voice-providers",
    tags=["frontend", "voice"],
)

_VOICE_KINDS: tuple[VoiceKind, ...] = ("stt", "tts")


class CompanySecretsMetaDTO(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    api_key_set: bool


class CompanyVoiceProviderItem(BaseModel):
    """Одна запись `ai_providers` (ответ GET/PUT без сырых секретов)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    kind: Literal["stt", "tts"] = Field(description="Тип провайдера речи.")
    provider: str = Field(description="Имя провайдера.")
    model: str | None = Field(default=None)
    voice: str | None = Field(default=None)
    language: str | None = Field(default=None)
    sample_rate: int | None = Field(default=None, gt=0)
    response_format: Literal["wav", "mp3", "ogg", "pcm", "lpcm"] | None = Field(
        default=None
    )
    secrets_meta: CompanySecretsMetaDTO | None = Field(default=None)


class SpeechConnection(BaseModel):
    """Reference and display data only. Connection details stay in Router admission."""

    kind: VoiceKind
    provider: str
    label: str
    model: str | None


class CompanyVoiceProvidersResponse(BaseModel):
    """Список настроек речи компании (stt/tts)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    company_id: str = Field(description="ID компании.")
    items: list[CompanyVoiceProviderItem] = Field(default_factory=list)
    connections: list[SpeechConnection]


class CompanyVoiceProviderUpsertRequest(BaseModel):
    """Тело PUT-запроса для одного kind-а."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, description="Имя провайдера речи.")
    model: str | None = Field(default=None)
    voice: str | None = Field(default=None)
    language: str | None = Field(default=None)
    sample_rate: int | None = Field(default=None, gt=0)
    response_format: Literal["wav", "mp3", "ogg", "pcm", "lpcm"] | None = Field(
        default=None
    )
    secrets: dict[str, str | None] | None = Field(
        default=None,
        description="Cloud.ru API key. Omit to keep it for the same provider. Null clears the key.",
    )


async def _company_profile(company_id: str) -> tuple[Company, CompanyAIProviders]:
    company = await Company.get(company_id)
    if company is None:
        raise_invalid(ValueError("Unknown company"))
    return company, CompanyAIProviders.from_metadata(company.metadata)


async def _ensure_user_can_read_company(
    di: Di, user: "User", company_id: str
) -> None:
    await di.authz_service.require_can_view(
        AuthzObject.company(company_id),
        user_id=user.user_id,
    )


async def _ensure_user_can_manage_company(
    di: Di, user: "User", company_id: str
) -> None:
    await di.authz_service.require_company_admin(
        company_id=company_id,
        user_id=user.user_id,
    )


def _reject_vad_path_kind(kind: str) -> None:
    if kind == "vad":
        raise WsCommandError(
            "gone",
            "Configure VAD in AI settings.",
            error_code="gone",
        )


def _validate_kind(kind: str) -> VoiceKind:
    if kind == "stt":
        return "stt"
    if kind == "tts":
        return "tts"
    raise WsCommandError(
        "ws_invalid_payload",
        f"Unknown kind: {kind!r}. Allowed: {', '.join(_VOICE_KINDS)}",
        error_code="ws_invalid_payload",
    )


def _item(kind: VoiceKind, profile: CompanyVoiceOverride) -> CompanyVoiceProviderItem:
    meta = None
    if profile.provider == "cloud_ru":
        meta = CompanySecretsMetaDTO(api_key_set=bool(profile.api_key_encrypted))
    return CompanyVoiceProviderItem(
        kind=kind, provider=profile.provider, model=profile.model, voice=profile.voice,
        language=profile.language, sample_rate=profile.sample_rate,
        response_format=profile.response_format, secrets_meta=meta,
    )


def _updated_key(payload: CompanyVoiceProviderUpsertRequest, previous: CompanyVoiceOverride | None) -> str | None:
    patch = payload.secrets
    if "secrets" in payload.model_fields_set:
        if patch is None:
            return None
        if patch:
            if payload.provider != "cloud_ru" or set(patch) != {"api_key"}:
                raise ValueError("Unsupported speech credentials")
            key = (patch["api_key"] or "").strip()
            return encrypt_secret(key) if key else None
    if previous and previous.provider == payload.provider:
        return previous.api_key_encrypted
    return None


@router.get("", response_model=CompanyVoiceProvidersResponse)
async def list_company_voice_providers(
    company_id: str,
    di: Di,
) -> CompanyVoiceProvidersResponse:
    """Список per-company override-ов провайдеров речи (stt/tts)."""
    user = require_context().user
    await _ensure_user_can_read_company(di, user, company_id)
    _, providers = await _company_profile(company_id)
    items = [_item(kind, profile) for kind in _VOICE_KINDS if (profile := providers.speech_profile(kind))]
    return CompanyVoiceProvidersResponse(
        company_id=company_id,
        items=items,
        connections=[
            SpeechConnection(
                kind=kind, provider=f"{CUSTOM_PROVIDER_REF_PREFIX}{connection.id}", label=connection.label,
                model=connection.model_by_capability.get(f"voice_{kind}"),
            )
            for connection in providers.custom_providers
            for kind in _VOICE_KINDS if f"voice_{kind}" in connection.capabilities
        ],
    )


@router.put("/{kind}", response_model=CompanyVoiceProviderItem)
async def upsert_company_voice_provider(
    company_id: str,
    kind: str,
    payload: CompanyVoiceProviderUpsertRequest,
    request: Request,
    di: Di,
) -> CompanyVoiceProviderItem:
    """Создать/обновить override для конкретного kind-а."""
    user = require_context().user
    await _ensure_user_can_manage_company(di, user, company_id)
    _reject_vad_path_kind(kind)
    voice_kind = _validate_kind(kind)
    company, providers = await _company_profile(company_id)
    effective_model = payload.model or None
    try:
        await validate_speech_selection(
            AICapability(f"voice_{voice_kind}"), payload.provider, effective_model,
            voice_label=resolve_brand_or_primary(request.headers.get("host")).voice_product_name,
        )
        profile = CompanyVoiceOverride(
            provider=payload.provider, model=effective_model, voice=payload.voice,
            language=payload.language, sample_rate=payload.sample_rate, response_format=payload.response_format,
            api_key_encrypted=_updated_key(payload, providers.speech_profile(voice_kind)),
        )
        updated = providers.with_speech_profile(voice_kind, profile)
        await company.replace_ai_providers(updated.to_metadata_dict())
    except ValueError as exc:
        raise_invalid(exc)
    logger.info(
        "frontend.company_voice_provider_upserted",
        company_id=company_id,
        voice_kind=voice_kind,
        provider=payload.provider,
        actor_user_id=user.user_id,
    )
    return _item(voice_kind, profile)


@router.delete("/{kind}")
async def delete_company_voice_provider(
    company_id: str,
    kind: str,
    di: Di,
) -> dict[str, bool]:
    """Снять per-company override (вернуть kind на deployment-default)."""
    user = require_context().user
    await _ensure_user_can_manage_company(di, user, company_id)
    _reject_vad_path_kind(kind)
    voice_kind = _validate_kind(kind)
    company, providers = await _company_profile(company_id)
    deleted = providers.speech_profile(voice_kind) is not None
    if deleted:
        try:
            updated = providers.with_speech_profile(voice_kind, None)
            await company.replace_ai_providers(updated.to_metadata_dict())
        except ValueError as exc:
            raise_invalid(exc)
    logger.info(
        "frontend.company_voice_provider_deleted",
        company_id=company_id,
        voice_kind=voice_kind,
        deleted=deleted,
        actor_user_id=user.user_id,
    )
    return {"deleted": deleted}

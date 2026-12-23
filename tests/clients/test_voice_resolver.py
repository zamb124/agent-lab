"""Unit-тесты `core.clients.voice_resolver`.

Проверяем:
* `resolve_stt_settings` отдаёт корректный provider/model/language с учётом
  трёхуровневого tier-резолва (`override → company → settings`).
* `get_stt_client` пишет лог `voice_resolver.stt_resolved` со значением
  `source_provider`/`source_language`.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from core.ai.company_settings import METADATA_KEY, CompanyAIProviders, CompanyVoiceOverride
from core.clients.speech_override import SpeechOverride
from core.clients.voice_resolver import (
    get_stt_client,
    get_vad_client,
    resolve_effective_tts_voice_for_ws,
    reset_voice_resolver_for_tests,
    resolve_stt_settings,
)
from core.config import get_settings
from core.logging.scope import SystemLogScope
from core.models.identity_models import Company

pytestmark = pytest.mark.timeout(15)


async def _company_stt(company_id: str) -> None:
    providers = CompanyAIProviders(voice_stt=CompanyVoiceOverride(
        provider="cloud_ru", model="openai/whisper-large-v3", language="en",
    ))
    await Company.set(Company(
        company_id=company_id, name=company_id, metadata={METADATA_KEY: providers.to_metadata_dict()},
    ))


@pytest.fixture(autouse=True)
def _reset_resolver_cache():
    reset_voice_resolver_for_tests()
    yield
    reset_voice_resolver_for_tests()


@pytest.mark.asyncio
async def test_resolve_stt_settings_uses_settings_when_no_company_override(
    unique_id: str,
) -> None:
    cid = f"company_{unique_id}"

    resolved = await resolve_stt_settings(company_id=cid)

    assert resolved.provider == get_settings().voice.stt.provider
    assert resolved.source_provider == "settings"
    assert resolved.source_language == "settings"


@pytest.mark.asyncio
async def test_resolve_stt_settings_company_override_wins(unique_id: str) -> None:
    cid = f"company_{unique_id}"
    await _company_stt(cid)

    resolved = await resolve_stt_settings(company_id=cid)

    assert resolved.provider == "cloud_ru"
    assert resolved.model == "openai/whisper-large-v3"
    assert resolved.language == "en"
    assert resolved.source_provider == "company"
    assert resolved.source_language == "company"


@pytest.mark.asyncio
async def test_resolve_stt_settings_override_beats_company(unique_id: str) -> None:
    cid = f"company_{unique_id}"
    await _company_stt(cid)

    resolved = await resolve_stt_settings(
        company_id=cid,
        override=SpeechOverride(provider="mock", language="ru"),
    )

    assert resolved.provider == "mock"
    assert resolved.language == "ru"
    assert resolved.source_provider == "override"
    assert resolved.source_language == "override"


@pytest.mark.asyncio
async def test_get_stt_client_logs_resolved_fields(
    unique_id: str
) -> None:
    """get_stt_client пишет info-лог `voice_resolver.stt_resolved` с провайдером, моделью и language."""
    cid = f"company_{unique_id}"

    with SystemLogScope(), patch("core.clients.voice_resolver.logger") as logger:
        client = await get_stt_client(
            company_id=cid,
            override=SpeechOverride(provider="mock", language="en"),
        )

    assert client is not None
    logger.info.assert_called_once()
    assert logger.info.call_args.args == ("voice_resolver.stt_resolved",)
    payload = logger.info.call_args.kwargs
    assert payload["provider"] == "mock"
    assert payload["language"] == "en"
    assert payload["source_provider"] == "override"
    assert payload["source_language"] == "override"


@pytest.mark.asyncio
async def test_get_vad_client_uses_current_company_model(
    unique_id: str
) -> None:
    cid = f"company_{unique_id}"
    profile = CompanyAIProviders(voice_vad=CompanyVoiceOverride(provider="inference", model="live-vad"))
    await Company.set(Company(company_id=cid, name=cid, metadata={METADATA_KEY: profile.to_metadata_dict()}))
    with SystemLogScope(), patch("core.clients.voice_resolver.logger") as logger:
        await get_vad_client(company_id=cid)

    logger.info.assert_called_once()
    assert logger.info.call_args.args == ("voice_resolver.vad_resolved",)
    payload = logger.info.call_args.kwargs
    assert payload["source_provider"] == "company"
    assert payload["model"] == "live-vad"


@pytest.mark.asyncio
async def test_company_voice_only_applies_to_its_model(unique_id: str) -> None:
    cid = f"company_{unique_id}"
    profile = CompanyAIProviders(voice_tts=CompanyVoiceOverride(provider="inference", model="alpha", voice="serena"))
    await Company.set(Company(company_id=cid, name=cid, metadata={METADATA_KEY: profile.to_metadata_dict()}))
    for selected, expected in (("alpha", "serena"), ("beta", None)):
        assert await resolve_effective_tts_voice_for_ws(
            company_id=cid, flow_tts=SpeechOverride(provider="inference", model=selected),
        ) == expected

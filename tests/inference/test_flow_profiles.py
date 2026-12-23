"""Contracts shared by saved Flow versions, Voice, file inputs and Sandbox calls."""

import pytest
from pydantic import ValidationError

from core.ai.company_settings.schema import CompanyAIProviders
from core.ai.providers import platform_provider_specs_for_capability
from core.clients.speech_override import SpeechOverride, VoiceSessionQuery
from core.clients.speech_provider_catalog import STT_TTS_PROVIDER_IDS
from core.models.flow_speech_settings import FlowSpeechSettings


@pytest.mark.parametrize(
    "invalid",
    [
        {"stt": {"model": ""}},
        {"stt": {"model": "  "}},
        {"stt": {"provider": "missing"}},
        {"tts": {"model": "wrong id"}},
        {"tts": {"provider": "inference", "response_format": "mp3"}},
        {"tts": {"provider": "inference", "sample_rate": 12345}},
        {"tts": {"sample_rate": 0}},
        {"tts": {"secrets": {"api_key": "invalid"}}},
        {"stt": {"base_url": "http://invalid"}},
        {"vad": {"threshold": -1}},
        {"vad": {"threshold": 1.01}},
        {"vad": {"sample_rate": 22050}},
        {"vad": {"provider": "cloud_ru"}},
        {"stt": {"voice": "ryan"}},
    ],
)
def test_invalid_profile_rejected(invalid):
    with pytest.raises(ValidationError):
        FlowSpeechSettings.model_validate(invalid)


@pytest.mark.parametrize("provider", ["yandex", "sber"])
@pytest.mark.parametrize("kind", ["stt", "tts"])
def test_unsupported_speech_provider_fails_before_dispatch(provider, kind):
    with pytest.raises(ValidationError):
        FlowSpeechSettings.model_validate({kind: {"provider": provider}})
    with pytest.raises(ValidationError):
        CompanyAIProviders.model_validate({f"voice_{kind}": {"provider": provider}})
    with pytest.raises(ValidationError):
        SpeechOverride.model_validate({"provider": provider})
    with pytest.raises(ValidationError):
        VoiceSessionQuery.model_validate({f"{kind}_provider_name": provider})


@pytest.mark.parametrize("kind", ["stt", "tts"])
def test_company_and_flow_speech_providers_match(kind):
    providers = {spec.provider for spec in platform_provider_specs_for_capability(f"voice_{kind}")}
    assert providers == STT_TTS_PROVIDER_IDS - {"mock"} == {"inference", "cloud_ru"}
    for provider in providers:
        CompanyAIProviders.model_validate({f"voice_{kind}": {"provider": provider}})


@pytest.mark.parametrize("source", sorted(STT_TTS_PROVIDER_IDS))
@pytest.mark.parametrize("target", sorted(STT_TTS_PROVIDER_IDS))
def test_provider_scope_and_lossless_voice_query(source, target):
    parent = FlowSpeechSettings.model_validate(
        {
            "stt": {"provider": source, "model": "recognize", "language": "en"},
            "tts": {
                "provider": source,
                "model": "speak",
                "language": "ru",
                "voice": "ryan",
                "sample_rate": 16000,
                "response_format": "pcm",
            },
            "vad": {"provider": "inference", "threshold": 0, "sample_rate": 8000},
        }
    )
    before = parent.model_dump_json()
    choice = FlowSpeechSettings.model_validate(
        {"tts": {"provider": target}, "stt": {"provider": target}}
    )
    overrides = parent.overlay(choice).overrides()
    stt, tts, vad = overrides
    if source == target:
        assert overrides == parent.overrides()
    else:
        assert stt == tts == SpeechOverride(provider=target)
    assert vad == SpeechOverride(provider="inference", threshold=0, sample_rate=8000)
    query = VoiceSessionQuery.from_overrides(*overrides).as_query()
    assert VoiceSessionQuery.model_validate(query).overrides() == overrides
    assert parent.model_dump_json() == before


def test_model_replacement_does_not_inherit_voice_and_checks_effective_format():
    base = FlowSpeechSettings.model_validate(
        {"tts": {"provider": "inference", "model": "a", "voice": "ryan"}}
    )
    branch = FlowSpeechSettings.model_validate({"tts": {"model": "b"}})
    assert base.overlay(branch).overrides()[1] == SpeechOverride(provider="inference", model="b")
    with pytest.raises(ValidationError, match="Unsupported speech format"):
        base.overlay(FlowSpeechSettings.model_validate({"tts": {"response_format": "mp3"}}))


def test_each_role_can_override_the_session_language_independently():
    for recognition, synthesis in [(None, "ru"), ("en", None), ("en", "ru"), (None, None)]:
        stt, tts, _ = VoiceSessionQuery(
            stt_language=recognition,
            tts_language=synthesis,
            language="de",
        ).overrides()
        assert stt.language == (recognition or "de")
        assert tts.language == (synthesis or "de")

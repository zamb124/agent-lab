"""Выбор TTS api_model_id по synthesis_locale (Inference каталог)."""

from __future__ import annotations

import pytest

import core.clients.voice_resolver as vr
from core.config.models import InferenceTTSModelEntry


def test_pick_prefers_matching_synthesis_locale() -> None:
    models = [
        InferenceTTSModelEntry(
            api_model_id="qwen3-tts-en",
            hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            voice="serena",
            sample_rate=24000,
            synthesis_locale="en",
        ),
        InferenceTTSModelEntry(
            api_model_id="qwen3-tts-es",
            hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            voice="serena",
            sample_rate=24000,
            synthesis_locale="es",
        ),
    ]
    out = vr._pick_tts_api_model_for_synthesis_locale(
        tts_models=models,
        session_locale="es-MX",
        tier_model="qwen3-tts-en",
    )
    assert out == "qwen3-tts-es"


def test_pick_keeps_tier_when_no_locale_match() -> None:
    models = [
        InferenceTTSModelEntry(
            api_model_id="only-default",
            hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            voice="serena",
            sample_rate=24000,
        ),
    ]
    out = vr._pick_tts_api_model_for_synthesis_locale(
        tts_models=models,
        session_locale="ru",
        tier_model="only-default",
    )
    assert out == "only-default"


def test_normalize_iso639_1_session_locale() -> None:
    assert vr._normalize_iso639_1_session_locale("ru-RU") == "ru"
    assert vr._normalize_iso639_1_session_locale(None) is None


def test_same_locale_requires_an_unambiguous_model() -> None:
    first = InferenceTTSModelEntry(
        api_model_id="a", hf_model_id="fixture/tts", voice="serena", sample_rate=24000, synthesis_locale="en",
    )
    entries = (first, first.model_copy(update={"api_model_id": "b"}))
    pick = vr._pick_tts_api_model_for_synthesis_locale
    assert pick(tts_models=entries, session_locale="en", tier_model="b") == "b"
    with pytest.raises(ValueError, match="explicit speech model"):
        pick(tts_models=entries, session_locale="en", tier_model="")

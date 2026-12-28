"""Validation without weights and real synthesis on the single stack replica."""

from __future__ import annotations

import io
import wave
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from apps.inference.catalog import ModelCatalog
from core.config.models import (
    InferenceInfraConfig,
    InferenceTTSModelEntry,
)
from core.models.inference_model import InferenceModel
from tests.fixtures.services import live_placement
from tests.inference.builders import TTSClient

if TYPE_CHECKING:
    from apps.inference.tts.engines import LocalTTSEngine

QWEN_TTS_API_ID = "qwen3-tts-test"
QWEN_TTS_HF_ID = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"


def _engine(
    *,
    voice: str | None = "serena",
) -> LocalTTSEngine:
    from apps.inference.tts.engines import LocalTTSEngine

    cfg = InferenceInfraConfig(
        tts_models=[
            InferenceTTSModelEntry(
                api_model_id=QWEN_TTS_API_ID,
                hf_model_id=QWEN_TTS_HF_ID,
                voice=voice,
                synthesis_locale="ru",
                sample_rate=24000,
            ),
        ],
    )
    return LocalTTSEngine(ModelCatalog.from_seed(cfg), device="cpu")


def _synthesize(
    engine: LocalTTSEngine,
    *,
    text: str = "Привет.",
    voice_override: str | None = None,
    sample_rate_override: int | None = None,
) -> bytes:
    return engine.synthesize(
        text=text,
        api_model_id=QWEN_TTS_API_ID,
        voice_override=voice_override,
        response_format="wav",
        sample_rate_override=sample_rate_override,
    )


def _wav_params(payload: bytes) -> tuple[int, int, int]:
    with wave.open(io.BytesIO(payload), "rb") as wf:
        return wf.getframerate(), wf.getnchannels(), wf.getnframes()


pytestmark = [pytest.mark.inference_cpu, pytest.mark.timeout(30)]


def test_generation_state_survives_each_decoder_step() -> None:
    import torch

    from apps.inference.tts.engines import _qwen_generation_cache

    state = object()
    decoder = torch.nn.Module()
    kwargs = {"cache": state, "generation_step": 1}
    _qwen_generation_cache(decoder, (), kwargs)
    assert kwargs == {"past_key_values": state, "generation_step": 1}
    _qwen_generation_cache(decoder, (), kwargs)
    assert kwargs["past_key_values"] is state
    with pytest.raises(ValueError, match="Ambiguous"):
        _qwen_generation_cache(decoder, (), {**kwargs, "cache": object()})


def test_synthesize_unknown_api_model_raises() -> None:
    engine = _engine()
    with pytest.raises(ValueError, match="неизвестная модель"):
        engine.synthesize(
            text="Привет",
            api_model_id="no-such-model",
            voice_override=None,
            response_format="wav",
            sample_rate_override=None,
        )


def test_synthesize_unknown_speaker_raises() -> None:
    engine = _engine()
    with pytest.raises(ValueError, match="CustomVoice speaker"):
        _synthesize(engine, voice_override="alloy")


def test_synthesize_voice_missing_everywhere_raises() -> None:
    engine = _engine(voice=None)
    with pytest.raises(ValueError, match="voice is not set"):
        _synthesize(engine)


def test_synthesize_bad_sample_rate_raises() -> None:
    engine = _engine()
    with pytest.raises(ValueError, match="sample_rate"):
        _synthesize(engine, sample_rate_override=12345)


def test_synthesize_empty_text_returns_silence_pcm() -> None:
    engine = _engine()
    payload = engine.synthesize(
        text="   ",
        api_model_id=QWEN_TTS_API_ID,
        voice_override=None,
        response_format="pcm",
        sample_rate_override=None,
    )
    assert isinstance(payload, bytes)
    assert len(payload) > 0
    assert len(payload) % 2 == 0
    assert payload == b"\x00\x00" * (len(payload) // 2)


def test_synthesize_invisible_only_returns_silence_wav() -> None:
    """Zero-width символы срезает sanitize → тишина в WAV без обращения к модели."""
    engine = _engine()
    payload = _synthesize(engine, text="\u200b\u200b")
    rate, channels, _frames = _wav_params(payload)
    assert rate == 24000
    assert channels == 1


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.timeout(600)
async def test_qwen_synthesize_russian_wav(tts_client: TTSClient) -> None:
    payload = await tts_client.synthesize("Проверка синтеза русской речи.")
    rate, channels, frames = _wav_params(payload)
    assert rate == 24000
    assert channels == 1
    assert frames > 24000 // 4  # хотя бы четверть секунды речи


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.timeout(600)
async def test_qwen_synthesize_pcm_format_and_resample(tts_client: TTSClient) -> None:
    payload = await tts_client.synthesize(
        text="Частота шестнадцать килогерц.",
        response_format="pcm",
        sample_rate_override=16000,
    )
    assert len(payload) % 2 == 0
    assert len(payload) > 16000 // 2  # >0.25с * 2 байта/сэмпл
    wav_payload = await tts_client.synthesize(
        text="Частота шестнадцать килогерц.",
        sample_rate_override=16000,
    )
    rate, _channels, _frames = _wav_params(wav_payload)
    assert rate == 16000


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.timeout(600)
async def test_qwen_synthesize_speakers_case_and_instruct(tts_client: TTSClient) -> None:
    """An isolated instruction profile must share the exact same pinned weights."""
    base = await InferenceModel.by_api_model_id(tts_client.tts.api_model_id)
    assert base and base.artifact_revision
    entry = tts_client.tts.model_copy(update={
        "api_model_id": f"qwen-instruct-{uuid4().hex}",
        "revision": base.artifact_revision,
        "instruct": "Говори медленно и спокойно",
    })
    async with live_placement("tts", entry) as current:
        assert current.artifact_revision == base.artifact_revision
        assert current.artifact_digest == base.artifact_digest
        payload = await tts_client.synthesize(
            "Говорю другим голосом.", voice_override="  SeReNa ", model=entry.api_model_id,
        )
    rate, _channels, frames = _wav_params(payload)
    assert rate == 24000
    assert frames > 0


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.timeout(600)
async def test_qwen_synthesize_long_text_segments(tts_client: TTSClient) -> None:
    text = ("Проверка длинного синтеза речи с разбиением на сегменты. " * 17).strip()
    assert len(text) > 900
    payload = await tts_client.synthesize(text)
    rate, _channels, frames = _wav_params(payload)
    assert rate == 24000
    assert frames > 24000 * 5  # длинный текст → несколько секунд аудио


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.timeout(600)
async def test_qwen_synthesize_latin_and_digits(tts_client: TTSClient) -> None:
    """Смешанный RU/LAT текст — без транслитерации, модель читает оба алфавита."""
    payload = await tts_client.synthesize(
        text="Звоните на iPhone 15 до 18 часов.",
        voice_override="serena",
    )
    rate, _channels, frames = _wav_params(payload)
    assert rate == 24000
    assert frames > 0

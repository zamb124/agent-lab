"""Реальный Silero ONNX на синтетическом аудио без внешних загрузок."""

from __future__ import annotations

import math
import struct

import pytest

from apps.inference.catalog import ModelCatalog
from core.config.models import InferenceInfraConfig
from tests.fixtures.audio_bytes import pcm16_silence
from tests.inference.builders import AudioClient

pytestmark = [
    pytest.mark.inference_cpu,
    pytest.mark.integration,
    pytest.mark.timeout(15),
]


def _generate_pcm16_tone(
    *, sample_rate: int, duration_s: float, frequency_hz: float, amplitude: float = 0.5
) -> bytes:
    """Чистая синусоида в PCM-16 mono."""
    n = int(sample_rate * duration_s)
    samples: list[int] = []
    two_pi_f = 2.0 * math.pi * frequency_hz
    for i in range(n):
        v = amplitude * math.sin(two_pi_f * i / sample_rate)
        samples.append(int(max(-1.0, min(1.0, v)) * 32767))
    return struct.pack(f"<{n}h", *samples)


async def test_silero_vad_detects_no_segments_on_pure_silence(live_vad_model, audio_actor):
    pcm = pcm16_silence(sample_rate=16000, duration_s=2.0)
    result = await AudioClient(*audio_actor).request("audio/vad", {"model": live_vad_model, "sample_rate": 16000}, pcm)
    segments = result.json()["segments"]
    assert segments == []


async def test_silero_vad_returns_list_for_synthetic_tone(live_vad_model, audio_actor):
    pcm = (
        pcm16_silence(sample_rate=16000, duration_s=0.4)
        + _generate_pcm16_tone(
            sample_rate=16000, duration_s=1.5, frequency_hz=220.0, amplitude=0.7
        )
        + pcm16_silence(sample_rate=16000, duration_s=0.4)
    )
    result = await AudioClient(*audio_actor).request("audio/vad", {"model": live_vad_model, "sample_rate": 16000}, pcm)
    segments = result.json()["segments"]
    assert isinstance(segments, list)
    for seg in segments:
        assert "start" in seg and "end" in seg
        assert seg["end"] > seg["start"]
        assert 0.0 <= seg["start"] <= 2.4
        assert 0.0 <= seg["end"] <= 2.4


def test_silero_vad_unknown_model_raises_value_error(unique_id):
    # Resolving an unknown ID fails before any ONNX session is opened.
    from apps.inference.vad.engines import LocalVADEngine

    engine = LocalVADEngine(ModelCatalog.from_seed(InferenceInfraConfig()))
    pcm = pcm16_silence(sample_rate=16000, duration_s=0.2)
    with pytest.raises(ValueError, match="unknown model"):
        engine.detect_segments(
            audio_bytes=pcm,
            api_model_id=f"unknown-{unique_id}",
            sample_rate_override=None,
            threshold_override=None,
        )

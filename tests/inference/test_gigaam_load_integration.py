"""GigaAM regression on the live CPU replica, including its real Qwen → GigaAM path.

A ready placement has completed _GigaAMAdapter.load and a transcription.
The isolated error cases below must fail before loading any weights.
"""

from __future__ import annotations

import pytest

from core.config.models import (
    GIGAAM_CODE_REVISION,
    InferenceInfraConfig,
)
from tests.fixtures.audio_bytes import minimal_wav_silence
from tests.inference.builders import STTClient, TTSClient

pytestmark = [
    pytest.mark.inference_cpu,
    pytest.mark.integration,
    pytest.mark.slow,
    pytest.mark.timeout(600),
]

GIGAAM_REPO_ID = "ai-sage/GigaAM-v3"
RU_SPEECH_TEXT = "Проверка распознавания русской речи."


async def test_gigaam_load_returns_transcribing_model(stt_client: STTClient):
    """The live replica must have warmed the pinned adapter, including transcribe()."""
    assert stt_client.stt.revision == GIGAAM_CODE_REVISION
    assert stt_client.stt.backend == "gigaam"
    assert stt_client.stt.hf_model_id == GIGAAM_REPO_ID


async def test_gigaam_transcribes_tts_russian_speech(stt_client: STTClient, tts_client: TTSClient):
    wav = await tts_client.synthesize(RU_SPEECH_TEXT)
    text = await stt_client.transcribe(wav)
    normalized = text.casefold()
    assert "проверка" in normalized
    assert "реч" in normalized


async def test_gigaam_transcribe_silence_returns_string(stt_client: STTClient):
    """Тишина — валидный вход: transcribe отдаёт строку без исключений."""
    text = await stt_client.transcribe(minimal_wav_silence())
    assert isinstance(text, str)


def test_gigaam_load_unknown_repo_raises():
    """Несуществующая HF-репа — ошибка наружу, без тихих фолбеков."""
    from apps.inference.stt.engines import _GigaAMAdapter

    adapter = _GigaAMAdapter(InferenceInfraConfig(), "cpu")
    with pytest.raises(ValueError, match="Unsupported GigaAM artifact"):
        adapter.load("definitely-not-a-repo/x-y-z-123", None)


def test_gigaam_load_cuda_device_without_cuda_raises(monkeypatch):
    """Запрошенный CUDA при её отсутствии — понятная ошибка до обращения к HF."""
    import torch

    from apps.inference.stt.engines import _GigaAMAdapter

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    adapter = _GigaAMAdapter(InferenceInfraConfig(), "cuda:0")
    with pytest.raises(RuntimeError, match="CUDA device is unavailable"):
        adapter.load(GIGAAM_REPO_ID, GIGAAM_CODE_REVISION)

"""Тесты универсальных streaming-адаптеров для STT/TTS/VAD.

Используем mock batch-клиенты из core.clients.{stt,tts,vad}_client
(не unittest.mock) для проверки контракта адаптеров.
"""

from __future__ import annotations

import pytest

from apps.voice.providers.streaming_adapters import (
    StreamingSTTProvider,
    StreamingVADProvider,
)
from core.clients.stt_client import BaseSTTClient, MockSTTClient, STTTranscriptionResult
from core.clients.tts_client import MockTTSClient
from core.clients.tts_streaming import BatchBackedTTSStreamer
from core.clients.vad_client import MockVADClient
from core.files.models import AudioTranscriptionStatus

# === StreamingSTTProvider ===


@pytest.mark.asyncio
async def test_streaming_stt_push_audio_accumulates(unique_id: str) -> None:
    provider = StreamingSTTProvider(stt_client=MockSTTClient(transcript_text="ок"))
    await provider.push_audio(b"frame1")
    await provider.push_audio(b"frame2")
    assert provider.has_buffered_audio() is True


@pytest.mark.asyncio
async def test_streaming_stt_flush_empty_returns_none(unique_id: str) -> None:
    provider = StreamingSTTProvider(stt_client=MockSTTClient(transcript_text="ок"))
    result = await provider.flush_buffer()
    assert result is None


@pytest.mark.asyncio
async def test_streaming_stt_flush_returns_transcription(unique_id: str) -> None:
    provider = StreamingSTTProvider(stt_client=MockSTTClient(transcript_text=f"text-{unique_id}"))
    await provider.push_audio(b"\x00" * 320)
    result = await provider.flush_buffer()
    assert result is not None
    assert result.text == f"text-{unique_id}"
    assert provider.has_buffered_audio() is False


@pytest.mark.asyncio
async def test_streaming_stt_flush_posts_wav_to_batch_client(unique_id: str) -> None:
    class CaptureSTT(BaseSTTClient):
        def __init__(self) -> None:
            self.calls: dict[str, object] = {}

        async def transcribe_audio(
            self,
            *,
            audio_bytes: bytes,
            file_name: str,
            content_type: str,
            language: str | None = None,
        ) -> STTTranscriptionResult:
            self.calls = {
                "file_name": file_name,
                "content_type": content_type,
                "is_wav": audio_bytes.startswith(b"RIFF"),
            }
            return STTTranscriptionResult(
                provider="capture",
                status=AudioTranscriptionStatus.DONE,
                text="ok",
                language=language,
            )

    cap = CaptureSTT()
    provider = StreamingSTTProvider(stt_client=cap)
    await provider.push_audio(b"\x00\x00" * 160)
    await provider.flush_buffer()
    assert cap.calls["file_name"] == "voice_segment.wav"
    assert cap.calls["content_type"] == "audio/wav"
    assert cap.calls["is_wav"] is True


@pytest.mark.asyncio
async def test_streaming_stt_reset_clears_buffer(unique_id: str) -> None:
    provider = StreamingSTTProvider(stt_client=MockSTTClient(transcript_text="ок"))
    await provider.push_audio(b"data")
    assert provider.has_buffered_audio()
    provider.reset()
    assert not provider.has_buffered_audio()


@pytest.mark.asyncio
async def test_streaming_stt_peek_returns_text_without_clearing_buffer(
    unique_id: str,
) -> None:
    """peek_transcript отдаёт результат и оставляет буфер для дальнейшего накопления."""
    provider = StreamingSTTProvider(
        stt_client=MockSTTClient(transcript_text=f"partial-{unique_id}")
    )
    await provider.push_audio(b"\x00\x00" * 16000)
    result = await provider.peek_transcript(min_buffer_bytes=8000)
    assert result is not None
    assert result.text == f"partial-{unique_id}"
    assert provider.has_buffered_audio()


@pytest.mark.asyncio
async def test_streaming_stt_peek_below_threshold_returns_none(unique_id: str) -> None:
    """При буфере короче min_buffer_bytes — None, batch-провайдер не дёргается."""
    provider = StreamingSTTProvider(
        stt_client=MockSTTClient(transcript_text="x")
    )
    await provider.push_audio(b"\x00\x00" * 100)
    result = await provider.peek_transcript(min_buffer_bytes=16000)
    assert result is None
    assert provider.has_buffered_audio()


@pytest.mark.asyncio
async def test_streaming_stt_peek_then_flush_returns_full_segment(
    unique_id: str,
) -> None:
    """После peek можно дописать ещё PCM и flush_buffer вернёт всё."""
    provider = StreamingSTTProvider(stt_client=MockSTTClient(transcript_text="full"))
    await provider.push_audio(b"\x00\x00" * 8000)
    peeked = await provider.peek_transcript(min_buffer_bytes=2000)
    assert peeked is not None
    await provider.push_audio(b"\x00\x00" * 8000)
    flushed = await provider.flush_buffer()
    assert flushed is not None
    assert flushed.text == "full"
    assert not provider.has_buffered_audio()


@pytest.mark.asyncio
async def test_tts_streamer_suppresses_silence_and_delivers_wav() -> None:
    streamer = BatchBackedTTSStreamer(
        tts_client=MockTTSClient(), sample_rate=8000, provider_name="mock", content_type="audio/wav"
    )
    assert await streamer.synthesize_chunk("  ") == b""
    audio = await streamer.synthesize_chunk("Привет мир")
    assert audio.startswith(b"RIFF") and audio[8:12] == b"WAVE" and len(audio) > 44


# === StreamingVADProvider ===
#
# MockVADClient.detect_speech_prob возвращает 1.0 для непустого PCM, 0.0 для
# пустого. Этого достаточно для проверки гистерезиса/сглаживания/pre-roll.


def _make_vad(
    *,
    min_speech_ms: int = 50,
    min_silence_ms: int = 100,
    prefix_padding_ms: int = 200,
) -> StreamingVADProvider:
    return StreamingVADProvider(
        vad_client=MockVADClient(),
        sample_rate=16000,
        activation_threshold=0.5,
        deactivation_threshold=0.35,
        min_speech_ms=min_speech_ms,
        min_silence_ms=min_silence_ms,
        prefix_padding_ms=prefix_padding_ms,
    )


@pytest.mark.asyncio
async def test_streaming_vad_silence_until_min_speech_confirmed(
    unique_id: str,
) -> None:
    """До накопления `min_speech_ms` непрерывной речи провайдер в SILENCE."""
    provider = _make_vad(min_speech_ms=100)
    frame_20ms = b"\x01\x00" * 320

    is_speech_1 = await provider.detect_speech(frame_20ms, 16000)
    assert is_speech_1 is False
    assert provider.state == "silence"

    is_speech_2 = await provider.detect_speech(frame_20ms, 16000)
    assert is_speech_2 is False
    assert provider.state == "silence"


@pytest.mark.asyncio
async def test_streaming_vad_transitions_to_speech_after_min_speech_ms(
    unique_id: str,
) -> None:
    """После ≥ `min_speech_ms` непрерывной речи провайдер переходит в SPEECH."""
    provider = _make_vad(min_speech_ms=50, min_silence_ms=100)
    frame_20ms = b"\x01\x00" * 320

    for _ in range(20):
        await provider.detect_speech(frame_20ms, 16000)

    assert provider.state == "speech"


@pytest.mark.asyncio
async def test_streaming_vad_holds_speech_until_min_silence_ms(
    unique_id: str,
) -> None:
    """SPEECH сохраняется, пока подряд не наберётся `min_silence_ms` тишины."""
    provider = _make_vad(min_speech_ms=50, min_silence_ms=200)
    speech_frame = b"\x01\x00" * 320
    silence_frame = b"\x00\x00" * 320

    for _ in range(20):
        await provider.detect_speech(speech_frame, 16000)
    assert provider.state == "speech"

    for _ in range(15):
        await provider.detect_speech(silence_frame, 16000)
    assert provider.state == "silence"


@pytest.mark.asyncio
async def test_streaming_vad_consume_preroll_returns_recent_pcm(
    unique_id: str,
) -> None:
    """consume_preroll отдаёт rolling-буфер последних `prefix_padding_ms` мс."""
    provider = _make_vad(prefix_padding_ms=200)
    frame_20ms = b"\x01\x00" * 320

    for _ in range(15):
        await provider.detect_speech(frame_20ms, 16000)

    preroll = provider.consume_preroll()
    expected_max = 16000 * 2 * 200 // 1000  # 6400 байт = 200 мс на 16 kHz
    assert len(preroll) <= expected_max
    assert len(preroll) > 0

    after = provider.consume_preroll()
    assert after == b"", "после первого consume rolling-буфер очищен"


@pytest.mark.asyncio
async def test_streaming_vad_reset_clears_state_and_buffer(
    unique_id: str,
) -> None:
    provider = _make_vad()
    frame_20ms = b"\x01\x00" * 320
    for _ in range(20):
        await provider.detect_speech(frame_20ms, 16000)
    assert provider.state == "speech"

    provider.reset_state()

    assert provider.state == "silence"
    assert provider.consume_preroll() == b""


@pytest.mark.asyncio
async def test_streaming_vad_raises_on_wrong_sample_rate(unique_id: str) -> None:
    provider = _make_vad()
    with pytest.raises(ValueError, match="sample_rate"):
        await provider.detect_speech(b"\x00\x00" * 320, 8000)


@pytest.mark.asyncio
async def test_streaming_vad_rejects_non_streaming_client(unique_id: str) -> None:
    """VAD-клиент без supports_streaming запрещён — невозможен real-time."""

    class _NonStreamingVAD:
        supports_streaming = False

        async def detect_segments(self, **_kwargs):  # noqa: D401
            return []

    with pytest.raises(ValueError, match="supports_streaming"):
        StreamingVADProvider(
            vad_client=_NonStreamingVAD(),  # pyright: ignore[reportArgumentType]
            sample_rate=16000,
        )


@pytest.mark.asyncio
async def test_vad_8khz_preserves_uplink_and_zero_threshold_silence() -> None:
    class WindowVAD(MockVADClient):
        async def detect_speech_prob(self, *, audio_bytes: bytes, sample_rate: int) -> float:
            assert sample_rate == 8000 and len(audio_bytes) == 512
            assert audio_bytes in (bytes(512), b"\x03\x00" * 256)
            return await super().detect_speech_prob(audio_bytes=audio_bytes, sample_rate=sample_rate)

    provider = StreamingVADProvider(
        vad_client=WindowVAD(), model_sample_rate=8000, activation_threshold=0, deactivation_threshold=0,
        min_speech_ms=32, min_silence_ms=32,
    )
    speech = b"\x02\x00\x04\x00" * 256
    assert not await provider.detect_speech(bytes(1024), 16000)
    assert not await provider.detect_speech(speech[:321], 16000)
    assert await provider.detect_speech(speech[321:], 16000)
    assert provider.consume_preroll() + speech[321:] == bytes(1024) + speech
    assert not await provider.detect_speech(bytes(1024), 16000)


@pytest.mark.asyncio
async def test_preview_and_final_share_one_request_only_for_identical_pcm():
    class RecordingClient(MockSTTClient):
        def __init__(self):
            super().__init__(transcript_text="один")
            self.requests = []

        async def transcribe_audio(self, **kwargs):
            self.requests.append(kwargs["audio_bytes"])
            return await super().transcribe_audio(**kwargs)

    client = RecordingClient()
    provider = StreamingSTTProvider(stt_client=client)
    await provider.push_audio(bytes(640))
    first = await provider.peek_transcript(min_buffer_bytes=640)
    assert first is not None
    assert await provider.peek_transcript(min_buffer_bytes=640) == first
    assert await provider.flush_buffer() == first
    assert await provider.flush_buffer() is None
    assert len(client.requests) == 1
    await provider.push_audio(bytes(640))
    assert await provider.peek_transcript(min_buffer_bytes=640) is not None
    await provider.push_audio(bytes(320))
    assert await provider.flush_buffer() is not None
    assert len(client.requests) == 3
    assert client.requests[0] == client.requests[1] != client.requests[2]

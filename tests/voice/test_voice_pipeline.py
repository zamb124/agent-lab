"""Интеграционные тесты голосового пайплайна.

Тестирует реальную цепочку: VoiceSession + VAD + STT + TTS + Chunker + Workers.
Внешние ML-модели заменены тестовыми реализациями (не mock.patch).

Тестовый VAD определяет речь по ненулевым байтам.
  - speech_frame = b'\\x01\\x00' * N  → VAD=True
  - silence_frame = b'\\x00\\x00' * N → VAD=False
"""

import asyncio

import pytest

from apps.voice.services.speak_worker import (
    enqueue_end_of_utterance,
    enqueue_speak,
    run_speak_worker,
)
from apps.voice.services.voice_barge_in import BargeInController
from apps.voice.services.voice_session import VoiceSession
from apps.voice.workers.stt_worker import run_stt_worker
from core.clients.voice_chunker import VoiceChunker
from core.config.models import VoiceBargeInSettings
from tests.voice.builders import FakeChannel, FakeTTSStreamer, MockSTTProvider, MockVADProvider

SPEECH_FRAME = b"\x01\x00" * 320  # ненулевые байты → VAD=True
SILENCE_FRAME = b"\x00\x00" * 320  # нулевые байты → VAD=False
SILENCE_THRESHOLD = 10  # количество тихих фреймов для flush


async def _feed_utterance(session: VoiceSession, *, speech_count: int = 3) -> None:
    """Подать речевые фреймы, затем тишину для триггера flush."""
    for _ in range(speech_count):
        await session.audio_in_queue.put(SPEECH_FRAME)
    for _ in range(SILENCE_THRESHOLD):
        await session.audio_in_queue.put(SILENCE_FRAME)


# ---------------------------------------------------------------------------
# STT-пайплайн
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.timeout(10)
async def test_stt_worker_produces_transcription(unique_id: str) -> None:
    """STT worker распознаёт речь и вызывает callback с текстом."""
    session = VoiceSession(session_id=f"sess-{unique_id}")
    vad = MockVADProvider()
    stt = MockSTTProvider(text="привет мир")

    done = asyncio.Event()
    transcribed: list[str] = []

    async def on_transcription(sess: VoiceSession, text: str, _lang: str | None) -> None:
        transcribed.append(text)
        done.set()

    worker_task = asyncio.create_task(
        run_stt_worker(session, vad, stt, on_final_transcription=on_transcription)
    )

    await _feed_utterance(session)

    # Ждём события транскрипции
    await asyncio.wait_for(done.wait(), timeout=5.0)

    worker_task.cancel()
    await asyncio.gather(worker_task, return_exceptions=True)

    assert transcribed == ["привет мир"]
    assert stt.call_count == 1


@pytest.mark.asyncio
@pytest.mark.timeout(10)
async def test_stt_worker_no_transcription_on_silence_only(unique_id: str) -> None:
    """STT worker не выдаёт транскрипцию если нет речевых фреймов."""
    session = VoiceSession(session_id=f"sess-{unique_id}")
    vad = MockVADProvider()  # нулевые байты → False
    stt = MockSTTProvider(text="не должно быть")

    transcribed: list[str] = []

    async def on_transcription(sess: VoiceSession, text: str, _lang: str | None) -> None:
        transcribed.append(text)

    worker_task = asyncio.create_task(
        run_stt_worker(session, vad, stt, on_final_transcription=on_transcription)
    )

    # Только тишина
    for _ in range(20):
        await session.audio_in_queue.put(SILENCE_FRAME)

    await asyncio.sleep(0.1)
    worker_task.cancel()
    await asyncio.gather(worker_task, return_exceptions=True)

    assert transcribed == []
    assert stt.call_count == 0


@pytest.mark.asyncio
@pytest.mark.timeout(15)
async def test_stt_worker_multiple_utterances(unique_id: str) -> None:
    """STT worker обрабатывает несколько фраз подряд."""
    session = VoiceSession(session_id=f"sess-{unique_id}")
    vad = MockVADProvider()
    stt = MockSTTProvider(text="слово")

    utterances: list[str] = []
    done = asyncio.Event()

    async def on_transcription(sess: VoiceSession, text: str, _lang: str | None) -> None:
        utterances.append(text)
        if len(utterances) >= 2:
            done.set()

    worker_task = asyncio.create_task(
        run_stt_worker(session, vad, stt, on_final_transcription=on_transcription)
    )

    await _feed_utterance(session)
    await _feed_utterance(session)

    await asyncio.wait_for(done.wait(), timeout=10.0)

    worker_task.cancel()
    await asyncio.gather(worker_task, return_exceptions=True)

    assert len(utterances) == 2
    assert stt.call_count == 2


# ---------------------------------------------------------------------------
# STT → TTS
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("phrase", ["Да", "Ответ без точки", "Длинная реплика. И ещё одно предложение."])
@pytest.mark.asyncio
@pytest.mark.timeout(10)
async def test_full_pipeline_stt_to_tts(unique_id: str, phrase: str) -> None:
    session = VoiceSession(session_id=f"sess-{unique_id}")
    vad = MockVADProvider()
    stt = MockSTTProvider(text=phrase)
    tts = FakeTTSStreamer()
    done = asyncio.Event()

    class Channel(FakeChannel):
        async def send_tts_state(self, state: str) -> None:
            assert session.is_tts_active == (state == "playing")
            await super().send_tts_state(state)
            if state == "stopped":
                done.set()

    channel = Channel()

    async def respond(sess: VoiceSession, text: str, _lang: str | None) -> None:
        await enqueue_speak(sess, text)
        await enqueue_end_of_utterance(sess)

    session.add_task(asyncio.create_task(run_stt_worker(session, vad, stt, on_final_transcription=respond)))
    session.add_task(asyncio.create_task(run_speak_worker(session, tts, channel=channel)))
    try:
        await _feed_utterance(session)
        await asyncio.wait_for(done.wait(), timeout=5)
        assert stt.call_count == 1 and " ".join(tts.calls) == phrase
        assert channel.tts_states == ["playing", "stopped"] and not session.is_tts_active
        assert channel.pcm_frames == [bytes([0x11] * 32)] * len(tts.calls)
        assert not channel.errors
    finally:
        await session.cancel()


# ---------------------------------------------------------------------------
# VoiceSession lifecycle
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.timeout(5)
async def test_voice_session_cancel_stops_workers(unique_id: str) -> None:
    """Отмена сессии прекращает работу всех воркеров."""
    session = VoiceSession(session_id=f"sess-{unique_id}")
    vad = MockVADProvider()
    stt = MockSTTProvider(text="test")

    stt_task = asyncio.create_task(run_stt_worker(session, vad, stt))
    session.add_task(stt_task)

    assert session.active

    await session.cancel()

    # После cancel задачи должны завершиться
    await asyncio.wait_for(
        asyncio.gather(stt_task, return_exceptions=True),
        timeout=3.0,
    )

    assert not session.active
    assert stt_task.done()


@pytest.mark.asyncio
@pytest.mark.timeout(5)
async def test_voice_session_bytes_accounting(unique_id: str) -> None:
    """VoiceSession правильно считает входящие кадры и их размер."""
    session = VoiceSession(session_id=f"sess-{unique_id}")

    assert await session.enqueue_pcm(bytes(1024)) == 1
    assert await session.enqueue_pcm(bytes(512)) == 2
    assert session.bytes_received == 1536

    await session.cancel()


# ---------------------------------------------------------------------------
# Barge-in + VoiceChunker
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.timeout(5)
async def test_barge_in_cancels_tts_when_user_speaks(unique_id: str) -> None:
    """BargeIn сбрасывает TTS active при обнаружении речи пользователя."""
    session = VoiceSession(session_id=f"sess-{unique_id}")
    barge_in = BargeInController(VoiceBargeInSettings(enabled=True, smart_turn_buffer_ms=300))

    session.mark_tts_active(True)
    assert session.is_tts_active

    # Речь 0.6 секунды при активном TTS — должно сработать barge-in
    triggered = barge_in.is_barge_in(
        vad_speech_seconds=0.6,
        stt_preview_text="",
        tts_is_active=session.is_tts_active,
    )

    assert triggered

    await barge_in.execute_barge_in(session)
    assert not session.is_tts_active

    await session.cancel()


def test_voice_chunker_real_sentences_split() -> None:
    """VoiceChunker правильно режет связный текст на предложения."""
    chunker = VoiceChunker(min_words=2, chunk_max_chars=200)

    result = chunker.feed("Первое предложение завершено. Второе тоже. А вот третье длиннее всего.")
    remainder = chunker.flush()
    all_chunks = result + remainder
    assert len(all_chunks) >= 2
    joined = " ".join(all_chunks)
    assert "Первое предложение завершено" in joined
    assert "Второе тоже" in joined


def test_voice_chunker_flush_returns_remainder() -> None:
    """flush() возвращает накопленный хвост без завершающей пунктуации."""
    chunker = VoiceChunker(min_words=2)
    chunks = chunker.feed("Без точки в конце")
    assert chunks == []

    remainder = chunker.flush()
    assert remainder == ["Без точки в конце"]


@pytest.mark.asyncio
@pytest.mark.timeout(5)
async def test_split_uplink_finalizes_once_and_bills_exact_pcm(unique_id):
    from apps.voice.services.voice_session import MicFinalizeRequest
    from core.config.models import VoiceQueueSettings
    from core.tracing.models import Span
    from core.tracing.tracer import get_tracer

    session = VoiceSession(
        session_id=unique_id, queue=VoiceQueueSettings(audio_in_size=2, synthesis_size=3)
    )
    assert session.audio_in_queue.maxsize == 2
    assert session.synthesis_queue.maxsize == 3
    stt = MockSTTProvider("Результат")
    completed = []

    async def on_final(*args):
        completed.append(args)

    async with get_tracer().resource_root_span(
        "voice.test", resource_type="voice", resource_id=unique_id,
    ) as span:
        session.add_task(asyncio.create_task(
            run_stt_worker(session, MockVADProvider(), stt, on_final_transcription=on_final)
        ))
        data = SPEECH_FRAME * 4 + SPEECH_FRAME[:160]
        try:
            await session.enqueue_pcm(data)
            for _ in range(2):
                req = MicFinalizeRequest(asyncio.get_running_loop().create_future())
                await session.enqueue_mic_finalize(req)
                await asyncio.wait_for(req.complete, 2)
            assert stt.call_count == 1
            assert completed == [(session, "Результат", None)]
            spans = await Span.list_for_trace_by_start_time_asc(format(span.get_span_context().trace_id, "032x"))
            usage, = [row for row in spans if row.event_type == "speech.stt"]
            assert usage.attributes["platform.stt.audio_seconds"] == len(data) / 32000
        finally:
            await session.cancel()


@pytest.mark.asyncio
async def test_buffer_limit_stops_before_inference(unique_id):
    from apps.voice.workers.stt_worker import PCM_BYTES_PER_SECOND

    session = VoiceSession(session_id=unique_id)
    stt = MockSTTProvider("unused")
    channel = FakeChannel()
    # Exercise the four-minute boundary without pre-filling a bounded queue.
    await session.audio_in_queue.put(SPEECH_FRAME * (240 * PCM_BYTES_PER_SECOND // len(SPEECH_FRAME)))
    await session.audio_in_queue.put(SPEECH_FRAME)
    with pytest.raises(ValueError, match="microphone buffer"):
        await asyncio.wait_for(run_stt_worker(session, MockVADProvider(), stt, channel=channel), 1)
    assert not stt.has_buffered_audio() and stt.call_count == 0
    assert [code for code, _ in channel.errors] == ["voice/stt/utterance_too_long"]
    await session.cancel()


@pytest.mark.asyncio
async def test_vad_failure_ends_turn_without_fallback(unique_id):
    class DisconnectedVAD(MockVADProvider):
        calls = 0

        async def detect_speech(self, audio_pcm: bytes, sample_rate: int) -> bool:
            self.calls += 1
            raise ConnectionError("lost Router connection")

    session = VoiceSession(session_id=unique_id)
    stt = MockSTTProvider("unused")
    vad = DisconnectedVAD()
    channel = FakeChannel()
    await session.enqueue_pcm(SPEECH_FRAME * 2)
    with pytest.raises(ConnectionError):
        await asyncio.wait_for(run_stt_worker(session, vad, stt, channel=channel), 1)
    assert vad.calls == 1
    assert stt.call_count == 0 and not stt.has_buffered_audio()
    assert [code for code, _ in channel.errors] == ["voice/vad/unavailable"]
    await session.cancel()

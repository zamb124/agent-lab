"""Текст, звук, порядок событий и прерывание потокового синтеза."""

from __future__ import annotations

import asyncio

import pytest

from apps.voice.services.speak_worker import (
    enqueue_end_of_utterance,
    enqueue_speak,
    run_speak_worker,
)
from apps.voice.services.voice_session import VoiceSession
from core.config.models import VoiceBargeInSettings
from tests.voice.builders import FakeChannel, FakeTTSStreamer


async def _spawn_worker(
    session: VoiceSession, streamer: FakeTTSStreamer, channel: FakeChannel
) -> asyncio.Task[None]:
    """Запустить speak-worker и прицепить его к session для cancel()."""
    task = asyncio.create_task(
        run_speak_worker(session, streamer, channel=channel)
    )
    session.add_task(task)
    return task


async def _shutdown(
    session: VoiceSession, task: asyncio.Task[None], *, timeout: float = 2.0
) -> None:
    await session.cancel()
    try:
        await asyncio.wait_for(task, timeout=timeout)
    except (asyncio.CancelledError, asyncio.TimeoutError):
        pass


@pytest.mark.asyncio
async def test_speak_worker_emits_pcm_after_sentence_boundary(
    unique_id: str,
) -> None:
    session = VoiceSession(session_id=f"sess-{unique_id}")
    streamer = FakeTTSStreamer(bytes_per_call=16)
    channel = FakeChannel()

    worker = await _spawn_worker(session, streamer, channel)

    await enqueue_speak(session, "Привет мир это тест.")
    await asyncio.sleep(0.05)

    assert len(channel.pcm_frames) >= 1
    assert channel.tts_states[:1] == ["playing"]
    assert any("Привет" in text for text in streamer.calls)

    await _shutdown(session, worker)


@pytest.mark.asyncio
async def test_speak_worker_end_of_utterance_flushes_chunker(
    unique_id: str,
) -> None:
    session = VoiceSession(session_id=f"sess-{unique_id}")
    streamer = FakeTTSStreamer(bytes_per_call=8)
    channel = FakeChannel()

    worker = await _spawn_worker(session, streamer, channel)

    await enqueue_speak(session, "Недописанная фраза без точки")
    await enqueue_end_of_utterance(session)
    await asyncio.sleep(0.05)

    assert any(
        "Недописанная" in text for text in streamer.calls
    ), "Конец фразы должен вызвать TTS на остатке буфера."
    assert "stopped" in channel.tts_states

    await _shutdown(session, worker)


@pytest.mark.asyncio
async def test_speak_worker_end_of_utterance_without_text_just_stops(
    unique_id: str,
) -> None:
    session = VoiceSession(session_id=f"sess-{unique_id}")
    streamer = FakeTTSStreamer()
    channel = FakeChannel()

    worker = await _spawn_worker(session, streamer, channel)

    await enqueue_end_of_utterance(session)
    await asyncio.sleep(0.05)

    assert streamer.calls == []
    assert channel.tts_states == []

    await _shutdown(session, worker)


@pytest.mark.asyncio
async def test_speak_worker_ignores_empty_payload(
    unique_id: str,
) -> None:
    session = VoiceSession(session_id=f"sess-{unique_id}")
    streamer = FakeTTSStreamer()
    channel = FakeChannel()

    worker = await _spawn_worker(session, streamer, channel)

    await enqueue_speak(session, "")
    await asyncio.sleep(0.05)

    assert streamer.calls == []
    assert channel.pcm_frames == []

    await _shutdown(session, worker)


@pytest.mark.asyncio
async def test_interrupt_drains_queued_text_and_end_marker(unique_id: str) -> None:
    session = VoiceSession(session_id=unique_id)
    await enqueue_speak(session, "скоро тебя отменят.")
    await enqueue_end_of_utterance(session)
    assert session.interrupt_synthesis() == 2
    assert session.synthesis_queue.empty()


@pytest.mark.parametrize("stop", ["barge_in", "stop_playback"])
@pytest.mark.parametrize("flush", [True, False])
async def test_late_audio_after_interrupt_never_reaches_next_turn(unique_id, stop, flush):
    from apps.voice.services.voice_barge_in import BargeInController
    from apps.voice.workers.ws_receiver import _handle_stop_playback

    started, cancelled, delivered = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class Streamer(FakeTTSStreamer):
        async def synthesize_chunk(self, text):
            self.calls.append(text)
            if len(self.calls) == 1:
                started.set()
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    cancelled.set()
                    return b"late audio"
            return b"new audio"

    class Channel(FakeChannel):
        async def send_tts_state(self, state):
            await super().send_tts_state(state)
            if self.tts_states.count("stopped") == 2:
                delivered.set()

    session = VoiceSession(session_id=unique_id)
    channel, streamer = Channel(), Streamer()
    worker = await _spawn_worker(session, streamer, channel)
    try:
        await enqueue_speak(session, "Остаток" if flush else "Первая длинная фраза. Лишний хвост")
        if flush:
            await enqueue_end_of_utterance(session)
        await asyncio.wait_for(started.wait(), 2)
        await enqueue_speak(session, "Эта часть тоже отменена.")
        if stop == "barge_in":
            await BargeInController(VoiceBargeInSettings(enabled=True)).execute_barge_in(session, channel=channel)
        else:
            await _handle_stop_playback(session=session, channel=channel)
        await asyncio.wait_for(cancelled.wait(), 2)
        await enqueue_speak(session, "__EOU__")
        await enqueue_end_of_utterance(session)
        await asyncio.wait_for(delivered.wait(), 2)
        assert streamer.calls == ["Остаток" if flush else "Первая длинная фраза.", "__EOU__"]
        assert channel.tts_states == ["playing", "stopped", "playing", "stopped"]
        assert channel.pcm_frames == [b"new audio"]
        assert not channel.errors
    finally:
        await _shutdown(session, worker)

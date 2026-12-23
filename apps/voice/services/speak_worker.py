"""Потоковое озвучивание текста Voice. Конец фразы передаётся отдельно от текста."""

from __future__ import annotations

import time

from apps.voice.services.voice_client_channel import VoiceSynthesisChannel
from apps.voice.services.voice_session import VoiceSession
from core.billing.service import COST_ORIGIN_PLATFORM
from core.billing.speech_usage import record_tts_usage_span, require_speech_billing_subjects
from core.clients.tts_streaming import BaseTTSStreamer
from core.clients.voice_logging import log_voice_tts_response
from core.logging import get_logger

logger = get_logger(__name__)

async def run_speak_worker(
    session: VoiceSession,
    tts_streamer: BaseTTSStreamer,
    *,
    channel: VoiceSynthesisChannel,
) -> None:
    """Читать ``synthesis_queue`` и отправлять клиенту PCM через ``channel``.

    Кроме аудио — публикует события ``tts_state`` (``playing`` / ``stopped``),
    чтобы клиент мог согласованно показывать состояние и детектировать
    barge-in на своей стороне.
    """
    chunker = tts_streamer.create_chunker()
    utterance_started_at: float | None = None
    ttfa_logged = False
    utterance_chars = 0

    generation = session.synthesis_generation
    while session.active:
        current, text_piece = await session.synthesis_queue.get()
        if current != session.synthesis_generation:
            continue
        if generation != current:
            chunker.reset()
            generation = current
            utterance_started_at = None
            ttfa_logged = False
            utterance_chars = 0

        if text_piece is not None:
            utterance_chars += len(text_piece)
            await _announce_tts_started(session=session, channel=channel)
            if utterance_started_at is None:
                utterance_started_at = time.perf_counter()
            pieces = chunker.feed(text_piece)
        else:
            pieces = chunker.flush()

        try:
            for speakable in pieces:
                if not session.active or generation != session.synthesis_generation:
                    break
                audio = await session.synthesize(tts_streamer, speakable, generation)
                if not audio:
                    continue
                if not ttfa_logged and utterance_started_at is not None:
                    ttfa_ms = (time.perf_counter() - utterance_started_at) * 1000.0
                    log_voice_tts_response(
                        provider=tts_streamer.provider,
                        duration_ms=ttfa_ms,
                        text_length=len(speakable),
                        audio_bytes=len(audio),
                        ttfa_ms=ttfa_ms,
                    )
                    ttfa_logged = True
                await channel.send_pcm(audio)
        except Exception as exc:
            if generation != session.synthesis_generation:
                continue
            logger.exception("voice.speak_worker.synthesis_failed", session_id=session.session_id)
            await channel.send_error(
                code="voice/speak/flush_failed" if text_piece is None else "voice/speak/synthesis_failed",
                detail=str(exc),
            )
        if text_piece is None and generation == session.synthesis_generation:
            await _announce_tts_stopped(session=session, channel=channel)
            if utterance_chars:
                await _record_session_tts(
                    session=session, provider=tts_streamer.provider, char_count=utterance_chars,
                )
            utterance_chars = 0
            utterance_started_at = None
            ttfa_logged = False


async def _record_session_tts(
    *,
    session: VoiceSession,
    provider: str,
    char_count: int,
) -> None:
    user, company = require_speech_billing_subjects()
    await record_tts_usage_span(
        user=user,
        company=company,
        provider=provider,
        char_count=char_count,
        cost_origin=COST_ORIGIN_PLATFORM,
        extra_attributes={
            "endpoint": "voice.session",
            "session_id": session.session_id,
        },
    )


async def _announce_tts_started(
    *, session: VoiceSession, channel: VoiceSynthesisChannel
) -> None:
    if session.is_tts_active:
        return
    session.mark_tts_active(True)
    await channel.send_tts_state("playing")


async def _announce_tts_stopped(
    *, session: VoiceSession, channel: VoiceSynthesisChannel
) -> None:
    if not session.is_tts_active:
        return
    session.mark_tts_active(False)
    await channel.send_tts_state("stopped")


async def enqueue_speak(session: VoiceSession, text: str) -> None:
    """Публичный helper: положить текст в ``synthesis_queue``."""
    if text == "":
        return
    await session.synthesis_queue.put((session.synthesis_generation, text))


async def enqueue_end_of_utterance(session: VoiceSession) -> None:
    """Публичный helper: завершить текущее высказывание (flush чанкера)."""
    await session.synthesis_queue.put((session.synthesis_generation, None))


__all__ = ["run_speak_worker", "enqueue_speak", "enqueue_end_of_utterance"]

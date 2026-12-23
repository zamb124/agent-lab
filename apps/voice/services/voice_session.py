"""Управление жизненным циклом голосовой сессии."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from core.clients.tts_streaming import BaseTTSStreamer
from core.config.models import VoiceQueueSettings
from core.logging import get_logger
from core.utils.background import run_with_log_context

logger = get_logger(__name__)



@dataclass(slots=True)
class MicFinalizeRequest:
    """Помещается в ``audio_in_queue`` по WS-команде ``end_recording``.

    После синхронного flush очередной фразы (если VAD считает сегмент открытым)
    stt_worker сигнализирует ``complete``: ws_receiver может дождаться и ответить
    клиенту текстом ``finalize_done`` до закрытия сокета.
    """

    complete: asyncio.Future[None]


MicAudioInItem = bytes | MicFinalizeRequest

UPLINK_SAMPLE_RATE = 16000
PCM_BYTES_PER_SECOND = UPLINK_SAMPLE_RATE * 2
PCM_FRAME_BYTES = PCM_BYTES_PER_SECOND // 50  # 20 ms mono s16le


class VoiceSession:
    """Одна голосовая сессия клиента.

    Содержит очереди для асинхронного обмена аудио и текстом
    между воркерами обработки.
    """

    def __init__(
        self,
        *,
        session_id: str,
        queue: VoiceQueueSettings | None = None,
    ) -> None:
        self.session_id: str = session_id
        queue = queue or VoiceQueueSettings()

        self.audio_in_queue: asyncio.Queue[MicAudioInItem] = asyncio.Queue(
            maxsize=queue.audio_in_size
        )
        self.synthesis_queue: asyncio.Queue[tuple[int, str | None]] = asyncio.Queue(maxsize=queue.synthesis_size)
        self.synthesis_generation: int = 0
        self._synthesis: asyncio.Task[bytes] | None = None

        self._active: bool = True
        self._tasks: list[asyncio.Task[None]] = []
        self._bytes_received: int = 0
        self._pcm_chunk_count: int = 0
        self._is_tts_active: bool = False

    def mark_tts_active(self, active: bool) -> None:
        """Отметить, что TTS в данный момент активен (для AEC VAD)."""
        self._is_tts_active = active

    @property
    def is_tts_active(self) -> bool:
        return self._is_tts_active

    async def enqueue_pcm(self, pcm: bytes) -> int:
        """Учесть один бинарный PCM-кадр uplink; возвращает порядковый номер chunk."""
        if not pcm:
            raise ValueError("Expected a non-empty microphone frame")
        for offset in range(0, len(pcm), PCM_FRAME_BYTES):
            await self.audio_in_queue.put(pcm[offset : offset + PCM_FRAME_BYTES])
        self._bytes_received += len(pcm)
        self._pcm_chunk_count += 1
        return self._pcm_chunk_count

    @property
    def bytes_received(self) -> int:
        return self._bytes_received

    def add_task(self, task: asyncio.Task[None]) -> None:
        self._tasks.append(task)

    async def enqueue_mic_finalize(self, req: MicFinalizeRequest) -> None:
        """Поставить в очередь обработки uplink запрос на немедленный flush STT-буфера."""
        if req.complete.done():
            raise ValueError("MicFinalizeRequest.complete is already finished.")
        if not self._active:
            req.complete.set_exception(
                RuntimeError("VoiceSession: сессия уже не активна.")
            )
            return
        await self.audio_in_queue.put(req)

    async def cancel(self) -> None:
        """Остановить все воркеры сессии."""
        self._active = False
        _ = self.interrupt_synthesis()
        for task in self._tasks:
            if not task.done():
                _ = task.cancel()
        if self._tasks:
            _ = await asyncio.gather(*self._tasks, return_exceptions=True)
            self._tasks.clear()
        while not self.audio_in_queue.empty():
            item = self.audio_in_queue.get_nowait()
            if isinstance(item, MicFinalizeRequest):
                _ = item.complete.cancel()
        logger.info("voice.session.cancelled", session_id=self.session_id)

    def interrupt_synthesis(self) -> int:
        """Invalidate queued text, the worker's partial sentence and any late audio."""
        self.synthesis_generation += 1
        if self._synthesis is not None:
            _ = self._synthesis.cancel()
        removed = self.synthesis_queue.qsize()
        while not self.synthesis_queue.empty():
            _ = self.synthesis_queue.get_nowait()
        return removed

    async def synthesize(
        self, streamer: BaseTTSStreamer, text: str, generation: int
    ) -> bytes:
        if not self.active or generation != self.synthesis_generation:
            return b""
        task = run_with_log_context(
            streamer.synthesize_chunk(text), name="voice.synthesize", background_kind="voice_session"
        )
        self._synthesis = task
        try:
            audio = await task
            return audio if self.active and generation == self.synthesis_generation else b""
        except asyncio.CancelledError:
            worker = asyncio.current_task()
            if generation == self.synthesis_generation or (worker and worker.cancelling()):
                raise
            return b""
        finally:
            self._synthesis = None

    @property
    def active(self) -> bool:
        return self._active


__all__ = [
    "MicAudioInItem",
    "MicFinalizeRequest",
    "VoiceSession",
]

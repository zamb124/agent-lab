"""Barge-in controller — обработка пользовательских прерываний."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from apps.voice.providers.base import BaseSTTProvider, BaseVADProvider
from apps.voice.services.voice_transport_interrupt import (
    VoiceTransportInterruptKind,
    execute_voice_transport_interrupt,
)
from core.config.models import VoiceBargeInSettings

if TYPE_CHECKING:
    from apps.voice.services.voice_client_channel import VoiceClientChannel
    from apps.voice.services.voice_session import VoiceSession


class BargeInController:
    """Каскад детекции прерываний: VAD-уровень → SmartTurn."""

    def __init__(self, settings: VoiceBargeInSettings) -> None:
        self._settings: VoiceBargeInSettings = settings
        self._last_barge_in_ts: float = 0

    def is_barge_in(
        self,
        *,
        vad_speech_seconds: float,
        stt_preview_text: str,
        tts_is_active: bool,
    ) -> bool:
        """Определить, является ли речь прерыванием (barge-in)."""
        if not self._settings.enabled:
            return False

        now = time.monotonic()
        if (now - self._last_barge_in_ts) * 1000 < self._settings.cooldown_ms:
            return False

        if vad_speech_seconds < 0.3:
            return False

        if not tts_is_active:
            return False

        words_lower = stt_preview_text.lower()
        for word in self._settings.smart_turn_command_words:
            if word in words_lower:
                return True

        if vad_speech_seconds >= self._settings.smart_turn_buffer_ms / 1000:
            return True

        return False

    def mark_barge_in_executed(self) -> None:
        """Обновить время последнего barge-in (cooldown в `is_barge_in`)."""
        self._last_barge_in_ts = time.monotonic()

    async def execute_barge_in(
        self,
        session: VoiceSession,
        *,
        stt_provider: BaseSTTProvider | None = None,
        vad_provider: BaseVADProvider | None = None,
        channel: VoiceClientChannel | None = None,
        language: str | None = None,
        peek_min_buffer_bytes: int | None = None,
    ) -> None:
        """Остановить TTS, очистить очередь синтеза и
        сбросить внутреннее состояние STT/VAD-провайдеров.

        Сброс STT/VAD обязателен: накопленный к моменту прерывания PCM —
        это аудио уходящего ответа TTS, а не следующая фраза пользователя;
        флэш этого буфера в финальный transcript даёт «чужие» слова.
        Перед сбросом — один ``peek_transcript`` и при непустом тексте
        `transcript` на клиент (`voice_transport_interrupt`).
        """
        await execute_voice_transport_interrupt(
            session=session,
            kind=VoiceTransportInterruptKind.BARGE_IN,
            reset_stt_vad=True,
            channel=channel,
            stt_provider=stt_provider,
            vad_provider=vad_provider,
            language=language,
            peek_min_buffer_bytes=peek_min_buffer_bytes,
            on_barge_in_timestamp=self.mark_barge_in_executed,
        )

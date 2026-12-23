"""Потоковые адаптеры распознавания и детекции речи для сеанса Voice."""

from __future__ import annotations

import asyncio
import struct
from typing import override

from apps.voice.providers.base import (
    BaseSTTProvider,
    BaseVADProvider,
)
from core.clients.stt_client import BaseSTTClient, STTTranscriptionResult
from core.clients.vad_client import BaseVADClient
from core.files.media.pcm_to_wav import pcm_s16le_mono_to_wav
from core.logging import get_logger
from core.types import JsonObject

logger = get_logger(__name__)


class StreamingSTTProvider(BaseSTTProvider):
    """Streaming STT через любой `BaseSTTClient`.

    Аккумулирует PCM-фреймы в буфере (`push_audio`); при `flush_buffer`
    упаковывает накопленное в WAV (mono s16le) и отправляет в batch-клиент.
    Сырой `audio/pcm` без заголовков Cloud.ru Whisper и ряд других эндпоинтов не принимают (`Format not recognised`).
    """

    def __init__(
        self,
        *,
        stt_client: BaseSTTClient,
        sample_rate: int = 16000,
        language: str | None = None,
    ) -> None:
        if sample_rate <= 0:
            raise ValueError("StreamingSTTProvider: sample_rate must be > 0.")
        self._stt_client: BaseSTTClient = stt_client
        self._sample_rate: int = sample_rate
        self._language: str | None = language
        self._audio_buffer: bytearray = bytearray()
        self._preview: STTTranscriptionResult | None = None

    @override
    async def init(self, config: JsonObject | None = None) -> None:
        _ = config
        return None

    @override
    async def push_audio(self, chunk: bytes) -> None:
        if not chunk:
            return
        self._preview = None
        self._audio_buffer.extend(chunk)

    @override
    async def flush_buffer(self) -> STTTranscriptionResult | None:
        if not self._audio_buffer:
            return None
        if self._preview is not None:
            result = self._preview
            self.reset()
            return result
        return await self._transcribe(partial=False)

    @override
    async def peek_transcript(
        self, *, min_buffer_bytes: int = 16000
    ) -> STTTranscriptionResult | None:
        """Прочитать текущий буфер без его сброса (chunked-batch partial).

        Используется `stt_worker` для периодической отправки промежуточных
        транскриптов (`final=False`) во время открытого VAD-окна. В отличие
        от ``flush_buffer`` буфер не очищается — продолжаем накапливать тот
        же самый сегмент, и финальный ``flush_buffer`` после паузы вернёт
        полный текст.

        ``min_buffer_bytes`` по умолчанию = 16000 байт = 0.5 s @ 16 kHz s16le mono.
        Если PCM меньше — возвращает ``None`` (батч-провайдеры на коротких
        фрагментах часто отдают пустую строку).
        """
        if min_buffer_bytes <= 0:
            raise ValueError(
                "StreamingSTTProvider.peek_transcript: min_buffer_bytes must be > 0"
            )
        if len(self._audio_buffer) < min_buffer_bytes:
            return None
        if self._preview is None:
            self._preview = await self._transcribe(partial=True)
        return self._preview

    async def _transcribe(self, *, partial: bool) -> STTTranscriptionResult:
        pcm = bytes(self._audio_buffer)
        if not partial:
            self.reset()
        wav = pcm_s16le_mono_to_wav(pcm, sample_rate=self._sample_rate)
        return await self._stt_client.transcribe_audio(
            audio_bytes=wav,
            file_name="voice_segment_partial.wav" if partial else "voice_segment.wav",
            content_type="audio/wav",
            language=self._language,
        )

    @override
    def reset(self) -> None:
        self._preview = None
        self._audio_buffer = bytearray()

    def has_buffered_audio(self) -> bool:
        return len(self._audio_buffer) > 0


class StreamingVADProvider(BaseVADProvider):
    """Streaming VAD по канону LiveKit/Pipecat поверх ``BaseVADClient``.

    Архитектура (`https://docs.livekit.io/agents/build/turns/vad`):

    1. Клиент шлёт PCM произвольной длины (типично 20 ms = 320 сэмплов на
       16 kHz). Провайдер копит во внутреннем буфере и режет на
       **фиксированные** chunks ровно по 512 сэмплов на 16 kHz / 256 на
       8 kHz — silero-vad v5 принимает только такие размеры
       (`https://github.com/snakers4/silero-vad/wiki/FAQ`).
    2. На каждом 32 ms-чанке вызывается ``vad_client.detect_speech_prob``
       — **без** сброса state модели между вызовами; state хранит
       контекст голосовой сессии, без которого короткие чанки неотличимы
       от шума.
    3. Решение state (`SILENCE` ↔ `SPEECH`) обновляется через гистерезис
       и сглаживание длительности:
       * SILENCE → SPEECH: prob ≥ ``activation_threshold`` непрерывно
         в течение ``min_speech_ms`` (защита от ложных стартов на
         щелчках).
       * SPEECH → SILENCE: prob < ``deactivation_threshold`` непрерывно
         в течение ``min_silence_ms`` (граница конца фразы).
    4. Pre-roll buffer ``prefix_padding_ms`` — rolling-окно последних N мс
       PCM. При переходе SILENCE → SPEECH ``stt_worker`` вызывает
       ``consume_preroll()`` и пушит pre-roll в STT, чтобы не потерять
       первый звук слова.

    Потоковый VAD использует выделенную сессию Router на время разговора.
    """

    def __init__(
        self,
        *,
        vad_client: BaseVADClient,
        sample_rate: int = 16000,
        model_sample_rate: int | None = None,
        activation_threshold: float = 0.5,
        deactivation_threshold: float = 0.35,
        min_speech_ms: int = 50,
        min_silence_ms: int = 550,
        prefix_padding_ms: int = 500,
    ) -> None:
        if sample_rate not in (8000, 16000):
            raise ValueError(
                "StreamingVADProvider: sample_rate must be 8000 or 16000."
            )
        if model_sample_rate is None:
            model_sample_rate = sample_rate
        if model_sample_rate != sample_rate and (sample_rate, model_sample_rate) != (16000, 8000):
            raise ValueError("Unsupported VAD sample rate conversion")
        self._model_sample_rate: int = model_sample_rate
        if not vad_client.supports_streaming:
            raise ValueError(
                f"StreamingVADProvider: vad_client {type(vad_client).__name__} "
                + "does not support streaming (supports_streaming=False); use "
                + "inference or mock."
            )
        if not 0.0 <= activation_threshold <= 1.0:
            raise ValueError("activation_threshold must be in [0.0, 1.0].")
        if not 0.0 <= deactivation_threshold <= 1.0:
            raise ValueError("deactivation_threshold must be in [0.0, 1.0].")
        if deactivation_threshold > activation_threshold:
            raise ValueError(
                "deactivation_threshold must be ≤ activation_threshold (hysteresis)."
            )
        if min_speech_ms < 0:
            raise ValueError("min_speech_ms must be ≥ 0.")
        if min_silence_ms < 0:
            raise ValueError("min_silence_ms must be ≥ 0.")
        if prefix_padding_ms < 0:
            raise ValueError("prefix_padding_ms must be ≥ 0.")

        self._vad_client: BaseVADClient = vad_client
        self._sample_rate: int = sample_rate
        self._activation_threshold: float = activation_threshold
        self._deactivation_threshold: float = deactivation_threshold
        self._min_speech_ms: int = min_speech_ms
        self._min_silence_ms: int = min_silence_ms

        self._chunk_samples: int = 512 if sample_rate == 16000 else 256
        self._chunk_bytes: int = self._chunk_samples * 2
        self._chunk_duration_ms: int = self._chunk_samples * 1000 // sample_rate

        self._preroll_max_bytes: int = sample_rate * 2 * prefix_padding_ms // 1000

        self._chunk_buffer: bytearray = bytearray()
        self._preroll_buffer: bytearray = bytearray()
        self._lock: asyncio.Lock = asyncio.Lock()

        self._state: str = "silence"
        self._pending_speech_ms: int = 0
        self._pending_silence_ms: int = 0

    @override
    async def detect_speech(self, audio_pcm: bytes, sample_rate: int) -> bool:
        if sample_rate != self._sample_rate:
            raise ValueError(
                f"StreamingVADProvider: expected sample_rate={self._sample_rate}, got {sample_rate}."
            )

        async with self._lock:
            self._chunk_buffer.extend(audio_pcm)
            while len(self._chunk_buffer) >= self._chunk_bytes:
                chunk = bytes(self._chunk_buffer[: self._chunk_bytes])
                del self._chunk_buffer[: self._chunk_bytes]
                if self._model_sample_rate != self._sample_rate:
                    # Reduce a complete 32 ms window only. STT and pre-roll retain the original 16 kHz PCM.
                    chunk = struct.pack("<256h", *((a + b) // 2 for a, b in struct.iter_unpack("<hh", chunk)))
                prob = await self._vad_client.detect_speech_prob(
                    audio_bytes=chunk,
                    sample_rate=self._model_sample_rate,
                )
                self._update_state(prob)

            # The worker passes the triggering frame to STT itself. Only keep earlier silence.
            if self._state == "speech":
                return True
            if self._preroll_max_bytes:
                self._preroll_buffer.extend(audio_pcm)
                excess = len(self._preroll_buffer) - self._preroll_max_bytes
                if excess > 0:
                    del self._preroll_buffer[:excess]
            return False

    def _update_state(self, prob: float) -> None:
        if self._state == "silence":
            # A zero threshold accepts any nonzero probability. Exact silence must still end the turn.
            if prob > 0 and prob >= self._activation_threshold:
                self._pending_speech_ms += self._chunk_duration_ms
                self._pending_silence_ms = 0
                if self._pending_speech_ms >= self._min_speech_ms:
                    self._state = "speech"
                    self._pending_speech_ms = 0
            else:
                self._pending_speech_ms = 0
            return

        if prob == 0 or prob < self._deactivation_threshold:
            self._pending_silence_ms += self._chunk_duration_ms
            self._pending_speech_ms = 0
            if self._pending_silence_ms >= self._min_silence_ms:
                self._state = "silence"
                self._pending_silence_ms = 0
        else:
            self._pending_silence_ms = 0

    @override
    def consume_preroll(self) -> bytes:
        """Забрать накопленный pre-roll PCM (rolling последние ``prefix_padding_ms``).

        Используется ``stt_worker`` ровно один раз на переходе
        SILENCE → SPEECH: то, что лежало в rolling-буфере до старта VAD,
        пушим в ``stt_provider.push_audio`` перед текущим фреймом.
        """
        out = bytes(self._preroll_buffer)
        self._preroll_buffer = bytearray()
        return out

    @property
    def state(self) -> str:
        return self._state

    @override
    async def close(self) -> None:
        await self._vad_client.close()

    @override
    def reset_state(self) -> None:
        self._chunk_buffer = bytearray()
        self._preroll_buffer = bytearray()
        self._state = "silence"
        self._pending_speech_ms = 0
        self._pending_silence_ms = 0
        self._vad_client.reset_streaming_state()


__all__ = [
    "StreamingSTTProvider",
    "StreamingVADProvider",
]

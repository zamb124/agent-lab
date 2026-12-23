"""Чанкинг текста для TTS — общий утилитарный класс платформы.

Разбивает поток текста на куски, пригодные для потокового синтеза речи:

1. При встрече терминального знака (``.``, ``?``, ``!``, ``;``) — чанк готов.
2. Если буфер превысил ``chunk_max_chars`` — режем по ближайшей запятой.
3. Микрочанки (< ``min_words`` слов) — копятся дальше, чтобы не портить
   интонацию синтезированной речи.

Используется streaming-TTS-клиентами (`core.clients.tts_streaming`) и
speak-воркером voice-сессии (`apps/voice/services/speak_worker.py`).

``flush()`` отдаёт остаток списком сегментов длиной не больше ``chunk_max_chars``,
чтобы TTS-бэкенды не получали один огромный ``input``.
"""

from __future__ import annotations


class VoiceChunker:
    """Интеллектуальное разделение текста для TTS."""

    def __init__(
        self,
        *,
        chunk_max_chars: int = 100,
        min_words: int = 3,
    ) -> None:
        if chunk_max_chars <= 0:
            raise ValueError("VoiceChunker: chunk_max_chars must be > 0.")
        if min_words <= 0:
            raise ValueError("VoiceChunker: min_words must be > 0.")
        self._chunk_max_chars: int = chunk_max_chars
        self._min_words: int = min_words
        self._buffer: str = ""

    def reset(self) -> None:
        """Отбросить незавершённую фразу при прерывании."""
        self._buffer = ""

    def feed(self, text: str) -> list[str]:
        """Добавить текст и вернуть готовые чанки."""
        self._buffer += text
        chunks: list[str] = []

        while self._buffer:
            chunk, remainder = self._extract_chunk()
            if chunk is None:
                break
            if chunk:
                chunks.append(chunk)
            self._buffer = remainder or ""

        return chunks

    def _extract_chunk(self) -> tuple[str | None, str]:
        """Извлечь один законченный чанк из буфера."""
        buf = self._buffer

        best_pos = -1
        for sep in (".", "?", "!", ";"):
            pos = buf.find(sep, 0, self._chunk_max_chars)
            if pos > 0 and (best_pos == -1 or pos < best_pos):
                best_pos = pos

        if best_pos > 0:
            chunk = buf[: best_pos + 1].strip()
            remainder = buf[best_pos + 1:]
            if self._words_in(chunk) >= self._min_words or len(self._buffer) > self._chunk_max_chars:
                return chunk, remainder

        if len(buf) > self._chunk_max_chars:
            end = self._chunk_max_chars
            comma = buf.rfind(",", 0, end)
            if comma > 0 and self._words_in(buf[:comma + 1]) >= self._min_words:
                end = comma + 1
            elif (space := buf.rfind(" ", 0, end)) > end // 2:
                end = space + 1
            return buf[:end].strip(), buf[end:].lstrip()

        return None, buf

    def flush(self) -> list[str]:
        """После feed остаётся не более одного неполного сегмента."""
        tail = self._buffer.strip()
        self.reset()
        return [tail] if tail else []

    @staticmethod
    def _words_in(text: str) -> int:
        return len(text.split())


__all__ = ["VoiceChunker"]

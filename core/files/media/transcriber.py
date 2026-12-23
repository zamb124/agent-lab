"""Подготовка аудио и видео из Files и Sync для общего клиента STT."""

import asyncio

from core.ai.runtime import transcribe_audio_bytes
from core.clients.speech_override import SpeechOverride
from core.clients.stt_client import STTTranscriptionResult
from core.files.media.audio_extract import extract_audio_from_video


class MediaTranscriber:
    def __init__(self, *, company_id: str, speech_override: SpeechOverride | None = None) -> None:
        if not company_id:
            raise ValueError("MediaTranscriber: company_id cannot be empty.")
        self._company_id: str = company_id
        self._speech_override: SpeechOverride | None = speech_override

    async def transcribe_audio(
        self,
        *,
        audio_bytes: bytes,
        file_name: str,
        content_type: str,
        language: str | None = None,
    ) -> STTTranscriptionResult:
        if not audio_bytes:
            raise ValueError("audio_bytes cannot be empty.")
        if file_name == "":
            raise ValueError("file_name cannot be empty.")
        if content_type == "":
            raise ValueError("content_type cannot be empty.")

        return await transcribe_audio_bytes(
            company_id=self._company_id,
            audio_bytes=audio_bytes,
            file_name=file_name,
            content_type=content_type,
            language=language,
            override=self._speech_override,
        )

    async def transcribe_video(
        self,
        *,
        video_bytes: bytes,
        file_name: str,
        language: str | None = None,
    ) -> STTTranscriptionResult:
        """Транскрибирует видеофайл: извлекает аудиодорожку через ffmpeg, затем STT.

        Аргументы:
            video_bytes: байты видеофайла
            file_name: имя файла
            language: язык (None — из tier-резолва)
        """
        if not video_bytes:
            raise ValueError("video_bytes cannot be empty.")
        if file_name == "":
            raise ValueError("file_name cannot be empty.")

        audio_bytes, audio_file_name = await asyncio.to_thread(
            extract_audio_from_video,
            video_bytes=video_bytes,
            base_name=file_name,
        )
        return await self.transcribe_audio(
            audio_bytes=audio_bytes,
            file_name=audio_file_name,
            content_type="audio/mpeg",
            language=language,
        )

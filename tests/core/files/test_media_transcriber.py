"""Тесты MediaTranscriber и FileReader на реальных аудио/видео файлах.

STT работает через MockSTTClient (провайдер mock из конфигурации тестов),
но весь пайплайн — реальный: ffmpeg, чанкование, извлечение дорожки.

company_id для tier-резолва — синтетический с суффиксом ``unique_id``: у компании
``system`` в БД часто есть override ``ai_providers.voice_stt`` (inference и т.д.),
он сильнее ``VOICE__STT__PROVIDER`` из окружения и даёт реальный HTTP без сервера.
"""

from __future__ import annotations

import pytest

from core.ai.inference_contracts import MAX_AUDIO_BYTES, MAX_BODY_BYTES
from core.clients.stt_client import BaseSTTClient, STTTranscriptionResult
from core.config import get_settings
from core.files.media.audio_extract import extract_audio_from_video
from core.files.media.chunked_stt import (
    audio_needs_mp3_upload_for_stt,
    is_stt_format_not_recognized_error,
    normalize_audio_to_mp3_for_stt,
    split_audio_for_stt_chunks,
    transcribe_audio_with_chunking,
    validate_stt_result_text,
)
from core.files.media.transcriber import MediaTranscriber
from core.files.models import AudioTranscriptionStatus
from core.files.reader import FileReader
from core.files.reader.models import FileReadKind, ReadFileArgs
from tests.fixtures.audio_bytes import minimal_wav_silence, mp4_with_audio


def _mock_stt_tier_company_id(unique_id: str) -> str:
    """Нет профиля ``ai_providers.voice_stt`` — STT из deployment (в тестах mock)."""
    return f"media_transcriber_tier_{unique_id}"


class TestExtractAudioFromVideo:
    def test_extracts_audio_from_valid_mp4(self) -> None:
        video_bytes = mp4_with_audio(minimal_wav_silence())
        audio_bytes, audio_name = extract_audio_from_video(
            video_bytes=video_bytes, base_name="meeting.mp4"
        )
        assert len(audio_bytes) > 0
        assert audio_name == "meeting-audio.mp3"

    def test_raises_on_empty_bytes(self) -> None:
        with pytest.raises(ValueError, match="video_bytes"):
            extract_audio_from_video(video_bytes=b"", base_name="x.mp4")

    def test_raises_on_invalid_video(self) -> None:
        with pytest.raises(RuntimeError, match="Unable to extract audio"):
            extract_audio_from_video(video_bytes=b"\x00\x01\x02", base_name="corrupt.mp4")


class TestSplitAudioForSttChunks:
    def test_single_chunk_for_small_wav(self) -> None:
        wav = minimal_wav_silence(duration_sec=1.0)
        chunks = split_audio_for_stt_chunks(
            audio_bytes=wav,
            file_name="voice.wav",
            content_type="audio/wav",
            max_upload_bytes=50 * 1024 * 1024,
            chunk_duration_seconds=300,
            chunk_bitrate_kbps=32,
            chunk_sample_rate_hz=16000,
            chunk_channels=1,
        )
        assert len(chunks) >= 1
        for name, data, mime in chunks:
            assert name.endswith(".mp3")
            assert len(data) > 0
            assert mime == "audio/mpeg"

    def test_raises_on_empty_audio(self) -> None:
        with pytest.raises(ValueError, match="audio_bytes"):
            split_audio_for_stt_chunks(
                audio_bytes=b"",
                file_name="x.wav",
                content_type="audio/wav",
                max_upload_bytes=1024,
                chunk_duration_seconds=10,
                chunk_bitrate_kbps=32,
                chunk_sample_rate_hz=16000,
                chunk_channels=1,
            )


class TestValidateSttResultText:
    def test_valid_result(self) -> None:
        result = STTTranscriptionResult(
            provider="mock",
            status=AudioTranscriptionStatus.DONE,
            text="Привет мир",
        )
        text = validate_stt_result_text(
            transcript_result=result, job_id="test-1", context="unit"
        )
        assert text == "Привет мир"

    def test_empty_text_means_no_speech(self) -> None:
        result = STTTranscriptionResult(
            provider="mock",
            status=AudioTranscriptionStatus.DONE,
            text="",
        )
        text = validate_stt_result_text(
            transcript_result=result, job_id="test-empty", context="unit"
        )
        assert text == ""

    def test_raises_on_failed_status(self) -> None:
        result = STTTranscriptionResult(
            provider="mock",
            status=AudioTranscriptionStatus.FAILED,
            text="",
            error="timeout",
        )
        with pytest.raises(ValueError, match="неуспешный статус"):
            validate_stt_result_text(
                transcript_result=result, job_id="test-2", context="unit"
            )


class TestAudioNeedsMp3UploadForStt:
    def test_m4a_by_suffix(self) -> None:
        assert audio_needs_mp3_upload_for_stt(file_name="v.m4a", content_type="audio/mp4") is True

    def test_mp4_content_type(self) -> None:
        assert audio_needs_mp3_upload_for_stt(file_name="x.bin", content_type="video/mp4") is True

    def test_wav_false(self) -> None:
        assert audio_needs_mp3_upload_for_stt(file_name="v.wav", content_type="audio/wav") is False


class TestNormalizeAudioToMp3ForStt:
    def test_wav_to_mp3(self) -> None:
        wav = minimal_wav_silence(duration_sec=0.5)
        mp3_bytes, name = normalize_audio_to_mp3_for_stt(
            audio_bytes=wav,
            file_name="a.wav",
            content_type="audio/wav",
            chunk_bitrate_kbps=32,
            chunk_sample_rate_hz=16000,
            chunk_channels=1,
        )
        assert name == "a.mp3"
        assert len(mp3_bytes) > 100
        assert mp3_bytes[:3] == b"ID3" or mp3_bytes[:2] == b"\xff\xfb" or mp3_bytes[:2] == b"\xff\xf3"


class TestIsSttFormatNotRecognizedError:
    def test_true_for_format_error(self) -> None:
        err = ValueError("Error: format not recognised")
        assert is_stt_format_not_recognized_error(err) is True

    def test_false_for_other_error(self) -> None:
        err = ValueError("Connection timeout")
        assert is_stt_format_not_recognized_error(err) is False


@pytest.mark.asyncio
class TestMediaTranscriberAudio:
    async def test_transcribe_wav_with_mock_stt(self, unique_id: str) -> None:
        wav = minimal_wav_silence(duration_sec=1.0)
        transcriber = MediaTranscriber(company_id=_mock_stt_tier_company_id(unique_id))
        result = await transcriber.transcribe_audio(
            audio_bytes=wav,
            file_name="voice.wav",
            content_type="audio/wav",
        )
        assert isinstance(result, STTTranscriptionResult)
        assert len(result.text) > 0

    async def test_raises_on_empty_audio(self, unique_id: str) -> None:
        transcriber = MediaTranscriber(company_id=_mock_stt_tier_company_id(unique_id))
        with pytest.raises(ValueError, match="audio_bytes"):
            await transcriber.transcribe_audio(
                audio_bytes=b"",
                file_name="voice.wav",
                content_type="audio/wav",
            )

    async def test_raises_on_empty_filename(self, unique_id: str) -> None:
        transcriber = MediaTranscriber(company_id=_mock_stt_tier_company_id(unique_id))
        with pytest.raises(ValueError, match="file_name"):
            await transcriber.transcribe_audio(
                audio_bytes=b"\x00\x01",
                file_name="",
                content_type="audio/wav",
            )


@pytest.mark.asyncio
class TestMediaTranscriberVideo:
    async def test_transcribe_mp4_with_mock_stt(self, unique_id: str) -> None:
        video_bytes = mp4_with_audio(minimal_wav_silence())
        transcriber = MediaTranscriber(company_id=_mock_stt_tier_company_id(unique_id))
        result = await transcriber.transcribe_video(
            video_bytes=video_bytes,
            file_name="call.mp4",
        )
        assert isinstance(result, STTTranscriptionResult)
        assert len(result.text) > 0

    async def test_raises_on_empty_video(self, unique_id: str) -> None:
        transcriber = MediaTranscriber(company_id=_mock_stt_tier_company_id(unique_id))
        with pytest.raises(ValueError, match="video_bytes"):
            await transcriber.transcribe_video(
                video_bytes=b"",
                file_name="call.mp4",
            )


@pytest.mark.asyncio
class TestFileReaderAudioVideo:
    async def test_recognize_audio_by_extension(self) -> None:
        reader = FileReader()
        info = reader.recognize_file_type(file_name="recording.mp3")
        assert info.detected_kind == FileReadKind.AUDIO

    async def test_recognize_video_by_extension(self) -> None:
        reader = FileReader()
        info = reader.recognize_file_type(file_name="meeting.mp4")
        assert info.detected_kind == FileReadKind.VIDEO

    async def test_recognize_audio_by_mime(self) -> None:
        reader = FileReader()
        info = reader.recognize_file_type(file_name="file.xyz")
        assert info.detected_kind == FileReadKind.UNKNOWN
        info2 = reader.recognize_file_type(file_name="file.ogg")
        assert info2.detected_kind == FileReadKind.AUDIO

    async def test_recognize_video_extensions(self) -> None:
        reader = FileReader()
        for ext in (".mp4", ".mkv", ".avi", ".mov", ".webm"):
            info = reader.recognize_file_type(file_name=f"file{ext}")
            assert info.detected_kind == FileReadKind.VIDEO, f"Failed for {ext}"

    async def test_recognize_audio_extensions(self) -> None:
        reader = FileReader()
        for ext in (".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac", ".wma", ".opus", ".amr"):
            info = reader.recognize_file_type(file_name=f"file{ext}")
            assert info.detected_kind == FileReadKind.AUDIO, f"Failed for {ext}"

    async def test_read_wav_returns_transcription(self, unique_id: str) -> None:
        wav = minimal_wav_silence(duration_sec=1.0)
        reader = FileReader()
        result = await reader.read(
            wav,
            ReadFileArgs(
                page_end=-1,
                transcription_company_id=_mock_stt_tier_company_id(unique_id),
            ),
            file_name="voice.wav",
        )
        assert result.kind == FileReadKind.AUDIO
        assert result.page_layout.pages_total == 1
        assert len(result.pages) == 1
        assert len(result.pages[0].text) > 0

    async def test_read_mp4_returns_transcription(self, unique_id: str) -> None:
        video_bytes = mp4_with_audio(minimal_wav_silence())
        reader = FileReader()
        result = await reader.read(
            video_bytes,
            ReadFileArgs(
                page_end=-1,
                transcription_company_id=_mock_stt_tier_company_id(unique_id),
            ),
            file_name="meeting.mp4",
        )
        assert result.kind == FileReadKind.VIDEO
        assert result.page_layout.pages_total == 1
        assert len(result.pages) == 1
        assert len(result.pages[0].text) > 0


@pytest.mark.parametrize("fail_at", [None, 2])
async def test_large_recording_splits_before_first_dispatch(monkeypatch: pytest.MonkeyPatch, fail_at: int | None) -> None:
    wav = minimal_wav_silence(duration_sec=22, sample_rate=192000)
    assert len(wav) > MAX_BODY_BYTES
    monkeypatch.setattr(get_settings().media_transcriber, "chunk_duration_seconds", 8)
    parts: list[str] = []

    class Recorder(BaseSTTClient):
        async def transcribe_audio(
            self, *, audio_bytes: bytes, file_name: str, content_type: str, language: str | None = None,
        ) -> STTTranscriptionResult:
            assert 0 < len(audio_bytes) <= MAX_AUDIO_BYTES
            assert content_type == "audio/mpeg" and language == "ru"
            parts.append(file_name)
            if fail_at == len(parts):
                raise TimeoutError("no receipt")
            return STTTranscriptionResult(
                provider="inference", status=AudioTranscriptionStatus.DONE,
                text=" " if len(parts) == 2 else f"фраза {len(parts)}", language=language,
            )

    job = transcribe_audio_with_chunking(
        stt_client=Recorder(), audio_bytes=wav, file_name="speech.wav", content_type="audio/wav", language="ru",
    )
    if fail_at is None:
        result = await job
        assert result.text == "фраза 1\nфраза 3"
        assert result.provider == "inference" and result.language == "ru"
    else:
        with pytest.raises(TimeoutError, match="no receipt"):
            await job
    assert parts == [f"speech-part-{index:04d}.mp3" for index in range(1, (fail_at or 3) + 1)]

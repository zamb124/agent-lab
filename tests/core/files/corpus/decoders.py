"""Проверка исходных байтов без базы, сети, Vision и STT."""

from __future__ import annotations

import subprocess

from core.files.media.ffmpeg_wav import transcode_audio_bytes_to_wav_pcm16_mono
from core.files.reader import FileReader
from core.files.reader.archive import ArchiveBudget, read_archive
from core.files.reader.models import CompressionMode, FileReadKind, ReadOptions
from core.files.reader.vision import prepare_visual_payload
from core.files.types import FileCategory, FileTypeEntry
from core.viz.models import parse_viz_document_bytes
from tests.core.files.corpus.manifest import CorpusFile, expected_kind


async def check_decoder(format_entry: FileTypeEntry, sample: CorpusFile) -> None:
    raw = sample.path.read_bytes()
    name = sample.path.name
    reader = FileReader()
    kind = expected_kind(format_entry.extension)
    detected = reader.recognize_file_type(file_name=name, head=raw[:8192])
    assert sample.path.suffix.lower() == format_entry.extension
    assert detected.detected_kind == kind == sample.expected_kind
    mime = format_entry.mime_types[0]
    if kind == FileReadKind.ARCHIVE:
        entries = read_archive(raw, ArchiveBudget(), name=name, expand=1)
        assert entries and entries[0].content and not entries[0].error
        assert (
            not sample.expected_text_substring or sample.expected_text_substring in entries[0].name
        )
        return
    if kind in (FileReadKind.AUDIO, FileReadKind.VIDEO):
        if kind == FileReadKind.VIDEO:
            # Mandatory video track. An audio-only container must not count as a video.
            _ = subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-xerror",
                    "-i",
                    str(sample.path),
                    "-map",
                    "0:v:0",
                    "-f",
                    "null",
                    "-",
                ],
                check=True,
                timeout=20,
            )
        wav = transcode_audio_bytes_to_wav_pcm16_mono(
            audio_bytes=raw, file_name=name, content_type=mime
        )
        assert wav.startswith(b"RIFF") and len(wav) > 1024
        return
    if format_entry.category == FileCategory.VIZ:
        _ = parse_viz_document_bytes(raw)
    result = await reader.read_raw_bytes(raw, name, ReadOptions())
    assert result.detected_kind == kind and result.page_count >= sample.expected_min_pages
    if kind == FileReadKind.IMAGE:
        payload, _ = prepare_visual_payload(
            raw, file_name=name, mime=mime, compression=CompressionMode.BEFORE_LLM
        )
        assert result.pages[0].assets and payload
        return
    text = "\n".join(page.text for page in result.pages)
    if not sample.uses_vision_llm:
        assert text.strip()
        assert not sample.expected_text_substring or sample.expected_text_substring in text

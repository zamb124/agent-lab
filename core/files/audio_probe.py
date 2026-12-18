"""Состав дорожек и длительность медиа через общий вызов ffprobe."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path

from core.models import FlexibleBaseModel


class MediaProbeNode(FlexibleBaseModel):
    """Duration fragment emitted by ffprobe format/stream sections."""

    duration: str | None = None
    codec_type: str | None = None


class MediaProbe(FlexibleBaseModel):
    """Typed ffprobe payload for duration probing."""

    format: MediaProbeNode | None = None
    streams: list[MediaProbeNode]

    @property
    def duration_ms(self) -> int:
        seconds = _audio_duration(self)
        if not 0 < seconds < float("inf"):
            raise ValueError(f"Invalid duration from ffprobe: {seconds!r}")
        return max(1, round(seconds * 1000))

    @property
    def single_audio_track(self) -> bool:
        return len(self.streams) == 1 and self.streams[0].codec_type == "audio"


async def probe_audio_duration_seconds_from_upload(*, data: bytes, file_name: str) -> float:
    """Длительность контейнерного аудио в секундах (ffprobe); Zero-Guess при ошибке — исключение."""
    raw_name = file_name.strip()
    if raw_name == "":
        raise ValueError("file_name for ffprobe cannot be empty.")
    suffix = Path(raw_name).suffix
    effective_suffix = suffix if suffix != "" else ".bin"
    ms = await probe_audio_duration_ms_from_bytes(data, effective_suffix)
    return ms / 1000.0


def _duration_text_to_seconds(duration: str | None) -> float | None:
    if duration is None:
        return None
    duration_text = duration.strip()
    if duration_text == "" or duration_text.upper() == "N/A":
        return None
    return float(duration_text)


def _audio_duration(payload: MediaProbe) -> float:
    """Извлекает duration из JSON-вывода ffprobe (format и stream уровни).

    Для контейнерных форматов (mp4, m4a) длительность лежит в format.duration.
    Для стриминговых (ogg-сегменты из LiveKit egress) format.duration = N/A,
    но stream-уровень содержит корректное значение.
    """
    if payload.format is not None:
        format_seconds = _duration_text_to_seconds(payload.format.duration)
        if format_seconds is not None:
            return format_seconds
    for stream in payload.streams:
        if stream.codec_type != "audio":
            continue
        stream_seconds = _duration_text_to_seconds(stream.duration)
        if stream_seconds is not None:
            return stream_seconds
    raise ValueError(
        "ffprobe did not return duration at format or stream level. "
        + f"probe={payload.model_dump(mode='json')!r}"
    )


async def probe_media(data: bytes, source_suffix: str) -> MediaProbe:
    if len(data) == 0:
        raise ValueError("Empty data for ffprobe.")
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise ValueError("ffprobe was not found in PATH.")
    suf = source_suffix if source_suffix.startswith(".") else f".{source_suffix}"
    if suf == ".":
        suf = ".bin"

    def _run() -> MediaProbe:
        with tempfile.TemporaryDirectory(prefix="platform-audio-probe-") as td:
            src = Path(td) / f"in{suf}"
            _ = src.write_bytes(data)
            result = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-show_entries",
                    "format=duration:stream=duration,codec_type",
                    "-of",
                    "json",
                    str(src),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
            if result.returncode != 0:
                stderr = (result.stderr or "").strip()
                raise ValueError(f"ffprobe failed: {stderr[:800]}")
            raw = (result.stdout or "").strip()
            if raw == "":
                raise ValueError("ffprobe returned empty output.")
            return MediaProbe.model_validate_json(raw)

    return await asyncio.to_thread(_run)


async def probe_audio_duration_ms_from_bytes(data: bytes, source_suffix: str) -> int:
    return (await probe_media(data, source_suffix)).duration_ms

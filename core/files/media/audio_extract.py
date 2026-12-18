"""Извлечение аудиодорожки из видеоконтейнера через ffmpeg."""

import subprocess
import tempfile
from pathlib import Path


def extract_audio_from_video(*, video_bytes: bytes, base_name: str) -> tuple[bytes, str]:
    """Извлекает аудио из видео в MP3 моно 16 kHz через ffmpeg.

    Аргументы:
        video_bytes: байты видеофайла
        base_name: исходное имя файла (для формирования имени аудио)

    Возвращает:
        (audio_bytes, audio_file_name)
    """
    if not video_bytes:
        raise ValueError("video_bytes cannot be empty.")
    stem = Path(base_name).stem or "recording"
    with tempfile.TemporaryDirectory(prefix="media-video-stt-") as work_dir:
        in_path = Path(work_dir) / "input.mp4"
        _ = in_path.write_bytes(video_bytes)
        return audio_clip(in_path), f"{stem}-audio.mp3"


def _decode(source: Path, start_ms: int, options: list[str]) -> bytes:
    # Seeking to zero can skip the first packets of an FLV with staggered stream starts.
    seek = ["-ss", f"{start_ms / 1000:.3f}"] if start_ms else []
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file",
        *seek, "-i", str(source), *options, "pipe:1",
    ]
    result = subprocess.run(command, check=False, capture_output=True)
    if result.returncode or not result.stdout:
        raise RuntimeError(f"Media extraction failed: {result.stderr[:400].decode(errors='replace')}")
    return result.stdout


def audio_clip(source: Path, *, start_ms: int = 0, length_ms: int | None = None) -> bytes:
    window = ["-t", f"{length_ms / 1000:.3f}"] if length_ms is not None else []
    try:
        return _decode(source, start_ms, [*window, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", "-f", "mp3"])
    except RuntimeError as exc:
        raise RuntimeError("Unable to extract audio for transcription") from exc


def video_frame(source: Path, start_ms: int) -> bytes:
    return _decode(source, start_ms, [
        "-an", "-frames:v", "1", "-vf", "scale=min(1920\\,iw):-2", "-c:v", "png", "-f", "image2pipe",
    ])

"""Склейка нескольких WAV (PCM s16le mono) в один файл.

Потоковый TTS отдаёт по одному полному WAV на каждый текстовый чанк. Конкатенация
сырых байт ``wav1 + wav2 + …`` не является одним медиафайлом: браузерный
``<audio>`` и большинство декодеров воспроизводят только первый RIFF.
"""

from __future__ import annotations

import io
import wave

from core.files.media.pcm_to_wav import pcm_s16le_mono_to_wav


def wav_s16le_mono_to_pcm(blob: bytes) -> tuple[bytes, int]:
    """Validate a mono PCM16 WAV and return headerless samples with their native rate."""
    with wave.open(io.BytesIO(blob), "rb") as audio:
        if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            raise ValueError("Expected PCM16 mono voice")
        return audio.readframes(audio.getnframes()), audio.getframerate()


def merge_wav_s16le_mono_files(wav_chunks: list[bytes]) -> bytes:
    if not wav_chunks:
        raise ValueError("merge_wav_s16le_mono_files: wav_chunks is empty.")
    pcm_parts: list[bytes] = []
    sample_rate: int | None = None
    for idx, blob in enumerate(wav_chunks):
        if len(blob) < 12 or blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
            raise ValueError(f"merge_wav_s16le_mono_files: chunk {idx} is not RIFF/WAV.")
        frames, framerate = wav_s16le_mono_to_pcm(blob)
        if sample_rate is None:
            sample_rate = framerate
        elif framerate != sample_rate:
            raise ValueError(
                f"merge_wav_s16le_mono_files: sample_rate {sample_rate} != {framerate} in chunk {idx}."
            )
        if frames:
            pcm_parts.append(frames)
    if sample_rate is None:
        raise ValueError("merge_wav_s16le_mono_files: failed to determine sample_rate.")
    merged_pcm = b"".join(pcm_parts)
    if not merged_pcm:
        raise ValueError("merge_wav_s16le_mono_files: PCM is empty after parsing WAV.")
    return pcm_s16le_mono_to_wav(merged_pcm, sample_rate=sample_rate)


__all__ = ["wav_s16le_mono_to_pcm", "merge_wav_s16le_mono_files"]

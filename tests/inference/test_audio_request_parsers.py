"""Парсеры тел запросов /v1/audio/* и helper'ы декодирования.

Без моков: реальные функции, реальные PCM-байты, реальный wave-модуль.
"""

from __future__ import annotations

import io
import struct
import wave

import pytest

from core.websocket import WsCommandError

pytestmark = [pytest.mark.inference_cpu, pytest.mark.timeout(15)]


def test_parse_tts_body_accepts_wav_response_format(unique_id):
    from apps.inference.tts.engines import parse_tts_body

    parsed = parse_tts_body(
        {"input": "Привет, мир", "response_format": "wav"},
    )
    assert parsed.text == "Привет, мир"
    assert parsed.voice_override is None
    assert parsed.response_format == "wav"


def test_parse_tts_body_unknown_response_format_raises_unprocessable(unique_id):
    from apps.inference.tts.engines import parse_tts_body

    with pytest.raises(WsCommandError) as exc_info:
        parse_tts_body(
            {"input": "Привет, мир", "response_format": "FLAC"},
        )
    assert exc_info.value.code == "unprocessable"


def test_parse_tts_body_normalizes_voice_to_lowercase(unique_id):
    from apps.inference.tts.engines import parse_tts_body

    parsed = parse_tts_body(
        {
            "input": "Тест",
            "model": f"qwen-tts-{unique_id}",
            "voice": "Serena",
            "response_format": "pcm",
        },
    )
    assert parsed.voice_override == "serena"


def test_parse_tts_body_accepts_voice_and_known_formats(unique_id):

    from apps.inference.tts.engines import parse_tts_body

    parsed = parse_tts_body(
        {
            "input": "Тест",
            "model": f"qwen-tts-{unique_id}",
            "voice": "serena",
            "response_format": "pcm",
        },
    )
    assert parsed.voice_override == "serena"
    assert parsed.response_format == "pcm"


def test_parse_tts_body_empty_input_raises_unprocessable(unique_id):
    from apps.inference.tts.engines import parse_tts_body

    with pytest.raises(WsCommandError) as exc_info:
        parse_tts_body(
            {"input": "   "},
        )
    assert exc_info.value.code == "unprocessable"


def test_parse_tts_body_replaces_lone_surrogate_so_unicode_is_safe_for_tts():
    """Литерал U+D800 ломает UTF-8 в FFI; parse убирает через UTF-16 roundtrip."""
    from apps.inference.tts.engines import parse_tts_body

    parsed = parse_tts_body(
        {"input": "a" + chr(0xD800) + "b"},
    )
    assert parsed.text == "a" + "\ufffd" + "b"
    assert chr(0xD800) not in parsed.text


def test_parse_tts_body_strips_format_chars_control_and_keeps_newline():
    from apps.inference.tts.engines import parse_tts_body

    text_in = "x\u200by\nz"
    parsed = parse_tts_body(
        {"input": text_in},
    )
    assert "\u200b" not in parsed.text
    assert "\n" in parsed.text
    assert parsed.text == "xy\nz"
    zwj = parse_tts_body(
        {"input": "a\u200db"},
    )
    assert "\u200d" not in zwj.text
    assert zwj.text == "ab"
    no_null = parse_tts_body(
        {"input": "a" + chr(0) + "b"},
    )
    assert chr(0) not in no_null.text
    assert no_null.text == "ab"


def test_vad_accepts_metadata_only():
    from apps.inference.vad.engines import VADDetectionInput

    assert VADDetectionInput.model_validate({"model": "vad", "sample_rate": 8000}).sample_rate == 8000
    with pytest.raises(ValueError):
        VADDetectionInput.model_validate({"model": "vad", "audio": [0, 0]})


def test_decode_audio_to_floats_rejects_raw_pcm16():
    from apps.inference.stt.engines import _decode_audio_to_floats

    pcm = struct.pack("<10h", *([16384] * 10))
    with pytest.raises(ValueError, match="container is not recognized"):
        _decode_audio_to_floats(pcm)


def test_decode_audio_to_floats_rejects_webm_magic():
    from apps.inference.stt.engines import _decode_audio_to_floats

    webm = b"\x1a\x45\xdf\xa3" + b"\x00" * 64
    with pytest.raises(ValueError, match="container is not recognized"):
        _decode_audio_to_floats(webm)


def test_decode_audio_to_floats_decodes_real_wav_via_soundfile():
    from apps.inference.stt.engines import _decode_audio_to_floats

    rate = 16000
    n = rate // 2
    samples = [int(8000) for _ in range(n)]
    pcm_bytes = struct.pack(f"<{n}h", *samples)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm_bytes)
    wav_bytes = buf.getvalue()

    floats, sr = _decode_audio_to_floats(wav_bytes)
    assert sr == rate
    assert len(floats) == n
    assert max(floats) > 0.2


def test_decode_audio_to_floats_empty_bytes_raises():
    from apps.inference.stt.engines import _decode_audio_to_floats

    with pytest.raises(ValueError, match="empty audio data"):
        _decode_audio_to_floats(b"")


def test_pcm_to_wav_produces_valid_wav_header():
    from apps.inference.tts.engines import _pcm_to_wav

    pcm = struct.pack("<8h", *([4096] * 8))
    wav_bytes = _pcm_to_wav(pcm, sample_rate=24000)
    assert wav_bytes[:4] == b"RIFF"
    assert wav_bytes[8:12] == b"WAVE"
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getframerate() == 24000
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getnframes() == 8

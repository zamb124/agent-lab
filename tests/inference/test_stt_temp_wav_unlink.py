"""Временный wav STT удаляется после транскрипции; отсутствующий файл не роняет вызов."""

import os
import tempfile

import pytest

pytestmark = pytest.mark.inference_cpu


def test_unlink_temp_wav_removes_file() -> None:
    from apps.inference.stt.engines import _unlink_temp_wav

    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    _unlink_temp_wav(path)
    assert os.path.exists(path) is False


def test_unlink_temp_wav_missing_file_returns() -> None:
    from apps.inference.stt.engines import _unlink_temp_wav

    missing = os.path.join(tempfile.gettempdir(), "inference-missing-stt.wav")
    if os.path.exists(missing):
        os.unlink(missing)
    _unlink_temp_wav(missing)

"""Артефакты тестов FileWriter: перезапись в каталоге рядом с тестами."""

from __future__ import annotations

import os
from pathlib import Path

OUTPUT_DIR = Path(os.environ.get("TEST_RUN_DIR", Path(__file__).resolve().parent)) / "file_writer_output"


def overwrite_artifact(filename: str, data: bytes) -> Path:
    folder = OUTPUT_DIR / os.environ.get("PYTEST_XDIST_WORKER", "master")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    path.write_bytes(data)
    return path

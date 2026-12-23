"""One directory per controller. Standalone pytest keeps its usual temp root."""

import os
from pathlib import Path

from pydantic import TypeAdapter

CALL_TIMES = "LINNEX_TEST_CALL_TIMES"
RUN_DIR = Path(os.environ.get("TEST_RUN_DIR", "/tmp"))


def worker_label() -> str:
    worker = os.environ.get("PYTEST_XDIST_WORKER", "").strip()
    if not worker:
        return "master"
    return worker if worker.startswith("gw") else f"gw{worker}"


def call_times() -> tuple[Path | None, dict[str, float]]:
    """Optional scheduling hints. A cold or unreadable cache never changes collection."""
    location = os.environ.get(CALL_TIMES)
    if not location:
        return None, {}
    path = Path(location)
    try:
        return path, TypeAdapter(dict[str, float]).validate_json(path.read_bytes(), strict=True)
    except (OSError, ValueError):
        return path, {}

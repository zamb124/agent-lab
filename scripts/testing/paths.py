"""One directory per controller. Standalone pytest keeps its usual temp root."""

import os
from pathlib import Path

RUN_DIR = Path(os.environ.get("TEST_RUN_DIR", "/tmp"))


def worker_label() -> str:
    worker = os.environ.get("PYTEST_XDIST_WORKER", "").strip()
    if not worker:
        return "master"
    return worker if worker.startswith("gw") else f"gw{worker}"

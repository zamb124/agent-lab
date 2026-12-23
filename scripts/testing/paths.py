"""One directory per controller. Standalone pytest keeps its usual temp root."""

import json
import os
from pathlib import Path
from typing import Protocol

from pydantic import TypeAdapter

CALL_TIMES = "LINNEX_TEST_CALL_TIMES"
RUN_DIR = Path(os.environ.get("TEST_RUN_DIR", "/tmp"))


class _Gateway(Protocol):
    id: str


class ReportNode(Protocol):
    gateway: _Gateway


def worker_label(node: ReportNode | None = None) -> str:
    worker = node.gateway.id if node is not None else os.environ.get("PYTEST_XDIST_WORKER", "").strip()
    if not worker:
        if node is not None:
            raise RuntimeError("xdist gateway id is missing")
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


def write_json(path: Path, payload: object, *, indent: int | None = 2) -> None:
    """Publish a single-writer snapshot only when all bytes are ready for readers."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.writing")
    _ = temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=indent),
        encoding="utf-8",
    )
    os.replace(temporary, path)

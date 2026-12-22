"""Каталоги кэша code runner из Settings."""

from __future__ import annotations

import fcntl
import hashlib
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from time import monotonic

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)


def ensure_sandbox_cache(
    cache: Path, ready: Callable[[], bool], install: Callable[[], None]
) -> None:
    """One writer per directory. A slow installation keeps ownership until close or process exit."""
    if ready():
        return
    digest = hashlib.sha256(os.fsencode(cache.resolve())).hexdigest()[:16]
    lock_dir = Path(tempfile.gettempdir()) / "sandbox-cache-locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / f"{cache.name}-{digest}.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            started = monotonic()
            logger.info("sandbox.cache.waiting", cache=cache.name)
            fcntl.flock(handle, fcntl.LOCK_EX)
            logger.info("sandbox.cache.acquired", cache=cache.name, wait_seconds=monotonic() - started)
        if ready():
            return
        cache.parent.mkdir(parents=True, exist_ok=True)
        install()
        if not ready():
            raise RuntimeError(f"Sandbox installation incomplete: {cache}")


def sandbox_exec_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _sandbox_cache_root() -> Path:
    # Zensical owns <repo>/.cache and removes it on every clean documentation build.
    return sandbox_exec_repo_root() / ".sandbox-cache"


def sandbox_lsp_cache_root() -> Path:
    """Корень кэша language server."""
    return _configured_dir(
        get_settings().sandbox_exec.lsp_cache,
        _sandbox_cache_root(),
    )


def python_sandbox_site_root() -> Path:
    """Target site-packages Python sandbox."""
    return _configured_dir(
        get_settings().sandbox_exec.python_sandbox_site,
        _sandbox_cache_root() / "sandbox-python-site",
    )


def node_sandbox_modules_root() -> Path:
    """Prefix npm-пакетов Node sandbox."""
    return _configured_dir(
        get_settings().sandbox_exec.node_sandbox_modules,
        _sandbox_cache_root() / "sandbox-node-modules",
    )


def _configured_dir(value: str, default: Path) -> Path:
    configured = value.strip()
    if configured == "":
        return default
    return Path(configured)


__all__ = [
    "sandbox_lsp_cache_root",
    "node_sandbox_modules_root",
    "python_sandbox_site_root",
    "sandbox_exec_repo_root",
    "ensure_sandbox_cache",
]

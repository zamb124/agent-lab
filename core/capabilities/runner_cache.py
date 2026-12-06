"""Каталоги кэша code runner из Settings."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import tempfile
from collections.abc import Generator
from pathlib import Path

from core.config import get_settings


@contextlib.contextmanager
def sandbox_cache_lock(cache_root: Path) -> Generator[None, None, None]:
    """flock в системном tmpdir: работает и при readOnlyRootFilesystem у родителя cache_root."""
    digest = hashlib.sha256(str(cache_root).encode("utf-8")).hexdigest()[:16]
    lock_dir = Path(tempfile.gettempdir()) / "sandbox-cache-locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / f"{cache_root.name}-{digest}.lock"
    with lock_path.open("w") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield


def sandbox_exec_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def sandbox_lsp_cache_root() -> Path:
    """Корень кэша language server."""
    return _configured_dir(
        get_settings().sandbox_exec.lsp_cache,
        sandbox_exec_repo_root() / ".cache",
    )


def python_sandbox_site_root() -> Path:
    """Target site-packages Python sandbox."""
    return _configured_dir(
        get_settings().sandbox_exec.python_sandbox_site,
        sandbox_exec_repo_root() / ".cache" / "sandbox-python-site",
    )


def node_sandbox_modules_root() -> Path:
    """Prefix npm-пакетов Node sandbox."""
    return _configured_dir(
        get_settings().sandbox_exec.node_sandbox_modules,
        sandbox_exec_repo_root() / ".cache" / "sandbox-node-modules",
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
    "sandbox_cache_lock",
]

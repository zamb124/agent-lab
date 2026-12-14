"""Резолв и компиляция Go-бинаря shim фермы code_agent.

Порядок резолва: предсобранный образ платформы (`/opt/sandbox/guest-shim/`) →
кэш `data_dir/shim-cache/<digest>/<goos>-<goarch>/shim` → компиляция host-тулчейном
через `resolve_runtime_executable("go")`. Digest — sha256 исходников shim: бинарь
всегда соответствует дереву репозитория.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import platform
import stat
import sys
from pathlib import Path

from core.capabilities.runner_cache import sandbox_cache_lock
from core.capabilities.runtime_executables import (
    resolve_runtime_executable,
    runtime_executable_required_message,
)
from core.logging import get_logger
from core.utils.process_env import child_process_env

logger = get_logger(__name__)

_SHIM_SOURCE_DIR = Path(__file__).resolve().parents[1] / "shim"
_PREBUILT_ROOT = Path("/opt/sandbox/guest-shim")


def shim_source_dir() -> Path:
    return _SHIM_SOURCE_DIR


def shim_source_digest() -> str:
    digest = hashlib.sha256()
    sources = [path for path in _SHIM_SOURCE_DIR.glob("*.go") if not path.name.endswith("_test.go")]
    for path in sorted([*sources, _SHIM_SOURCE_DIR / "go.mod"]):
        name = path.name
        digest.update(name.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(path.read_bytes())
        digest.update(b"\x00")
    return digest.hexdigest()


def host_goos() -> str:
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform == "linux":
        return "linux"
    raise RuntimeError(f"unsupported shim host platform: {sys.platform}")


def host_goarch() -> str:
    machine = platform.machine().lower()
    if machine in {"x86_64", "amd64"}:
        return "amd64"
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    raise RuntimeError(f"unsupported shim host architecture: {machine}")


def docker_target_goarch() -> str:
    """Архитектура linux-образов на этом dockerd: следует за архитектурой хоста."""
    return host_goarch()


def _prebuilt_path(goos: str, goarch: str) -> Path:
    return _PREBUILT_ROOT / f"shim-{goos}-{goarch}"


def _prebuilt_matches(goos: str, goarch: str, digest: str) -> Path | None:
    binary = _prebuilt_path(goos, goarch)
    if not binary.is_file():
        return None
    sidecar = _PREBUILT_ROOT / f"shim-{goos}-{goarch}.sha256"
    if sidecar.is_file() and sidecar.read_text(encoding="utf-8").strip() != digest:
        return None
    return binary


def _cache_path(data_dir: Path, digest: str, goos: str, goarch: str) -> Path:
    return data_dir / "shim-cache" / digest / f"{goos}-{goarch}" / "shim"


async def resolve_shim_binary(data_dir: Path, *, goos: str, goarch: str) -> Path:
    """Готовый бинарь shim для целевой платформы. Компилирует при промахе кэша."""
    digest = shim_source_digest()
    prebuilt = _prebuilt_matches(goos, goarch, digest)
    if prebuilt is not None:
        return prebuilt
    cached = _cache_path(data_dir, digest, goos, goarch)
    if cached.is_file():
        return cached
    await _compile_shim(digest=digest, goos=goos, goarch=goarch, target=cached)
    if not cached.is_file():
        raise RuntimeError(f"shim compile did not produce binary: {cached}")
    return cached


async def _compile_shim(
    *,
    digest: str,
    goos: str,
    goarch: str,
    target: Path,
) -> None:
    go_bin = resolve_runtime_executable("go")
    if go_bin is None:
        raise RuntimeError(runtime_executable_required_message("go"))
    with sandbox_cache_lock(target.parent):
        if target.is_file():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        staging_binary = target.parent / f".shim-build-{os.getpid()}"
        env = child_process_env({"CGO_ENABLED": "0", "GOOS": goos, "GOARCH": goarch})
        _ = env.setdefault("GOFLAGS", "-mod=mod")
        process = await asyncio.create_subprocess_exec(
            go_bin,
            "build",
            "-trimpath",
            "-o",
            str(staging_binary),
            ".",
            cwd=str(_SHIM_SOURCE_DIR),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        output, _ = await process.communicate()
        if process.returncode != 0:
            raise RuntimeError(
                f"shim go build failed ({goos}/{goarch}): {output.decode('utf-8', errors='replace')}"
            )
        staging_binary.chmod(staging_binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(staging_binary, target)
        logger.info(
            "guest.shim.compiled",
            goos=goos,
            goarch=goarch,
            digest=digest[:12],
            path=str(target),
        )


def shim_binary_bytes(binary: Path) -> bytes:
    return binary.read_bytes()

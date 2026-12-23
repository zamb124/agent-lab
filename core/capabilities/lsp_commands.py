"""Изолированный интерпретатор редактора без пакетов платформы."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

from core.capabilities.runner_cache import (
    ensure_sandbox_cache,
    sandbox_exec_repo_root,
    sandbox_lsp_cache_root,
)
from core.utils.process_env import sandbox_process_env


def python_lsp_interpreter(root: Path | None = None) -> Path:
    project = sandbox_exec_repo_root()
    cache = (root or sandbox_lsp_cache_root()) / "sandbox-python-lsp-venv"
    python_bin = cache / "bin" / "python"
    langserver = cache / "bin" / "basedpyright-langserver"
    marker = cache / ".venv.ok"
    revision = hashlib.sha256((project / "uv.lock").read_bytes()).hexdigest()

    def ready() -> bool:
        return (
            python_bin.is_file()
            and python_bin.samefile(sys.executable)
            and langserver.is_file()
            and marker.is_file()
            and marker.read_text() == revision
        )

    def install() -> None:
        uv_cache = subprocess.check_output(["uv", "cache", "dir"], text=True).strip()
        _ = subprocess.run(
            ["uv", "sync", "--locked", "--only-group", "python-lsp", "--link-mode", "copy", "--python", sys.executable],
            cwd=project,
            env=sandbox_process_env(
                cache.parent,
                {"UV_PROJECT_ENVIRONMENT": str(cache.resolve()), "UV_CACHE_DIR": uv_cache},
            ),
            check=True,
        )
        _ = marker.write_text(revision)

    ensure_sandbox_cache(cache, ready, install)
    return python_bin

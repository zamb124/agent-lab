"""Интерпретатор и language server Python без platform site-packages."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from core.capabilities.runner_cache import ensure_sandbox_cache, sandbox_lsp_cache_root
from core.utils.process_env import sandbox_process_env


def python_lsp_interpreter() -> Path:
    """Пустой venv + basedpyright: `import apps` / `import core` не резолвятся."""
    cache = sandbox_lsp_cache_root() / "sandbox-python-lsp-venv"
    python_bin = cache / "bin" / "python"
    langserver = cache / "bin" / "basedpyright-langserver"
    marker = cache / ".venv.ok"

    def ready() -> bool:
        return python_bin.is_file() and langserver.is_file() and marker.is_file()

    def install() -> None:
        if cache.exists():
            shutil.rmtree(cache)
        uv_bin = shutil.which("uv")
        if uv_bin is None:
            raise RuntimeError("uv is required to create the python LSP interpreter")
        venv_completed = subprocess.run(
            [uv_bin, "venv", str(cache), "--python", sys.executable],
            env=sandbox_process_env(cache.parent),
            check=False,
            capture_output=True,
            text=True,
        )
        if venv_completed.returncode != 0 or not python_bin.is_file():
            raise RuntimeError(f"python LSP venv failed: {venv_completed.stderr}")
        pip_completed = subprocess.run(
            [uv_bin, "pip", "install", "--python", str(python_bin), "basedpyright>=1.39.4"],
            env=sandbox_process_env(cache.parent),
            check=False,
            capture_output=True,
            text=True,
        )
        if pip_completed.returncode != 0 or not langserver.is_file():
            raise RuntimeError(f"python LSP basedpyright install failed: {pip_completed.stderr}")
        _ = marker.write_text("ok", encoding="utf-8")

    ensure_sandbox_cache(cache, ready, install)
    return python_bin


def python_lsp_command() -> list[str]:
    interpreter = python_lsp_interpreter()
    binary = interpreter.parent / "basedpyright-langserver"
    if not binary.is_file():
        raise RuntimeError("basedpyright-langserver is required for python code_node LSP")
    return [str(binary), "--stdio"]

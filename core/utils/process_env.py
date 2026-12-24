"""Окружение дочернего процесса: копия окружения родителя и точечные замены."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path


def single_thread_math_env() -> dict[str, str]:
    """Keep independent CPU workers from each reserving the entire host for BLAS."""
    return dict.fromkeys(("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"), "1")


def child_process_env(updates: Mapping[str, str] | None = None) -> dict[str, str]:
    """Копия окружения текущего процесса. ``updates`` перекрывают одноимённые ключи."""
    env = dict(os.environ)
    if updates is not None:
        env.update(dict(updates))
    return env


def sandbox_process_env(
    workspace_dir: Path,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Минимальное окружение дочернего sandbox-процесса без секретов родительского пода."""
    parent_path = os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    workspace = str(workspace_dir)
    env: dict[str, str] = {
        "PATH": parent_path,
        "HOME": workspace,
        "TMPDIR": workspace,
        "TMP": workspace,
        "TEMP": workspace,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        **single_thread_math_env(),
    }
    if extra is not None:
        env.update(dict(extra))
    return env


def pod_name_env() -> str | None:
    """``HOSTNAME`` окружения процесса — имя пода в Kubernetes/test-стеке; None, если не задан."""
    return os.environ.get("HOSTNAME")


__all__ = [
    "child_process_env",
    "pod_name_env",
    "sandbox_process_env",
    "single_thread_math_env",
]

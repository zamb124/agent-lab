"""Размер пула code runner из Settings."""

from __future__ import annotations

import os
from typing import Literal

from core.config import get_settings

CodeRunnerKind = Literal["python", "node", "go", "csharp"]


def code_runner_pool_size(kind: CodeRunnerKind) -> int:
    """Число worker или слотов сборки. Незаданное поле — от 2 до 8 по CPU."""
    pool = get_settings().code_runner
    match kind:
        case "python":
            configured = pool.python_workers
            floor = 1
        case "node":
            configured = pool.node_workers
            floor = 1
        case "go":
            configured = pool.go_workers
            floor = 2
        case "csharp":
            configured = pool.csharp_workers
            floor = 2
    if configured is None:
        return _default_code_runner_pool_size()
    return max(floor, configured)


def _default_code_runner_pool_size() -> int:
    cpu = os.cpu_count()
    if cpu is None:
        cpu = 2
    return max(2, min(8, cpu))


def code_runner_max_concurrent(kind: CodeRunnerKind) -> int:
    """Лимит одновременных исполнений одного процесса code-runner."""
    cfg = get_settings().code_runner
    match kind:
        case "python":
            return max(1, cfg.python_max_concurrent)
        case "node":
            return max(1, cfg.node_max_concurrent)
        case "go":
            return max(1, cfg.go_max_concurrent)
        case "csharp":
            return max(1, cfg.csharp_max_concurrent)


def code_runner_queue_wait_timeout_seconds() -> float:
    return float(get_settings().code_runner.queue_wait_timeout_seconds)


def code_runner_build_timeout_seconds() -> float:
    return float(get_settings().code_runner.build_timeout_seconds)


__all__ = [
    "CodeRunnerKind",
    "code_runner_build_timeout_seconds",
    "code_runner_max_concurrent",
    "code_runner_pool_size",
    "code_runner_queue_wait_timeout_seconds",
]

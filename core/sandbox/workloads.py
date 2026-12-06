"""Каталог процессов пода sandbox."""

from __future__ import annotations

import sys

from core.config.models import SandboxConfig
from core.sandbox.template import TemplateClass, WorkloadSpec


def _granian(app: str, port: int, workers: int) -> tuple[str, ...]:
    return (
        sys.executable,
        "-m",
        "granian",
        "--interface",
        "asgi",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--http",
        "auto",
        "--ws",
        "--workers",
        str(workers),
        app,
    )


def execution_workloads(config: SandboxConfig) -> tuple[WorkloadSpec, ...]:
    """exec — четыре раннера. capability — gateway и ферма code_agent."""
    return (
        WorkloadSpec(
            template_class=TemplateClass.CAPABILITY,
            name="capability",
            command=_granian(
                "apps.sandbox.capability.main:app",
                config.capability_port,
                config.capability_workers,
            ),
            port=config.capability_port,
            health_path="/health",
        ),
        WorkloadSpec(
            template_class=TemplateClass.EXEC,
            name="python",
            command=_granian(
                "apps.sandbox.python.main:app",
                config.python_port,
                config.python_workers,
            ),
            port=config.python_port,
            health_path="/health",
        ),
        WorkloadSpec(
            template_class=TemplateClass.EXEC,
            name="node",
            command=_granian(
                "apps.sandbox.node.main:app",
                config.node_port,
                config.node_workers,
            ),
            port=config.node_port,
            health_path="/health",
        ),
        WorkloadSpec(
            template_class=TemplateClass.EXEC,
            name="go",
            command=_granian(
                "apps.sandbox.go.main:app",
                config.go_port,
                config.go_workers,
            ),
            port=config.go_port,
            health_path="/health",
        ),
        WorkloadSpec(
            template_class=TemplateClass.EXEC,
            name="csharp",
            command=_granian(
                "apps.sandbox.csharp.main:app",
                config.csharp_port,
                config.csharp_workers,
            ),
            port=config.csharp_port,
            health_path="/health",
        ),
        WorkloadSpec(
            template_class=TemplateClass.CAPABILITY,
            name="guest",
            command=_granian(
                "apps.sandbox.guest.main:app",
                config.guest_port,
                config.guest_workers,
            ),
            port=config.guest_port,
            health_path="/health",
        ),
    )

"""Супервизор: поднимает exec и capability и гасит их вместе с процессом."""

from __future__ import annotations

from core.config.models import SandboxConfig
from core.sandbox.executor import ProcessSandboxExecutor
from core.sandbox.template import WorkloadSpec
from core.sandbox.workloads import execution_workloads


class SandboxSupervisor:
    """Родитель без доменной логики. Дочерние процессы — каталог execution_workloads."""

    def __init__(self, config: SandboxConfig) -> None:
        self._config: SandboxConfig = config
        self._executor: ProcessSandboxExecutor = ProcessSandboxExecutor(config)

    def catalog(self) -> tuple[WorkloadSpec, ...]:
        return execution_workloads(self._config)

    def port_of(self, name: str) -> int:
        for spec in self.catalog():
            if spec.name == name:
                return spec.port
        raise RuntimeError(f"sandbox workload is not configured: {name}")

    async def start(self) -> None:
        await self._executor.start_all()

    async def aclose(self) -> None:
        await self._executor.aclose()

"""Запуск дочернего granian и ожидание его /health."""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass

from core.capabilities.tokens import active_execution_token_public_key_b64
from core.config import get_settings
from core.config.models import SandboxConfig
from core.logging import get_logger
from core.sandbox.template import TemplateClass, WorkloadSpec
from core.sandbox.workloads import execution_workloads
from core.utils.background import run_with_log_context
from core.utils.process_env import runner_workload_env, trusted_workload_env

logger = get_logger(__name__)

_HEALTH_TIMEOUT_SECONDS = 120.0


@dataclass(slots=True)
class RunningWorkload:
    spec: WorkloadSpec
    process: asyncio.subprocess.Process
    drain: asyncio.Task[None]


def workload_env(spec: WorkloadSpec) -> dict[str, str]:
    """exec без секретов платформы. capability наследует окружение пода."""
    if spec.template_class is TemplateClass.EXEC:
        settings = get_settings()
        env = runner_workload_env(
            spec.port,
            sandbox_url=settings.server.get_service_url("sandbox"),
            execution_token_public_key=active_execution_token_public_key_b64(),
        )
    else:
        env = trusted_workload_env(spec.port)
    env["SANDBOX__WORKLOAD_NAME"] = spec.name
    return env


class ProcessSandboxExecutor:
    """Поднимает каталог execution_workloads отдельными процессами granian.

    Runtime-супервизия: health-проба каждого workload по таймауту; зависший
    event loop (проба не отвечает) — restart дочернего процесса с backoff.
    Без этого health проверялся один раз на старте и wedged-процесс жил вечно:
    фасад при этом отвечал, и k8s probe проблему не видел.
    """

    def __init__(self, config: SandboxConfig) -> None:
        self._config: SandboxConfig = config
        self._running: dict[str, RunningWorkload] = {}
        self._health_tasks: dict[str, asyncio.Task[None]] = {}
        self._restart_count: dict[str, int] = {}
        self._last_restart_monotonic: dict[str, float] = {}
        self._closed: bool = False

    async def start_all(self) -> None:
        for spec in execution_workloads(self._config):
            running = await self._start_one(spec)
            self._running[spec.name] = running
            logger.info(
                "sandbox.workload.started",
                template_class=spec.template_class.value,
                name=spec.name,
                port=spec.port,
                pid=running.process.pid,
            )
            self._health_tasks[spec.name] = run_with_log_context(
                self._health_loop(spec),
                name=f"sandbox.health.{spec.name}",
                background_kind="supervision",
            )

    async def aclose(self) -> None:
        self._closed = True
        for task in self._health_tasks.values():
            if not task.done():
                _ = task.cancel()
        for name, task in self._health_tasks.items():
            try:
                await task
            except asyncio.CancelledError:
                if not task.cancelled():
                    raise
            except Exception:
                logger.exception("sandbox.health.shutdown_error", name=name)
        self._health_tasks.clear()
        while self._running:
            _, running = self._running.popitem()
            await _stop(running)

    async def _health_loop(self, spec: WorkloadSpec) -> None:
        failures = 0
        while not self._closed:
            await asyncio.sleep(self._config.health_interval_seconds)
            try:
                healthy = await asyncio.wait_for(
                    _probe_health(spec),
                    timeout=self._config.health_probe_timeout_seconds,
                )
            except (OSError, TimeoutError, asyncio.TimeoutError):
                healthy = False
            except Exception:
                logger.exception("sandbox.health.probe_error", name=spec.name)
                continue
            if healthy:
                failures = 0
                continue
            failures += 1
            logger.warning(
                "sandbox.health.failed",
                name=spec.name,
                consecutive_failures=failures,
            )
            if failures >= self._config.health_failure_threshold:
                failures = 0
                await self._restart(spec)

    async def _restart(self, spec: WorkloadSpec) -> None:
        if self._closed:
            return
        now = asyncio.get_running_loop().time()
        last = self._last_restart_monotonic.get(spec.name, 0.0)
        if now - last > self._config.restart_backoff_cap_seconds:
            self._restart_count[spec.name] = 0
        count = self._restart_count.get(spec.name, 0) + 1
        self._restart_count[spec.name] = count
        self._last_restart_monotonic[spec.name] = now
        backoff_base: float = self._config.restart_backoff_base_seconds
        delay: float = min(
            backoff_base * float(1 << (count - 1)),
            self._config.restart_backoff_cap_seconds,
        )
        logger.warning(
            "sandbox.workload.restart",
            name=spec.name,
            restart_count=count,
            backoff_seconds=round(delay, 3),
        )
        running = self._running.get(spec.name)
        if running is not None:
            await _stop(running)
            _ = self._running.pop(spec.name, None)
        await asyncio.sleep(delay)
        if self._closed:
            return
        try:
            replacement = await self._start_one(spec)
        except (OSError, RuntimeError):
            logger.exception("sandbox.workload.restart_failed", name=spec.name)
            return
        self._running[spec.name] = replacement
        logger.warning(
            "sandbox.workload.restarted",
            name=spec.name,
            pid=replacement.process.pid,
        )

    async def _start_one(self, spec: WorkloadSpec) -> RunningWorkload:
        process = await asyncio.create_subprocess_exec(
            *spec.command,
            env=workload_env(spec),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        drain = run_with_log_context(
            _drain(spec.name, process),
            name=f"sandbox.drain.{spec.name}",
            background_kind="supervision",
        )
        running = RunningWorkload(spec=spec, process=process, drain=drain)
        try:
            await _wait_health(spec, process)
        except (OSError, RuntimeError):
            await _stop(running)
            raise
        return running


async def _drain(name: str, process: asyncio.subprocess.Process) -> None:
    stdout = process.stdout
    if stdout is None:
        return
    while True:
        line = await stdout.readline()
        if not line:
            return
        logger.info(
            "sandbox.workload.output",
            name=name,
            line=line.decode("utf-8", errors="replace").rstrip(),
        )


async def _wait_health(spec: WorkloadSpec, process: asyncio.subprocess.Process) -> None:
    deadline = time.monotonic() + _HEALTH_TIMEOUT_SECONDS
    last_error = "no response"
    while time.monotonic() < deadline:
        if process.returncode is not None:
            raise RuntimeError(
                f"sandbox workload {spec.name} exited {process.returncode} before {spec.health_path}"
            )
        try:
            probe = await _probe_health(spec)
        except OSError as exc:
            last_error = str(exc)
            await asyncio.sleep(0.1)
            continue
        if probe:
            return
        last_error = "health probe returned a non-200 status"
        await asyncio.sleep(0.1)
    raise RuntimeError(f"sandbox workload {spec.name} health failed: {last_error}")


async def _probe_health(spec: WorkloadSpec) -> bool:
    """Один HTTP GET health_path. Сброс соединения до готовности granian — OSError вызывающему."""
    reader, writer = await asyncio.open_connection("127.0.0.1", spec.port)
    try:
        writer.write(
            f"GET {spec.health_path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n".encode()
        )
        await writer.drain()
        raw = await reader.read(256)
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
    status_line = raw.split(b"\r\n", 1)[0]
    parts = status_line.split(b" ")
    return len(parts) >= 2 and parts[1] == b"200"


async def _stop(running: RunningWorkload) -> None:
    process = running.process
    if process.returncode is None:
        _ = process.terminate()
        try:
            _ = await asyncio.wait_for(process.wait(), timeout=5)
        except TimeoutError:
            _ = process.kill()
            _ = await process.wait()
    if not running.drain.done():
        _ = running.drain.cancel()
        try:
            await running.drain
        except asyncio.CancelledError:
            return

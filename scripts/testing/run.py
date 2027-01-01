"""Единый запуск проверок Linnex. Make задаёт выбор, координатор владеет стендом."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import signal
import subprocess
import sys
from collections.abc import AsyncGenerator
from contextlib import ExitStack, asynccontextmanager, suppress
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import final
from uuid import uuid4
from xml.etree.ElementTree import ParseError

from core.config.loader import get_config_paths
from core.python_runtime import require_free_threading
from scripts.build.desktop_sidecar import DESKTOP, macos_deployment_target
from scripts.dev.process_env import child_environment
from scripts.gates.registry import GATES
from scripts.testing.corpus import CORPUS_SNAPSHOT
from scripts.testing.docker_engine import (
    desktop_priority,
    desktop_warning,
    engine_failure,
    require_docker,
    stack_failure,
)
from scripts.testing.file_acceptance import ROOT, tree_digest, verify_report
from scripts.testing.inventory import (
    PytestCounts,
    capture_pytest_inventory,
    expected_web,
    functional_steps,
    node_sources,
    pytest_counts,
    required_full_steps,
    stress_steps,
    verify_node,
    verify_pytest,
    verify_rust,
    verify_stress,
    verify_web,
)
from scripts.testing.memory_guard import (
    BackgroundSlots,
    MemoryGuard,
    largest_processes,
    sample_memory,
)
from scripts.testing.paths import CALL_TIMES, UI_WORKERS, write_json
from scripts.testing.ports import local_ports
from scripts.testing.profiles import (
    STRESS_PROFILES,
    device_cases,
    intersects,
    native_capacity,
    needs_live_speech,
    selection,
    stress_environment,
)
from scripts.testing.progress import (
    BrowserProgress,
    Progress,
    PytestProgress,
    StackProgress,
    StressProgress,
    fraction,
)
from scripts.testing.resources import (
    DEFER_MODELS,
    REDUCED_DISPATCH,
    RESOURCE_DIR,
    SERIAL_DISPATCH,
    BrowserProfile,
    RunResources,
    reduced_workers,
    report_startups,
    run_resources,
    startup_status,
)
from scripts.testing.stack import (
    StackManifest,
    TaskiqTrace,
    listen_backlog,
    needs_serial_stack,
    record_taskiq,
    required_stack_stages,
    resolve_pytest_workers,
)
from scripts.testing.stack_lock import STACK_LOCK_FD, StackBusy, resource_lease
from scripts.testing.terminal import Terminal
from tests.fixtures.test_database_env import clear_external_llm_env
from tests.timing.measure import append_jsonl

FUNCTIONAL_BUDGET_SECONDS = 300
# Even --reruns=0 buffers setup reports until teardown. xdist needs the
# successful setup event immediately to release readers of a shared fixture.
PYTEST_SINGLE_ATTEMPT = ("-p", "no:rerunfailures")
# Replace a dead process so untouched items can still run. The crashed item
# stays failed, and Evidence rejects the whole run on any lost worker.
MAX_WORKER_RESTARTS = 4
_PYTHON = (sys.executable, "-m")
_MAKE = ("make", "--no-print-directory")
_STACK = (*_PYTHON, "scripts.testing.stack")
_JS = (*_PYTHON, "scripts.dev.ui_dependencies")


def _config_digest(path: Path) -> bytes | None:
    try:
        return hashlib.sha256(path.read_bytes()).digest()
    except FileNotFoundError:
        return None


async def guard_config(job: asyncio.Task[None], paths: list[Path]) -> str | None:
    """Prevent lazy service imports from reading a different config than the running stack."""
    try:
        initial = {path: _config_digest(path) for path in paths}
        while True:
            _ = await asyncio.wait((job,), timeout=1)
            for path, digest in initial.items():
                if _config_digest(path) != digest:
                    _ = job.cancel()
                    return f"Изменён {path.name} во время прогона. Повторите запуск."
            if job.done():
                return None
    except OSError as error:
        _ = job.cancel()
        return f"Ошибка чтения конфигурации ({type(error).__name__})"


@final
class Run:
    def __init__(self, only: str, *, reports: Path = ROOT / "reports" / "tests") -> None:
        self.started = monotonic()
        self.docker_throttled = False
        self.docker_priority_events: list[dict[str, int | float]] = []
        self.terminal = Terminal.stdout()
        self.functional: set[str] = functional_steps() if not only else set()
        self.functional_seconds: float | None = None
        self.functional_overrun: dict[str, object] | None = None
        self.ready_at: float | None = None
        self.completed_at: float | None = None
        self.only = only
        self.paths = selection(only)
        self.web = only in ("", "ui", "web", "kit")
        self.coverage = not only
        self.profile = os.environ.get("PROFILE") == "1"
        # Browser work and concurrent builds keep the UI budget. Mixed suites
        # can use the remaining CPU and memory for independent backend tests.
        self.build_workers = resolve_pytest_workers(ui=self.web or intersects(self.paths, "tests/ui"))
        ui_only = all(path == "tests/ui" or path.startswith("tests/ui/") for path in self.paths)
        self.stack_workers = self.build_workers if ui_only else resolve_pytest_workers()
        memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        self.initial_memory = sample_memory() if self.coverage else None
        if self.initial_memory is not None and os.environ.get("WORKERS", "").strip() in ("", "auto"):
            # Each full worker imports the whole inventory and retains coverage,
            # browser and service fixtures. Size the pool before collection.
            self.stack_workers = min(
                self.stack_workers, max(3, memory // (9 << 30)), self.initial_memory.collection_slots(),
            )
            self.build_workers = min(self.build_workers, self.stack_workers)
        # Increasing xdist alone must not multiply TaskIQ consumers, UI browsers,
        # native build jobs or concurrent repository scans.
        xdist = os.environ.get("XDIST_WORKERS", "").strip()
        self.workers = self.stack_workers
        if xdist not in ("", "auto"):
            if not xdist.isdecimal() or int(xdist) < 1:
                raise ValueError("XDIST_WORKERS должен быть положительным целым числом")
            self.workers = int(xdist)
        # Linters and repository scans compete for the same cores as cold imports.
        # Share one budget across both producers, including gates launched by web_checks.
        audit_workers = self.build_workers if only else max(1, self.build_workers // 2)
        self.audit_slots = asyncio.Semaphore(min(4, audit_workers))
        self.background = BackgroundSlots(self.initial_memory)
        self.needs_sdk = intersects(self.paths, "tests/sdk/codex_mcp_pilot.py")
        self.needs_desktop = intersects(self.paths, "tests/ui/desktop") or intersects(
            self.paths, "tests/sdk/desktop_mcp_pilot.py"
        )
        self.sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        self.id = uuid4().hex
        self.root = reports / self.id
        self.root.mkdir(parents=True)
        self.junit = self.root / "junit.xml"
        self.cov = ROOT / "reports" / "coverage" / self.id
        self.codes: dict[str, int] = {}
        self.stack_ready = asyncio.Event()
        self.stack_pids: tuple[int, ...] = ()
        self.devices_ready = asyncio.Event()
        self.stack_owners: list[int] = []
        self.interrupted_by: str | None = None
        self.taskiq = TaskiqTrace()
        self.native_jobs = native_capacity(cpus=os.process_cpu_count() or 1, memory=memory)
        self.native_slots = asyncio.Semaphore(self.native_jobs)
        self.native_owners: set[str] = set()
        self.native_waiting: dict[str, float] = {}
        self.progress: dict[str, Progress] = {}
        self.pytest_suites: dict[str, PytestCounts] = {}
        self.gate_names: set[str] = set()
        self.starts: dict[str, float] = {}
        self.durations: dict[str, float] = {}
        self.status: dict[str, str] = {}
        self.required: set[str] = required_full_steps() if not only else set()
        if only == "k6":
            self.required = stress_steps() | {"stack", "sandbox-kit", "resources", "cleanup"}
        self.env = {
            **child_environment(),
            "WORKERS": str(self.stack_workers),
            "PLATFORM_TEST_PROFILE_RUNTIME": str(int(self.profile)),
            "CARGO_BUILD_JOBS": str(max(1, self.build_workers // 2)),
            "PYTHONUNBUFFERED": "1",
            "TEST_RUN_DIR": str(self.root),
            CORPUS_SNAPSHOT: str(self.root / "example-docs.json"),
            "LOGGING__LEVEL": "WARNING",
            "TEST_COVERAGE": str(int(self.coverage)),
            "COV_RUN_ID": self.id,
            "COVERAGE_FILE": str(self.cov / ".coverage"),
        }

        clear_external_llm_env(self.env)
        for key in (
            CALL_TIMES,
            UI_WORKERS,
            "XDIST_WORKERS",
            "PYTEST_ADDOPTS",
            "TEST_STRESS_TOKEN",
            "INFERENCE__INFRA__ENABLED_WORKERS",
            STACK_LOCK_FD,
            RESOURCE_DIR,
        ):
            _ = self.env.pop(key, None)
        if only != "kit":
            _ = self.env.pop("PUBLISH_UI_GUIDES", None)
        if not only:
            # Only the isolated sandbox profile is valid for the managed device suite.
            self.env["PUSH_PROFILE"] = "test"
            _ = self.env.pop("PUSH_TEST_FCM_FILE", None)
        if only in ("", "k6"):
            _ = self.env.pop("TEST_STACK_ONLY", None)
            _ = self.env.pop("UI_E2E_WORKER", None)
            for key in list(self.env):
                if key.startswith(("LINNEX_SIM_", "K6_", "STRESS_")):
                    del self.env[key]
        if needs_live_speech(self.paths):
            self.env.update(
                VOICE__STT__INFERENCE__ENABLED="true",
                VOICE__TTS__INFERENCE__ENABLED="true",
            )

    @property
    def wait_for_stack(self) -> bool:
        # A full run promises every suite. Focused runs can opt into the queue.
        return self.env.get("WAIT_FOR_STACK", "0" if self.only else "1") == "1"

    async def progress_line(self, now: float) -> str:
        parts: list[str] = []
        if self.status.get("stack-wait", "").startswith("BLOCKED"):
            parts.append("стенд занят · pytest не запустится · для ожидания WAIT_FOR_STACK=1")
        elif "stack-wait" in self.starts:
            owner = f" · PID {self.stack_owners[-1]}" if self.stack_owners else ""
            parts.append(f"ждём стенд{owner} · {now - self.starts['stack-wait']:.0f}с")
        elif self.status.get("stack", "").startswith("FAILED"):
            parts.append(f"стенд не поднялся · {self.status['stack']}")
        if self.gate_names:
            done = sum(name in self.durations for name in self.gate_names)
            if done < len(self.gate_names):
                parts.append(f"гейты {fraction(done, len(self.gate_names))}")
        other: list[str] = []
        for name, start in tuple(self.starts.items()):
            if name.startswith("gate-") or name == "stack-wait":
                continue
            if not (progress := self.progress.get(name)):
                other.append(f"{name} {now - start:.0f}с")
                continue
            try:
                detail = await asyncio.to_thread(progress.read)
            except (OSError, ValueError):
                detail = "ожидание данных"
            if name in self.starts:
                title = name
                if isinstance(progress, PytestProgress) and progress.ids and not progress.not_collected and not self.terminal.color:
                    title += " завершено"
                parts.append(f"{title} {detail}")
        if other:
            parts.append(other[0] + (f" и ещё {len(other) - 1}" if len(other) > 1 else ""))
        if self.native_waiting:
            owners = ", ".join(sorted(self.native_owners))
            waiting = ", ".join(f"{job} {now - start:.0f}с" for job, start in self.native_waiting.items())
            reason = f"слот занят {owners}" if owners else "очередь фоновых проверок"
            if not owners and self.background.devices_deferred:
                reason = "устройства ждут свободной памяти или завершения pytest"
            parts.append(f"{reason} · ждут {waiting}")
        flows, idle_ms = self.taskiq.flows
        if flows is not None and (not flows.idle or self.taskiq.phase.startswith("k6-")):
            lag = flows.lag if flows.lag is not None else "?"
            age = f" · без подтверждения до {idle_ms // 1000}с в выборке" if idle_ms >= 10_000 else ""
            parts.append(f"Flows · выдано без подтверждения {flows.pending} · в очереди {lag} · потребителей {flows.consumers}{age}")
        separator = self.terminal.continuation if self.terminal.color else " | "
        return separator.join(parts)

    async def show_progress(self) -> None:
        next_priority_check = self.started + 30
        while True:
            await asyncio.sleep(5)
            now = monotonic()
            if now >= next_priority_check and ("stack" in self.starts or "pytest" in self.starts):
                await self._report_docker_priority()
                next_priority_check = now + 30
            if line := await self.progress_line(now):
                print(f"{self.terminal.elapsed(now - self.started)}  {line}", flush=True)

    async def _report_docker_priority(self) -> None:
        priority = await asyncio.to_thread(desktop_priority)
        if priority is None:
            return
        warning = desktop_warning(priority)
        if bool(warning) != self.docker_throttled:
            self.docker_throttled = bool(warning)
            self.docker_priority_events.append({"seconds": round(monotonic() - self.started, 2), "priority": priority})
            print(warning or f"Docker Desktop · приоритет восстановлен (PRI {priority})", flush=True)

    def result(self, name: str, status: str, *, checked: int | None = None) -> None:
        if name == "stack" and status.startswith("FAILED") and (progress := self.progress.get(name)):
            # Capture before cleanup removes the temporary per-stage receipts.
            with suppress(OSError, ValueError):
                status += f" · {progress.read()}"
            with suppress(OSError):
                if reason := stack_failure(self.root / "stack.log"):
                    status += f" · {reason}"
        self.status[name] = status
        now = monotonic()
        if status == "RUNNING":
            self.starts[name] = now
        elif name in self.starts:
            self.durations[name] = round(now - self.starts.pop(name), 2)
        elapsed = round(now - self.started, 2)
        if name not in self.gate_names or status not in {"RUNNING", "OK"}:
            display = "INCOMPLETE" if name == "overall" and status == "OK" and self.pytest_skipped else status
            print(self.terminal.step(elapsed, name, display, checked), flush=True)
        if name == "stack" and status == "OK":
            self.ready_at = now
        if name == "cleanup" and status == "RUNNING":
            self.completed_at = now
        elif self.completed_at is not None and status != "RUNNING" and name not in {
            "cleanup", "resources", "coverage", "files-matrix", "tree", "overall",
        }:
            # Independent jobs (web, Rust and gates) can outlive the stack.
            self.completed_at = now
        if name in self.functional and self.ready_at is not None and self.functional_seconds is None:
            if all(self.status.get(step, "RUNNING") != "RUNNING" for step in self.functional):
                self.functional_seconds = now - self.ready_at
                print(f"Функциональные тесты и UI · {self.functional_seconds:.2f} с после готовности стека", flush=True)
        self._summary(now)

    def report_functional_overrun(self) -> None:
        """Snapshot the critical path even when no subprocess finishes for minutes."""
        if self.ready_at is None or self.functional_seconds is not None or self.functional_overrun is not None:
            return
        now = monotonic()
        running = {name: round(now - self.starts[name], 2) for name in sorted(self.functional & self.starts.keys())}
        self.functional_overrun = {
            "after_stack_seconds": round(now - self.ready_at, 2),
            "running_seconds": running,
            "not_started": sorted(self.functional - self.status.keys()),
            **self.native_activity(now),
        }
        self._summary(now)
        print(
            f"Бюджет {FUNCTIONAL_BUDGET_SECONDS} с исчерпан · выполняются {', '.join(running)}"
            + f" · заняли слот {', '.join(sorted(self.native_owners)) or '—'}"
            + f" · ждут {', '.join(self.native_waiting) or '—'}",
            flush=True,
        )

    def observe_stack_owner(self, pid: int) -> None:
        if not self.stack_owners or self.stack_owners[-1] != pid:
            self.stack_owners.append(pid)
        self._summary(monotonic())

    @property
    def pytest_skipped(self) -> int:
        return sum(counts.skipped for counts in self.pytest_suites.values())

    def _summary(self, now: float) -> None:
        active = None if self.ready_at is None else (self.completed_at or now) - self.ready_at
        no_skips = not self.pytest_skipped
        functional_passed = (
            no_skips and self.functional_seconds is not None
            and self.status.get("network-ui", "OK") == "OK"
            and not self.taskiq.functional_loss
            and all(self.status.get(step) == "OK" for step in self.functional)
        )
        summary = {
            "sha": self.sha,
            "controller_pid": os.getpid(),
            "stack_wait_owner_pids": self.stack_owners,
            "only": self.only,
            "workers": self.workers,
            "stack_workers": self.stack_workers,
            "initial_memory": asdict(self.initial_memory) if self.initial_memory else None,
            "docker_priority_events": self.docker_priority_events,
            "build_workers": self.build_workers,
            "native_jobs": self.native_jobs,
            "elapsed": round(now - self.started, 2),
            "after_stack_seconds": None if active is None else round(active, 3),
            "functional_seconds": None if self.functional_seconds is None else round(self.functional_seconds, 3),
            "functional_passed": functional_passed,
            "within_300s_functional": functional_passed and self.functional_seconds is not None and self.functional_seconds <= FUNCTIONAL_BUDGET_SECONDS,
            "functional_overrun": self.functional_overrun,
            "taskiq": self.taskiq.peaks if "cleanup" in self.status else {},
            "pytest_suites": {name: counts.model_dump() for name, counts in self.pytest_suites.items()},
            "steps": self.status,
            "seconds": self.durations,
            "missing_steps": sorted(self.required - self.status.keys()),
            "full_passed": no_skips and not self.only and self.status.get("overall") == "OK",
        }
        write_json(self.root / "summary.json", summary)

    async def step(
        self,
        name: str,
        *command: str,
        cwd: Path = ROOT,
        fd: int | None = None,
        extra: dict[str, str] | None = None,
        timeout: float = 5400,
    ) -> bool:
        env = self.env.copy()
        if sys.platform == "darwin" and name.startswith("desktop-"):
            # Tauri sets this for the updater. Changing it between Cargo calls
            # invalidates the shared native dependencies of the whole workspace.
            env["MACOSX_DEPLOYMENT_TARGET"] = macos_deployment_target()
        if extra:
            env.update(extra)
        if fd is not None:
            env[STACK_LOCK_FD] = str(fd)
        log = self.root / f"{name}.log"
        self.result(name, "RUNNING")
        with log.open("wb") as output:
            try:
                child = await asyncio.create_subprocess_exec(
                    *command,
                    env=env,
                    cwd=cwd,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    pass_fds=() if fd is None else (fd,),
                )
            except OSError as error:
                self.result(name, f"BLOCKED {error}")
                return False
            try:
                code = await asyncio.wait_for(child.wait(), timeout)
            except (TimeoutError, asyncio.CancelledError) as exc:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                    _ = await asyncio.wait_for(child.wait(), 10)
                except TimeoutError:
                    os.killpg(child.pid, signal.SIGKILL)
                    _ = await child.wait()
                except ProcessLookupError:
                    pass
                reason = f"timeout={timeout:g}s" if isinstance(exc, TimeoutError) else "cancelled"
                self.result(name, f"INTERRUPTED {reason} {log.name}")
                if isinstance(exc, asyncio.CancelledError):
                    raise
                return False
        self.codes[name] = code
        self.result(name, "OK" if code == 0 else f"FAILED ({code}) {log.name}")
        return code == 0

    async def node_tests(self) -> None:
        sources = node_sources(ROOT)
        if not sources:
            self.result("node", "FAILED no Node tests")
            return
        receipt = self.root / "node.xml"
        async with self.background.slot(independent=True):
            _ = await self.step(
                "node",
                *_JS,
                "node",
                "--test",
                "--test-reporter=junit",
                f"--test-reporter-destination={receipt}",
                *sources,
            )
        try:
            count = verify_node(ROOT, receipt, sources)
        except (OSError, SyntaxError, ValueError, ParseError) as exc:
            self.result("node-evidence", f"FAILED {str(exc)[:500]}")
        else:
            self.result("node-evidence", "OK", checked=count)

    async def web_tests(self, name: str, script: str, *options: str) -> None:
        receipt = self.root / f"{name}.json"
        if name in ("browser", "touch"):
            try:
                expected = await asyncio.to_thread(expected_web, ROOT, name)
            except (OSError, ValueError) as exc:
                self.result(name, "BLOCKED inventory")
                self.result(f"{name}-evidence", f"FAILED {exc}")
                return
            self.progress[name] = BrowserProgress(self.root / f"{name}.log", expected)
            options = (*options, "--port", str(local_ports(1)[0]))
        if name == "unit":
            options = (*options, "--reporter=json", f"--outputFile={receipt}")
        args = ("--", *options) if options else ()
        async with self.background.slot(independent=True, heavy=name in ("unit", "browser")):
            _ = await self.step(
                name, *_JS, "npm", "run", script, *args, extra={"WTR_RECEIPT": str(receipt)}
            )
        try:
            count = verify_web(ROOT, name, receipt)
        except (OSError, ValueError) as exc:
            self.result(f"{name}-evidence", f"FAILED {str(exc)[:500]}")
        else:
            self.result(f"{name}-evidence", "OK", checked=count)

    async def audit(self, name: str, *command: str) -> None:
        async with self.audit_slots, self.background.slot(
            independent=True, heavy=name in ("basedpyright", "ui-typecheck"),
        ):
            _ = await self.step(name, *command)

    async def gates(self) -> None:
        # Unittest discovery of MobileDiscoveryTest is already part of the full pytest inventory.
        async with asyncio.TaskGroup() as tasks:
            for gate in GATES:
                if self.only == "static" and not gate.suites.intersection(("lint", "static")):
                    continue
                if self.web and self.only and "lint_ts" not in gate.suites:
                    continue
                if not self.only and gate.name == "repo.mobile_stores":
                    continue
                self.gate_names.add(f"gate-{gate.name}")
                _ = tasks.create_task(self.audit(f"gate-{gate.name}", *gate.command))
        count = len(self.gate_names)
        failed = sum(self.status[name] != "OK" for name in self.gate_names)
        print(f"Гейты {fraction(count, count)} · ошибок {failed}", flush=True)

    async def browser(self) -> None:
        # A second coordinator used to launch a second Chromium/WebKit matrix,
        # Vitest and the same gates while the first one was still running.
        self.result("web-wait", "RUNNING")
        try:
            async with resource_lease(wait=True, web=True):
                self.result("web-wait", "OK")
                await self.web_checks()
        finally:
            if "web-wait" in self.starts:
                self.result("web-wait", "INTERRUPTED")

    async def standalone_ui_build(self) -> None:
        # A concurrent stack owns its served chunks. Exercise the same publish
        # pipeline here without replacing files under its open pages.
        with TemporaryDirectory(prefix="ui-", dir=self.root) as output:
            _ = await self.step("ui-build", *_MAKE, "ui-build", extra={"LINNEX_UI_BUILD_ROOT": output})

    async def web_checks(self) -> None:
        args = (
            f"--coverage.reportsDirectory={self.cov / 'js'}",
            "--coverage.reporter=lcov",
            "--coverage.reporter=html",
            "--coverage.reporter=text",
        )
        async with asyncio.TaskGroup() as jobs:
            _ = jobs.create_task(self.node_tests())
            _ = jobs.create_task(self.audit("ui-typecheck", *_JS, "npm", "run", "typecheck:ui"))
            # Touch already fills the shared page budget across Chromium and WebKit.
            # Keep their render loops responsive during cold module loading.
            await self.web_tests("touch", "test:core-touch")
            if self.only == "web":
                _ = jobs.create_task(self.standalone_ui_build())
            _ = jobs.create_task(self.web_tests("browser", "test:core-browser"))
            _ = jobs.create_task(self.web_tests("unit", "test:core-unit", *args, "--maxWorkers", str(self.build_workers)))
            _ = jobs.create_task(self.gates())

    async def sdk(self) -> None:
        if await self.step("sdk-build", *_PYTHON, "tests.sdk.typescript"):
            _ = await self.step("sdk-test", *_JS, "npm", "--prefix", "sdk/typescript", "run", "test")
        else:
            self.result("sdk-test", "BLOCKED sdk-build")

    async def stack_stage_available(self, stage: str, *, starting: bool = False) -> bool:
        """Stop waiting on the first failed build or when stack startup exits."""
        directory = Path(self.env[RESOURCE_DIR])
        while not self.stack_ready.is_set():
            record = startup_status(directory, stage)
            if record and (starting or record.status != "starting"):
                return record.status != "failed"
            await asyncio.sleep(0.1)
        return self.status.get("stack") == "OK"

    def native_activity(self, now: float) -> dict[str, object]:
        return {
            "owners": sorted(self.native_owners),
            "waiting": {job: round(now - start, 3) for job, start in self.native_waiting.items()},
        }

    @asynccontextmanager
    async def native_slot(self, name: str, *, device: bool = False) -> AsyncGenerator[None]:
        """Track each handoff, including cancelled waiters and changes of owner."""
        def snapshot() -> None:
            now = monotonic()
            append_jsonl(self.root / "native-slots.jsonl", {
                "elapsed": round(now - self.started, 3), **self.native_activity(now),
            })

        self.native_waiting[name] = monotonic()
        try:
            if self.native_slots.locked() or (device and self.background.devices_deferred):
                snapshot()
            async with self.native_slots, self.background.slot(device=device):
                self.durations[f"{name}-wait"] = round(monotonic() - self.native_waiting.pop(name), 3)
                self.native_owners.add(name)
                snapshot()
                yield
        finally:
            _ = self.native_waiting.pop(name, None)
            self.native_owners.discard(name)
            snapshot()

    async def desktop(self) -> None:
        async def build(step: str) -> bool:
            return await self.step(step, *_PYTHON, "tests.ui.desktop.binaries", step)

        if not await build("desktop-prepare"):
            self.result("desktop-binary", "BLOCKED desktop-prepare")
            return
        # The embedded frontend is the only stack artifact Cargo needs.
        # Migrations and service readiness may still be in progress.
        if not await self.stack_stage_available("ui-build"):
            self.result("desktop-binary", "BLOCKED stack")
            return
        async with self.native_slot("desktop-build"):
            built = await build("desktop-binary")
            if built and intersects(self.paths, "tests/ui/desktop/test_native_updater.py"):
                _ = await build("desktop-updater")
        if self.only == "agent-access":
            await self.rust("desktop-cli", DESKTOP, "-p", "linnex-core", case="mcp_install")
        if not self.only:
            await self.desktop_rust()

    async def desktop_rust(self) -> None:
        # --include-ignored runs the isolated native CLI round trip in this same suite.
        await self.rust("desktop-rust", DESKTOP, "--workspace", "--all-targets")
        await self.rust("desktop-doc", DESKTOP, "--workspace", "--doc")

    async def rust(self, name: str, cwd: Path, *targets: str, case: str = "") -> None:
        # Use the same cwd and pinned toolchain for both invocations. --list runs no tests.
        command = ("cargo", "test", "--color", "never", "--locked", *targets)
        if case:
            command = (*command, case)
        command = (*command, "--", "--format", "pretty", "--include-ignored")
        async with self.background.slot(independent=True):
            _ = await self.step(f"{name}-list", *command, "--list", cwd=cwd)
            _ = await self.step(name, *command, cwd=cwd)
        try:
            count = verify_rust(
                self.root / f"{name}-list.log", self.root / f"{name}.log",
                docs_only="--doc" in targets, filtered=bool(case),
            )
        except (OSError, ValueError) as exc:
            self.result(f"{name}-evidence", f"FAILED {str(exc)[:500]}")
        else:
            self.result(f"{name}-evidence", "OK", checked=count)

    async def pytest_suite(
        self, name: str, directory: Path, paths: tuple[str, ...], *command: str, fd: int,
        extra: dict[str, str] | None = None, timeout: float = 5400,
    ) -> None:
        evidence = "evidence" if name == "pytest" else f"{name}-evidence"
        try:
            inventory = await asyncio.to_thread(capture_pytest_inventory, ROOT, directory, paths)
        except (OSError, SyntaxError, ValueError) as exc:
            self.result(evidence, f"FAILED {str(exc)[:500]}")
            self.result(name, "BLOCKED inventory")
            return
        if name == "pytest":
            # Full collection imports the entire platform in every worker. Let the
            # CPU model queue drain first, then overlap collection with Flows seed.
            stage = "seed-networkle" if not self.only else "readiness"
            if not await self.stack_stage_available(stage, starting=bool(self.only) and not self.profile):
                self.result(name, "BLOCKED stack")
                return
        self.progress[name] = PytestProgress(directory, self.terminal, inventory)
        try:
            _ = await self.step(name, *command, fd=fd, extra=extra, timeout=timeout)
        finally:
            # SIGINT stops the child too. Preserve partial evidence without swallowing cancellation.
            summary = None
            status = "OK"
            try:
                summary = await asyncio.to_thread(verify_pytest, ROOT, directory, inventory)
            except (OSError, SyntaxError, ValueError, ParseError) as exc:
                status = f"FAILED {str(exc)[:500]}"
            try:
                counts = await asyncio.to_thread(pytest_counts, directory, summary, inventory)
            except (OSError, ValueError) as exc:
                counts = None
                if summary is not None:
                    status = f"FAILED {str(exc)[:500]}"
            if counts is not None:
                self.pytest_suites[name] = counts
                print(f"{name} · {self.terminal.pytest_summary(counts)}", flush=True)
            if self.status.get(name, "").startswith("INTERRUPTED") and status.startswith("FAILED"):
                status = status.replace("FAILED", "INTERRUPTED", 1)
            self.result(evidence, status)

    async def python(self, fd: int) -> None:
        # Cover inventory, cold collection and early failure as well as dispatch.
        await self.background.pytest_running(True)
        try:
            await self.python_checks(fd)
        finally:
            await self.background.pytest_running(False)

    async def python_checks(self, fd: int) -> None:
        profile = (*_PYTHON, "scripts.testing.db_profile")
        if self.profile:
            _ = await self.stack_ready.wait()
            if self.status.get("stack") != "OK":
                return
            _ = await self.step("db-reset", *profile, "reset")
        coverage = ("--cov=apps", "--cov=core", "--cov-report=") if self.coverage else ()
        await self.pytest_suite(
            "pytest", self.root, self.paths,
            *_PYTHON,
            "pytest",
            "-p",
            "scripts.testing.evidence",
            "--evidence-dir",
            str(self.root),
            "-o",
            f"cache_dir={self.root / 'cache'}",
            "-o",
            f"junit_suite_name=desktop-{self.sha}",
            "--junitxml",
            str(self.junit),
            "-n",
            str(self.workers),
            "--dist=load",
            f"--max-worker-restart={MAX_WORKER_RESTARTS}",
            *PYTEST_SINGLE_ATTEMPT,
            *coverage,
            *self.paths,
            fd=fd,
            extra={CALL_TIMES: str(self.root.parent / ".call-times.json"), UI_WORKERS: str(self.build_workers)},
            timeout=float(os.environ.get("PYTEST_COMMAND_TIMEOUT_SECONDS", "5400" if self.only else "21600")),
        )
        if self.only in ("", "sandbox"):
            _ = await self.step(
                "sandbox-matrix", *_PYTHON, "scripts.testing.sandbox_coverage", str(self.junit)
            )
        if self.only in ("", "ui"):
            _ = await self.step(
                "desktop-matrix",
                *_PYTHON,
                "scripts.gates.desktop.coverage_matrix",
                "--junit",
                str(self.junit),
                "--sha",
                self.sha,
            )
        if self.profile:
            workers_profile = (*_PYTHON, "scripts.testing.pytest_workers_profile")
            _ = await self.step(
                "workers-collect",
                *workers_profile,
                "collect",
                "--run-id",
                self.id,
                "--workers",
                str(self.workers),
                "--exit-code",
                str(self.codes.get("pytest", 1)),
                "--max-worker-restart",
                str(MAX_WORKER_RESTARTS),
            )
            _ = await self.step("workers-report", *workers_profile, "report", "--run-id", self.id)
            for action in ("collect", "report"):
                _ = await self.step(f"db-{action}", *profile, action, "--run-id", self.id)

    async def release_devices(self, python: asyncio.Task[None] | None) -> None:
        # Keep driver builds and sender checks concurrent with startup. Booting
        # emulators during xdist imports starves both the WebView and collection.
        # A failed controller must not strand the independent device suites.
        while python is not None and not python.done():
            dispatch = startup_status(Path(self.env[RESOURCE_DIR]), "pytest-dispatch")
            if dispatch and dispatch.status != "starting":
                break
            _ = await asyncio.wait((python,), timeout=0.25)
        self.devices_ready.set()

    async def mobile(self, fd: int) -> None:
        if not await self.step("mobile-prepare", *_JS, "--mobile"):
            self.result("ios-driver", "BLOCKED mobile-prepare")
            return
        async with asyncio.TaskGroup() as jobs:
            driver = jobs.create_task(self.step("ios-driver", "bash", "mobile/scripts/webdriver.sh", "build"))
            _ = jobs.create_task(self.devices("android", fd, push=True))
            _ = jobs.create_task(self.devices("android", fd, push=False))
            _ = jobs.create_task(self.devices("ios", fd, driver=driver))

    async def devices(
        self, platform: str, fd: int, *, push: bool | None = None, driver: asyncio.Task[bool] | None = None,
    ) -> None:
        fcm_ready = False
        if platform == "android" and push is not False and self.env.get("PUSH_PROFILE") == "test":
            fcm_ready = await self.step(
                "android-fcm", *_MAKE, "mobile-push-check",
                extra={"PUSH_CHECK_OAUTH": "1", "PRODUCT": "", "ANDROID_GOOGLE_SERVICES_JSON_BASE64": ""},
            )
        _ = await self.devices_ready.wait()
        if self.status.get("stack") != "OK":
            return
        for index, case in enumerate(device_cases(platform)):
            if push is not None and case.push != push:
                continue
            name = f"{platform}-{case.name}"
            blocked = None
            if platform == "ios" and case.options.get("FILES") and (driver is None or not await driver):
                blocked = "BLOCKED ios-driver"
            elif case.push and self.env.get("PUSH_PROFILE") != "test":
                blocked = "BLOCKED requires PUSH_PROFILE=test"
            elif platform == "android" and case.push and not fcm_ready:
                blocked = "BLOCKED android-fcm"
            if blocked:
                self.result(name, blocked)
                if case.pytest_paths:
                    self.result(f"{name}-evidence", blocked)
                continue
            directory = self.root / name
            directory.mkdir()
            extra = case.environment(index)
            if case.push and fcm_ready:
                extra["LINNEX_SIM_FCM_CHECKED"] = "1"
            extra["TEST_RUN_DIR"] = str(directory)
            extra["LINNEX_PYTEST_PYTHON"] = sys.executable
            command = ("bash", "mobile/scripts/native-resume.sh", platform, *case.pytest_paths)
            # Admit one case at a time per slot so all lanes can make progress.
            async with self.native_slot(name, device=True):
                if case.pytest_paths:
                    await self.pytest_suite(name, directory, case.pytest_paths, *command, fd=fd, extra=extra)
                else:
                    _ = await self.step(name, *command, extra=extra)

    async def worktracker_load(self, fd: int) -> None:
        load_test = (
            "tests/worktracker/api/test_created_tasks_http.py::test_concurrent_personal_catalog"
        )
        directory = self.root / "worktracker-load"
        directory.mkdir()
        await self.pytest_suite(
            "worktracker-load", directory, (load_test,),
            *_PYTHON,
            "pytest",
            "-p",
            "scripts.testing.evidence",
            "--evidence-dir",
            str(directory),
            "--junitxml",
            str(directory / "junit.xml"),
            "--worktracker-http-load",
            *PYTEST_SINGLE_ATTEMPT,
            "-n0",
            load_test,
            fd=fd,
            extra={"TEST_RUN_DIR": str(directory)},
        )

    async def stress(self) -> None:
        from scripts.testing.stack import wait_for_taskiq_idle

        command = ("bash", "scripts/stress/run.sh")
        bundle = {"STRESS_BUNDLE": str(self.root / "flows.js"), "SERVICE": "flows", "STRESS_NON_INTERACTIVE": "1"}
        if not await self.step("k6-build", *command, "--build", extra=bundle):
            for profile in STRESS_PROFILES:
                self.result(f"k6-{profile}", "BLOCKED k6-build")
            return
        # All profiles measure the same Flows queue. Concurrent profiles change
        # the requested arrival rate and block the smoke probe behind hard.
        for profile in STRESS_PROFILES:
            name = f"k6-{profile}"
            wait = f"{name}-wait"
            self.taskiq.phase = wait
            self.result(wait, "RUNNING")
            try:
                await wait_for_taskiq_idle("flows_worker")
            except TimeoutError as exc:
                self.result(wait, "FAILED queue")
                self.result(name, f"BLOCKED {exc}")
                self.result(f"{name}-evidence", "BLOCKED queue")
                continue
            except asyncio.CancelledError:
                self.result(wait, "INTERRUPTED")
                raise
            self.result(wait, "OK")
            self.taskiq.phase = name
            env = stress_environment(profile, str(self.root / name))
            self.progress[name] = StressProgress(self.root / f"{name}.log")
            _ = await self.step(name, *command, extra={**bundle, **env})
            try:
                count = verify_stress(self.root / name / "summary.json")
            except (OSError, ValueError) as exc:
                self.result(f"{name}-evidence", f"FAILED {str(exc)[:500]}")
            else:
                self.result(f"{name}-evidence", "OK", checked=count)

    async def sandbox_load(self, fd: int) -> None:
        # Each capacity measurement owns the same VM pool for its entire sample.
        for suite in ("kata_load", "sandbox_load"):
            _ = await self.step(
                suite,
                *_PYTHON,
                f"scripts.testing.{suite}",
                "--count",
                "30",
                "--clients",
                "1",
                "4",
                fd=fd,
            )
        for mode in ("hot", "transport"):
            _ = await self.step(
                f"latency-{mode}",
                *_PYTHON,
                "scripts.testing.sandbox_latency",
                "--count",
                "3",
                f"--{mode}",
                fd=fd,
            )

    async def platform(self) -> None:
        self.result("stack-wait", "RUNNING")
        try:
            async with resource_lease(wait=self.wait_for_stack, observe=self.observe_stack_owner) as lease:
                self.result("stack-wait", "OK")
                if self.only == "desktop-rust":
                    if await self.step("desktop-prepare", *_MAKE, "desktop-prepare"):
                        await self.desktop_rust()
                    return
                fd = lease.fileno()
                # Prewarm only broad suites with a guaranteed Chromium consumer.
                warm: frozenset[BrowserProfile] = frozenset()
                if set(self.paths).intersection({"tests", "tests/ui", "tests/ui/e2e", "tests/ui/perf", *selection("kit")}):
                    warm = frozenset({"chromium"})
                with run_resources(warm=warm) as resources:
                    self.env[RESOURCE_DIR] = str(resources.directory)
                    stages = required_stack_stages(self.env.get("TEST_STACK_ONLY", ""))
                    self.progress["stack"] = StackProgress(resources.directory, stages)
                    try:
                        # An unhealthy stack cancels only its dependent jobs.
                        # The owner still joins the sampler and performs cleanup.
                        with ExitStack() as monitors:
                            async with asyncio.TaskGroup() as dependent:
                                job = dependent.create_task(self.on_stack(fd, monitors))
                                if reason := await guard_config(job, get_config_paths()):
                                    self.result("stack-config", f"FAILED {reason}")
                    finally:
                        _ = self.env.pop(RESOURCE_DIR)
                        required = stages | warm | ({"pytest-dispatch"} if self.paths else set[str]())
                        await self._join_cleanup(fd, resources, required)
        except StackBusy as error:
            self.result("stack-wait", f"BLOCKED {error}")
        except RuntimeError as error:
            step = "stack-wait" if "stack-wait" in self.starts else "platform"
            self.result(step, f"FAILED {error}")
        finally:
            if "stack-wait" in self.starts:
                self.result("stack-wait", "INTERRUPTED")

    async def _join_cleanup(self, fd: int, resources: RunResources, required: frozenset[str]) -> None:
        # Keep the lease and resource directory alive until the stack is down.
        # A cancellation during shutdown must still be reported to the caller.
        cleanup = asyncio.create_task(self._close_stack(fd, resources, required))
        interrupted = False
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                interrupted = True
        cleanup.result()
        if interrupted:
            raise asyncio.CancelledError

    async def _close_stack(self, fd: int, resources: RunResources, required: frozenset[str]) -> None:
        resources.stop()
        if self.taskiq.exited:
            reason = await asyncio.to_thread(engine_failure)
            failures = ", ".join(self.taskiq.exited.values())
            self.result("stack-health", "FAILED " + (f"{reason} · " if reason else "") + failures)
        _ = await self.step("cleanup", *_STACK, "down", fd=fd, timeout=120)
        closed = False
        try:
            await resources.wait_closed()
            closed = True
        finally:
            # The per-run directory disappears on exit, even if a browser failed to close.
            # A cancelled startup cannot publish downstream receipts.
            # Still report every attempted stage that actually failed.
            failed = report_startups(
                resources.directory, self.root / "resources.json",
                required=required if self.status.get("stack") == "OK" else frozenset(),
            )
            if not closed:
                failed.append("UI shutdown")
            if failed == ["pytest-dispatch"] and self.status.get("pytest", "").startswith("INTERRUPTED"):
                self.result("resources", "INTERRUPTED pytest-dispatch")
            else:
                self.result("resources", f"FAILED {', '.join(failed)}" if failed else "OK")

    async def on_stack(self, fd: int, monitors: ExitStack) -> None:
        # These builds write shared target directories. A queued or rejected
        # coordinator must never overwrite a running suite's inputs.
        async with asyncio.TaskGroup() as jobs:
            if self.needs_desktop:
                _ = jobs.create_task(self.desktop())
            if self.needs_sdk:
                _ = jobs.create_task(self.sdk())
            if not self.only:
                _ = jobs.create_task(self.mobile(fd))
            python = jobs.create_task(self.python(fd)) if self.paths else None
            try:
                ready = await self.step(
                    "stack", *_STACK, "up", "--infra", fd=fd,
                    extra={
                        "XDIST_WORKERS": str(self.workers),
                        "TEST_ROUTER_CONSOLE": str(int(intersects(self.paths, "tests/ui/e2e/test_router_connections.py"))),
                    },
                )
            finally:
                self.stack_ready.set()
            kit = startup_status(Path(self.env[RESOURCE_DIR]), "sandbox-kit")
            if kit is not None or self.only in ("", "sandbox", "k6"):
                self.result("sandbox-kit", "OK" if kit and kit.status == "ready" else "BLOCKED stack.log")
            if not ready:
                self.devices_ready.set()
                if python is not None:
                    if python.cancel():
                        _ = await asyncio.gather(python, return_exceptions=True)
                    self.result("pytest", "BLOCKED stack")
                return
            processes = StackManifest.load().processes
            self.stack_pids = tuple(process.pid for process in processes)
            _ = monitors.enter_context(record_taskiq(self.root / "taskiq.jsonl", processes, self.taskiq))
            if not self.only:
                budget = asyncio.get_running_loop().call_later(FUNCTIONAL_BUDGET_SECONDS, self.report_functional_overrun)
                _ = monitors.callback(budget.cancel)
                await self.release_devices(python)

        if not self.only:
            self.taskiq.phase = "performance"
            # Collect latency metrics after all functional traffic has drained.
            _ = await self.step(
                "lighthouse",
                "bash",
                "mobile/scripts/run-lighthouse-ci.sh",
                extra={"PWA_LIGHTHOUSE_URL": "http://localhost:9004/"},
            )
            await self.worktracker_load(fd)
            await self.sandbox_load(fd)
        # k6 drives real code nodes through the same Sandbox. A saturated
        # queue also affects consumers after k6 has exited.
        if self.only in ("", "k6"):
            await self.stress()

    async def watch_memory(self, job: asyncio.Task[int]) -> None:
        guard = MemoryGuard()
        next_snapshot = 0.0
        with (self.root / "memory.jsonl").open("w") as log:
            while not job.done():
                sample = await asyncio.to_thread(sample_memory)
                previous = guard.throttled
                reduced = guard.reduced_dispatch
                serial = guard.serial_dispatch
                reason = guard.observe(sample)
                await self.background.throttle(guard.throttled, available_mib=sample.available_mib)
                if not reason and (directory := self.env.get(RESOURCE_DIR)):
                    for name, enabled in (
                        (REDUCED_DISPATCH, guard.reduced_dispatch),
                        (SERIAL_DISPATCH, guard.serial_dispatch),
                        (DEFER_MODELS, guard.throttled),
                    ):
                        marker = Path(directory) / name
                        if enabled and not marker.exists():
                            marker.touch()
                        elif not enabled and marker.exists():
                            marker.unlink(missing_ok=True)
                # Capture a bounded snapshot on warning, never delay an emergency stop.
                snapshot = None
                if guard.throttled and not reason and (not previous or monotonic() >= next_snapshot):
                    snapshot = [asdict(row) for row in await asyncio.to_thread(largest_processes, self.stack_pids)]
                    next_snapshot = monotonic() + 60
                record = {
                    "seconds": round(monotonic() - self.started, 2), **asdict(sample),
                    "swap_growth_mib": guard.swap_growth_mib,
                    "episode_growth_mib": guard.episode_growth_mib,
                    "recent_growth_mib": guard.recent_growth_mib,
                    "stop_reason": reason,
                    **({"largest_processes": snapshot} if snapshot is not None else {}),
                    "throttled": guard.throttled,
                    "checks_deferred": self.background.checks_deferred,
                    "reduced_dispatch": guard.reduced_dispatch,
                    "serial_dispatch": guard.serial_dispatch,
                    "devices_deferred": self.background.devices_deferred,
                    "native_owners": sorted(self.native_owners),
                }
                print(json.dumps(record), file=log, flush=True)
                if job.done() or job.cancelling():
                    return
                if reason:
                    self.interrupted_by = reason
                    self.result("memory", f"FAILED {reason}")
                    # Never interrupt the stack owner's finalizer.
                    if "cleanup" not in self.starts:
                        _ = job.cancel()
                        return
                elif previous != guard.throttled or reduced != guard.reduced_dispatch or serial != guard.serial_dispatch:
                    actions: list[str] = []
                    if guard.throttled:
                        actions.append(
                            "новые фоновые проверки отложены" if self.background.checks_deferred else "фоновые проверки по одной"
                        )
                    else:
                        actions.append("обычный параллелизм восстановлен")
                    if guard.serial_dispatch and self.workers > 1:
                        actions.append("xdist · цель 1 активный воркер")
                    elif guard.reduced_dispatch and self.workers > 2:
                        actions.append(f"xdist · цель {reduced_workers(self.workers)} активных воркеров")
                    elif reduced and guard.throttled:
                        actions.append("лимит xdist снят")
                    print(f"Память · доступно {sample.available_mib} МиБ · {' · '.join(actions)}", flush=True)
                _ = await asyncio.wait((job,), timeout=2)

    async def execute(self) -> int:
        async with asyncio.TaskGroup() as tasks:
            display = tasks.create_task(self.show_progress())
            job = tasks.create_task(self._execute())
            monitor = tasks.create_task(self.watch_memory(job))
            try:
                return await job
            finally:
                _ = monitor.cancel()
                _ = display.cancel()

    def _apply_listen_backlog(self, backlog: int | None) -> None:
        if self.paths and needs_serial_stack(backlog):
            self.workers = self.stack_workers = 1
            self.env["WORKERS"] = "1"
            print(f"kern.ipc.somaxconn={backlog} · один воркер pytest, сборки остаются параллельными", flush=True)

    async def _execute(self) -> int:
        if self.paths and self.workers > 1:
            self._apply_listen_backlog(listen_backlog())
        print(
            f"{'Срез ' + self.only if self.only else 'Полный прогон'} · {self.workers} gw · "
            + f"стенд {self.stack_workers} · сборки и UI {self.build_workers} · {self.root}",
            flush=True,
        )
        controller = asyncio.current_task()
        if controller is not None:
            def terminate(received: signal.Signals) -> None:
                if self.interrupted_by is None:
                    self.interrupted_by = received.name
                    _ = controller.cancel()

            for received in (signal.SIGINT, signal.SIGTERM):
                asyncio.get_running_loop().add_signal_handler(received, terminate, received)
        # A dead Docker Desktop can leave its socket open. Probe the actual
        # server before starting workers, native builds, browsers or the gates.
        if self.paths or self.only == "k6":
            self.result("docker", "RUNNING")
            try:
                _ = await asyncio.to_thread(require_docker)
            except RuntimeError as error:
                self.result("docker", f"FAILED {error}")
                return self.finish()
            self.result("docker", "OK")
            await self._report_docker_priority()
        async with asyncio.TaskGroup() as preparation:
            fingerprint = None
            if self.coverage:
                fingerprint = preparation.create_task(asyncio.to_thread(tree_digest, ROOT))
                _ = preparation.create_task(
                    self.step(
                        "coverage-reset",
                        *_PYTHON,
                        "scripts.testing.coverage_report",
                        "reset",
                        "--run-id",
                        self.id,
                        "--workers",
                        str(self.workers),
                    )
                )
            if self.web or intersects(self.paths, "tests/ui"):
                _ = preparation.create_task(self.step("web-prepare", *_MAKE, "_test-browsers"))
        before = fingerprint.result() if fingerprint is not None else ""
        await self.jobs()
        if self.coverage and "pytest" not in self.codes:
            reason = "pytest прерван" if self.status.get("pytest", "").startswith("INTERRUPTED") else "pytest не запускался"
            self.result("coverage", f"BLOCKED {reason}")
            self.result("files-matrix", f"BLOCKED {reason}")
        elif self.coverage:
            _ = await self.step(
                "coverage",
                *_PYTHON,
                "scripts.testing.coverage_report",
                "report",
                "--run-id",
                self.id,
            )
            after = tree_digest(ROOT)
            try:
                files = verify_report(
                    self.root / "files",
                    self.junit,
                    before=before,
                    after=after,
                    exit_code=self.codes["pytest"],
                )
            except (OSError, ValueError, ParseError) as error:
                self.result("files-matrix", f"FAILED {error}")
            else:
                self.result("files-matrix", "OK" if files == 0 else "FAILED files/report.json")
            if before != after:
                self.result("tree", "FAILED исходники изменились во время прогона")
        return self.finish()

    async def jobs(self) -> None:
        async with asyncio.TaskGroup() as jobs:
            if self.paths or self.only in ("desktop-rust", "k6"):
                _ = jobs.create_task(self.platform())
            if self.only == "static":
                _ = jobs.create_task(self.gates())
            if self.only == "agent-access":
                _ = jobs.create_task(self.step("agent-stores", *_MAKE, "agent-stores"))
                _ = jobs.create_task(
                    self.step(
                        "connections",
                        *_JS,
                        "npm",
                        "run",
                        "test:core-browser",
                        "--",
                        "--files",
                        "tests/frontend_core/browser/companion/mcp-connections.spec.ts",
                    )
                )
            if self.web:
                _ = jobs.create_task(self.browser())
            if self.only in ("", "static"):
                _ = jobs.create_task(self.audit("ruff", *_MAKE, "_lint-ruff"))
                _ = jobs.create_task(self.audit("basedpyright", *_MAKE, "_lint-types"))
            if self.only in ("", "rust", "router"):
                _ = jobs.create_task(self.rust("native-rust", ROOT / "core", "--workspace"))
            if not self.only:
                _ = jobs.create_task(self.audit("lint-native", *_MAKE, "lint-native"))
            for service in ("sandbox", "router"):
                if self.only in ("", "rust", service):
                    _ = jobs.create_task(
                        self.rust(f"{service}-rust", ROOT / "apps" / service, "--workspace")
                    )
                if not self.only:
                    _ = jobs.create_task(self.audit(f"lint-{service}", *_MAKE, f"lint-{service}"))
            if self.only in ("", "rust", "sandbox", "agent-access"):
                _ = jobs.create_task(self.audit("capabilities", *_MAKE, "_sandbox-capabilities"))
            if self.only in ("", "agent-access"):
                _ = jobs.create_task(
                    self.audit("wire", *_PYTHON, "scripts.build.wire_types", "--check")
                )

    def finish(self) -> int:
        missing = self.required - self.status.keys()
        passed = (
            bool(self.status)
            and not missing
            and all(value == "OK" for value in self.status.values())
        )
        self.result("overall", "OK" if passed else "FAILED")
        if "pytest" in self.pytest_suites:
            print(f"Итог pytest · {self.terminal.pytest_summary(self.pytest_suites['pytest'])}")
        if not self.only:
            if not passed:
                verdict = self.terminal.status("FAILED", label="НЕ ПРОЙДЕН")
            elif self.pytest_skipped:
                verdict = self.terminal.status("SKIPPED", label=f"С ПРОПУСКАМИ · {self.pytest_skipped}")
            else:
                verdict = self.terminal.status("PASSED", label="ВСЕ ПРОВЕРКИ ПРОШЛИ")
            print(f"Полный прогон · {verdict}")
        if not self.only and self.completed_at is not None and self.ready_at is not None:
            print(f"С нагрузкой после готовности стека {self.completed_at - self.ready_at:.2f} с")
        if self.status.get("stack-wait", "").startswith("BLOCKED"):
            print("pytest не запускался. Для ожидания стенда используйте make test WAIT_FOR_STACK=1")
        elif self.status.get("stack", "").startswith("FAILED"):
            print(f"Стенд не поднялся · {self.status['stack']}")
        if missing:
            print(f"Нет результатов для {len(missing)} этапов · список в summary.json")
        print(f"Отчёт {self.root / 'summary.json'}")
        return int(not passed)


def main() -> int:
    require_free_threading()
    try:
        run = Run(os.environ.get("ONLY", "").strip())
        try:
            return asyncio.run(run.execute())
        except (KeyboardInterrupt, asyncio.CancelledError) as error:
            reason = run.interrupted_by or ("SIGINT" if isinstance(error, KeyboardInterrupt) else "cancelled")
            run.result("overall", f"INTERRUPTED {reason}")
            return 130
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Единый запуск проверок Linnex. Make задаёт выбор, координатор владеет стендом."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from time import monotonic
from typing import final
from uuid import uuid4
from xml.etree.ElementTree import ParseError

from scripts.build.desktop_sidecar import DESKTOP
from scripts.dev.process_env import child_environment
from scripts.gates.registry import GATES, Gate
from scripts.testing.corpus import CORPUS_SNAPSHOT
from scripts.testing.file_acceptance import ROOT, tree_digest, verify_report
from scripts.testing.inventory import (
    capture_pytest_inventory,
    node_sources,
    required_full_steps,
    verify_node,
    verify_pytest,
    verify_rust,
    verify_web,
)
from scripts.testing.ports import local_ports
from scripts.testing.profiles import device_cases, intersects, selection, stress_environment
from scripts.testing.resources import (
    RESOURCE_DIR,
    BrowserProfile,
    report_startups,
    run_resources,
    startup_status,
)
from scripts.testing.stack import (
    required_stack_stages,
    resolve_pytest_workers,
)
from scripts.testing.stack_lock import STACK_LOCK_FD, stack_lease

_PYTHON = (sys.executable, "-m")
_MAKE = ("make", "--no-print-directory")
_STACK = (*_PYTHON, "scripts.testing.stack")
_JS = (*_PYTHON, "scripts.dev.ui_dependencies")


@final
class Run:
    def __init__(self, only: str, *, reports: Path = ROOT / "reports" / "tests") -> None:
        self.started = monotonic()
        self.only = only
        self.paths = selection(only)
        self.web = only in ("", "ui", "web", "kit")
        self.coverage = not only
        self.profile = os.environ.get("PROFILE") == "1"
        self.workers = resolve_pytest_workers(
            coverage=self.coverage, ui=self.web or intersects(self.paths, "tests/ui"),
        )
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
        self.starts: dict[str, float] = {}
        self.durations: dict[str, float] = {}
        self.status: dict[str, str] = {}
        self.required: set[str] = required_full_steps() if not only else set()
        self.env = {
            **child_environment(),
            "WORKERS": str(self.workers),
            "PLATFORM_TEST_PROFILE_RUNTIME": str(int(self.profile)),
            "CARGO_BUILD_JOBS": str(max(1, self.workers // 2)),
            "PYTHONUNBUFFERED": "1",
            "TEST_RUN_DIR": str(self.root),
            CORPUS_SNAPSHOT: str(self.root / "example-docs.json"),
            "LOGGING__LEVEL": "WARNING",
            "TEST_COVERAGE": str(int(self.coverage)),
            "COV_RUN_ID": self.id,
            "COVERAGE_FILE": str(self.cov / ".coverage"),
        }

        for key in (
            "PYTEST_ADDOPTS",
            "TEST_LIVE_SCOPE",
            STACK_LOCK_FD,
            RESOURCE_DIR,
        ):
            _ = self.env.pop(key, None)
        if only != "kit":
            _ = self.env.pop("PUBLISH_UI_GUIDES", None)
        if not only:
            _ = self.env.pop("TEST_STACK_ONLY", None)
            _ = self.env.pop("UI_E2E_WORKER", None)
            for key in list(self.env):
                if key.startswith("LINNEX_SIM_"):
                    del self.env[key]
            self.env["BROWSER_E2E"] = "1"
        if self.env.get("TEST_LIVE_MODEL") and intersects(self.paths, "tests/ui/e2e"):
            self.env["TEST_LIVE_SCOPE"] = f"test_e2e_live{self.id}"
        if only in ("", "voice"):
            self.env.update(
                VOICE__STT__LITSERVE__ENABLED="true",
                VOICE__TTS__LITSERVE__ENABLED="true",
                PROVIDER_LITSERVE__INFRA__ENABLED_WORKERS='["embedding","rerank","stt","tts"]',
            )

    def result(self, name: str, status: str) -> None:
        self.status[name] = status
        now = monotonic()
        if status == "RUNNING":
            self.starts[name] = now
        elif name in self.starts:
            self.durations[name] = round(now - self.starts.pop(name), 2)
        elapsed = round(now - self.started, 2)
        print(f"{elapsed:8.2f}s  {name:25} {status}", flush=True)
        full_passed = not self.only and self.status.get("overall") == "OK"
        summary = {
            "sha": self.sha,
            "only": self.only,
            "workers": self.workers,
            "elapsed": elapsed,
            "steps": self.status,
            "seconds": self.durations,
            "missing_steps": sorted(self.required - self.status.keys()),
            "full_passed": full_passed,
            "within_120s": full_passed and elapsed <= 120,
        }
        pending = self.root / "summary.tmp"
        _ = pending.write_text(json.dumps(summary, ensure_ascii=False, indent=2))
        _ = pending.replace(self.root / "summary.json")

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
                self.result(name, f"INTERRUPTED {log.name}")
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
            self.result("node-evidence", "OK")
            print(f"node  {count} проверок")

    async def web_tests(self, name: str, script: str, *options: str) -> None:
        receipt = self.root / f"{name}.json"
        if name == "unit":
            options = (*options, "--reporter=json", f"--outputFile={receipt}")
        args = ("--", *options) if options else ()
        _ = await self.step(
            name, *_JS, "npm", "run", script, *args, extra={"WTR_RECEIPT": str(receipt)}
        )
        try:
            count = verify_web(ROOT, name, receipt)
        except (OSError, ValueError) as exc:
            self.result(f"{name}-evidence", f"FAILED {str(exc)[:500]}")
        else:
            self.result(f"{name}-evidence", "OK")
            print(f"{name}  {count} проверок")

    async def gates(self) -> None:
        # Unittest discovery of MobileDiscoveryTest is already part of the full pytest inventory.
        limit = asyncio.Semaphore(min(4, self.workers))

        async def check(gate: Gate) -> None:
            async with limit:
                _ = await self.step(f"gate-{gate.name}", *gate.command)

        async with asyncio.TaskGroup() as tasks:
            for gate in GATES:
                if self.only == "static" and not gate.suites.intersection(("lint", "static")):
                    continue
                if self.web and self.only and "lint_ts" not in gate.suites:
                    continue
                if not self.only and gate.name == "repo.mobile_stores":
                    continue
                _ = tasks.create_task(check(gate))

    async def browser(self) -> None:
        browser_port, touch_port = local_ports(2)
        args = (
            f"--coverage.reportsDirectory={self.cov / 'js'}",
            "--coverage.reporter=lcov",
            "--coverage.reporter=html",
            "--coverage.reporter=text",
        )
        _ = await asyncio.gather(
            self.node_tests(),
            self.web_tests("unit", "test:core-unit", *args, "--maxWorkers", str(self.workers)),
            self.web_tests("browser", "test:core-browser", "--port", str(browser_port)),
            self.web_tests("touch", "test:core-touch", "--port", str(touch_port)),
            self.step("ui-typecheck", *_JS, "npm", "run", "typecheck:ui"),
            self.gates(),
        )

    async def sdk(self) -> None:
        if await self.step("sdk-build", *_PYTHON, "tests.sdk.typescript"):
            _ = await self.step("sdk-test", "npm", "--prefix", "sdk/typescript", "run", "test")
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
            self.result(f"{name}-evidence", "OK")
            print(f"{name}  {count} проверок")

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
        if name == "pytest" and not await self.stack_stage_available("readiness", starting=not self.profile):
            self.result(name, "BLOCKED stack")
            return
        _ = await self.step(name, *command, fd=fd, extra=extra, timeout=timeout)
        try:
            summary = await asyncio.to_thread(verify_pytest, ROOT, directory, inventory)
        except (OSError, SyntaxError, ValueError, ParseError) as exc:
            self.result(evidence, f"FAILED {str(exc)[:500]}")
        else:
            self.result(evidence, "OK")
            subtests = sum(map(len, summary.subtests.values()))
            suffix = f"  + {subtests} subtests" if subtests else ""
            print(f"{evidence}  {summary.executed} / {summary.collected}{suffix}")

    async def python(self, fd: int) -> None:
        profile = (*_PYTHON, "scripts.testing.db_profile")
        if self.profile:
            await self.stack_ready.wait()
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
            "--max-worker-restart=4",
            "--reruns=0",
            *coverage,
            *(("--crawl-live-llm",) if self.only in ("", "crawl") else ()),
            *self.paths,
            fd=fd,
            timeout=float(os.environ.get("PYTEST_COMMAND_TIMEOUT_SECONDS", "5400")),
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
                "4",
            )
            _ = await self.step("workers-report", *workers_profile, "report", "--run-id", self.id)
            for action in ("collect", "report"):
                _ = await self.step(f"db-{action}", *profile, action, "--run-id", self.id)

    async def devices(self, platform: str, fd: int) -> None:
        for index, case in enumerate(device_cases(platform)):
            name = f"{platform}-{case.name}"
            if case.push and self.env.get("PUSH_PROFILE") != "test":
                self.result(name, "BLOCKED requires PUSH_PROFILE=test")
                continue
            directory = self.root / name
            directory.mkdir()
            extra = case.environment(index)
            extra["TEST_RUN_DIR"] = str(directory)
            extra["LINNEX_PYTEST_PYTHON"] = sys.executable
            command = ("bash", "mobile/scripts/native-resume.sh", platform)
            if case.pytest_paths:
                await self.pytest_suite(name, directory, case.pytest_paths, *command, fd=fd, extra=extra)
            else:
                _ = await self.step(name, *command, fd=fd, extra=extra)

    async def load(self, fd: int) -> None:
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
            "--reruns=0",
            "-n0",
            load_test,
            fd=fd,
            extra={"TEST_RUN_DIR": str(directory)},
        )
        token = self.env.get("TEST_STRESS_TOKEN", "")
        for profile in ("smoke", "local", "hard"):
            name = f"k6-{profile}"
            if not token:
                self.result(name, "BLOCKED requires TEST_STRESS_TOKEN for test Flows")
                continue
            _ = await self.step(
                name,
                "bash",
                "scripts/stress/run.sh",
                extra=stress_environment(profile, str(self.root / name), token),
            )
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
            async with stack_lease(wait=self.env.get("WAIT_FOR_STACK") == "1") as lease:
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
                    try:
                        await self.on_stack(fd)
                    finally:
                        _ = self.env.pop(RESOURCE_DIR)
                        resources.stop()
                        _ = await self.step("cleanup", *_STACK, "down", fd=fd)
                        await resources.wait_closed()
                        failed = report_startups(
                            resources.directory, self.root / "resources.json",
                            required=required_stack_stages(self.env.get("TEST_STACK_ONLY", "")) | warm | {"pytest-dispatch"},
                        )
                        self.result("resources", f"FAILED {', '.join(failed)}" if failed else "OK")
        except RuntimeError as error:
            step = "stack-wait" if "stack-wait" in self.starts else "platform"
            self.result(step, f"BLOCKED {error}")
        finally:
            if "stack-wait" in self.starts:
                self.result("stack-wait", "INTERRUPTED")

    async def on_stack(self, fd: int) -> None:
        # These builds write shared target directories. A queued or rejected
        # coordinator must never overwrite a running suite's inputs.
        async with asyncio.TaskGroup() as jobs:
            if self.needs_desktop:
                _ = jobs.create_task(self.desktop())
            if self.needs_sdk:
                _ = jobs.create_task(self.sdk())
            python = jobs.create_task(self.python(fd))
            try:
                ready = await self.step("stack", *_STACK, "up", "--infra", fd=fd)
            finally:
                self.stack_ready.set()
            kit = startup_status(Path(self.env[RESOURCE_DIR]), "sandbox-kit")
            if kit is not None or self.only in ("", "sandbox"):
                self.result("sandbox-kit", "OK" if kit and kit.status == "ready" else "BLOCKED stack.log")
            if not ready:
                if python.cancel():
                    _ = await asyncio.gather(python, return_exceptions=True)
                self.result("pytest", "BLOCKED stack")
                return
            # The two device queues have private companies, ports and report directories.
            # Only consumers of SDK and Desktop artifacts wait for the corresponding build.
            if not self.only:
                for platform in ("ios", "android"):
                    _ = jobs.create_task(self.devices(platform, fd))

        if not self.only:
            # Collect latency metrics after all functional traffic has drained.
            _ = await self.step(
                "lighthouse",
                "bash",
                "mobile/scripts/run-lighthouse-ci.sh",
                extra={"PWA_LIGHTHOUSE_URL": "http://localhost:9004/"},
            )
            await self.load(fd)

    async def execute(self) -> int:
        print(
            f"{'Срез ' + self.only if self.only else 'Полный прогон'} · {self.workers} gw · {self.root}",
            flush=True,
        )
        controller = asyncio.current_task()
        if controller is not None:
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, controller.cancel)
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
            if self.web:
                _ = preparation.create_task(self.step("web-prepare", *_JS, "node", "--version"))
        if not self.only and not self.env.get("TEST_LIVE_MODEL"):
            self.result("network-ui", "BLOCKED requires TEST_LIVE_MODEL")
        before = fingerprint.result() if fingerprint is not None else ""
        await self.jobs()
        if self.coverage:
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
                    exit_code=self.codes.get("pytest", 1),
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
            if self.paths or self.only == "desktop-rust":
                _ = jobs.create_task(self.platform())
            if self.only == "web":
                _ = jobs.create_task(self.step("ui-build", *_MAKE, "ui-build"))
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
                _ = jobs.create_task(self.step("ruff", *_MAKE, "_lint-ruff"))
                _ = jobs.create_task(self.step("basedpyright", *_MAKE, "_lint-types"))
            for service in ("sandbox", "router"):
                if self.only in ("", "rust", service):
                    _ = jobs.create_task(
                        self.rust(f"{service}-rust", ROOT / "apps" / service, "--workspace")
                    )
                if not self.only:
                    _ = jobs.create_task(self.step(f"lint-{service}", *_MAKE, f"lint-{service}"))
            if self.only in ("", "rust", "sandbox", "agent-access"):
                _ = jobs.create_task(self.step("capabilities", *_MAKE, "_sandbox-capabilities"))
            if self.only in ("", "agent-access"):
                _ = jobs.create_task(
                    self.step("wire", *_PYTHON, "scripts.build.wire_types", "--check")
                )

    def finish(self) -> int:
        missing = self.required - self.status.keys()
        passed = (
            bool(self.status)
            and not missing
            and all(value == "OK" for value in self.status.values())
        )
        self.result("overall", "OK" if passed else "FAILED")
        if missing:
            print(f"Нет результатов для {', '.join(sorted(missing))}")
        print(f"Отчёт {self.root / 'summary.json'}")
        return int(not passed)


def main() -> int:
    try:
        return asyncio.run(Run(os.environ.get("ONLY", "").strip()).execute())
    except KeyboardInterrupt, asyncio.CancelledError:
        return 130
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

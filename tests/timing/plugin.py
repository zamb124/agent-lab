"""Печатает setup/call/teardown каждого теста на контроллере, пока прогон ещё идёт.

Печать из воркера xdist не видна до конца фазы: stdout уходит вместе с отчётом.
Медленная фикстура, которая ещё не вернулась, пишется из heartbeat-файла.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Protocol, final, runtime_checkable

import pytest

from core.types import JsonObject, JsonValue, parse_json_object
from scripts.testing.paths import ReportNode, call_times, worker_label, write_json
from scripts.testing.processes import is_live
from tests.timing.contention import active_waits, completed_waits
from tests.timing.episodes import (
    EpisodeLabel,
    WorkerSnapshot,
    classify_episode,
    longest_snapshot,
)
from tests.timing.measure import (
    FixtureSpan,
    TimingThresholds,
    decode_span,
    default_timing_directory,
    encode_span,
    format_live_line,
    format_timing_line,
    load_thresholds,
    merged_path,
    timing_directory,
    timing_enabled,
    unattributed_seconds,
)
from tests.timing.pg_snapshot import lock_summary, monitor_snapshot
from tests.timing.recorder import HeartbeatFile, WorkerRecorder, parse_heartbeat
from tests.timing.report import (
    EpisodeRow,
    FixtureTotalsRow,
    MergedTiming,
    TestRow,
    merge_fixture_rows,
    parse_fixture_rows,
    render_text,
)

_FIXTURE_PROPERTY = "platform_timing_fixture"
_UNATTRIBUTED_PROPERTY = "platform_timing_unattributed_setup"
_LIVE_REPEAT_SECONDS = 10.0
_MONITOR_PERIOD_SECONDS = 2.0
_HEARTBEAT_PERIOD_SECONDS = 1.0
_SNAPSHOT_INTERVAL_SECONDS = 15.0
_CLOCK_SKEW_SECONDS = 1.0


class _Role(Enum):
    WORKER = "worker"
    CONTROLLER = "controller"
    SOLO = "solo"


@runtime_checkable
class _Terminal(Protocol):
    def write(self, content: str, *, flush: bool = False) -> None: ...

    def write_line(self, line: str) -> None: ...


@runtime_checkable
class _HasWorkerInput(Protocol):
    workerinput: Mapping[str, object]


@runtime_checkable
class _XdistNode(Protocol):
    workerinput: dict[str, object]


@runtime_checkable
class _ReportWithNode(Protocol):
    node: ReportNode


@final
@dataclass(slots=True)
class _OpenTest:
    nodeid: str
    worker: str
    setup_s: float | None = None
    call_s: float | None = None
    teardown_s: float | None = None
    setup_outcome: str | None = None
    spans: list[FixtureSpan] = field(default_factory=list)
    unattributed_setup_s: float | None = None
    printed: bool = False


@final
class _LiveController:
    def __init__(self, config: pytest.Config, session: pytest.Session) -> None:
        self._config = config
        self._session = session
        self._thresholds = load_thresholds()
        self._lock = threading.Lock()
        self._completed = 0
        self._open: dict[tuple[str, str], _OpenTest] = {}
        self._finished: list[_OpenTest] = []
        self._episodes: list[EpisodeRow] = []
        self._episode: EpisodeRow | None = None
        self._episode_label: EpisodeLabel | None = None
        self._waiting: set[str] = set()
        self._last_snapshot_wall = 0.0
        self._live_printed: dict[str, tuple[str, float]] = {}
        self._print_lock = threading.Lock()

    def on_report(self, report: pytest.TestReport) -> None:
        worker = _worker_from_report(report)
        key = (worker, report.nodeid)
        if report.when == "setup":
            self._on_setup(key, report, worker)
            return
        if report.when == "call":
            current = self._require_open(key, report.when)
            current.call_s = report.duration
            return
        if report.when == "teardown":
            self._on_teardown(key, report)
            return
        raise RuntimeError(f"unexpected test report phase {report.when!r}")

    def tick(self, *, now: float) -> None:
        waits = dict(active_waits(timing_directory()))
        for key in waits.keys() - self._waiting:
            self._write_line(f"timing BLOCKED {waits[key]}")
        self._waiting = set(waits)
        heartbeats = _read_heartbeats()
        snapshots = [_snapshot(heartbeat, now=now) for heartbeat in heartbeats]
        remaining = self._tests_remaining()
        label = classify_episode(
            snapshots,
            dist=_dist_mode(self._config),
            tests_remaining=remaining,
            live_seconds=self._thresholds.live_s,
        )
        self._shift_episode(label, snapshots, now)
        self._print_live(snapshots, label, now)
        if label is not None:
            self._maybe_snapshot(now)

    def stop_episode(self, *, now: float) -> None:
        self._shift_episode(None, [], now)

    def merged(self) -> MergedTiming:
        self._seal_open_tests()
        workers, fixture_rows = _load_aggregates()
        return MergedTiming(
            dist=_dist_mode(self._config),
            coverage=_coverage_label(),
            workers_requested=_workers_requested(self._config),
            directory=str(timing_directory()),
            workers=workers,
            fixtures=merge_fixture_rows(fixture_rows),
            tests=[_test_row(test) for test in self._finished],
            episodes=self._episodes,
            waits=completed_waits(timing_directory()),
        )

    def _on_setup(
        self,
        key: tuple[str, str],
        report: pytest.TestReport,
        worker: str,
    ) -> None:
        previous = self._open.get(key)
        if previous is not None:
            self._finished.append(previous)
        current = _OpenTest(nodeid=report.nodeid, worker=worker)
        current.setup_s = report.duration
        current.setup_outcome = report.outcome
        pairs = _property_pairs(report)
        current.spans.extend(_spans_from_pairs(pairs))
        current.unattributed_setup_s = _unattributed_from_pairs(pairs)
        self._open[key] = current
        if report.outcome == "failed":
            self._print_test(current)
            current.printed = True

    def _on_teardown(self, key: tuple[str, str], report: pytest.TestReport) -> None:
        current = self._require_open(key, report.when)
        current.teardown_s = report.duration
        current.spans.extend(_spans_from_pairs(_property_pairs(report)))
        if not current.printed:
            self._print_test(current)
            current.printed = True
        self._finished.append(current)
        del self._open[key]
        with self._lock:
            self._completed += 1

    def _require_open(self, key: tuple[str, str], phase: str) -> _OpenTest:
        current = self._open.get(key)
        if current is None:
            raise RuntimeError(
                f"timing saw {phase} without setup for {key[0]} {key[1]}"
            )
        return current

    def _print_test(self, test: _OpenTest) -> None:
        self._write_line(
            format_timing_line(
                worker=test.worker,
                nodeid=test.nodeid,
                setup_s=test.setup_s,
                call_s=test.call_s,
                teardown_s=test.teardown_s,
                spans=test.spans,
                unattributed_setup_s=test.unattributed_setup_s,
                thresholds=self._thresholds,
            )
        )

    def _print_live(
        self,
        snapshots: list[WorkerSnapshot],
        label: EpisodeLabel | None,
        now: float,
    ) -> None:
        episode = label or ""
        for snapshot in snapshots:
            if snapshot["phase"] not in {"setup", "call", "teardown"}:
                continue
            if snapshot["age_s"] < self._thresholds.live_s:
                continue
            signature = f"{snapshot['phase']}:{snapshot['nodeid']}"
            previous = self._live_printed.get(snapshot["worker"])
            if (
                previous is not None
                and previous[0] == signature
                and now - previous[1] < _LIVE_REPEAT_SECONDS
            ):
                continue
            self._live_printed[snapshot["worker"]] = (signature, now)
            self._write_line(
                format_live_line(
                    worker=snapshot["worker"],
                    phase=snapshot["phase"],
                    age_s=snapshot["age_s"],
                    fixture_name=snapshot["fixture_name"],
                    scope=snapshot["scope"],
                    nodeid=snapshot["nodeid"],
                    episode=episode,
                )
            )

    def _shift_episode(
        self,
        label: EpisodeLabel | None,
        snapshots: list[WorkerSnapshot],
        now: float,
    ) -> None:
        if label == self._episode_label:
            return
        if self._episode is not None:
            self._episode["ended_wall"] = now
            self._episode = None
        self._episode_label = label
        self._last_snapshot_wall = 0.0
        if label is None:
            return
        longest = longest_snapshot(snapshots)
        if longest is None:
            raise RuntimeError(f"episode {label} has no worker in setup, call, or teardown")
        episode = EpisodeRow(
            label=label,
            started_wall=now,
            ended_wall=None,
            worker=longest["worker"],
            fixture_name=longest["fixture_name"],
            scope=longest["scope"],
            nodeid=longest["nodeid"],
            phase=longest["phase"],
            snapshots=[],
        )
        self._episodes.append(episode)
        self._episode = episode

    def _maybe_snapshot(self, now: float) -> None:
        if now - self._last_snapshot_wall < _SNAPSHOT_INTERVAL_SECONDS:
            return
        try:
            snapshot = monitor_snapshot(now=now, period=_MONITOR_PERIOD_SECONDS)
        except TimeoutError:
            # Only repeat the read-only sample. Two 10s deadlines fit into
            # the monitor's 30s join budget. A second failure stays fatal.
            self._write_line("timing PostgreSQL snapshot timed out, retrying once")
            now = time.time()
            snapshot = monitor_snapshot(now=now, period=_MONITOR_PERIOD_SECONDS)
        if snapshot is None:
            return
        if self._episode is None:
            raise RuntimeError("lock snapshot without an open episode")
        for row in snapshot["rows"]:
            self._write_line(f"timing {lock_summary(row)}")
        self._episode["snapshots"].append(snapshot)
        self._last_snapshot_wall = now

    def _tests_remaining(self) -> int:
        collected = self._session.testscollected
        with self._lock:
            completed = self._completed
        if collected < completed:
            return 0
        return collected - completed

    def _seal_open_tests(self) -> None:
        for current in list(self._open.values()):
            if not current.printed:
                self._print_test(current)
                current.printed = True
            self._finished.append(current)
        self._open.clear()

    def _write_line(self, line: str) -> None:
        with self._print_lock:
            # -q пишет точку без перевода строки; ensure_newline её не видит.
            _terminal(self._config).write("\n" + line + "\n", flush=True)


@final
class _Runtime:
    def __init__(self, config: pytest.Config, role: _Role) -> None:
        self.config = config
        self.role = role
        self.thresholds: TimingThresholds = load_thresholds()
        self.recorder: WorkerRecorder | None = (
            WorkerRecorder(self.thresholds) if role is _Role.WORKER else None
        )
        self.controller: _LiveController | None = None
        self._stop = threading.Event()
        self._flusher: threading.Thread | None = None
        self._monitor: threading.Thread | None = None
        self._failure: BaseException | None = None
        self._failure_lock = threading.Lock()

    def start_flusher(self) -> None:
        if self.recorder is None:
            raise RuntimeError("timing flusher started without a worker recorder")
        self._flusher = threading.Thread(
            target=self._flush_loop,
            name="platform-test-timing-heartbeat",
            daemon=True,
        )
        self._flusher.start()

    def start_monitor(self, session: pytest.Session) -> None:
        self.controller = _LiveController(self.config, session)
        self._monitor = threading.Thread(
            target=self._monitor_loop,
            name="platform-test-timing-live",
            daemon=True,
        )
        self._monitor.start()

    def finish(self) -> BaseException | None:
        self._stop.set()
        self._join(self._flusher)
        self._join(self._monitor)
        if self.recorder is not None:
            self.recorder.write_aggregate()
        controller = self.controller
        if controller is not None:
            controller.stop_episode(now=time.time())
            merged = controller.merged()
            write_json(merged_path(), merged)
            if self.role is _Role.CONTROLLER:
                path, history = call_times()
                if path is not None:
                    for row in merged["tests"]:
                        duration = row["call_s"]
                        if duration is None:
                            continue
                        if duration >= self.thresholds.live_s:
                            history[row["nodeid"]] = duration
                        else:
                            _ = history.pop(row["nodeid"], None)
                    write_json(path, history)
            _terminal(self.config).write("\n" + render_text(merged) + "\n", flush=True)
        return self._stored_failure()

    def attach(self, report: pytest.TestReport) -> None:
        recorder = self.recorder
        if recorder is None:
            return
        if report.when == "setup":
            spans = recorder.take_setup_spans()
            gap_s = unattributed_seconds(
                report.duration,
                sum(span.exclusive_s for span in spans),
            )
            _attach_spans(report, spans, self.thresholds)
            report.user_properties.append((_UNATTRIBUTED_PROPERTY, f"{gap_s:.6f}"))
            return
        if report.when == "teardown":
            _attach_spans(report, recorder.take_teardown_spans(), self.thresholds)

    def on_report(self, report: pytest.TestReport) -> None:
        if self.recorder is not None:
            self.recorder.note_phase(
                phase=report.when,
                nodeid=report.nodeid,
                duration_s=report.duration,
                outcome=report.outcome,
            )
            if report.when == "teardown":
                self.recorder.begin_phase("idle", report.nodeid)
        controller = self.controller
        if controller is not None:
            controller.on_report(report)

    def begin_phase(self, phase: str, nodeid: str) -> None:
        if self.recorder is not None:
            self.recorder.begin_phase(phase, nodeid)

    def begin_fixture(self, name: str, scope: str) -> None:
        if self.recorder is None:
            raise RuntimeError("fixture timing started on the xdist controller")
        self.recorder.begin_fixture(name, scope)

    def end_fixture(self, elapsed_s: float) -> None:
        if self.recorder is None:
            raise RuntimeError("fixture timing ended on the xdist controller")
        self.recorder.end_fixture(elapsed_s)

    def arm_teardown_stop(
        self,
        request: pytest.FixtureRequest,
        name: str,
        scope: str,
    ) -> None:
        if self.recorder is None:
            raise RuntimeError("fixture teardown timing armed on the xdist controller")
        self.recorder.arm_teardown_stop(request, name, scope)

    def arm_teardown_start(
        self,
        request: pytest.FixtureRequest,
        name: str,
        scope: str,
    ) -> None:
        if self.recorder is None:
            raise RuntimeError("fixture teardown timing armed on the xdist controller")
        self.recorder.arm_teardown_start(request, name, scope)

    def _flush_loop(self) -> None:
        while not self._stop.wait(_HEARTBEAT_PERIOD_SECONDS):
            try:
                if self.recorder is None:
                    raise RuntimeError("timing heartbeat thread has no recorder")
                self.recorder.flush_heartbeat()
            except Exception as exc:
                self._store_failure(exc)
                return

    def _monitor_loop(self) -> None:
        while not self._stop.wait(_MONITOR_PERIOD_SECONDS):
            try:
                if self.controller is None:
                    raise RuntimeError("timing live thread has no controller")
                self.controller.tick(now=time.time())
            except Exception as exc:
                self._store_failure(exc)
                _write_line(self.config, f"timing monitor failed: {type(exc).__name__}: {exc}")
                return

    def _store_failure(self, exc: BaseException) -> None:
        with self._failure_lock:
            if self._failure is None:
                self._failure = exc

    def _stored_failure(self) -> BaseException | None:
        with self._failure_lock:
            return self._failure

    def _join(self, thread: threading.Thread | None) -> None:
        if thread is None:
            return
        thread.join(timeout=30.0)
        if thread.is_alive():
            raise RuntimeError(f"timing thread {thread.name} did not stop")


_runtime: _Runtime | None = None


def pytest_configure(config: pytest.Config) -> None:
    global _runtime
    if not timing_enabled() or _collect_only(config):
        _runtime = None
        return
    if hasattr(config, "workerinput"):
        _adopt_worker_directory(config)
        _runtime = _Runtime(config, _Role.WORKER)
        return
    _prepare_controller_directory()
    _runtime = _Runtime(config, _Role.CONTROLLER)


def pytest_configure_node(node: object) -> None:
    if _runtime is None:
        return
    if not isinstance(node, _XdistNode):
        raise RuntimeError("xdist node has no workerinput")
    directory = os.environ.get("PLATFORM_TEST_TIMING_DIR")
    if directory is None or not directory.strip():
        raise RuntimeError("PLATFORM_TEST_TIMING_DIR is not set before xdist node setup")
    node.workerinput["platform_timing_dir"] = directory


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    runtime = _runtime
    if runtime is None:
        return
    if runtime.role is _Role.WORKER:
        runtime.start_flusher()
        return
    if _dist_mode(session.config) != "no":
        runtime.role = _Role.CONTROLLER
        runtime.start_monitor(session)
        return
    runtime.role = _Role.SOLO
    runtime.recorder = WorkerRecorder(runtime.thresholds)
    runtime.start_flusher()
    runtime.start_monitor(session)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    runtime = _runtime
    if runtime is None:
        return
    failure = runtime.finish()
    if failure is None:
        return
    if runtime.role is _Role.WORKER:
        raise failure
    # Let pytest finish printing the original failures and writing JUnit.
    _write_line(session.config, f"timing failed: {type(failure).__name__}: {failure}")
    if exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, None, None]:
    runtime = _runtime
    if runtime is None or runtime.recorder is None:
        return (yield)
    runtime.begin_phase("setup", item.nodeid)
    return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, None, None]:
    runtime = _runtime
    if runtime is None or runtime.recorder is None:
        return (yield)
    runtime.begin_phase("call", item.nodeid)
    return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(
    item: pytest.Item, nextitem: pytest.Item | None
) -> Generator[None, None, None]:
    _ = nextitem
    runtime = _runtime
    if runtime is None or runtime.recorder is None:
        return (yield)
    runtime.begin_phase("teardown", item.nodeid)
    return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_fixture_setup(
    fixturedef: pytest.FixtureDef[object],
    request: pytest.FixtureRequest,
) -> Generator[None, object, object]:
    runtime = _runtime
    if runtime is None or runtime.recorder is None:
        return (yield)
    runtime.begin_fixture(fixturedef.argname, fixturedef.scope)
    # Стоп-таймер добавляется раньше yield-финализатора и поэтому выполняется
    # после него: между стартом и стопом лежит teardown тела фикстуры.
    runtime.arm_teardown_stop(request, fixturedef.argname, fixturedef.scope)
    started = time.perf_counter()
    try:
        return (yield)
    finally:
        try:
            runtime.end_fixture(time.perf_counter() - started)
        finally:
            runtime.arm_teardown_start(request, fixturedef.argname, fixturedef.scope)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(
    item: pytest.Item,
    call: pytest.CallInfo[None],
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    _ = (item, call)
    report = yield
    runtime = _runtime
    if runtime is not None:
        runtime.attach(report)
    return report


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    runtime = _runtime
    # Подтест не имеет собственного setup и teardown. Его время входит в вызов родительского теста.
    if runtime is None or isinstance(report, pytest.SubtestReport):
        return
    if report.when not in {"setup", "call", "teardown"}:
        return
    runtime.on_report(report)


def _prepare_controller_directory() -> None:
    raw = os.environ.get("PLATFORM_TEST_TIMING_DIR")
    if raw is None or not raw.strip():
        directory = default_timing_directory()
        os.environ["PLATFORM_TEST_TIMING_DIR"] = str(directory)
    else:
        directory = Path(raw)
    directory.mkdir(parents=True, exist_ok=True)


def _adopt_worker_directory(config: pytest.Config) -> None:
    holder = _as_object(config)
    if not isinstance(holder, _HasWorkerInput):
        raise RuntimeError("xdist workerinput is missing")
    directory = holder.workerinput.get("platform_timing_dir")
    if not isinstance(directory, str) or not directory.strip():
        inherited = os.environ.get("PLATFORM_TEST_TIMING_DIR")
        if inherited is None or not inherited.strip():
            raise RuntimeError("platform_timing_dir is missing in xdist workerinput")
        return
    os.environ["PLATFORM_TEST_TIMING_DIR"] = directory


def _collect_only(config: pytest.Config) -> bool:
    return any(arg in {"--collect-only", "--co"} for arg in config.invocation_params.args)


def _dist_mode(config: pytest.Config) -> str:
    # xdist normalizes -n1, -n auto and ini addopts before sessionstart.
    return str(config.getoption("dist", default="no"))


def _workers_requested(config: pytest.Config) -> str:
    return str(config.getoption("numprocesses", default=None) or 1)


def _coverage_label() -> str:
    raw = os.environ.get("TEST_COVERAGE")
    if raw is None:
        return "unset"
    return raw


def _worker_from_report(report: pytest.TestReport) -> str:
    return worker_label(report.node if isinstance(report, _ReportWithNode) else None)


def _attach_spans(
    report: pytest.TestReport,
    spans: list[FixtureSpan],
    thresholds: TimingThresholds,
) -> None:
    for span in spans:
        if span.exclusive_s < thresholds.fixture_s:
            continue
        report.user_properties.append((_FIXTURE_PROPERTY, encode_span(span)))


def _property_pairs(report: pytest.TestReport) -> list[tuple[str, object]]:
    # xdist привозит пары как list, локальный прогон — как tuple. Распаковка
    # работает для обоих, и тип pytest остаётся tuple[str, object].
    pairs: list[tuple[str, object]] = []
    for name, value in report.user_properties:
        pairs.append((name, value))
    return pairs


def _as_object(value: object) -> object:
    return value


def _spans_from_pairs(pairs: list[tuple[str, object]]) -> list[FixtureSpan]:
    spans: list[FixtureSpan] = []
    for name, value in pairs:
        if name != _FIXTURE_PROPERTY:
            continue
        if not isinstance(value, str):
            raise RuntimeError(f"fixture timing property must be str, got {value!r}")
        spans.append(decode_span(value))
    return spans


def _unattributed_from_pairs(pairs: list[tuple[str, object]]) -> float | None:
    found: float | None = None
    for name, value in pairs:
        if name != _UNATTRIBUTED_PROPERTY:
            continue
        if not isinstance(value, str):
            raise RuntimeError(f"unattributed setup must be str, got {value!r}")
        if found is not None:
            raise RuntimeError("duplicate unattributed setup timing")
        try:
            found = float(value)
        except ValueError as exc:
            raise RuntimeError(f"unattributed setup is not a number: {value!r}") from exc
    return found


def _snapshot(heartbeat: HeartbeatFile, *, now: float) -> WorkerSnapshot:
    age_s = now - heartbeat["phase_started_wall"]
    if age_s < -_CLOCK_SKEW_SECONDS:
        raise RuntimeError(
            f"timing heartbeat for {heartbeat['worker']} is {-age_s:.1f}s in the future"
        )
    if age_s < 0:
        age_s = 0.0
    return WorkerSnapshot(
        worker=heartbeat["worker"],
        phase=heartbeat["phase"],
        age_s=age_s,
        fixture_name=heartbeat["fixture_name"],
        scope=heartbeat["scope"],
        nodeid=heartbeat["nodeid"],
    )


def _read_heartbeats() -> list[HeartbeatFile]:
    directory = timing_directory()
    heartbeats: list[HeartbeatFile] = []
    for path in sorted(directory.glob("*.heartbeat.json")):
        document = parse_json_object(path.read_text(encoding="utf-8"), path.name)
        heartbeat = parse_heartbeat(document)
        # xdist can replace a killed worker without its normal final heartbeat.
        if is_live(heartbeat["pid"]):
            heartbeats.append(heartbeat)
    return heartbeats


def _load_aggregates() -> tuple[list[str], list[FixtureTotalsRow]]:
    workers: list[str] = []
    rows: list[FixtureTotalsRow] = []
    for path in sorted(timing_directory().glob("*.aggregate.json")):
        document = parse_json_object(path.read_text(encoding="utf-8"), path.name)
        worker = _json_text(document, "worker")
        if not worker.strip():
            raise RuntimeError(f"{path} is missing worker")
        workers.append(worker)
        rows.extend(parse_fixture_rows(document.get("fixtures")))
    return workers, rows


def _json_text(document: JsonObject, field: str) -> str:
    value: JsonValue | None = document.get(field)
    if not isinstance(value, str):
        raise RuntimeError(f"timing field {field} must be str, got {value!r}")
    return value


def _test_row(test: _OpenTest) -> TestRow:
    return TestRow(
        nodeid=test.nodeid,
        worker=test.worker,
        setup_s=test.setup_s,
        call_s=test.call_s,
        teardown_s=test.teardown_s,
    )


def _terminal(config: pytest.Config) -> _Terminal:
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if not isinstance(reporter, _Terminal):
        raise RuntimeError("terminalreporter is not registered")
    return reporter


def _write_line(config: pytest.Config, line: str) -> None:
    _terminal(config).write_line(line)

"""Hang-guard xdist: один зависший gw не держит всю сессию до wall-clock pytest.

pytest-timeout ``thread`` убивает процесс на фазе call. Setup/teardown при
``func_only=true`` этим не покрыты. Master читает heartbeat воркеров и SIGKILL
процесс, который застрял в setup/call/teardown дольше timeout+slack.
Воркер в ``idle`` (ждёт следующую пачку тестов, пока сосед гоняет 180с) не трогаем.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import signal
import threading
import time
from collections.abc import Awaitable, Callable, Generator
from functools import wraps
from pathlib import Path
from typing import TypedDict

import pytest
from pytest_timeout import Settings

from core.types import JsonObject, parse_json_object, parse_json_value
from scripts.testing.paths import RUN_DIR, worker_label
from scripts.testing.processes import is_live

_CALL_DEADLINE = pytest.StashKey[float]()
_HEARTBEAT_DIR = RUN_DIR
_HUNG_WORKER_DUMP = RUN_DIR / "pytest-hung-worker.txt"
_KILLS_LOG = RUN_DIR / "platform_test_hang_guard_kills.jsonl"
_EVENTS_LOG = RUN_DIR / "platform_test_hang_guard_events.jsonl"
_SETUP_TEARDOWN_FLOOR_SECONDS = 60.0
_SLACK_SECONDS = 15.0
_MONITOR_PERIOD_SECONDS = 2.0
# Grace на выход процесса, когда ни один живой воркер не выполняет тест:
# прогон кончился, idle/session_finish процесс с живым playwright-драйвером
# — это зависший teardown, который heartbeat-фазы больше не фиксируют.
_GRACEFUL_SHUTDOWN_SECONDS = 120.0

_stop_event = threading.Event()
_monitor_thread: threading.Thread | None = None
_killed_pids: set[int] = set()
_monitor_started_wall = 0.0


def bounded_call[**P, T](call: Callable[P, Awaitable[T]], seconds: float) -> Callable[P, Awaitable[T]]:
    """Cancel a stalled coroutine before pytest-timeout terminates its worker."""
    @wraps(call)
    async def run(*args: P.args, **kwargs: P.kwargs) -> T:
        deadline = asyncio.timeout(seconds)
        try:
            async with deadline:
                result = await call(*args, **kwargs)
        except TimeoutError as exc:
            if not deadline.expired():
                raise
            raise TimeoutError(f"{call.__name__} exceeded {seconds:g}s") from exc
        if deadline.expired():
            raise TimeoutError(f"{call.__name__} suppressed timeout cancellation")
        return result

    return run


class WorkerHeartbeat(TypedDict):
    worker: str
    pid: int
    nodeid: str
    phase: str
    timeout_sec: float
    monotonic: float
    time: float


def hung_worker_deadline_seconds(
    *, phase: str, timeout_sec: float, global_active: bool
) -> float:
    """Секунды с последнего heartbeat, после которых воркер считается зависшим."""
    if phase in {"idle", "session_finish"}:
        # Пока кто-то исполняет тест, idle-воркер легально ждёт следующую
        # пачку (loadfile-хвост может держать соседей по 10+ минут).
        # Активных нет — все результаты уже у мастера, процесс должен умереть.
        return float("inf") if global_active else _GRACEFUL_SHUTDOWN_SECONDS
    if phase.startswith("session"):
        return float("inf")
    if timeout_sec <= 0:
        return float("inf")
    if phase in {"setup", "teardown"}:
        return max(timeout_sec, _SETUP_TEARDOWN_FLOOR_SECONDS) + _SLACK_SECONDS
    return timeout_sec + _SLACK_SECONDS


def heartbeat_is_hung(
    heartbeat: WorkerHeartbeat,
    *,
    now_monotonic: float,
    global_active: bool,
    last_active: float = 0.0,
) -> bool:
    since = heartbeat["monotonic"]
    if heartbeat["phase"] in {"idle", "session_finish"}:
        # xdist keeps completed gateways alive until the final worker reports.
        # Waiting for a peer must not consume the shutdown grace period.
        since = max(since, last_active)
    age = now_monotonic - since
    deadline = hung_worker_deadline_seconds(
        phase=heartbeat["phase"],
        timeout_sec=heartbeat["timeout_sec"],
        global_active=global_active,
    )
    return age > deadline


def _heartbeat_path(worker: str | None = None) -> Path:
    label = worker if worker is not None else worker_label()
    return _HEARTBEAT_DIR / f"platform_test_hang_guard_{label}.json"


def _append_jsonl(path: Path, payload: JsonObject) -> None:
    try:
        with path.open("a", encoding="utf-8") as stream:
            _ = stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except OSError:
        return


def _append_session_event(kind: str) -> None:
    _append_jsonl(
        _EVENTS_LOG,
        {
            "kind": kind,
            "worker": worker_label(),
            "pid": os.getpid(),
            "time": time.time(),
            "monotonic": time.monotonic(),
        },
    )


def _cleanup_stale_run_files() -> None:
    for path in _HEARTBEAT_DIR.glob("platform_test_hang_guard_*.json"):
        try:
            path.unlink()
        except OSError:
            continue
    for log_path in (_KILLS_LOG, _EVENTS_LOG, _HUNG_WORKER_DUMP):
        try:
            log_path.unlink()
        except OSError:
            continue


def _timeout_seconds_for_item(item: pytest.Item) -> float:
    marker = item.get_closest_marker("timeout")
    raw = parse_json_value(
        json.dumps(
            marker.args[0]
            if marker is not None and marker.args
            else item.config.getini("timeout")
        ),
        "pytest timeout",
    )
    if isinstance(raw, str):
        if not raw.strip():
            raise ValueError("pytest timeout is empty")
        return float(raw)
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        raise ValueError(f"pytest timeout has unexpected type: {type(raw)}")
    return float(raw)


def write_worker_heartbeat(
    nodeid: str,
    phase: str,
    *,
    timeout_sec: float,
) -> None:
    payload: WorkerHeartbeat = {
        "worker": worker_label(),
        "pid": os.getpid(),
        "nodeid": nodeid,
        "phase": phase,
        "timeout_sec": timeout_sec,
        "monotonic": time.monotonic(),
        "time": time.time(),
    }
    path = _heartbeat_path()
    _ = path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _parse_heartbeat(raw: JsonObject) -> WorkerHeartbeat | None:
    worker = raw.get("worker")
    pid = raw.get("pid")
    nodeid = raw.get("nodeid")
    phase = raw.get("phase")
    timeout_sec = raw.get("timeout_sec")
    monotonic = raw.get("monotonic")
    stamp = raw.get("time")
    if not isinstance(worker, str) or not worker.strip():
        return None
    if not isinstance(pid, int) or pid <= 0:
        return None
    if not isinstance(nodeid, str) or not nodeid.strip():
        return None
    if not isinstance(phase, str) or not phase.strip():
        return None
    if not isinstance(timeout_sec, int | float):
        return None
    if not isinstance(monotonic, int | float):
        return None
    if not isinstance(stamp, int | float):
        return None
    return {
        "worker": worker,
        "pid": pid,
        "nodeid": nodeid,
        "phase": phase,
        "timeout_sec": float(timeout_sec),
        "monotonic": float(monotonic),
        "time": float(stamp),
    }


def _read_heartbeat(path: Path) -> WorkerHeartbeat | None:
    try:
        return _parse_heartbeat(parse_json_object(path.read_text(encoding="utf-8"), path.name))
    except (OSError, ValueError):
        return None


def _kill_hung_worker(heartbeat: WorkerHeartbeat, *, age: float) -> None:
    pid = heartbeat["pid"]
    if pid in _killed_pids:
        return
    if pid == os.getpid():
        return
    if heartbeat["worker"] == "master":
        return
    # Heartbeat из прошлого прогона: в этой сессии монитор стартовал позже
    # записи файла — убивать нельзя (pid уже мог быть переиспользован ОС).
    if heartbeat["time"] < _monitor_started_wall - 1.0:
        return
    if not is_live(pid):
        return
    line = (
        f"hang_guard SIGKILL worker={heartbeat['worker']} pid={pid} "
        f"phase={heartbeat['phase']} age={age:.1f}s timeout={heartbeat['timeout_sec']}s "
        f"test={heartbeat['nodeid']}\n"
    )
    print(f"\n=== {line.strip()} ===\n", flush=True)
    _ = _HUNG_WORKER_DUMP.write_text(line, encoding="utf-8")
    _append_jsonl(
        _KILLS_LOG,
        {
            "worker": heartbeat["worker"],
            "pid": pid,
            "nodeid": heartbeat["nodeid"],
            "phase": heartbeat["phase"],
            "timeout_sec": heartbeat["timeout_sec"],
            "age_seconds": round(age, 3),
            "time": time.time(),
        },
    )
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    _killed_pids.add(pid)


def _is_collect_only(session: pytest.Session) -> bool:
    return any(
        arg in {"--collect-only", "--co"}
        for arg in session.config.invocation_params.args
    )


def _monitor_loop() -> None:
    last_active = time.monotonic()
    while not _stop_event.wait(timeout=_MONITOR_PERIOD_SECONDS):
        now = time.monotonic()
        heartbeats: list[WorkerHeartbeat] = []
        for path in sorted(_HEARTBEAT_DIR.glob("platform_test_hang_guard_*.json")):
            heartbeat = _read_heartbeat(path)
            if heartbeat is None:
                continue
            # Мёртвый pid и heartbeat из прошлого прогона не участвуют ни
            # в kill-решении, ни в картине «кто-то ещё работает».
            if heartbeat["time"] < _monitor_started_wall - 1.0:
                continue
            if not is_live(heartbeat["pid"]):
                continue
            heartbeats.append(heartbeat)
        global_active = any(
            heartbeat["phase"] in {"setup", "call", "teardown"}
            for heartbeat in heartbeats
        )
        if global_active:
            last_active = now
        for heartbeat in heartbeats:
            if not heartbeat_is_hung(
                heartbeat, now_monotonic=now, global_active=global_active, last_active=last_active
            ):
                continue
            age = now - heartbeat["monotonic"]
            _kill_hung_worker(heartbeat, age=age)


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    if _is_collect_only(session):
        # Discovery IDE (`pytest --collect-only`) не участвует в прогоне:
        # чистка снесла бы артефакты реального запуска.
        return
    if not hasattr(session.config, "workerinput"):
        # Мастер стартует до spawn воркеров: файлы прошлых прогонов — мусор.
        _cleanup_stale_run_files()
    write_worker_heartbeat("session", "session_start", timeout_sec=0)
    _append_session_event("session_start")
    if hasattr(session.config, "workerinput"):
        return
    global _monitor_thread, _monitor_started_wall
    _stop_event.clear()
    _killed_pids.clear()
    _monitor_started_wall = time.time()
    _monitor_thread = threading.Thread(
        target=_monitor_loop,
        name="platform-test-hang-guard",
        daemon=True,
    )
    _monitor_thread.start()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    _ = exitstatus
    if _is_collect_only(session):
        return
    write_worker_heartbeat("session", "session_finish", timeout_sec=0)
    _append_session_event("session_finish")
    if hasattr(session.config, "workerinput"):
        return
    _stop_event.set()
    if _monitor_thread is not None:
        _monitor_thread.join(timeout=1.0)


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, object, object]:
    write_worker_heartbeat(item.nodeid, "setup", timeout_sec=_timeout_seconds_for_item(item))
    yield
    write_worker_heartbeat(item.nodeid, "idle", timeout_sec=_timeout_seconds_for_item(item))


@pytest.hookimpl(tryfirst=True)
def pytest_timeout_set_timer(item: pytest.Item, settings: Settings) -> None:
    # Observe the actual hard deadline, including setup when func_only=False.
    # Return None so pytest-timeout still installs its thread for blocking code.
    seconds = float(settings.timeout)
    item.stash[_CALL_DEADLINE] = time.monotonic() + seconds - min(0.5, seconds / 2)


@pytest.hookimpl(trylast=True, hookwrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, object, object]:
    timeout = _timeout_seconds_for_item(item)
    write_worker_heartbeat(item.nodeid, "call", timeout_sec=timeout)
    deadline = item.stash.get(_CALL_DEADLINE, None)
    try:
        if deadline is not None and isinstance(item, pytest.Function) and inspect.iscoroutinefunction(item.obj):
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(item, "obj", bounded_call(item.obj, max(0.0, deadline - time.monotonic())))
                yield
        else:
            yield
    finally:
        write_worker_heartbeat(item.nodeid, "idle", timeout_sec=timeout)


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_teardown(item: pytest.Item) -> Generator[None, object, object]:
    write_worker_heartbeat(item.nodeid, "teardown", timeout_sec=_timeout_seconds_for_item(item))
    yield
    write_worker_heartbeat(item.nodeid, "idle", timeout_sec=_timeout_seconds_for_item(item))

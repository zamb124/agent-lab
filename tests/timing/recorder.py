"""Состояние одного процесса pytest: фазы, exclusive фикстур, heartbeat."""

from __future__ import annotations

import os
import threading
import time
from typing import TypedDict, final

import pytest

from core.types import JsonObject, JsonValue
from scripts.testing.paths import worker_label
from tests.timing.measure import (
    HEARTBEAT_AFTER_SECONDS,
    ExclusiveStack,
    FixtureSpan,
    FixtureTotals,
    TimingThresholds,
    aggregate_path,
    append_jsonl,
    events_path,
    heartbeat_path,
    write_json,
)
from tests.timing.report import FixtureTotalsRow, fixture_totals_row

_HEARTBEAT_PHASES = frozenset({"setup", "call", "teardown", "idle"})


class HeartbeatFile(TypedDict):
    worker: str
    pid: int
    phase: str
    nodeid: str
    fixture_name: str
    scope: str
    phase_started_wall: float


@final
class WorkerRecorder:
    def __init__(self, thresholds: TimingThresholds) -> None:
        self._thresholds = thresholds
        self._worker = worker_label()
        self._exclusive = ExclusiveStack()
        self._lock = threading.Lock()
        self._phase = "collect"
        self._nodeid = "collect"
        self._fixture_name = ""
        self._scope = ""
        self._fixture_stack: list[tuple[str, str]] = []
        self._phase_started_wall = time.time()
        self._setup_spans: list[FixtureSpan] = []
        self._teardown_spans: list[FixtureSpan] = []
        self._teardown_starts: list[float] = []
        self._totals: dict[tuple[str, str], FixtureTotals] = {}

    def begin_phase(self, phase: str, nodeid: str) -> None:
        if self._exclusive.depth != 0:
            raise RuntimeError(
                f"fixture timing stack depth is {self._exclusive.depth} at phase {phase}"
            )
        if phase == "setup":
            self._setup_spans.clear()
        elif phase == "teardown":
            self._teardown_spans.clear()
        with self._lock:
            self._phase = phase
            self._nodeid = nodeid
            self._fixture_name = ""
            self._scope = ""
            self._fixture_stack.clear()
            self._phase_started_wall = time.time()
            heartbeat_path(self._worker).unlink(missing_ok=True)

    def begin_fixture(self, name: str, scope: str) -> None:
        self._exclusive.enter()
        with self._lock:
            self._fixture_stack.append((name, scope))
            self._fixture_name = name
            self._scope = scope

    def end_fixture(self, elapsed_s: float) -> None:
        accounting_error: RuntimeError | None = None
        exclusive_s = 0.0
        try:
            exclusive_s = self._exclusive.exit(elapsed_s)
        except RuntimeError as exc:
            accounting_error = exc
        name, scope = self._pop_fixture_name()
        if accounting_error is None:
            self._remember_setup(name, scope, exclusive_s)
        if accounting_error is not None:
            raise accounting_error

    def arm_teardown_stop(
        self,
        request: pytest.FixtureRequest,
        name: str,
        scope: str,
    ) -> None:
        request.addfinalizer(lambda: self._stop_teardown(name, scope))

    def arm_teardown_start(
        self,
        request: pytest.FixtureRequest,
        name: str,
        scope: str,
    ) -> None:
        request.addfinalizer(lambda: self._start_teardown(name, scope))

    def _start_teardown(self, name: str, scope: str) -> None:
        self._exclusive.enter()
        self._push_fixture_name(name, scope)
        self._teardown_starts.append(time.perf_counter())

    def _stop_teardown(self, name: str, scope: str) -> None:
        if not self._teardown_starts:
            raise RuntimeError(f"teardown timer for {name} stopped before it started")
        started = self._teardown_starts.pop()
        accounting_error: RuntimeError | None = None
        exclusive_s = 0.0
        try:
            exclusive_s = self._exclusive.exit(time.perf_counter() - started)
        except RuntimeError as exc:
            accounting_error = exc
        popped_name, popped_scope = self._pop_fixture_name()
        if accounting_error is None and (popped_name, popped_scope) != (name, scope):
            accounting_error = RuntimeError(
                f"teardown finalizer stack returned {popped_name!r}, expected {name!r}"
            )
        if accounting_error is None:
            self._remember_teardown(name, scope, exclusive_s)
        if accounting_error is not None:
            raise accounting_error

    def take_setup_spans(self) -> list[FixtureSpan]:
        spans = self._setup_spans
        self._setup_spans = []
        return spans

    def take_teardown_spans(self) -> list[FixtureSpan]:
        spans = self._teardown_spans
        self._teardown_spans = []
        return spans

    def note_phase(
        self,
        *,
        phase: str,
        nodeid: str,
        duration_s: float,
        outcome: str,
    ) -> None:
        append_jsonl(
            events_path(self._worker),
            {
                "kind": "phase",
                "worker": self._worker,
                "nodeid": nodeid,
                "phase": phase,
                "duration_s": duration_s,
                "outcome": outcome,
                "wall": time.time(),
            },
        )

    def flush_heartbeat(self) -> None:
        with self._lock:
            if self._phase not in _HEARTBEAT_PHASES:
                heartbeat_path(self._worker).unlink(missing_ok=True)
                return
            age_s = time.time() - self._phase_started_wall
            path = heartbeat_path(self._worker)
            if age_s <= HEARTBEAT_AFTER_SECONDS:
                path.unlink(missing_ok=True)
                return
            write_json(path, self._heartbeat_payload())

    def write_aggregate(self) -> None:
        rows: list[FixtureTotalsRow] = [
            fixture_totals_row(totals) for totals in self._totals.values()
        ]
        write_json(
            aggregate_path(self._worker),
            {"worker": self._worker, "fixtures": rows},
        )

    def _remember_setup(self, name: str, scope: str, exclusive_s: float) -> None:
        span = FixtureSpan(
            name=name, scope=scope, part="setup", exclusive_s=exclusive_s
        )
        self._setup_spans.append(span)
        self._totals_for(name, scope).add_setup(exclusive_s)
        self._note_fixture_event(span)

    def _remember_teardown(self, name: str, scope: str, exclusive_s: float) -> None:
        span = FixtureSpan(
            name=name, scope=scope, part="teardown", exclusive_s=exclusive_s
        )
        self._teardown_spans.append(span)
        self._totals_for(name, scope).add_teardown(exclusive_s)
        self._note_fixture_event(span)

    def _note_fixture_event(self, span: FixtureSpan) -> None:
        if span.exclusive_s < self._thresholds.fixture_s:
            return
        append_jsonl(
            events_path(self._worker),
            {
                "kind": "fixture",
                "worker": self._worker,
                "nodeid": self._current_nodeid(),
                "name": span.name,
                "scope": span.scope,
                "part": span.part,
                "exclusive_s": span.exclusive_s,
                "wall": time.time(),
            },
        )

    def _totals_for(self, name: str, scope: str) -> FixtureTotals:
        key = (name, scope)
        totals = self._totals.get(key)
        if totals is None:
            totals = FixtureTotals(name=name, scope=scope)
            self._totals[key] = totals
        return totals

    def _push_fixture_name(self, name: str, scope: str) -> None:
        with self._lock:
            self._fixture_stack.append((name, scope))
            self._fixture_name = name
            self._scope = scope

    def _pop_fixture_name(self) -> tuple[str, str]:
        with self._lock:
            if not self._fixture_stack:
                raise RuntimeError("fixture name stack is empty")
            name, scope = self._fixture_stack.pop()
            if self._fixture_stack:
                self._fixture_name, self._scope = self._fixture_stack[-1]
            else:
                self._fixture_name = ""
                self._scope = ""
            return name, scope

    def _current_nodeid(self) -> str:
        with self._lock:
            return self._nodeid

    def _heartbeat_payload(self) -> HeartbeatFile:
        return HeartbeatFile(
            worker=self._worker,
            pid=os.getpid(),
            phase=self._phase,
            nodeid=self._nodeid,
            fixture_name=self._fixture_name,
            scope=self._scope,
            phase_started_wall=self._phase_started_wall,
        )


def parse_heartbeat(raw: JsonObject) -> HeartbeatFile:
    return HeartbeatFile(
        worker=_require_text(raw.get("worker"), "worker"),
        pid=_require_int(raw.get("pid"), "pid"),
        phase=_require_text(raw.get("phase"), "phase"),
        nodeid=_require_text(raw.get("nodeid"), "nodeid"),
        fixture_name=_require_text(raw.get("fixture_name"), "fixture_name"),
        scope=_require_text(raw.get("scope"), "scope"),
        phase_started_wall=_require_float(
            raw.get("phase_started_wall"), "phase_started_wall"
        ),
    )


def _require_text(value: JsonValue | None, field: str) -> str:
    if field in {"fixture_name", "scope"}:
        if not isinstance(value, str):
            raise RuntimeError(f"timing heartbeat {field} must be str, got {value!r}")
        return value
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"timing heartbeat {field} must be str, got {value!r}")
    return value


def _require_int(value: JsonValue | None, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeError(f"timing heartbeat {field} must be int, got {value!r}")
    return value


def _require_float(value: JsonValue | None, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise RuntimeError(f"timing heartbeat {field} must be float, got {value!r}")
    return float(value)

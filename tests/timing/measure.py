"""Пороги, exclusive-стек фикстур и строки, которые контроллер печатает сразу."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from scripts.testing.paths import RUN_DIR

_FIXTURE_SECONDS_DEFAULT = 0.25
_SETUP_SECONDS_DEFAULT = 1.0
_LIVE_SECONDS_DEFAULT = 5.0
HEARTBEAT_AFTER_SECONDS = 2.0
# Шум между вложенными hookwrapper: меньше этого exclusive не считается двойным учётом.
_EXCLUSIVE_NOISE_SECONDS = 0.01
_UNATTRIBUTED_PRINT_SECONDS = 0.05

FixturePart = Literal["setup", "teardown"]


@dataclass(frozen=True, slots=True)
class TimingThresholds:
    fixture_s: float
    setup_s: float
    live_s: float


@dataclass(frozen=True, slots=True)
class FixtureSpan:
    name: str
    scope: str
    part: FixturePart
    exclusive_s: float


@dataclass(slots=True)
class FixtureTotals:
    name: str
    scope: str
    count: int = 0
    setup_sum_s: float = 0.0
    setup_max_s: float = 0.0
    teardown_sum_s: float = 0.0
    teardown_max_s: float = 0.0

    def add_setup(self, seconds: float) -> None:
        self.count += 1
        self.setup_sum_s += seconds
        if seconds > self.setup_max_s:
            self.setup_max_s = seconds

    def add_teardown(self, seconds: float) -> None:
        self.teardown_sum_s += seconds
        if seconds > self.teardown_max_s:
            self.teardown_max_s = seconds

    @property
    def exclusive_sum_s(self) -> float:
        return self.setup_sum_s + self.teardown_sum_s


class ExclusiveStack:
    """Время хука родителя включает детей: exclusive — это тело без них.

    Сумма exclusive братьев равна времени верхнего уровня, а не сумме inclusive.
    """

    def __init__(self) -> None:
        self._child_inclusive: list[float] = []

    def enter(self) -> None:
        self._child_inclusive.append(0.0)

    @property
    def depth(self) -> int:
        return len(self._child_inclusive)

    def exit(self, elapsed_s: float) -> float:
        if not self._child_inclusive:
            raise RuntimeError("fixture timing stack is empty")
        children_s = self._child_inclusive.pop()
        exclusive_s = elapsed_s - children_s
        if self._child_inclusive:
            self._child_inclusive[-1] += elapsed_s
        if exclusive_s < -_EXCLUSIVE_NOISE_SECONDS:
            raise RuntimeError(
                f"fixture exclusive {exclusive_s:.4f}s is below elapsed {elapsed_s:.4f}s; "
                + "child time was counted outside the parent hook"
            )
        if exclusive_s < 0:
            return 0.0
        return exclusive_s


def timing_enabled() -> bool:
    raw = os.environ.get("PLATFORM_TEST_TIMING")
    if raw is None or raw == "1":
        return True
    if raw == "0":
        return False
    raise RuntimeError(f"PLATFORM_TEST_TIMING must be 0 or 1, got {raw!r}")


def load_thresholds() -> TimingThresholds:
    return TimingThresholds(
        fixture_s=_env_seconds(
            "PLATFORM_TEST_TIMING_FIXTURE_SECONDS", _FIXTURE_SECONDS_DEFAULT
        ),
        setup_s=_env_seconds(
            "PLATFORM_TEST_TIMING_SETUP_SECONDS", _SETUP_SECONDS_DEFAULT
        ),
        live_s=_env_seconds("PLATFORM_TEST_TIMING_LIVE_SECONDS", _LIVE_SECONDS_DEFAULT),
    )


def default_timing_directory() -> Path:
    return RUN_DIR / f"platform_test_timing_{os.getpid()}"


def timing_directory() -> Path:
    raw = os.environ.get("PLATFORM_TEST_TIMING_DIR")
    if raw is None or not raw.strip():
        raise RuntimeError("PLATFORM_TEST_TIMING_DIR is not set")
    return Path(raw)


def heartbeat_path(worker: str) -> Path:
    return timing_directory() / f"{worker}.heartbeat.json"


def aggregate_path(worker: str) -> Path:
    return timing_directory() / f"{worker}.aggregate.json"


def events_path(worker: str) -> Path:
    return timing_directory() / f"{worker}.jsonl"


def merged_path() -> Path:
    return timing_directory() / "merged.json"


def unattributed_seconds(phase_s: float, exclusive_s: float) -> float:
    gap_s = phase_s - exclusive_s
    if gap_s < -_EXCLUSIVE_NOISE_SECONDS:
        raise RuntimeError(
            f"fixture exclusive {exclusive_s:.4f}s exceeds phase {phase_s:.4f}s"
        )
    if gap_s < 0:
        return 0.0
    return gap_s


def encode_span(span: FixtureSpan) -> str:
    return f"{span.name}\t{span.scope}\t{span.part}\t{span.exclusive_s:.6f}"


def decode_span(raw: str) -> FixtureSpan:
    name, scope, part, seconds_text = raw.split("\t")
    if part not in ("setup", "teardown"):
        raise RuntimeError(f"fixture span part must be setup or teardown, got {part!r}")
    if not name or not scope:
        raise RuntimeError(f"fixture span is missing name or scope: {raw!r}")
    return FixtureSpan(
        name=name,
        scope=scope,
        part=part,
        exclusive_s=float(seconds_text),
    )


def format_seconds(seconds: float | None) -> str:
    if seconds is None:
        return "n/a"
    return f"{seconds:.2f}"


def format_timing_line(
    *,
    worker: str,
    nodeid: str,
    setup_s: float | None,
    call_s: float | None,
    teardown_s: float | None,
    spans: list[FixtureSpan],
    unattributed_setup_s: float | None,
    thresholds: TimingThresholds,
) -> str:
    line = (
        f"timing {worker} setup={format_seconds(setup_s)}s "
        f"call={format_seconds(call_s)}s teardown={format_seconds(teardown_s)}s {nodeid}"
    )
    slow = [span for span in spans if span.exclusive_s >= thresholds.fixture_s]
    setup_is_slow = setup_s is not None and setup_s >= thresholds.setup_s
    if not slow and not setup_is_slow:
        return line
    if slow:
        ordered = sorted(slow, key=lambda span: span.exclusive_s, reverse=True)
        rendered = ",".join(
            f"{span.name}:{span.exclusive_s:.2f}s:{span.part}:{span.scope}"
            for span in ordered
        )
        line = f"{line} fixtures={rendered}"
    if (
        setup_is_slow
        and unattributed_setup_s is not None
        and unattributed_setup_s >= _UNATTRIBUTED_PRINT_SECONDS
    ):
        line = f"{line} unattributed={unattributed_setup_s:.2f}s"
    return line


def format_live_line(
    *,
    worker: str,
    phase: str,
    age_s: float,
    fixture_name: str,
    scope: str,
    nodeid: str,
    episode: str,
) -> str:
    fixture = ""
    if fixture_name:
        fixture = f" fixture={fixture_name} scope={scope}"
    episode_part = f" episode={episode}" if episode else ""
    # Host pressure is context, never evidence that another test owns a lock.
    try:
        pressure = f" load1={os.getloadavg()[0]:.1f} cpus={os.cpu_count()}"
    except (AttributeError, OSError):
        pressure = ""
    return f"timing LIVE {worker} {phase} {age_s:.0f}s{fixture}{episode_part}{pressure} {nodeid}"


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.writing")
    _ = temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def append_jsonl(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        _ = handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _env_seconds(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    if not raw.strip():
        raise RuntimeError(f"{name} must be a positive number, got {raw!r}")
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a positive number, got {raw!r}") from exc
    if value <= 0:
        raise RuntimeError(f"{name} must be a positive number, got {raw!r}")
    return value

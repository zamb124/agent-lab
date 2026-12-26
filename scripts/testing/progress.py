"""Read-only terminal progress. Only the final receipts determine success."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from time import time
from typing import TYPE_CHECKING, Protocol, final

from pydantic import TypeAdapter

from scripts.testing.evidence import SUCCESS
from scripts.testing.paths import read_collection
from scripts.testing.processes import is_live
from scripts.testing.resources import startup_status
from scripts.testing.terminal import Terminal

if TYPE_CHECKING:
    from tests.timing.recorder import HeartbeatFile

_EVENT = TypeAdapter(dict[str, object])


class Progress(Protocol):
    def read(self) -> str: ...


class CollectionInventory(Protocol):
    def missing(self, collected: list[str]) -> list[str]: ...


def fraction(done: int, total: int) -> str:
    if not total:
        return "0/0"
    # An unfinished collection must never round up to 100%.
    tenths = 1000 * done // total
    percent = "<0.1" if done and not tenths else f"{tenths / 10:g}"
    return f"{done}/{total} ({percent}%)"


@final
class StackProgress:
    def __init__(self, directory: Path, required: frozenset[str]) -> None:
        self.directory = directory
        self.required = required

    def read(self) -> str:
        ready = 0
        pending: list[str] = []
        failed: list[str] = []
        for name in sorted(self.required):
            status = startup_status(self.directory, name)
            if status is None:
                continue
            if status.status == "ready":
                ready += 1
            elif status.status == "starting":
                pending.append(name)
            else:
                reason = status.error_type or "FAILED"
                failed.append(f"{name} ({reason}, {status.seconds:g}с)")
        parts = [fraction(ready, len(self.required))]
        if failed:
            parts.append("ошибки " + ", ".join(failed))
        if pending:
            parts.append(", ".join(pending))
        return " · ".join(parts)


class Journal:
    """Consume each complete line once, even while a worker is appending it."""

    def __init__(self) -> None:
        self.offsets: dict[Path, int] = {}

    def lines(self, path: Path, *, final: bool = False) -> Iterator[bytes]:
        with path.open("rb") as stream:
            offset = self.offsets.get(path, 0)
            _ = stream.seek(offset)
            for line in stream:
                if not final and not line.endswith(b"\n"):
                    break
                offset += len(line)
                self.offsets[path] = offset
                yield line


@final
class StressProgress:
    """k6 reports elapsed scenario time. Only the receipt counts successful tasks."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.journal = Journal()
        self.users = ""
        self.duration = "подготовка нагрузки"

    def read(self) -> str:
        for line in self.journal.lines(self.path):
            if active := re.match(rb"running \([^)]+\), (\d+/\d+) VUs, (\d+) complete and (\d+) interrupted", line):
                self.users = f" · активных VU {active[1].decode()} · итераций завершено {int(active[2])}"
                if interrupted := int(active[3]):
                    self.users += f" · прервано {interrupted}"
            if scenario := re.match(rb"a2a_async (.*?)\[\s*(\d+)%\s*\]", line):
                self.duration = f"время профиля {scenario[2].decode()}%"
                if scenario[1].strip() == "↓".encode():
                    self.duration += " · завершаются активные итерации"
        return self.duration + self.users


class PhaseLog:
    def __init__(self) -> None:
        self.journal: Journal = Journal()
        self.seen: set[str] = set()
        self.finished: set[str] = set()
        self.failed: set[str] = set()
        self.setup_failed: set[str] = set()
        self.skipped: set[str] = set()
        self.damaged: int = 0
        self._steps: dict[str, int] = {}

    def update(self, directory: Path, *, final: bool = False) -> None:
        for log in directory.glob("platform_test_timing_*/*.jsonl"):
            if not log.name.endswith(".waits.jsonl"):
                self._consume(log, final=final, phases=True)
        # Subtests have no timings. The controller journals their failures and skips.
        failures = directory / "failures.jsonl"
        if failures.is_file():
            self._consume(failures, final=final, phases=False)

    def _consume(self, path: Path, *, final: bool, phases: bool) -> None:
        for line in self.journal.lines(path, final=final):
            try:
                row = _EVENT.validate_json(line, strict=True)
            except ValueError:
                self.damaged += 1
                continue
            node = row.get("nodeid")
            if not isinstance(node, str) or (phases and row.get("kind") != "phase"):
                continue
            outcome = row.get("outcome")
            if outcome == "failed":
                self.failed.add(node)
                if row.get("phase") == "setup":
                    self.setup_failed.add(node)
            elif outcome == "skipped":
                self.skipped.add(node)
            if not phases:
                continue
            self.seen.add(node)
            phase = row.get("phase")
            if phase == "teardown":
                self.finished.add(node)
            # A duplicate, missing or failed phase cannot produce a green counter.
            step = self._steps.get(node, 0)
            valid = 0 <= step < len(SUCCESS) and (phase, outcome) == SUCCESS[step]
            self._steps[node] = step + 1 if valid else -1

    def passed(self, ids: set[str]) -> int:
        return sum(self._steps.get(node) == len(SUCCESS) for node in ids - self.failed - self.skipped)

    def active(self, directory: Path) -> Iterator[HeartbeatFile]:
        from core.types import parse_json_object
        from tests.timing.recorder import parse_heartbeat

        for path in sorted(directory.glob("platform_test_timing_*/*.heartbeat.json")):
            try:
                pulse = parse_heartbeat(parse_json_object(path.read_bytes()))
            except FileNotFoundError:
                continue  # The worker finished this phase between glob and read.
            except (ValueError, RuntimeError):
                self.damaged += 1
                continue
            if pulse["phase"] in {"setup", "call", "teardown"} and pulse["nodeid"] not in self.finished:
                yield pulse


def describe_phase(pulse: HeartbeatFile) -> str:
    fixture = pulse["fixture_name"]
    return f"{pulse['worker']}:{pulse['phase']}" + (f"/{fixture}" if fixture else "")


@final
class PytestProgress(PhaseLog):
    def __init__(
        self, directory: Path, terminal: Terminal | None = None, inventory: CollectionInventory | None = None,
    ) -> None:
        super().__init__()
        self.directory = directory
        self.terminal = terminal or Terminal()
        self.inventory = inventory
        self.not_collected: list[str] = []
        self.ids: set[str] = set()
        self.ui: set[str] = set()

    def read(self) -> str:
        from tests.timing.contention import active_waits

        if not self.ids:
            collection = read_collection(self.directory)
            if collection is None:
                return "сбор тестов"
            if self.inventory is not None:
                self.not_collected = self.inventory.missing(collection)
            self.ids = set(collection)
            self.ui = {node for node in self.ids if node.startswith("tests/ui/")}
        self.update(self.directory)
        done, total = len(self.finished & self.ids), len(self.ids)
        if self.not_collected:
            detail = self.terminal.status("FAILED", label=f"не собрано {len(self.not_collected)}")
            detail += f" · завершено {done} из {total} собранных · {self.not_collected[0]}"
        else:
            detail = self.terminal.bar(done, total) + fraction(done, total)
        if self.ui and self.ui != self.ids:
            detail += f" · из них UI {fraction(len(self.finished & self.ui), len(self.ui))}"
        passed = self.passed(self.finished & self.ids)
        failed = len(self.failed & self.ids)
        skipped = len((self.skipped - self.failed) & self.ids)
        detail += self.terminal.counters(passed, failed, skipped)
        if setup := len(self.setup_failed & self.ids):
            detail += self.terminal.continuation + self.terminal.status(
                "FAILED", label=f"Ошибки до вызова теста (setup) · {setup} из {failed}",
            )
        now = time()
        slow = sorted(
            (pulse for pulse in self.active(self.directory)
             if pulse["nodeid"] in self.ids and now - pulse["phase_started_wall"] >= 10 and is_live(pulse["pid"])),
            key=lambda pulse: pulse["phase_started_wall"],
        )
        for pulse in slow[:3]:
            age = now - pulse["phase_started_wall"]
            name = pulse["nodeid"].partition("[")[0].split("::")[-1]
            detail += f"{self.terminal.continuation}{describe_phase(pulse)} {age:.0f}с {name}"
        if len(slow) > 3:
            detail += f" · ещё {len(slow) - 3}"
        for directory in self.directory.glob("platform_test_timing_*"):
            for _, wait in active_waits(directory, compact=True):
                detail += f"{self.terminal.continuation}{wait}"
        return detail


@final
class BrowserProgress:
    def __init__(self, path: Path, expected: set[tuple[str, str]]) -> None:
        self.path = path
        self.expected = expected
        self.journal: Journal = Journal()
        self.sessions: set[tuple[str, str]] = set()
        self.slow: set[tuple[str, str]] = set()

    def read(self) -> str:
        for line in self.journal.lines(self.path):
            parts = line.decode(errors="replace").strip().split(maxsplit=4)
            if len(parts) != 5 or parts[0] != "timing":
                continue
            if parts[1] == "LIVE":
                self.slow.add((parts[2].lower(), parts[3]))
            elif parts[3] == "FINISHED":
                self.sessions.add((parts[2].lower(), parts[4]))
        remaining = self.expected - self.sessions
        detail = fraction(len(self.expected) - len(remaining), len(self.expected))
        if slow := self.slow & remaining:
            engine, path = min(slow)
            detail += f" · {engine} {Path(path).name}"
        return f"сессии {detail}"

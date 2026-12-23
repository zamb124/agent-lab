"""Read-only terminal progress. Only the final receipts determine success."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from time import time
from typing import TYPE_CHECKING, Protocol, final

from pydantic import TypeAdapter

from scripts.testing.paths import read_collection
from scripts.testing.processes import is_live
from scripts.testing.resources import startup_status

if TYPE_CHECKING:
    from tests.timing.recorder import HeartbeatFile

_EVENT = TypeAdapter(dict[str, object])


class Progress(Protocol):
    def read(self) -> str: ...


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
        for name in sorted(self.required):
            status = startup_status(self.directory, name)
            if status is None:
                continue
            if status.status == "ready":
                ready += 1
            elif status.status == "starting":
                pending.append(name)
        detail = fraction(ready, len(self.required))
        return detail + (" · " + ", ".join(pending) if pending else "")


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
            if active := re.match(rb"running \([^)]+\), (\d+/\d+) VUs", line):
                self.users = f" · активных VU {active[1].decode()}"
            if scenario := re.match(rb"a2a_async .*?\[\s*(\d+)%\s*\]", line):
                self.duration = f"время профиля {scenario[1].decode()}%"
        return self.duration + self.users


class PhaseLog:
    def __init__(self) -> None:
        self.journal: Journal = Journal()
        self.seen: set[str] = set()
        self.finished: set[str] = set()
        self.failed: set[str] = set()
        self.skipped: set[str] = set()
        self.damaged: int = 0

    def update(self, directory: Path, *, final: bool = False) -> None:
        for log in directory.glob("platform_test_timing_*/*.jsonl"):
            if log.name.endswith(".waits.jsonl"):
                continue
            for line in self.journal.lines(log, final=final):
                try:
                    row = _EVENT.validate_json(line, strict=True)
                except ValueError:
                    self.damaged += 1
                    continue
                node = row.get("nodeid")
                if row.get("kind") != "phase" or not isinstance(node, str):
                    continue
                self.seen.add(node)
                if row.get("phase") == "teardown":
                    self.finished.add(node)
                if row.get("outcome") == "failed":
                    self.failed.add(node)
                elif row.get("outcome") == "skipped":
                    self.skipped.add(node)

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
    def __init__(self, directory: Path) -> None:
        super().__init__()
        self.directory = directory
        self.ids: set[str] = set()
        self.ui: set[str] = set()

    def read(self) -> str:
        from tests.timing.contention import active_waits

        if not self.ids:
            collection = read_collection(self.directory)
            if collection is None:
                return "сбор тестов"
            self.ids = set(collection)
            self.ui = {node for node in self.ids if node.startswith("tests/ui/")}
        self.update(self.directory)
        detail = fraction(len(self.finished & self.ids), len(self.ids))
        if self.ui and self.ui != self.ids:
            detail += f" · из них UI {fraction(len(self.finished & self.ui), len(self.ui))}"
        if failed := self.failed & self.ids:
            detail += f" · упало {len(failed)}"
        if skipped := (self.skipped - self.failed) & self.ids:
            detail += f" · пропущено {len(skipped)}"
        oldest = min(
            (p for p in self.active(self.directory) if p["nodeid"] in self.ids and is_live(p["pid"])),
            key=lambda p: p["phase_started_wall"],
            default=None,
        )
        if oldest and (age := time() - oldest["phase_started_wall"]) >= 10:
            detail += f" · {describe_phase(oldest)} {age:.0f}с {oldest['nodeid'].partition('[')[0].split('::')[-1]}"
        for directory in self.directory.glob("platform_test_timing_*"):
            for _, wait in active_waits(directory, compact=True):
                detail += f" · {wait}"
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

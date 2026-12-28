"""Presentation only. Never put terminal escape sequences in receipts or subprocess logs."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Protocol

_COLORS = {
    "PASSED": 32, "OK": 32,
    "FAILED": 31, "INTERRUPTED": 31,
    "BLOCKED": 33, "SKIPPED": 33, "INCOMPLETE": 33,
    "RUNNING": 36,
}


class PytestSummary(Protocol):
    verified: bool
    failed: int
    skipped: int

    def describe(self) -> str: ...


@dataclass(frozen=True, slots=True)
class Terminal:
    color: bool = False

    @classmethod
    def stdout(cls) -> Terminal:
        enabled = (
            sys.stdout.isatty()
            and os.environ.get("TERM") != "dumb"
            and "NO_COLOR" not in os.environ
            and not os.environ.get("CI")
        )
        return cls(color=enabled)

    def paint(self, text: str, style: str) -> str:
        return f"\033[{style}m{text}\033[0m" if self.color and text else text

    def status(self, status: str, *, label: str | None = None) -> str:
        word, sep, reason = status.partition(" ")
        text = label if label is not None else word
        if word in _COLORS:
            text = self.paint(text, f"1;{_COLORS[word]}")
        return text + sep + reason

    @property
    def continuation(self) -> str:
        return "\n           " if self.color else " · "

    def elapsed(self, seconds: float) -> str:
        return self.paint(f"{seconds:8.2f}s", "2")

    def step(self, seconds: float, name: str, status: str, checked: int | None = None) -> str:
        if status == "OK" and checked is not None:
            name = name.removesuffix("-evidence")
            result = self.status("PASSED", label=f"{checked} PASSED") if checked else "0 проверок"
        elif name == "overall" and status == "OK":
            result = self.status("PASSED")
        else:
            result = self.status(status)
        return f"{self.elapsed(seconds)}  {name:25} {result}"

    def pytest_summary(self, counts: PytestSummary) -> str:
        if counts.verified and counts.skipped:
            return f"{self.status('SKIPPED', label='С ПРОПУСКАМИ')} · {counts.describe()}"
        verdict = "PASSED" if counts.verified else "FAILED" if counts.failed else "INCOMPLETE"
        return f"{self.status(verdict)} · {counts.describe()}"

    def counters(self, passed: int, failed: int, skipped: int) -> str:
        if not self.color:
            fields = (("прошли", passed), ("упало", failed), ("пропущено", skipped))
            return "".join(f" · {label} {count}" for label, count in fields if count)
        counters = (("PASSED", passed), ("FAILED", failed), ("SKIPPED", skipped))
        return self.continuation + "    ".join(
            self.status(word, label=f"{count} {word}") if count else self.paint(f"0 {word}", "2")
            for word, count in counters
        )

    def bar(self, done: int, total: int) -> str:
        if not self.color or not total:
            return ""
        width = 16
        eighths = max(int(done > 0), width * 8 * done // total)
        filled, edge = divmod(eighths, 8)
        bar = "█" * filled + " ▏▎▍▌▋▊▉"[edge].strip()
        return self.paint(bar, "36") + self.paint("░" * (width - len(bar)), "2") + "  "

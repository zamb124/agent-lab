"""Снимок воркеров: простой очереди xdist отдельно от одновременного ожидания."""

from __future__ import annotations

from typing import Literal, TypedDict

EpisodeLabel = Literal[
    "self_slow",
    "scheduler_hold",
    "loadfile_tail",
    "setup_convoy",
    "teardown_convoy",
    "call_convoy",
]

_ACTIVE_PHASES = frozenset({"setup", "call", "teardown"})
_CONVOY_LABELS: dict[str, EpisodeLabel] = {
    "setup": "setup_convoy",
    "teardown": "teardown_convoy",
    "call": "call_convoy",
}


class WorkerSnapshot(TypedDict):
    worker: str
    phase: str
    age_s: float
    fixture_name: str
    scope: str
    nodeid: str


def classify_episode(
    snapshots: list[WorkerSnapshot],
    *,
    dist: str,
    tests_remaining: int,
    live_seconds: float,
) -> EpisodeLabel | None:
    """Один ярлык на снимок. Два воркера в одной долгой фазе важнее idle-очереди."""
    slow = [
        snapshot
        for snapshot in snapshots
        if snapshot["phase"] in _ACTIVE_PHASES and snapshot["age_s"] >= live_seconds
    ]
    if not slow:
        return None
    for phase, label in _CONVOY_LABELS.items():
        if sum(1 for snapshot in slow if snapshot["phase"] == phase) >= 2:
            return label
    idle = [
        snapshot
        for snapshot in snapshots
        if snapshot["phase"] == "idle" and snapshot["age_s"] >= live_seconds
    ]
    running = sum(snapshot["phase"] in _ACTIVE_PHASES for snapshot in snapshots)
    if idle and tests_remaining > running:
        if dist == "load":
            return "scheduler_hold"
        if dist == "loadfile":
            return "loadfile_tail"
    return "self_slow"


def longest_snapshot(snapshots: list[WorkerSnapshot]) -> WorkerSnapshot | None:
    active = [
        snapshot for snapshot in snapshots if snapshot["phase"] in _ACTIVE_PHASES
    ]
    if not active:
        return None
    return max(active, key=lambda snapshot: snapshot["age_s"])

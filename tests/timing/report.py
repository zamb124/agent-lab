"""Сводка exclusive-времени фикстур и эпизодов блокировки воркеров."""

from __future__ import annotations

from typing import TypedDict

from pydantic import TypeAdapter

from core.types import JsonObject, JsonValue, parse_json_object
from tests.timing.contention import ResourceWait
from tests.timing.measure import FixtureTotals
from tests.timing.pg_snapshot import (
    LockRow,
    LockSnapshot,
    lock_summary,
    parse_lock_row,
    waiting_rows,
)

_TOP_N = 15


class FixtureTotalsRow(TypedDict):
    name: str
    scope: str
    count: int
    setup_sum_s: float
    setup_max_s: float
    teardown_sum_s: float
    teardown_max_s: float


class TestRow(TypedDict):
    nodeid: str
    worker: str
    setup_s: float | None
    call_s: float | None
    teardown_s: float | None


class EpisodeRow(TypedDict):
    label: str
    started_wall: float
    ended_wall: float | None
    worker: str
    fixture_name: str
    scope: str
    nodeid: str
    phase: str
    snapshots: list[LockSnapshot]


class MergedTiming(TypedDict):
    dist: str
    coverage: str
    workers_requested: str
    directory: str
    workers: list[str]
    fixtures: list[FixtureTotalsRow]
    tests: list[TestRow]
    episodes: list[EpisodeRow]
    waits: list[ResourceWait]


def fixture_totals_row(totals: FixtureTotals) -> FixtureTotalsRow:
    return FixtureTotalsRow(
        name=totals.name,
        scope=totals.scope,
        count=totals.count,
        setup_sum_s=totals.setup_sum_s,
        setup_max_s=totals.setup_max_s,
        teardown_sum_s=totals.teardown_sum_s,
        teardown_max_s=totals.teardown_max_s,
    )


def merge_fixture_rows(rows: list[FixtureTotalsRow]) -> list[FixtureTotalsRow]:
    merged: dict[tuple[str, str], FixtureTotalsRow] = {}
    for row in rows:
        key = (row["name"], row["scope"])
        current = merged.get(key)
        if current is None:
            merged[key] = FixtureTotalsRow(
                name=row["name"],
                scope=row["scope"],
                count=row["count"],
                setup_sum_s=row["setup_sum_s"],
                setup_max_s=row["setup_max_s"],
                teardown_sum_s=row["teardown_sum_s"],
                teardown_max_s=row["teardown_max_s"],
            )
            continue
        current["count"] += row["count"]
        current["setup_sum_s"] += row["setup_sum_s"]
        current["teardown_sum_s"] += row["teardown_sum_s"]
        if row["setup_max_s"] > current["setup_max_s"]:
            current["setup_max_s"] = row["setup_max_s"]
        if row["teardown_max_s"] > current["teardown_max_s"]:
            current["teardown_max_s"] = row["teardown_max_s"]
    return sorted(
        merged.values(),
        key=lambda item: item["setup_sum_s"] + item["teardown_sum_s"],
        reverse=True,
    )


def parse_fixture_rows(raw: JsonValue | None) -> list[FixtureTotalsRow]:
    if not isinstance(raw, list):
        raise RuntimeError("timing aggregate fixtures must be a list")
    rows: list[FixtureTotalsRow] = []
    for item in raw:
        rows.append(_parse_fixture_row(item))
    return rows


def parse_merged(raw: JsonObject) -> MergedTiming:
    return MergedTiming(
        dist=_require_text(raw.get("dist"), "dist"),
        coverage=_require_text(raw.get("coverage"), "coverage"),
        workers_requested=_require_text(raw.get("workers_requested"), "workers_requested"),
        directory=_require_text(raw.get("directory"), "directory"),
        workers=_require_text_list(raw.get("workers"), "workers"),
        fixtures=parse_fixture_rows(raw.get("fixtures")),
        tests=_parse_test_rows(raw.get("tests")),
        episodes=_parse_episode_rows(raw.get("episodes")),
        waits=TypeAdapter(list[ResourceWait]).validate_python(raw.get("waits", []), strict=True),
    )


def load_merged(path_text: str) -> MergedTiming:
    with open(path_text, encoding="utf-8") as handle:
        return parse_merged(parse_json_object(handle.read(), path_text))


def render_text(merged: MergedTiming) -> str:
    lines = [
        "=== TEST TIMING ===",
        (
            f"workers={merged['workers_requested']} dist={merged['dist']} "
            f"coverage={merged['coverage']}"
        ),
        f"directory={merged['directory']}",
        f"workers_reported={','.join(merged['workers']) or '-'}",
    ]
    waits = sorted(merged["waits"], key=lambda row: row["seconds"], reverse=True)
    if waits:
        total = sum(row["seconds"] for row in waits)
        lines.append(f"resource waits={len(waits)} worker_seconds={total:.2f}")
        for wait in waits[:_TOP_N]:
            lines.append(
                f"  {wait['resource']} {wait['seconds']:.2f}s acquired={wait['acquired']} "
                + f"waiting={wait['waiting']} held_by={wait['held_by']}"
            )
    for scope in ("session", "package", "module", "class", "function"):
        scoped = [row for row in merged["fixtures"] if row["scope"] == scope]
        if not scoped:
            continue
        lines.append(f"fixtures scope={scope} by exclusive sum:")
        for row in scoped[:_TOP_N]:
            lines.append(_format_fixture_row(row))
    by_max = sorted(
        merged["fixtures"],
        key=lambda row: max(row["setup_max_s"], row["teardown_max_s"]),
        reverse=True,
    )
    if by_max:
        lines.append("fixtures by max exclusive:")
        for row in by_max[:_TOP_N]:
            lines.append(_format_fixture_row(row))
    # Report wall time spent inside the test separately from setup/teardown.
    # A slow call can be a load test: the threshold is diagnostic, not a timeout.
    calls = [row for row in merged["tests"] if row["call_s"] is not None]
    over_budget = sorted(
        ((row["call_s"], row["worker"], row["nodeid"]) for row in calls
         if row["call_s"] is not None and row["call_s"] > 2.0),
        reverse=True,
    )
    lines.append(
        f"calls >2s={len(over_budget)}/{len(calls)} "
        f">10s={sum(seconds > 10 for seconds, _, _ in over_budget)} "
        f">60s={sum(seconds > 60 for seconds, _, _ in over_budget)} "
        f"worker_seconds={sum(seconds for seconds, _, _ in over_budget):.2f}"
    )
    for seconds, worker, nodeid in over_budget[:_TOP_N]:
        lines.append(f"  call {seconds:.2f}s {worker} {nodeid}")
    slow_tests = sorted(
        (row for row in merged["tests"] if row["setup_s"] is not None),
        key=lambda row: row["setup_s"] if row["setup_s"] is not None else 0.0,
        reverse=True,
    )
    if slow_tests:
        lines.append("slowest setup phases:")
        for row in slow_tests[:_TOP_N]:
            setup_s = row["setup_s"]
            setup_text = f"{setup_s:.2f}s" if setup_s is not None else "n/a"
            lines.append(f"  {setup_text} {row['worker']} {row['nodeid']}")
    if merged["episodes"]:
        lines.append("episodes:")
        for episode in merged["episodes"]:
            lines.append(_format_episode(episode))
    else:
        lines.append("episodes: none")
    lines.append("=== END TEST TIMING ===")
    return "\n".join(lines)


def _format_fixture_row(row: FixtureTotalsRow) -> str:
    return (
        f"  {row['scope']} {row['name']} "
        f"setup={row['setup_sum_s']:.2f}s teardown={row['teardown_sum_s']:.2f}s "
        f"max_setup={row['setup_max_s']:.2f}s max_teardown={row['teardown_max_s']:.2f}s "
        f"n={row['count']}"
    )


def _format_episode(episode: EpisodeRow) -> str:
    ended = episode["ended_wall"]
    started = episode["started_wall"]
    duration = (ended - started) if ended is not None else 0.0
    line = (
        f"  {episode['label']} {duration:.1f}s worker={episode['worker']} "
        f"phase={episode['phase']} fixture={episode['fixture_name'] or '-'} "
        f"scope={episode['scope'] or '-'} {episode['nodeid']}"
    )
    waiters = [
        row
        for snapshot in episode["snapshots"]
        for row in waiting_rows(snapshot["rows"])
    ]
    if not waiters:
        return line
    preview = "; ".join(
        f"{lock_summary(row)} granted={row['granted']} {row['query_preview'] or ''}"
        for row in waiters[:5]
    )
    return f"{line}\n    pg_waiters={len(waiters)} {preview}"


def _parse_fixture_row(raw: JsonValue) -> FixtureTotalsRow:
    if not isinstance(raw, dict):
        raise RuntimeError("fixture totals row must be an object")
    return FixtureTotalsRow(
        name=_require_text(raw.get("name"), "name"),
        scope=_require_text(raw.get("scope"), "scope"),
        count=_require_int(raw.get("count"), "count"),
        setup_sum_s=_require_float(raw.get("setup_sum_s"), "setup_sum_s"),
        setup_max_s=_require_float(raw.get("setup_max_s"), "setup_max_s"),
        teardown_sum_s=_require_float(raw.get("teardown_sum_s"), "teardown_sum_s"),
        teardown_max_s=_require_float(raw.get("teardown_max_s"), "teardown_max_s"),
    )


def _parse_test_rows(raw: JsonValue | None) -> list[TestRow]:
    if not isinstance(raw, list):
        raise RuntimeError("timing tests must be a list")
    rows: list[TestRow] = []
    for item in raw:
        if not isinstance(item, dict):
            raise RuntimeError("timing test row must be an object")
        rows.append(
            TestRow(
                nodeid=_require_text(item.get("nodeid"), "nodeid"),
                worker=_require_text(item.get("worker"), "worker"),
                setup_s=_optional_float(item.get("setup_s"), "setup_s"),
                call_s=_optional_float(item.get("call_s"), "call_s"),
                teardown_s=_optional_float(item.get("teardown_s"), "teardown_s"),
            )
        )
    return rows


def _parse_episode_rows(raw: JsonValue | None) -> list[EpisodeRow]:
    if not isinstance(raw, list):
        raise RuntimeError("timing episodes must be a list")
    rows: list[EpisodeRow] = []
    for item in raw:
        if not isinstance(item, dict):
            raise RuntimeError("timing episode must be an object")
        snapshots_raw = item.get("snapshots")
        if not isinstance(snapshots_raw, list):
            raise RuntimeError("episode snapshots must be a list")
        snapshots = [_parse_snapshot(snapshot) for snapshot in snapshots_raw]
        rows.append(
            EpisodeRow(
                label=_require_text(item.get("label"), "label"),
                started_wall=_require_float(item.get("started_wall"), "started_wall"),
                ended_wall=_optional_float(item.get("ended_wall"), "ended_wall"),
                worker=_require_text(item.get("worker"), "worker"),
                fixture_name=_require_text(item.get("fixture_name"), "fixture_name"),
                scope=_require_text(item.get("scope"), "scope"),
                nodeid=_require_text(item.get("nodeid"), "nodeid"),
                phase=_require_text(item.get("phase"), "phase"),
                snapshots=snapshots,
            )
        )
    return rows


def _parse_snapshot(raw: JsonValue) -> LockSnapshot:
    if not isinstance(raw, dict):
        raise RuntimeError("lock snapshot must be an object")
    rows_raw = raw.get("rows")
    if not isinstance(rows_raw, list):
        raise RuntimeError("lock snapshot rows must be a list")
    truncated = raw.get("truncated")
    if not isinstance(truncated, bool):
        raise RuntimeError("lock snapshot truncated must be bool")
    return LockSnapshot(
        taken_wall=_require_float(raw.get("taken_wall"), "taken_wall"),
        truncated=truncated,
        rows=[_parse_lock_row(row) for row in rows_raw],
    )


def _parse_lock_row(raw: JsonValue) -> LockRow:
    if not isinstance(raw, dict):
        raise RuntimeError("lock row must be an object")
    return parse_lock_row(_require_text(raw.get("database"), "database"), raw)


def _require_text(value: JsonValue | None, field: str) -> str:
    if not isinstance(value, str):
        raise RuntimeError(f"timing field {field} must be str, got {value!r}")
    return value


def _require_text_list(value: JsonValue | None, field: str) -> list[str]:
    if not isinstance(value, list):
        raise RuntimeError(f"timing field {field} must be a list")
    texts: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise RuntimeError(f"timing field {field} must contain strings, got {item!r}")
        texts.append(item)
    return texts


def _require_int(value: JsonValue | None, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeError(f"timing field {field} must be int, got {value!r}")
    return value


def _require_float(value: JsonValue | None, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise RuntimeError(f"timing field {field} must be float, got {value!r}")
    return float(value)


def _optional_float(value: JsonValue | None, field: str) -> float | None:
    if value is None:
        return None
    return _require_float(value, field)

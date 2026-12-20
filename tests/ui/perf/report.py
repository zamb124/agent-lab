"""Запись per-test JSON и сводного SUMMARY.md."""

from __future__ import annotations

import os
import re
from pathlib import Path
from time import time_ns

from tests.ui.perf.models import UiPerfTestReport

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ARTIFACTS_ROOT = _REPO_ROOT / "artifacts" / "ui-perf"
_TOP_PATHS_N = 25
_TOP_TESTS_N = 20


def artifacts_root() -> Path:
    return _ARTIFACTS_ROOT


def safe_nodeid(nodeid: str) -> str:
    cleaned = re.sub(r"[^\w.\-]+", "_", nodeid)
    if not cleaned:
        raise ValueError(f"empty safe_nodeid for {nodeid!r}")
    return cleaned[:200]


def report_path(worker_id: str, nodeid: str, *, root: Path = _ARTIFACTS_ROOT) -> Path:
    return root / worker_id / f"{safe_nodeid(nodeid)}.json"


def write_test_report(report: UiPerfTestReport, *, root: Path = _ARTIFACTS_ROOT) -> Path:
    path = report_path(report.worker_id, report.nodeid, root=root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path = path.with_name(f"{path.stem}-{time_ns()}.json")
    staging_path = path.with_suffix(".json.tmp")
    _ = staging_path.write_text(
        report.model_dump_json(indent=2),
        encoding="utf-8",
    )
    os.replace(staging_path, path)
    return path


def _load_all_reports(root: Path) -> list[UiPerfTestReport]:
    if not root.is_dir():
        return []
    reports: list[UiPerfTestReport] = []
    for path in sorted(root.glob("*/*.json")):
        reports.append(UiPerfTestReport.model_validate_json(path.read_bytes()))
    return reports


def rebuild_summary(*, root: Path = _ARTIFACTS_ROOT) -> Path | None:
    reports = _load_all_reports(root)
    if not reports:
        return None

    summary_path = root / "SUMMARY.md"
    lines: list[str] = [
        "# UI E2E perf SUMMARY",
        "",
        f"Tests with metrics: **{len(reports)}**",
        "",
        "## Slowest tests (wall_ms)",
        "",
        "| wall_ms | requests | long_tasks | max_long_ms | nodeid |",
        "|---:|---:|---:|---:|---|",
    ]
    by_wall = sorted(reports, key=lambda item: item.wall_ms, reverse=True)
    for item in by_wall[:_TOP_TESTS_N]:
        row = (
            f"| {item.wall_ms:.0f} | {item.request_count} | {item.long_task_count} "
            f"| {item.long_task_max_ms:.0f} | `{item.nodeid}` |"
        )
        lines.append(row)

    lines.extend([
        "",
        "## Interaction coverage by document",
        "",
        "Missing data needs a trace. Event durations use the slowest event per interaction.",
        "",
        "| motion | interactions | max event ms | unexpected shift | unavailable | nodeid |",
        "|---|---:|---:|---:|---|---|",
    ])
    for report in reports:
        if not report.observations:
            lines.append(f"| — | — | — | — | No document snapshot | `{report.nodeid}` |")
        for observation in report.observations:
            peak = max((entry.duration_ms for entry in observation.interactions), default=None)
            motion = {True: "reduce", False: "normal", None: "—"}[observation.reduced_motion]
            shift = observation.layout_shift
            missing = ", ".join(f"{key} ({reason})" for key, reason in observation.unavailable.items())
            lines.append(
                f"| {motion} | {len(observation.interactions)} | {peak if peak is not None else '—'} "
                + f"| {shift if shift is not None else '—'} | {missing or '—'} | `{report.nodeid}` |"
            )

    path_durations: dict[str, list[float]] = {}
    path_counts: dict[str, int] = {}
    for report in reports:
        for req in report.requests:
            if req.duration_ms is None:
                continue
            key = f"{req.method} {req.path}"
            path_durations.setdefault(key, []).append(req.duration_ms)
            path_counts[key] = path_counts.get(key, 0) + 1

    lines.extend(
        [
            "",
            "## Slowest API paths (avg duration_ms)",
            "",
            "| avg_ms | max_ms | count | path |",
            "|---:|---:|---:|---|",
        ]
    )
    ranked_paths = sorted(
        path_durations.items(),
        key=lambda pair: sum(pair[1]) / len(pair[1]),
        reverse=True,
    )
    for key, durations in ranked_paths[:_TOP_PATHS_N]:
        avg_ms = sum(durations) / len(durations)
        max_ms = max(durations)
        lines.append(
            f"| {avg_ms:.0f} | {max_ms:.0f} | {path_counts[key]} | `{key}` |"
        )

    lines.extend(
        [
            "",
            "## Most long-task heavy tests",
            "",
            "| long_total_ms | long_count | max_ms | requests | nodeid |",
            "|---:|---:|---:|---:|---|",
        ]
    )
    by_long = sorted(reports, key=lambda item: item.long_task_total_ms, reverse=True)
    for item in by_long[:_TOP_TESTS_N]:
        if item.long_task_count == 0:
            continue
        row = (
            f"| {item.long_task_total_ms:.0f} | {item.long_task_count} "
            f"| {item.long_task_max_ms:.0f} | {item.request_count} | `{item.nodeid}` |"
        )
        lines.append(row)

    lines.extend(
        [
            "",
            "## Errors",
            "",
            "| 4xx | 5xx | failed | nodeid |",
            "|---:|---:|---:|---|",
        ]
    )
    with_errors = [
        item
        for item in reports
        if item.error_4xx_count or item.error_5xx_count or item.failed_request_count
    ]
    if not with_errors:
        lines.append("| 0 | 0 | 0 | _(none)_ |")
    else:
        for item in sorted(
            with_errors,
            key=lambda row: row.error_5xx_count + row.failed_request_count,
            reverse=True,
        )[:_TOP_TESTS_N]:
            row = (
                f"| {item.error_4xx_count} | {item.error_5xx_count} "
                f"| {item.failed_request_count} | `{item.nodeid}` |"
            )
            lines.append(row)

    lines.append("")
    # Каждый процесс xdist публикует сводку из собственного файла.
    staging_path = summary_path.with_suffix(f".{os.getpid()}.md.tmp")
    _ = staging_path.write_text("\n".join(lines), encoding="utf-8")
    os.replace(staging_path, summary_path)
    return summary_path

"""MegaFlow load ladder: полный coverage-граф × cohort 50/100/500 параллельных сессий.

Каждая сессия исполняет весь скомпилированный mega-graph (все capability-вызовы).
Метрики: send-фаза, session latency percentiles, throughput, error distribution.
"""

from __future__ import annotations

import os

import pytest

from tests.megaflow.compiler import (
    compile_invocations,
    order_invocations,
    specs_from_manifest,
)
from tests.megaflow.harness import run_cohort
from tests.megaflow.matrix import fetch_live_inventory
from tests.megaflow.test_coverage_languages import _build_coverage_graph

pytestmark = [pytest.mark.timeout(7200, func_only=True)]

A2A_VERSION_HEADERS = {"A2A-Version": "1.0"}


def _ladder_sizes() -> list[int]:
    raw = os.environ.get("MEGAFLOW_LADDER", "50,100")
    return [int(x) for x in raw.split(",") if x.strip()]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(len(ordered) * pct / 100))
    return ordered[idx]


async def test_megaflow_load_ladder(
    flows_client_http,
    sandbox_services,
    unique_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    """Лестница параллельных cohort'ов на полном coverage-графе (python)."""
    inventory_live = await fetch_live_inventory(sandbox_services)
    caps = [
        {
            "name": c.name,
            "sdk_namespace": c.sdk_namespace,
            "sdk_method": c.sdk_method,
            "input_schema": c.input_schema,
        }
        for c in inventory_live.manifest.capabilities
    ]
    specs = specs_from_manifest(caps)
    inventory = compile_invocations(specs)
    ordered = order_invocations(inventory.invocations)
    print(f"\nLADDER GRAPH: {inventory.covered_count}/{inventory.total} capabilities")

    graph = _build_coverage_graph(ordered, language="python")
    flow_id = f"megaload_{unique_id}"[:60]
    created = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=auth_headers_system,
        json={"flow_id": flow_id, "name": f"megaflow load {unique_id}", **graph},
    )
    assert created.status_code == 200, created.text[:300]

    headers = {**A2A_VERSION_HEADERS, **auth_headers_system}
    ladder: list[dict] = []
    for size in _ladder_sizes():
        report = await run_cohort(
            size=size,
            flows_base="http://127.0.0.1:9001",
            worktracker_base="http://127.0.0.1:9021",
            flow_id=flow_id,
            run_tag=f"{unique_id}-l{size}",
            headers=headers,
            timeout_seconds=3600.0,
        )
        summary = report.summary()
        session_walls = [s.wall_seconds for s in report.sessions if s.wall_seconds]
        errors: dict[str, int] = {}
        for s in report.sessions:
            if s.error:
                key = s.error.split(":")[0][:60]
                errors[key] = errors.get(key, 0) + 1
        row = {
            "size": size,
            "completed": summary["completed"],
            "failed": summary.get("failed", 0),
            "wall": summary["wall_seconds"],
            "throughput_per_min": round(summary["completed"] / max(summary["wall_seconds"], 0.1) * 60, 1),
            "send_p50": summary.get("send_p50"),
            "session_p50": round(_percentile(session_walls, 50), 1),
            "session_p95": round(_percentile(session_walls, 95), 1),
            "session_max": round(max(session_walls), 1) if session_walls else 0,
            "error_kinds": errors,
        }
        ladder.append(row)
        print(f"LADDER size={size}: {row}")

    print("\n=== LOAD LADDER ===")
    for row in ladder:
        print(
            f"size={row['size']}: completed={row['completed']}/{row['size']} "
            f"wall={row['wall']}s throughput={row['throughput_per_min']}/min "
            f"send_p50={row['send_p50']}s sess_p50={row['session_p50']}s "
            f"p95={row['session_p95']}s max={row['session_max']}s errors={row['error_kinds']}"
        )

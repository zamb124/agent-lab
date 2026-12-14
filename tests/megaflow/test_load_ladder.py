"""MegaFlow load ladder: полный coverage-граф × cohort 50/100/500 параллельных сессий.

Каждая сессия исполняет весь скомпилированный mega-graph (все capability-вызовы).
Метрики: send-фаза, session latency percentiles, throughput, error distribution.
"""

from __future__ import annotations

import os

import pytest

from tests.megaflow.compiler import (
    build_coverage_graph,
    compile_invocations,
    order_invocations,
)
from tests.megaflow.harness import run_cohort
from tests.megaflow.matrix import fetch_live_inventory

pytestmark = [pytest.mark.timeout(7200, func_only=True)]


def _ladder_sizes() -> list[int]:
    raw = os.environ.get("MEGAFLOW_LADDER", "50,100")
    return [int(x) for x in raw.split(",") if x.strip()]


async def test_megaflow_load_ladder(
    flows_client_http,
    sandbox_services,
    unique_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    """Лестница параллельных cohort'ов на полном coverage-графе (python)."""
    inventory_live = await fetch_live_inventory(sandbox_services)
    inventory = compile_invocations(inventory_live.manifest.capabilities)
    ordered = order_invocations(inventory.invocations)
    print(f"\nLADDER GRAPH: {inventory.covered_count}/{inventory.total} capabilities")

    graph = build_coverage_graph(ordered, language="python")
    flow_id = f"megaload_{unique_id}"[:60]
    created = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=auth_headers_system,
        json={"flow_id": flow_id, "name": f"megaflow load {unique_id}", **graph},
    )
    assert created.status_code == 200, created.text[:300]

    ladder = []
    for size in _ladder_sizes():
        report = await run_cohort(
            size=size,
            flows_base="http://127.0.0.1:9001",
            worktracker_base="http://127.0.0.1:9021",
            flow_id=flow_id,
            run_tag=f"{unique_id}-l{size}",
            headers=auth_headers_system,
            timeout_seconds=3600.0,
        )
        summary = report.summary()
        ladder.append(summary)
        print(f"LADDER size={size}: {summary}")

    assert ladder
    for row in ladder:
        assert row["failed"] == 0, row
        assert row["completed"] == row["size"], row

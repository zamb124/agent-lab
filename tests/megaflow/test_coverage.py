"""MegaFlow coverage: schema-driven compiler против live manifest, per-call oracle.

Полная матрица: каждый язык × скомпилированный mega-graph из live capabilities.
Oracle: per-call records в финальном state каждой ноды — ok/error по каждому вызову.
"""

from __future__ import annotations

import pytest

from tests.megaflow.compiler import (
    build_coverage_graph,
    compile_invocations,
    order_invocations,
)
from tests.megaflow.harness import run_cohort
from tests.megaflow.matrix import fetch_live_inventory

pytestmark = [pytest.mark.timeout(1800, func_only=True)]


async def test_megaflow_full_coverage_python(
    flows_client_http,
    sandbox_services,
    unique_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    """Python mega-flow coverage: compile → execute → terminal A2A Task."""
    inventory_live = await fetch_live_inventory(sandbox_services)
    inventory = compile_invocations(inventory_live.manifest.capabilities)
    ordered = order_invocations(inventory.invocations)

    print(f"\nCOVERAGE COMPILED: {inventory.covered_count}/{inventory.total}")
    uncovered_sample = sorted(inventory.uncovered.items())[:10]
    for name, reason in uncovered_sample:
        print(f"  uncovered: {name} — {reason}")

    graph = build_coverage_graph(ordered, language="python")
    flow_id = f"megaflow_cov_{unique_id}"
    created = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=auth_headers_system,
        json={"flow_id": flow_id, "name": f"megaflow coverage {unique_id}", **graph},
    )
    assert created.status_code == 200, created.text

    report = await run_cohort(
        size=1,
        flows_base="http://127.0.0.1:9001",
        worktracker_base="http://127.0.0.1:9021",
        flow_id=flow_id,
        run_tag=f"{unique_id}-cov",
        headers=auth_headers_system,
        timeout_seconds=1500.0,
    )
    summary = report.summary()
    print("COHORT:", summary)
    assert summary["completed"] == 1, summary

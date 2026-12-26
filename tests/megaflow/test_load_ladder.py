"""MegaFlow load ladder: полный coverage-граф × cohort 50/100/500 параллельных сессий.

Каждая сессия исполняет весь скомпилированный mega-graph (все capability-вызовы).
Метрики: send-фаза, session latency percentiles, throughput, error distribution.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable

import pytest

from tests.megaflow.compiler import (
    CoverageInventory,
    Invocation,
    build_coverage_graph,
    order_invocations,
)
from tests.megaflow.harness import run_cohort

pytestmark = [pytest.mark.sandbox_vm(exclusive=True), pytest.mark.timeout(7200, func_only=True)]


def _ladder_sizes() -> list[int]:
    raw = os.environ.get("MEGAFLOW_LADDER", "50,100")
    return [int(x) for x in raw.split(",") if x.strip()]


async def test_megaflow_load_ladder(
    flows_client_http,
    megaflow_inventory: CoverageInventory,
    seed_megaflow_llm: Callable[[list[Invocation], int], Awaitable[None]],
    unique_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    """Лестница параллельных cohort'ов на полном coverage-графе (python)."""
    inventory = megaflow_inventory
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

    sizes = _ladder_sizes()
    assert sizes and all(size > 0 for size in sizes), sizes
    # Validate the actual generated graph before submitting a large cohort.
    if sizes[0] > 1:
        sizes.insert(0, 1)
    for size in sizes:
        await seed_megaflow_llm(ordered, size)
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
        print(f"LADDER size={size}: {summary}")
        # Never amplify an already failing workload at the next concurrency.
        assert summary["failed"] == 0, (size, summary["errors"])
        assert summary["completed"] == size, summary

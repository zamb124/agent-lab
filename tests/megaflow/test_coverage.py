"""MegaFlow coverage: schema-driven compiler против live manifest, per-call oracle.

Полная матрица: каждый язык × скомпилированный mega-graph из live capabilities.
Oracle: per-call records в финальном state каждой ноды — ok/error по каждому вызову.
"""

from __future__ import annotations

import pytest

from tests.megaflow.compiler import (
    COVERAGE_CODEGEN,
    chunk_invocations,
    compile_invocations,
    order_invocations,
    specs_from_manifest,
)
from tests.megaflow.harness import run_cohort
from tests.megaflow.matrix import fetch_live_inventory

pytestmark = [pytest.mark.timeout(1800, func_only=True)]

A2A_VERSION_HEADERS = {"A2A-Version": "1.0"}
BATCH_SIZE = 40


def _build_coverage_graph(ordered: list, *, language: str) -> dict:
    codegen = COVERAGE_CODEGEN[language]
    chunks = chunk_invocations(ordered, BATCH_SIZE)
    nodes: dict[str, object] = {}
    order: list[str] = []
    for idx, chunk in enumerate(chunks):
        node_id = f"cov_{idx}"
        nodes[node_id] = {
            "node_type": "code",
            "language": language,
            "code": codegen(chunk, tag=node_id),
        }
        order.append(node_id)
    edges = [{"from_node": a, "to_node": b} for a, b in zip(order, order[1:], strict=False)]
    edges.append({"from_node": order[-1], "to_node": None})
    return {"entry": order[0], "nodes": nodes, "edges": edges}


async def test_megaflow_full_coverage_python(
    di,
    flows_client_http,
    sandbox_services,
    unique_id: str,
    system_user_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    """Python mega-flow coverage: compile → execute → per-call oracle report."""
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

    print(f"\nCOVERAGE COMPILED: {inventory.covered_count}/{inventory.total}")
    uncovered_sample = sorted(inventory.uncovered.items())[:10]
    for name, reason in uncovered_sample:
        print(f"  uncovered: {name} — {reason}")

    graph = _build_coverage_graph(ordered, language="python")
    flow_id = f"megaflow_cov_{unique_id}"
    created = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=auth_headers_system,
        json={"flow_id": flow_id, "name": f"megaflow coverage {unique_id}", **graph},
    )
    assert created.status_code == 200, created.text

    headers = {**A2A_VERSION_HEADERS, **auth_headers_system}
    report = await run_cohort(
        size=1,
        flows_base="http://127.0.0.1:9001",
        worktracker_base="http://127.0.0.1:9021",
        flow_id=flow_id,
        run_tag=f"{unique_id}-cov",
        headers=headers,
        timeout_seconds=1500.0,
    )
    summary = report.summary()
    print("COHORT:", summary)
    assert summary["completed"] == 1, summary

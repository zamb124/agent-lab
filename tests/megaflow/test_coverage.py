"""MegaFlow coverage: schema-driven compiler против live manifest, per-call oracle.

Полная матрица: каждый язык × скомпилированный mega-graph из live capabilities.
Oracle: per-call records в финальном state каждой ноды — ok/error по каждому вызову.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

import pytest
from httpx2 import AsyncClient

from tests.fixtures.llm_runtime import CaptureMockLLM
from tests.megaflow.compiler import (
    CoverageInventory,
    Invocation,
    build_coverage_graph,
    order_invocations,
)
from tests.megaflow.harness import CohortReport, run_cohort

if TYPE_CHECKING:
    from apps.flows.di import FlowsDi

pytestmark = [pytest.mark.sandbox_vm, pytest.mark.timeout(1800, func_only=True)]


async def test_megaflow_full_coverage_python(
    flows_client_http: AsyncClient,
    megaflow_inventory: CoverageInventory,
    seed_megaflow_llm: Callable[[list[Invocation], int], Awaitable[None]],
    unique_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    """Python mega-flow coverage: compile → execute → terminal A2A Task."""
    inventory = megaflow_inventory
    ordered = order_invocations(inventory.invocations)

    print(f"\nCOVERAGE COMPILED: {inventory.covered_count}/{inventory.total}")
    uncovered_sample = sorted(inventory.uncovered.items())[:10]
    for name, reason in uncovered_sample:
        print(f"  uncovered: {name} — {reason}")

    await seed_megaflow_llm(ordered, 1)
    _ = await _run_coverage(flows_client_http, ordered, f"megaflow_cov_{unique_id}", auth_headers_system, size=1)


async def test_megaflow_concurrent_mock_llm(
    di: FlowsDi,
    flows_client_http: AsyncClient,
    megaflow_inventory: CoverageInventory,
    seed_megaflow_llm: Callable[[list[Invocation], int], Awaitable[None]],
    mock_llm_capture: CaptureMockLLM,
    unique_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    llm_names = {"images.generate", "images.edit", "text.format_markdown", "text.summarize", "llm.complete"}
    names = llm_names | {"tools.agent_plan_get", "tools.agent_plan_write"}
    ordered = order_invocations([call for call in megaflow_inventory.invocations if call.capability in names])
    assert {call.capability for call in ordered} == names
    flow_id = f"mega_llm_{unique_id}"
    size = 2
    await seed_megaflow_llm(ordered, size)
    report = await _run_coverage(flows_client_http, ordered, flow_id, auth_headers_system, size=size)
    assert len({session.context_id for session in report.sessions}) == size
    for session in report.sessions:
        state = await di.workflow_runtime.get_state(f"{flow_id}:{session.context_id}")
        assert state is not None
        records = state.json_extra()["covrec_cov_0"]
        assert isinstance(records, dict) and len(records) == len(names)
        completed: set[str] = set()
        for record in records.values():
            assert isinstance(record, dict) and record["ok"] is True, record
            name = record["capability"]
            assert isinstance(name, str)
            completed.add(name)
        assert completed == names
    assert len(await mock_llm_capture()) == size * len(llm_names)


async def _run_coverage(
    flows_client_http: AsyncClient,
    ordered: list[Invocation],
    flow_id: str,
    auth_headers_system: dict[str, str],
    *,
    size: int,
) -> CohortReport:
    graph = build_coverage_graph(ordered, language="python")
    created = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=auth_headers_system,
        json={"flow_id": flow_id, "name": f"megaflow coverage {flow_id}", **graph},
    )
    assert created.status_code == 200, created.text

    report = await run_cohort(
        size=size,
        flows_base="http://127.0.0.1:9001",
        worktracker_base="http://127.0.0.1:9021",
        flow_id=flow_id,
        run_tag=flow_id,
        headers=auth_headers_system,
        timeout_seconds=1500.0,
    )
    summary = report.summary()
    print("COHORT:", summary)
    assert summary["completed"] == size, (summary["errors"], summary)
    return report

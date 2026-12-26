"""MegaFlow coverage matrix: 5 языков × скомпилированный mega-graph.

Oracle: per-call records читаются из ExecutionState (in-process через di) —
сессия = f"{flow_id}:{context_id}".
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

from tests.megaflow.compiler import (
    CoverageInventory,
    Invocation,
    build_coverage_graph,
    order_invocations,
)
from tests.megaflow.harness import run_cohort

pytestmark = [pytest.mark.sandbox_vm, pytest.mark.timeout(3600, func_only=True)]

LANGUAGES = ("python", "javascript", "typescript", "go", "csharp")


async def test_megaflow_coverage_all_languages(
    di,
    flows_client_http,
    megaflow_inventory: CoverageInventory,
    seed_megaflow_llm: Callable[[list[Invocation], int], Awaitable[None]],
    unique_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    """Все 5 языков: compile once → per-language flow → execution + per-call oracle."""
    inventory = megaflow_inventory
    ordered = order_invocations(inventory.invocations)
    print(f"\nCOVERAGE COMPILED: {inventory.covered_count}/{inventory.total}")

    for language in LANGUAGES:
        graph = build_coverage_graph(ordered, language=language)
        flow_id = f"megacov_{language}_{unique_id}"[:60]
        created = await flows_client_http.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json={"flow_id": flow_id, "name": f"megaflow coverage {language} {unique_id}", **graph},
        )
        assert created.status_code == 200, f"{language}: {created.text[:300]}"

        await seed_megaflow_llm(ordered, 1)
        report = await run_cohort(
            size=1,
            flows_base="http://127.0.0.1:9001",
            worktracker_base="http://127.0.0.1:9021",
            flow_id=flow_id,
            run_tag=f"{unique_id}-{language}",
            headers=auth_headers_system,
            timeout_seconds=1200.0,
        )
        summary = report.summary()
        session = report.sessions[0]
        assert summary["completed"] == 1, (language, summary["errors"], summary)
        session_id = f"{flow_id}:{session.context_id}"
        state = await di.workflow_runtime.get_state(session_id)
        assert state is not None, summary
        records = {
            key: value
            for name, batch in state.json_extra().items()
            if name.startswith("covrec_") and isinstance(batch, dict)
            for key, value in batch.items()
        }
        assert len(records) == len(ordered) > 0, (language, summary)
        assert {record["capability"] for record in records.values()} == {inv.capability for inv in ordered}
        assert all(isinstance(record["ok"], bool) for record in records.values())
        failed = sorted(record["capability"] for record in records.values() if not record["ok"])
        assert len(failed) < len(records), language
        print(f"LANG {language}: records={len(records)} errors={len(failed)} wall={summary['wall_seconds']}s")
        print(f"CALL_ERRORS {language}: {','.join(failed)}")

"""MegaFlow coverage matrix: 5 языков × скомпилированный mega-graph.

Oracle: per-call records читаются из ExecutionState (in-process через di) —
сессия = f"{flow_id}:{context_id}".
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

pytestmark = [pytest.mark.timeout(3600, func_only=True)]

A2A_VERSION_HEADERS = {"A2A-Version": "1.0"}
BATCH_SIZE = 40
LANGUAGES = ("python", "javascript", "typescript", "go", "csharp")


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


def _records_from_state(state: object) -> dict[str, dict]:
    """Вытаскивает per-call records из финального ExecutionState.

    Codegen пишет records в sandbox state под ключом covrec_<node_id>;
    merge в ExecutionState кладёт их в json_extra.
    """
    records: dict[str, dict] = {}
    if state is None:
        return records
    extras: dict = {}
    json_extra = getattr(state, "json_extra", None)
    if callable(json_extra):
        extras = json_extra() or {}
    for key, value in extras.items():
        if not isinstance(key, str) or not key.startswith("covrec_"):
            continue
        if isinstance(value, dict):
            for record_key, record in value.items():
                if isinstance(record, dict) and "capability" in record:
                    records[record_key] = record
    return records


async def test_megaflow_coverage_all_languages(
    di,
    flows_client_http,
    sandbox_services,
    unique_id: str,
    system_user_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    """Все 5 языков: compile once → per-language flow → execution + per-call oracle."""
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

    headers = {**A2A_VERSION_HEADERS, **auth_headers_system}
    matrix: dict[str, dict] = {}
    for language in LANGUAGES:
        graph = _build_coverage_graph(ordered, language=language)
        flow_id = f"megacov_{language}_{unique_id}"[:60]
        created = await flows_client_http.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json={"flow_id": flow_id, "name": f"megaflow coverage {language} {unique_id}", **graph},
        )
        assert created.status_code == 200, f"{language}: {created.text[:300]}"

        report = await run_cohort(
            size=1,
            flows_base="http://127.0.0.1:9001",
            worktracker_base="http://127.0.0.1:9021",
            flow_id=flow_id,
            run_tag=f"{unique_id}-{language}",
            headers=headers,
            timeout_seconds=1200.0,
        )
        summary = report.summary()
        session = report.sessions[0]
        context_id = session.context_id
        session_id = f"{flow_id}:{context_id}"
        state = await di.workflow_runtime.get_state(session_id)
        records = _records_from_state(state) if state is not None else {}
        ok = sum(1 for r in records.values() if r.get("ok"))
        errors = sum(1 for r in records.values() if not r.get("ok"))
        matrix[language] = {
            "completed": summary["completed"],
            "wall": summary["wall_seconds"],
            "send_p50": summary.get("send_p50"),
            "records": len(records),
            "ok": ok,
            "errors": errors,
            "final_state": summary.get("failed") and "failed" or "completed",
            "error": session.error[:200] if session.error else "",
        }
        print(f"LANG {language}: {matrix[language]}")

    print("\n=== COVERAGE MATRIX ===")
    for language, row in matrix.items():
        print(
            f"{language}: completed={row['completed']} records={row['records']} "
            f"ok={row['ok']} err={row['errors']} wall={row['wall']}s"
        )
    for language, row in matrix.items():
        assert row["completed"] == 1, f"{language}: {row['error']}"
        assert row["records"] > 0, f"{language}: no oracle records extracted"

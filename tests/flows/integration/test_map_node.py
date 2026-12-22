"""Durable Map node: измеримый fan-out на малом и большом объёме.

Проверяет не только финальный массив, но и durable ledger: каждый item —
одна activity с deterministic identity, повторный проход не дублирует
completed item execution. Отчёты пишутся в artifacts/flows-map/.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI

from apps.flows.di import FlowsDi
from apps.flows.src.durable_execution.models.activity_attempt import ActivityAttempt
from apps.flows.src.durable_execution.models.activity_task import ActivityTask
from apps.flows.src.durable_execution.models.contracts import ActivityStatus
from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.state import ExecutionState
from core.files.models import FileRecord
from core.types import JsonObject, require_json_array, require_json_object
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state

pytestmark = pytest.mark.timeout(300)


def _flows_di(app: FastAPI) -> FlowsDi:
    return cast(FlowsDi, cast(object, app.state.di))


def _write_map_report(report: JsonObject, *, unique_id: str, label: str) -> None:
    artifact_dir = Path("artifacts/flows-map")
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path = artifact_dir / f"{unique_id}-{label}.json"
    payload = {"generated_at": datetime.now(timezone.utc).isoformat(), **report}
    _ = path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _map_flow_config(
    *,
    flow_id: str,
    code: str,
    max_concurrency: int,
    failure_policy: str = "fail_fast",
) -> dict[str, object]:
    return {
        "flow_id": flow_id,
        "name": "Durable map test",
        "entry": "map_items",
        "nodes": {
            "map_items": {
                "node_type": "map",
                "code": code,
                "language": "python",
                "input_mapping": {"items": "@state:items"},
                "max_concurrency": max_concurrency,
                "failure_policy": failure_policy,
                "side_effect_policy": "idempotent",
            }
        },
        "edges": [{"from_node": "map_items", "to_node": None}],
        "variables": {},
        "interface": default_chat_document().model_dump(mode="json"),
    }


async def _run_map_flow(
    *,
    app: FastAPI,
    unique_id: str,
    label: str,
    items: list[int],
    code: str,
    max_concurrency: int,
    failure_policy: str = "fail_fast",
) -> tuple[ExecutionState, Flow]:
    di = _flows_di(app)
    flow_id = f"map_{label}_{unique_id}"
    flow = await Flow.from_config(
        _map_flow_config(
            flow_id=flow_id,
            code=code,
            max_concurrency=max_concurrency,
            failure_policy=failure_policy,
        ),
        node_constructor=di.node_constructor,
        tool_registry=di.tool_registry,
        flow_factory=di.flow_factory,
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=f"{unique_id}-{label}",
        content="run map",
        items=items,
    )
    return await run_flow(di=di, flow=flow, state=state), flow


async def _map_activity_rows(session_id: str) -> list[ActivityTask]:
    return await ActivityTask.objects.filter(
        session_id=session_id,
        activity_type="map_item",
    ).all()


async def _completed_map_attempt_count(session_id: str) -> int:
    rows = await ActivityAttempt.objects.filter(
        session_id=session_id,
        status=ActivityStatus.completed,
    ).all()
    return len([row for row in rows if ":map_item:" in row.activity_id])


@pytest.mark.asyncio
async def test_map_small_fanout_results_are_ordered_and_ledger_backed(
    app: FastAPI,
    sandbox_services: dict[str, str],
    unique_id: str,
) -> None:
    _ = sandbox_services
    code = """
async def run(args, state):
    return {"value": args["item"] * 2, "index": args["index"]}
"""
    started = time.perf_counter()
    result, _flow = await _run_map_flow(
        app=app,
        unique_id=unique_id,
        label="small",
        items=[1, 2, 3],
        code=code,
        max_concurrency=2,
    )
    duration = time.perf_counter() - started

    assert result["results"] == [
        {"value": 2, "index": 0},
        {"value": 4, "index": 1},
        {"value": 6, "index": 2},
    ]
    assert result["errors"] == []
    assert result["item_count"] == 3
    assert result["completed_count"] == 3
    assert result["error_count"] == 0

    rows = await _map_activity_rows(result.session_id)
    assert len(rows) == 3
    assert len({row.activity_id for row in rows}) == 3
    assert all(":map_item:" in row.activity_id for row in rows)
    _write_map_report(
        {
            "scenario": "small_fanout",
            "item_count": 3,
            "duration_seconds": round(duration, 6),
            "activity_count": len(rows),
            "unique_activity_count": len({row.activity_id for row in rows}),
            "results_exact": True,
            "error_count": 0,
        },
        unique_id=unique_id,
        label="small",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("item_count", [1, 10, 50, 100])
async def test_map_large_fanout_preserves_order_and_creates_one_activity_per_item(
    app: FastAPI,
    sandbox_services: dict[str, str],
    unique_id: str,
    item_count: int,
) -> None:
    _ = sandbox_services
    code = """
async def run(args, state):
    return {"square": args["item"] * args["item"], "index": args["index"]}
"""
    started = time.perf_counter()
    result, _flow = await _run_map_flow(
        app=app,
        unique_id=unique_id,
        label="large",
        items=list(range(item_count)),
        code=code,
        max_concurrency=8,
    )
    duration = time.perf_counter() - started

    expected = [{"square": item * item, "index": item} for item in range(item_count)]
    assert result["results"] == expected
    assert result["item_count"] == item_count
    assert result["completed_count"] == item_count
    assert result["error_count"] == 0

    rows = await _map_activity_rows(result.session_id)
    assert len(rows) == item_count
    assert len({row.activity_id for row in rows}) == item_count
    _write_map_report(
        {
            "scenario": "large_fanout",
            "item_count": item_count,
            "duration_seconds": round(duration, 6),
            "activity_count": len(rows),
            "unique_activity_count": len({row.activity_id for row in rows}),
            "results_exact": result["results"] == expected,
            "error_count": 0,
        },
        unique_id=unique_id,
        label="large",
    )


@pytest.mark.asyncio
async def test_map_replay_returns_completed_item_results_without_duplicate_execution(
    app: FastAPI,
    sandbox_services: dict[str, str],
    unique_id: str,
) -> None:
    """Random per-item output — execution fingerprint.

    Если бы повторный проход реально исполнял code runner заново, random fingerprint
    изменился бы. Совпадение fingerprint при неизменном input доказывает replay из
    completed activity ledger, а не duplicate execution.
    """
    _ = sandbox_services
    code = """
import uuid

async def run(args, state):
    return {"fingerprint": uuid.uuid4().hex, "index": args["index"]}
"""
    items = [10, 20, 30]
    first, flow = await _run_map_flow(
        app=app,
        unique_id=unique_id,
        label="replay",
        items=items,
        code=code,
        max_concurrency=3,
    )
    first_results = first["results"]
    rows_before = await _map_activity_rows(first.session_id)
    assert len(rows_before) == 3

    di = _flows_di(app)
    replay_state = workflow_state(
        flow_id=flow.flow_id,
        unique_id=f"{unique_id}-replay",
        content="run map",
        items=items,
    )
    # Тот же durable session, что у первого прохода: replay читает тот же ledger scope.
    replay_state.session_id = first.session_id
    replay_state.context_id = first.context_id
    replay_state.task_id = first.task_id
    second = await run_flow(di=di, flow=flow, state=replay_state)

    assert second["results"] == first_results
    rows_after = await _map_activity_rows(first.session_id)
    assert len(rows_after) == len(rows_before)
    _write_map_report(
        {
            "scenario": "duplicate_prevention_replay",
            "item_count": len(items),
            "activity_count_before": len(rows_before),
            "activity_count_after": len(rows_after),
            "fingerprints_replayed_exactly": second["results"] == first_results,
        },
        unique_id=unique_id,
        label="replay",
    )


@pytest.mark.asyncio
async def test_map_collect_errors_preserves_successful_items_and_typed_failure(
    app: FastAPI,
    sandbox_services: dict[str, str],
    unique_id: str,
) -> None:
    _ = sandbox_services
    code = """
async def run(args, state):
    if args["item"] == 2:
        raise ValueError("boom")
    return args["item"] * 10
"""
    result, _flow = await _run_map_flow(
        app=app,
        unique_id=unique_id,
        label="partial",
        items=[1, 2, 3],
        code=code,
        max_concurrency=3,
        failure_policy="collect_errors",
    )

    assert result["results"] == [10, None, 30]
    assert result["item_count"] == 3
    assert result["completed_count"] == 2
    assert result["error_count"] == 1
    errors = result["errors"]
    assert isinstance(errors, list)
    assert len(errors) == 1
    error = errors[0]
    assert isinstance(error, dict)
    assert error["index"] == 1
    assert error["error_type"] == "CodeExecutionRuntimeError"
    assert "boom" in str(error["message"])

    rows = await _map_activity_rows(result.session_id)
    assert len(rows) == 3
    _write_map_report(
        {
            "scenario": "partial_failure_collect_errors",
            "item_count": 3,
            "completed_count": 2,
            "error_count": 1,
            "successful_results_preserved": result["results"] == [10, None, 30],
            "activity_count": len(rows),
        },
        unique_id=unique_id,
        label="partial",
    )


@pytest.mark.asyncio
async def test_map_cancel_restart_rehydrates_ledger_and_does_not_duplicate_completed_items(
    app: FastAPI,
    sandbox_services: dict[str, str],
    unique_id: str,
    system_user_id: str,
) -> None:
    """Crash-style cancel между items + холодный restart из persisted workflow head.

    Первый item завершается, runner отменяется во втором item. После этого тест
    выбрасывает in-memory state/flow, перечитывает workflow head из durable ledger
    и запускает новый Flow object. Fingerprint завершённого до crash item должен
    совпасть после resume, а activity rows не должны вырасти — это доказывает
    durable replay без duplicate execution.
    """
    _ = sandbox_services
    code = """
import asyncio
import uuid

async def run(args, state):
    if args["index"] == 1:
        await asyncio.sleep(1)
    output = await files.create(
        content="Report " + str(args["item"]),
        original_name="part-" + str(args["index"]) + ".txt", delivery_id="part-" + str(args["index"]),
    )
    return {"fingerprint": uuid.uuid4().hex, "index": args["index"], "file_id": output["file_id"]}
"""
    di = _flows_di(app)
    flow_id = f"map_restart_{unique_id}"
    config = _map_flow_config(flow_id=flow_id, code=code, max_concurrency=1)
    flow = await Flow.from_config(
        config,
        node_constructor=di.node_constructor,
        tool_registry=di.tool_registry,
        flow_factory=di.flow_factory,
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=f"{unique_id}-restart",
        user_id=system_user_id,
        content="run map",
        items=[7, 8],
    )

    runner = asyncio.create_task(run_flow(di=di, flow=flow, state=state))
    # Wait for the durable checkpoint, including a cold sandbox start. The module
    # timeout bounds the run. Surface the actual runner failure instead of masking it.
    try:
        while not runner.done():
            if await _completed_map_attempt_count(state.session_id) == 1:
                break
            await asyncio.sleep(0.05)
        else:
            outcome = await runner
            raise AssertionError(f"Map finished before crash injection: {outcome.terminal_task_error}")
    finally:
        runner.cancel()
        try:
            await runner
        except asyncio.CancelledError:
            pass

    rows_mid = await _map_activity_rows(state.session_id)
    completed_mid = await _completed_map_attempt_count(state.session_id)
    assert completed_mid == 1
    assert len(rows_mid) >= 1
    completed_attempts = await ActivityAttempt.objects.filter(
        session_id=state.session_id,
        status=ActivityStatus.completed,
    ).all()
    completed_zero = [row for row in completed_attempts if ":map_item:0:" in row.activity_id]
    assert len(completed_zero) == 1
    completed_payload = completed_zero[0].result_json
    assert isinstance(completed_payload, dict)
    completed_envelope = completed_payload.get("result")
    assert isinstance(completed_envelope, dict)
    completed_item_result = completed_envelope.get("result")
    assert isinstance(completed_item_result, dict)
    first_fingerprint_before_restart = completed_item_result.get("fingerprint")
    assert isinstance(first_fingerprint_before_restart, str)

    # Worker не вернул lease: crash recovery сработал после истечения lease timeout.
    # В тесте время сдвигается детерминированно через сам durable lease record,
    # а не через ожидание реального таймаута.
    _ = await ActivityAttempt.objects.filter(
        session_id=state.session_id,
        status=ActivityStatus.started,
    ).update(
        returning=False,
        using="flows",
        lease_until=datetime.now(timezone.utc) - timedelta(seconds=1),
    )

    restarted_flow = await Flow.from_config(
        config,
        node_constructor=di.node_constructor,
        tool_registry=di.tool_registry,
        flow_factory=di.flow_factory,
    )
    persisted = await di.workflow_runtime.get_state(state.session_id)
    assert persisted is not None
    assert persisted.session_id == state.session_id

    resumed = await run_flow(di=di, flow=restarted_flow, state=persisted)
    rows_after = await _map_activity_rows(state.session_id)
    assert resumed["item_count"] == 2
    assert resumed["completed_count"] == 2
    assert resumed["error_count"] == 0
    results = [require_json_object(item) for item in require_json_array(resumed["results"])]
    assert [item["index"] for item in results] == [0, 1]
    assert len(rows_after) == 2
    assert len({row.activity_id for row in rows_after}) == 2

    first_fingerprint = results[0]["fingerprint"]
    second_fingerprint = results[1]["fingerprint"]
    assert first_fingerprint == first_fingerprint_before_restart
    assert results[0]["file_id"] == completed_item_result["file_id"]
    assert results[0]["file_id"] != results[1]["file_id"]
    for item in results:
        fid = item["file_id"]
        assert isinstance(fid, str)
        doc = await FileRecord.get(fid)
        assert doc and doc.catalog_id
        origin = require_json_object(doc.metadata["source_ref"])
        assert origin["session_id"] == state.session_id
    assert isinstance(second_fingerprint, str) and second_fingerprint
    rows_final = await _map_activity_rows(state.session_id)
    assert len(rows_final) == 2

    _write_map_report(
        {
            "scenario": "cancel_restart_resume",
            "item_count": 2,
            "completed_before_restart": completed_mid,
            "activity_count_mid": len(rows_mid),
            "activity_count_after_resume": len(rows_after),
            "activity_count_after_cold_replay": len(rows_final),
            "completed_item_fingerprint_replayed_exactly": first_fingerprint == first_fingerprint_before_restart,
            "duplicate_completed_items": len(rows_final) != 2,
        },
        unique_id=unique_id,
        label="restart",
    )

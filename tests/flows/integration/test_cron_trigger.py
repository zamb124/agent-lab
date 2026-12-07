"""Cron trigger: platform scheduler dispatch → canonical flow ingress."""

from __future__ import annotations

import pytest

from apps.flows.src.models import FlowConfig, TriggerConfig, TriggerType
from apps.flows.src.tasks.cron_trigger_tasks import dispatch_cron_trigger
from tests.flows.conftest import persist_owned_flow

pytestmark = pytest.mark.asyncio


async def test_cron_dispatch_runs_once_for_duplicate_logical_tick(
    di,
    unique_id,
    mock_llm_with_queue,
):
    """Один deterministic cron tick запускает flow один раз даже при retry dispatch."""
    mock_llm_with_queue(["cron completed"])
    flow_id = f"cron_dispatch_{unique_id}"
    trigger_id = "daily"
    trigger = TriggerConfig(
        trigger_id=trigger_id,
        name="Daily cron",
        type=TriggerType.CRON,
        config={
            "cron": "0 9 * * *",
            "timezone": "UTC",
            "initial_content": f"wake {unique_id}",
            "initial_variables": {"source": "cron"},
        },
        post_flow_output_enabled=False,
    )
    flow_config = FlowConfig(
        flow_id=flow_id,
        name="Cron Dispatch Agent",
        entry="main",
        nodes={
            "main": {
                "node_type": "llm_node",
                "prompt": "Answer: {{content}}",
                "llm": {"provider": "mock", "model": "mock-gpt-4"},
            }
        },
        triggers={trigger_id: trigger},
    )
    await persist_owned_flow(di, flow_config)

    schedule_task_id = f"schedule_{unique_id}"
    first = await dispatch_cron_trigger(
        company_id="system",
        schedule_task_id=schedule_task_id,
        flow_id=flow_id,
        trigger_id=trigger_id,
        di=di,
    )
    assert first["status"] == "started"
    session_id = first["session_id"]

    state = await di.workflow_runtime.get_state(session_id)
    assert state is not None
    assert state.content == f"wake {unique_id}"
    assert state.response == "cron completed"
    assert state.triggers[trigger_id].payload["schedule_task_id"] == schedule_task_id
    assert state.variables["source"] == "cron"

    second = await dispatch_cron_trigger(
        company_id="system",
        schedule_task_id=schedule_task_id,
        flow_id=flow_id,
        trigger_id=trigger_id,
        di=di,
    )
    assert second == {
        "status": "duplicate",
        "task_id": first["task_id"],
        "context_id": first["context_id"],
        "session_id": session_id,
    }

    await FlowConfig.delete_by_flow_id(flow_id)

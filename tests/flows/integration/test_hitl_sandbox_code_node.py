"""HITL builtin tool через прямой CodeNode sandbox capability path."""

from __future__ import annotations

import asyncio
from typing import cast

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.state.interrupt import OperatorTaskInterrupt
from core.context import set_context
from core.models.context_models import Context
from core.models.identity_models import User
from core.worktracker.models import UserActor, WorkItem, WorkItemResolution
from tests.fixtures.ai_provider_defaults import make_test_company
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.timeout(120, func_only=True)]


async def test_code_node_hitl_operator_task_receives_durable_tool_context(
    di: FlowsDi,
    unique_id: str,
    sandbox_services: object,
    auth_token_system: str,
    system_user_id: str,
) -> None:
    """CodeNode → runner → gateway → tools.hitl_operator_task создаёт operator interrupt."""
    _ = sandbox_services
    _context_token = set_context(
        Context(
            user=User(user_id=system_user_id, name="HITL sandbox"),
            active_company=make_test_company(company_id="system", name="System"),
            auth_token=auth_token_system,
            channel="a2a",
            metadata={
                "user_id": system_user_id,
                "email": "test@example.com",
                "grps": [],
            },
        )
    )
    queue_slug = f"hitl-code-{unique_id}"
    queue = await di.work_item_service.create_queue(
        company_id="system",
        name=f"HITL code {unique_id}",
        slug=queue_slug,
        creator=UserActor(user_id=system_user_id),
    )
    _ = await di.work_item_service.add_queue_member(
        company_id="system",
        work_queue_id=queue.work_queue_id,
        member=UserActor(user_id=system_user_id),
    )

    flow_id = f"hitl_code_{unique_id}"
    # Линейный код без checkpoint-ветвлений: replay-safe durable primitive.
    # Первая генерация — interrupt; resume-генерация — tool возвращает ответ оператора.
    code = (
        "async def run(args, state):\n"
        f"    answer = await tools.hitl_operator_task(question='Need operator {unique_id}', "
        f"task_title='HITL code {unique_id}', assignee_queue='{queue_slug}')\n"
        "    return {'operator_answer': answer}\n"
    )
    _ = await FlowConfig.create_version(
        FlowConfig.model_validate(
            {
                "flow_id": flow_id,
                "name": "HITL direct CodeNode",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "code",
                        "language": "python",
                        "code": code,
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            }
        )
    )

    state = workflow_state(
        flow_id=flow_id,
        unique_id=unique_id,
        content=f"hitl {unique_id}",
        user_id=system_user_id,
    )
    flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
    if flow is None:
        raise RuntimeError(f"HITL code flow {flow_id} missing after create")
    result = await run_flow(di=di, flow=cast(Flow, flow), state=state)

    assert result.interrupt is not None
    assert isinstance(result.interrupt.body, OperatorTaskInterrupt)
    body = result.interrupt.body
    assert body.assignee_queue == queue_slug
    assert body.work_item_id
    correlation_id = result.interrupt.correlation_id
    assert correlation_id is not None
    work_item = await WorkItem.any_by_correlation_id(
        company_id="system",
        correlation_id=str(correlation_id),
    )
    assert work_item is not None
    assert work_item.work_item_id == body.work_item_id

    reply = f"operator reply {unique_id}"
    _ = await di.work_item_service.complete(
        company_id="system",
        work_item_id=work_item.work_item_id,
        resolution=WorkItemResolution(text=reply, resolved_by=UserActor(user_id=system_user_id)),
    )

    deadline = asyncio.get_running_loop().time() + 30.0
    resumed = None
    while asyncio.get_running_loop().time() < deadline:
        resumed = await di.workflow_runtime.get_state(result.session_id)
        if resumed is not None and resumed.interrupt is None and resumed.get("operator_answer") == reply:
            break
        await asyncio.sleep(0.2)
    assert resumed is not None
    assert resumed.interrupt is None
    assert resumed.get("operator_answer") == reply
    # exactly-once: re-execution не создал второй WorkItem и consumption очистил сигнал.
    assert resumed.hitl_handoff_correlation_id is None
    reloaded_item = await WorkItem.any_by_correlation_id(
        company_id="system",
        correlation_id=str(correlation_id),
    )
    assert reloaded_item is not None
    assert reloaded_item.work_item_id == work_item.work_item_id

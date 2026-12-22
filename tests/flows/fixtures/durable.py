"""Event payloads shared by state, branch operations and API tests."""

import asyncio
from datetime import datetime

from fastapi import FastAPI

from apps.flows.di import FlowsDi
from apps.flows.src.durable_execution import (
    RunStartedPayload,
    SuperstepCommittedPayload,
    UserInputAppliedPayload,
    WorkflowEventType,
)
from apps.flows.src.durable_execution.models import WorkflowInstance
from apps.flows.src.state import ExecutionState
from core.context import require_active_company
from core.di import require_di
from tests.flows.fixtures.state import workflow_state


def user_input_payload(state: ExecutionState) -> UserInputAppliedPayload:
    return UserInputAppliedPayload(
        task_id=state.task_id,
        context_id=state.context_id,
        is_resume=False,
    )


def manual_superstep_payload(step: str) -> SuperstepCommittedPayload:
    return SuperstepCommittedPayload(completed_nodes=[step], next_nodes=[])


def session_state(
    session_id: str,
    user_id: str,
    *,
    first_message: str | None = None,
    message_count: int = 0,
    branch_id: str = "default",
) -> ExecutionState:
    import uuid

    task_id = str(uuid.uuid4())
    flow_id, context_id = session_id.split(":", 1)
    state = workflow_state(
        flow_id=flow_id,
        task_id=task_id,
        context_id=context_id,
        user_id=user_id,
        branch_id=branch_id,
    )

    from a2a.types import Message, Part
    from a2a.types.a2a_pb2 import (
        ROLE_AGENT,
        ROLE_USER,
    )

    messages = []
    if first_message:
        messages.append(
            Message(
                message_id="msg1",
                role=ROLE_USER,
                parts=[Part(text=first_message)],
                task_id=task_id,
            )
        )

    for i in range(max(0, message_count - (1 if first_message else 0))):
        role = ROLE_AGENT if i % 2 == 0 else ROLE_USER
        messages.append(
            Message(
                message_id=f"msg{i + 2}",
                role=role,
                parts=[Part(text=f"Message {i + 2}")],
                task_id=task_id,
            )
        )

    state.messages = messages
    return state


async def await_completed_state(di, session_id: str, *, timeout_sec: float = 20.0):
    deadline = asyncio.get_running_loop().time() + timeout_sec
    last_state = None
    while asyncio.get_running_loop().time() < deadline:
        last_state = await di.workflow_runtime.get_state(session_id)
        if last_state is not None and last_state.terminal_task_state == "completed":
            return last_state
        await asyncio.sleep(0.1)
    raise AssertionError(
        f"session {session_id!r} not completed in {timeout_sec}s; "
        f"terminal={getattr(last_state, 'terminal_task_state', None)!r}"
    )


async def persist_runner_state(app: FastAPI, state: ExecutionState) -> FlowsDi:
    di = flows_di(app)
    _ = await di.workflow_runtime.record_state_event(
        state.session_id,
        state,
        event_type=WorkflowEventType.run_started,
        payload=RunStartedPayload(),
        snapshot=True,
    )
    return di


def flows_di(app: FastAPI) -> FlowsDi:
    return require_di(app, FlowsDi)


async def save_test_state(state: ExecutionState, di: FlowsDi) -> None:
    _ = await di.workflow_runtime.record_state_event(
        state.session_id,
        state,
        event_type=WorkflowEventType.user_input_applied,
        payload=user_input_payload(state),
        snapshot=True,
    )


async def set_instance_time(session_id: str, updated_at: datetime) -> None:
    company_id = require_active_company().company_id
    _ = await WorkflowInstance.objects.filter(
        company_id=company_id,
        session_id=session_id,
    ).update(
        returning=False,
        using="flows",
        created_at=updated_at,
        updated_at=updated_at,
    )

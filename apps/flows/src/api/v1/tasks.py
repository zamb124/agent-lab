"""
История, состояние и ветки исполнения сессии.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from apps.flows.di import Di
from apps.flows.realtime.durable_operations import (
    op_flows_durable_branches,
    op_flows_durable_fork,
    op_flows_durable_history,
    op_flows_durable_manual_patch,
    op_flows_durable_retry_from_failure,
    op_flows_durable_rewind,
    op_flows_durable_state_at,
    op_flows_sessions_state,
    op_flows_sessions_state_update,
)
from apps.flows.src.durable_execution.models import WorkflowBranchResult
from apps.flows.src.models.durable_api import (
    DurableForkPayload,
    DurableHistoryPayload,
    DurableManualPatchPayload,
    DurableRetryPayload,
    DurableRewindPayload,
    DurableSessionIdPayload,
    DurableSessionStatePayload,
    DurableSessionStateUpdatePayload,
    DurableStateAtPayload,
    WorkflowBranchesResponse,
    WorkflowHistoryResponse,
)
from apps.flows.src.state import ExecutionState
from core.context import require_context

router = APIRouter(tags=["tasks"])


@router.get("/state", response_model=ExecutionState)
async def get_state(
    di: Di,
    session_id: str | None = None,
    context_id: str | None = None,
    flow_id: str | None = None,
) -> ExecutionState:
    return await op_flows_sessions_state(
        DurableSessionStatePayload(
            session_id=session_id,
            context_id=context_id,
            flow_id=flow_id,
        ),
        user=require_context().user,
        di=di,
    )


@router.put("/state", response_model=ExecutionState)
async def update_state(
    request: DurableSessionStateUpdatePayload,
    di: Di,
    session_id: str | None = None,
    context_id: str | None = None,
    flow_id: str | None = None,
) -> ExecutionState:
    return await op_flows_sessions_state_update(
        request.model_copy(
            update={
                "session_id": session_id if session_id is not None else request.session_id,
                "context_id": context_id if context_id is not None else request.context_id,
                "flow_id": flow_id if flow_id is not None else request.flow_id,
            }
        ),
        user=require_context().user,
        di=di,
    )


@router.get("/{session_id}/history", response_model=WorkflowHistoryResponse)
async def get_state_history(
    session_id: str,
    di: Di,
    execution_branch_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WorkflowHistoryResponse:
    return await op_flows_durable_history(
        DurableHistoryPayload(
            session_id=session_id,
            execution_branch_id=execution_branch_id,
            limit=limit,
            offset=offset,
        ),
        user=require_context().user,
        di=di,
    )


@router.get("/{session_id}/branches", response_model=WorkflowBranchesResponse)
async def list_execution_branches(
    session_id: str,
    di: Di,
) -> WorkflowBranchesResponse:
    return await op_flows_durable_branches(
        DurableSessionIdPayload(session_id=session_id),
        user=require_context().user,
        di=di,
    )


@router.post("/{session_id}/fork", response_model=WorkflowBranchResult)
async def fork_state(
    session_id: str,
    request: DurableForkPayload,
    di: Di,
) -> WorkflowBranchResult:
    return await op_flows_durable_fork(
        request.model_copy(update={"session_id": session_id}),
        user=require_context().user,
        di=di,
    )


@router.post("/{session_id}/rewind", response_model=WorkflowBranchResult)
async def rewind_state(
    session_id: str,
    request: DurableRewindPayload,
    di: Di,
) -> WorkflowBranchResult:
    return await op_flows_durable_rewind(
        request.model_copy(update={"session_id": session_id}),
        user=require_context().user,
        di=di,
    )


@router.post("/{session_id}/manual-patch", response_model=WorkflowBranchResult)
async def manual_state_patch(
    session_id: str,
    request: DurableManualPatchPayload,
    di: Di,
) -> WorkflowBranchResult:
    return await op_flows_durable_manual_patch(
        request.model_copy(update={"session_id": session_id}),
        user=require_context().user,
        di=di,
    )


@router.post("/{session_id}/retry-from-failure", response_model=WorkflowBranchResult)
async def retry_from_failure(
    session_id: str,
    request: DurableRetryPayload,
    di: Di,
) -> WorkflowBranchResult:
    return await op_flows_durable_retry_from_failure(
        request.model_copy(update={"session_id": session_id}),
        user=require_context().user,
        di=di,
    )


@router.get("/{session_id}/state-at/{sequence}", response_model=ExecutionState)
async def get_state_at_sequence(
    session_id: str,
    sequence: int,
    di: Di,
    execution_branch_id: str | None = None,
) -> ExecutionState:
    return await op_flows_durable_state_at(
        DurableStateAtPayload(
            session_id=session_id,
            sequence=sequence,
            execution_branch_id=execution_branch_id,
        ),
        user=require_context().user,
        di=di,
    )

"""Подтверждение Lara pending-actions из embed без повторного tool-call через LLM."""

from fastapi import APIRouter

from apps.flows.di import Di
from apps.flows.realtime.lara_operations import (
    LaraDecisionPayload,
    LaraPendingActionApplyPayload,
    op_flows_lara_pending_actions_apply,
    op_flows_lara_pending_actions_reject,
)
from core.capabilities.action_engine import PendingAction
from core.context import require_context

router = APIRouter(prefix="/lara", tags=["Lara"])


@router.post("/pending-actions/apply")
async def lara_pending_actions_apply(
    body: LaraPendingActionApplyPayload,
    di: Di,
) -> PendingAction:
    return await op_flows_lara_pending_actions_apply(
        body,
        user=require_context().user,
        di=di,
    )


@router.post("/pending-actions/reject")
async def lara_pending_actions_reject(body: LaraDecisionPayload, di: Di) -> PendingAction:
    return await op_flows_lara_pending_actions_reject(body, user=require_context().user, di=di)

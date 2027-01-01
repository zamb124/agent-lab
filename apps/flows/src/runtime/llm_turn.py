"""Bind every scheduled model call to the same workflow identity before delivery."""

from apps.flows.src.state import ExecutionState
from core.ai.router_flow import FlowPurpose, FlowTurn, router_api_url
from core.clients.llm import LLMClient, MockLLM
from core.context import get_context
from core.identity.embed_sessions import current_public_embed


def scheduled_turn(
    llm: LLMClient | MockLLM,
    state: ExecutionState,
    *,
    node_id: str,
    activity_id: str,
    branch_id: str | None,
    task_id: str,
    context_id: str,
    iteration: int,
    purpose: FlowPurpose,
) -> FlowTurn | None:
    if isinstance(llm, MockLLM):
        return None
    return require_scheduled_turn(
        state, node_id=node_id, activity_id=activity_id, branch_id=branch_id,
        task_id=task_id, context_id=context_id, iteration=iteration, purpose=purpose,
    )


def require_scheduled_turn(
    state: ExecutionState,
    *,
    node_id: str,
    activity_id: str,
    branch_id: str | None,
    task_id: str,
    context_id: str,
    iteration: int,
    purpose: FlowPurpose,
) -> FlowTurn:
    ctx = get_context()
    schedule = state.durable_node_schedule_sequence
    if ctx is None or ctx.active_company is None or schedule is None or not branch_id:
        raise RuntimeError("A scheduled workflow and active company are required for Router")
    return FlowTurn(
        publication=current_public_embed(),
        url=router_api_url(),
        company_id=ctx.active_company.company_id, initiator=state.initiator_user_id or state.user_id,
        executor=state.user_id, flow_id=state.session_flow_id, branch_id=state.branch_id,
        session_id=state.session_id, task_id=task_id, context_id=context_id,
        execution_branch=branch_id, schedule=schedule, node_id=node_id, activity_id=activity_id,
        iteration=iteration, purpose=purpose,
    )

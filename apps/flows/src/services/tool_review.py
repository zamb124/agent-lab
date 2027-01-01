"""One-use consent for a server tool in an interactive company chat.

Only the preview and an opaque decision ID travel in the browser wave. The
original call stays in assistant history. The caller cannot supply replacement
arguments or substitute its own result for a server activity.
"""

from uuid import uuid4

from apps.flows.src.services.tool_preview import mask_secret_like_args, requires_review
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.base import BaseTool
from core.a2a.client_tools import ClientToolCallSpec, ClientToolOutcome
from core.clients.llm import LLMToolCall
from core.context import get_context
from core.types import JsonObject

REVIEW_TOOL = "platform_review_tool"


def _review_fields(tool: BaseTool, args: JsonObject, state: ExecutionState) -> JsonObject | None:
    if tool.operation_name.startswith("local_") or not requires_review(tool, args):
        return None
    ctx = get_context()
    if ctx is None or ctx.active_company is None:
        raise ValueError("A company is required to review an action")
    return {
        "tool": tool.operation_name, "floor": tool.confirmation_floor, "effects": list(tool.effects),
        "fields": mask_secret_like_args(args),
        "user_id": state.user_id, "company_id": ctx.active_company.company_id,
        "namespace": ctx.active_namespace, "branch": state.branch_id, "task": state.task_id,
    }


async def review_request(
    tool: BaseTool, call: LLMToolCall, state: ExecutionState, node_id: str,
) -> ClientToolCallSpec | None:
    args = tool.effective_arguments(call.arguments)
    fields = _review_fields(tool, args, state)
    if fields is None:
        return None
    labels = await tool.review_targets(state, args)
    if labels:
        fields["targets"] = labels
    return ClientToolCallSpec(
        name=REVIEW_TOOL, node_id=node_id, tool_call_id=call.id,
        arguments={**fields, "decision_id": str(uuid4())},
    )


async def review_decision(
    spec: ClientToolCallSpec, call: LLMToolCall, tool: BaseTool, state: ExecutionState, node_id: str,
) -> ClientToolOutcome:
    replies = [reply for reply in state.client_tool_results or [] if reply.tool_call_id == spec.tool_call_id]
    if len(replies) != 1 or replies[0].files:
        return ClientToolOutcome.CANCELLED
    reply = replies[0]
    if reply.outcome != ClientToolOutcome.OK:
        return reply.outcome
    if spec.node_id != node_id or call.id != spec.tool_call_id or not reply.output:
        return ClientToolOutcome.CANCELLED
    args = tool.effective_arguments(call.arguments)
    fields = _review_fields(tool, args, state)
    snapshot = dict(spec.arguments)
    labels = snapshot.pop("targets", {})
    if fields is None or snapshot != {**fields, "decision_id": reply.output}:
        return ClientToolOutcome.CANCELLED
    if labels != await tool.review_targets(state, args):
        return ClientToolOutcome.CANCELLED
    return ClientToolOutcome.OK

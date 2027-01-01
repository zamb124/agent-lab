"""One-use consent for a server tool in an interactive company chat.

Only the preview and an opaque decision ID travel in the browser wave. The
original call stays in assistant history. The caller cannot supply replacement
arguments or substitute its own result for a server activity.
"""

from uuid import uuid4

from apps.flows.src.services.tool_preview import mask_secret_like_args, requires_review
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.base import BaseTool
from apps.flows.src.tools.decorator import FunctionTool
from core.a2a.client_tools import ClientToolCallSpec, ClientToolOutcome
from core.clients.llm import LLMToolCall
from core.context import get_context
from core.types import JsonObject

REVIEW_TOOL = "platform_review_tool"


def review_fields(tool: BaseTool, call: LLMToolCall, state: ExecutionState) -> JsonObject | None:
    if tool.name.startswith("local_") or not requires_review(tool):
        return None
    if tool.name == "networkle_memory_import" and not call.arguments.get("preview_digest"):
        # Producing the dry-run digest performs no write.
        return None
    ctx = get_context()
    if ctx is None or ctx.active_company is None:
        raise ValueError("A company is required to review an action")
    args = tool.effective_arguments(call.arguments) if isinstance(tool, FunctionTool) else call.arguments
    return {
        "tool": tool.name, "floor": tool.confirmation_floor,
        "fields": mask_secret_like_args(args),
        "user_id": state.user_id, "company_id": ctx.active_company.company_id,
        "namespace": ctx.active_namespace, "branch": state.branch_id, "task": state.task_id,
    }


def review_request(
    tool: BaseTool, call: LLMToolCall, state: ExecutionState, node_id: str,
) -> ClientToolCallSpec | None:
    fields = review_fields(tool, call, state)
    if fields is None:
        return None
    return ClientToolCallSpec(
        name=REVIEW_TOOL, node_id=node_id, tool_call_id=call.id,
        arguments={**fields, "decision_id": str(uuid4())},
    )


def review_decision(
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
    fields = review_fields(tool, call, state)
    if fields is None or spec.arguments != {**fields, "decision_id": reply.output}:
        return ClientToolOutcome.CANCELLED
    return ClientToolOutcome.OK

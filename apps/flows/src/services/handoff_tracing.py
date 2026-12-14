"""
Handoff trace propagation: fork/continue TraceContext и атрибуты spans.
"""

from __future__ import annotations

import core.tracing.attributes as attr
from core.tracing.context import TraceContext, get_current_trace_context
from core.tracing.provider import is_tracing_enabled
from core.tracing.tracer import get_tracer
from core.types import OtelAttributes, OtelAttributeValue

HANDOFF_OP_INITIATED = "flows.handoff.initiated"
HANDOFF_OP_ROUTE_REPLY = "flows.handoff.route_reply"
HANDBACK_OP_COMPLETED = "flows.handback.completed"
HANDOFF_OP_EXTERNAL = "flows.handoff.external"


def resolve_active_trace_context() -> TraceContext | None:
    if not is_tracing_enabled():
        return None
    raw = get_current_trace_context()
    if raw is not None:
        return TraceContext.from_dict(raw)
    return get_tracer().get_current_trace_context()


def handoff_span_attributes(
    *,
    phase: str,
    parent_session_id: str,
    child_session_id: str | None = None,
    target_flow_id: str | None = None,
    depth: int | None = None,
    trace_id: str | None = None,
) -> OtelAttributes:
    attrs: dict[str, OtelAttributeValue] = {
        attr.ATTR_HANDOFF_PHASE: phase,
        attr.ATTR_HANDOFF_PARENT_SESSION_ID: parent_session_id,
    }
    if child_session_id is not None:
        attrs[attr.ATTR_HANDOFF_CHILD_SESSION_ID] = child_session_id
    if target_flow_id is not None:
        attrs[attr.ATTR_HANDOFF_TARGET_FLOW_ID] = target_flow_id
    if depth is not None:
        attrs[attr.ATTR_HANDOFF_DEPTH] = depth
    if trace_id is not None:
        attrs[attr.ATTR_HANDOFF_TRACE_ID] = trace_id
    return attrs

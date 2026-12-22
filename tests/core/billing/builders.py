from __future__ import annotations

from datetime import datetime, timezone

from core.tracing.models import Span
from core.types import JsonObject


def settlement_span(
    *,
    operation_name: str = "flows.node.run",
    service_name: str = "flows",
    event_type: str | None = None,
    attributes: JsonObject | None = None,
) -> Span:
    return Span(
        span_id="s1",
        trace_id="t1",
        operation_name=operation_name,
        start_time=datetime(2026, 1, 1, tzinfo=timezone.utc),
        service_name=service_name,
        event_type=event_type,
        attributes=attributes if attributes is not None else {},
    )

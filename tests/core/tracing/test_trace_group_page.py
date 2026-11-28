"""Страница трейсов: total — число трейсов, оба спана одного трейса на одной странице."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.tracing.attributes import ATTR_FLOW_ID
from core.tracing.models import Span


def _span(
    *,
    span_id: str,
    trace_id: str,
    flow_id: str,
    start_time: datetime,
) -> Span:
    return Span(
        span_id=span_id,
        trace_id=trace_id,
        parent_span_id=None,
        operation_name="trace.group",
        kind="INTERNAL",
        start_time=start_time,
        end_time=start_time,
        duration_ms=0,
        status="OK",
        service_name=f"svc-{flow_id}",
        company_id="system",
        namespace="default",
        attributes={ATTR_FLOW_ID: flow_id},
        events=[],
    )


async def test_trace_group_page_keeps_spans_of_one_trace_together(unique_id: str) -> None:
    """Более поздний трейс первый и целиком. Чужой flow в total не входит."""
    flow_id = f"flow-{unique_id}"
    other_flow_id = f"other-{unique_id}"
    base = datetime(2026, 7, 1, tzinfo=timezone.utc)
    newer_trace = f"tr-new-{unique_id}"
    older_trace = f"tr-old-{unique_id}"
    rows = [
        _span(
            span_id=f"{unique_id}-a1",
            trace_id=newer_trace,
            flow_id=flow_id,
            start_time=base,
        ),
        _span(
            span_id=f"{unique_id}-a2",
            trace_id=newer_trace,
            flow_id=flow_id,
            start_time=base + timedelta(seconds=2),
        ),
        _span(
            span_id=f"{unique_id}-b1",
            trace_id=older_trace,
            flow_id=flow_id,
            start_time=base + timedelta(seconds=1),
        ),
        _span(
            span_id=f"{unique_id}-c1",
            trace_id=f"tr-foreign-{unique_id}",
            flow_id=other_flow_id,
            start_time=base + timedelta(seconds=3),
        ),
    ]
    for row in rows:
        await Span.insert_span_once(row)
    first = await Span.trace_group_page_by_latest_start_time_desc(
        flow_id=flow_id, limit=1, offset=0
    )
    assert first.total == 2
    assert first.limit == 1
    assert first.offset == 0
    assert [item.trace_id for item in first.items] == [newer_trace]
    assert [span.span_id for span in first.items[0].spans] == [
        f"{unique_id}-a2",
        f"{unique_id}-a1",
    ]
    second = await Span.trace_group_page_by_latest_start_time_desc(
        flow_id=flow_id, limit=1, offset=1
    )
    assert second.total == 2
    assert [item.trace_id for item in second.items] == [older_trace]
    assert [span.span_id for span in second.items[0].spans] == [f"{unique_id}-b1"]
    empty = await Span.trace_group_page_by_latest_start_time_desc(
        flow_id=flow_id, limit=1, offset=2
    )
    assert empty.items == []
    assert empty.total == 2
    with pytest.raises(ValueError, match="limit must be >= 1"):
        _ = await Span.trace_group_page_by_latest_start_time_desc(
            flow_id=flow_id, limit=0, offset=0
        )

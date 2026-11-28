"""Страницы голов и событий durable execution."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from apps.flows.src.durable_execution.models.contracts import (
    ExecutionStateDelta,
    RunStartedPayload,
    WorkflowEventType,
    WorkflowStatus,
    workflow_event_payload_json,
)
from apps.flows.src.durable_execution.models.workflow_event import WorkflowEvent
from apps.flows.src.durable_execution.models.workflow_instance import WorkflowInstance
from core.types import require_json_object


def _instance(
    *,
    company_id: str,
    session_id: str,
    branch_id: str,
    updated_at: datetime,
) -> WorkflowInstance:
    return WorkflowInstance(
        workflow_instance_id=str(uuid4()),
        company_id=company_id,
        session_id=session_id,
        active_execution_branch_id=branch_id,
        created_at=updated_at,
        updated_at=updated_at,
        head_sequence=1,
        status=WorkflowStatus.running,
        flow_id="flow-page",
        user_id="user-page",
        head_state_hash="a" * 64,
    )


def _event(
    *,
    company_id: str,
    session_id: str,
    branch_id: str,
    sequence: int,
    created_at: datetime,
) -> WorkflowEvent:
    return WorkflowEvent(
        event_id=str(uuid4()),
        company_id=company_id,
        session_id=session_id,
        execution_branch_id=branch_id,
        sequence=sequence,
        event_type=WorkflowEventType.run_started,
        payload=workflow_event_payload_json(RunStartedPayload()),
        state_delta=require_json_object(
            ExecutionStateDelta().model_dump(mode="json"),
            "WorkflowEvent.state_delta",
        ),
        next_state_hash="b" * 64,
        created_at=created_at,
    )


async def test_workflow_pages_keep_company_and_branch(unique_id: str) -> None:
    """Более поздняя голова первой. События ветки идут по sequence. Чужие строки не входят в total."""
    company_id = f"wf-page-{unique_id}"
    other_company_id = f"wf-other-{unique_id}"
    session_id = f"flow-page:sess-{unique_id}"
    other_session_id = f"flow-page:other-{unique_id}"
    branch_id = f"branch-{unique_id}"
    other_branch_id = f"branch-other-{unique_id}"
    base = datetime(2026, 8, 1, tzinfo=timezone.utc)
    later = _instance(
        company_id=company_id,
        session_id=session_id,
        branch_id=branch_id,
        updated_at=base + timedelta(seconds=2),
    )
    earlier = _instance(
        company_id=company_id,
        session_id=other_session_id,
        branch_id=branch_id,
        updated_at=base,
    )
    foreign = _instance(
        company_id=other_company_id,
        session_id=session_id,
        branch_id=branch_id,
        updated_at=base + timedelta(seconds=5),
    )
    first_event = _event(
        company_id=company_id,
        session_id=session_id,
        branch_id=branch_id,
        sequence=1,
        created_at=base,
    )
    second_event = _event(
        company_id=company_id,
        session_id=session_id,
        branch_id=branch_id,
        sequence=2,
        created_at=base + timedelta(seconds=1),
    )
    foreign_event = _event(
        company_id=company_id,
        session_id=session_id,
        branch_id=other_branch_id,
        sequence=1,
        created_at=base + timedelta(seconds=3),
    )
    try:
        _ = await WorkflowInstance.objects.create(instance=later)
        _ = await WorkflowInstance.objects.create(instance=earlier)
        _ = await WorkflowInstance.objects.create(instance=foreign)
        _ = await WorkflowEvent.objects.create(instance=first_event)
        _ = await WorkflowEvent.objects.create(instance=second_event)
        _ = await WorkflowEvent.objects.create(instance=foreign_event)

        heads = await WorkflowInstance.instances_and_total_by_updated_at_desc(
            company_id=company_id,
            limit=1,
            offset=0,
        )
        assert heads.total == 2
        assert heads.limit == 1
        assert heads.offset == 0
        assert [row.session_id for row in heads.items] == [session_id]
        next_heads = await WorkflowInstance.instances_and_total_by_updated_at_desc(
            company_id=company_id,
            limit=1,
            offset=1,
        )
        assert next_heads.total == 2
        assert [row.session_id for row in next_heads.items] == [other_session_id]
        empty_heads = await WorkflowInstance.instances_and_total_by_updated_at_desc(
            company_id=company_id,
            limit=1,
            offset=2,
        )
        assert empty_heads.items == []
        assert empty_heads.total == 2

        events = await WorkflowInstance.event_records_and_total_by_sequence_asc(
            company_id=company_id,
            session_id=session_id,
            execution_branch_id=branch_id,
            limit=1,
            offset=0,
        )
        assert events.total == 2
        assert [row.sequence for row in events.items] == [1]
        assert events.items[0].event_type is WorkflowEventType.run_started
        next_events = await WorkflowInstance.event_records_and_total_by_sequence_asc(
            company_id=company_id,
            session_id=session_id,
            execution_branch_id=branch_id,
            limit=1,
            offset=1,
        )
        assert next_events.total == 2
        assert [row.sequence for row in next_events.items] == [2]
        empty_events = await WorkflowInstance.event_records_and_total_by_sequence_asc(
            company_id=company_id,
            session_id=session_id,
            execution_branch_id=branch_id,
            limit=1,
            offset=2,
        )
        assert empty_events.items == []
        assert empty_events.total == 2
        with pytest.raises(ValueError, match="limit must be >= 1"):
            _ = await WorkflowInstance.instances_and_total_by_updated_at_desc(
                company_id=company_id,
                limit=0,
            )
        with pytest.raises(ValueError, match="limit must be >= 1"):
            _ = await WorkflowInstance.event_records_and_total_by_sequence_asc(
                company_id=company_id,
                session_id=session_id,
                limit=0,
            )
    finally:
        _ = await WorkflowEvent.objects.filter(company_id=company_id).delete()
        _ = await WorkflowEvent.objects.filter(company_id=other_company_id).delete()
        _ = await WorkflowInstance.objects.filter(company_id=company_id).delete()
        _ = await WorkflowInstance.objects.filter(company_id=other_company_id).delete()

"""Страницы проекции A2A: владелец, контекст и состояние не смешиваются."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from a2a.types import Task, TaskState, TaskStatus

from apps.flows.src.models.a2a_projection.task_projection import (
    A2ATaskProjection,
    task_from_row,
)
from core.a2a.codec import task_to_json_dict


def _row(
    *,
    company_id: str,
    owner_user_id: str,
    flow_id: str,
    context_id: str,
    task_id: str,
    state: TaskState,
    updated_at: datetime,
) -> A2ATaskProjection:
    task = Task(
        id=task_id,
        context_id=context_id,
        status=TaskStatus(state=state),
    )
    return A2ATaskProjection(
        task_id=task_id,
        company_id=company_id,
        context_id=context_id,
        session_id=f"{flow_id}:{context_id}",
        flow_id=flow_id,
        owner_user_id=owner_user_id,
        task_state=TaskState.Name(state),
        task_json=task_to_json_dict(task),
        created_at=updated_at,
        updated_at=updated_at,
    )


async def test_a2a_task_pages_keep_owner_context_and_state(unique_id: str) -> None:
    """Более поздняя задача владельца первая. Чужой владелец, контекст, состояние и компания в total не входят."""
    company_id = f"a2a-page-{unique_id}"
    other_company_id = f"a2a-other-{unique_id}"
    flow_id = f"flow-{unique_id}"
    owner_id = f"owner-{unique_id}"
    other_owner_id = f"other-owner-{unique_id}"
    context_id = f"ctx-{unique_id}"
    other_context_id = f"ctx-other-{unique_id}"
    base = datetime(2026, 9, 1, tzinfo=timezone.utc)
    newer_id = f"task-new-{unique_id}"
    older_id = f"task-old-{unique_id}"
    other_owner_task_id = f"task-owner-{unique_id}"
    other_context_id_task = f"task-ctx-{unique_id}"
    done_id = f"task-done-{unique_id}"
    foreign_id = f"task-foreign-{unique_id}"
    rows = [
        _row(
            company_id=company_id,
            owner_user_id=owner_id,
            flow_id=flow_id,
            context_id=context_id,
            task_id=newer_id,
            state=TaskState.TASK_STATE_WORKING,
            updated_at=base + timedelta(seconds=2),
        ),
        _row(
            company_id=company_id,
            owner_user_id=owner_id,
            flow_id=flow_id,
            context_id=context_id,
            task_id=older_id,
            state=TaskState.TASK_STATE_WORKING,
            updated_at=base,
        ),
        _row(
            company_id=company_id,
            owner_user_id=other_owner_id,
            flow_id=flow_id,
            context_id=context_id,
            task_id=other_owner_task_id,
            state=TaskState.TASK_STATE_WORKING,
            updated_at=base + timedelta(seconds=3),
        ),
        _row(
            company_id=company_id,
            owner_user_id=owner_id,
            flow_id=flow_id,
            context_id=other_context_id,
            task_id=other_context_id_task,
            state=TaskState.TASK_STATE_WORKING,
            updated_at=base + timedelta(seconds=4),
        ),
        _row(
            company_id=company_id,
            owner_user_id=owner_id,
            flow_id=flow_id,
            context_id=context_id,
            task_id=done_id,
            state=TaskState.TASK_STATE_COMPLETED,
            updated_at=base + timedelta(seconds=1),
        ),
        _row(
            company_id=other_company_id,
            owner_user_id=owner_id,
            flow_id=flow_id,
            context_id=context_id,
            task_id=foreign_id,
            state=TaskState.TASK_STATE_WORKING,
            updated_at=base + timedelta(seconds=5),
        ),
    ]
    try:
        for row in rows:
            _ = await A2ATaskProjection.objects.create(instance=row)

        owner_page = await A2ATaskProjection.tasks_for_owner_and_total_by_updated_at_desc(
            company_id=company_id,
            owner_user_id=owner_id,
            flow_id=flow_id,
            task_state=None,
            limit=1,
            offset=0,
        )
        assert owner_page.total == 4
        assert owner_page.limit == 1
        assert owner_page.offset == 0
        assert [row.task_id for row in owner_page.items] == [other_context_id_task]
        assert task_from_row(owner_page.items[0]).id == other_context_id_task
        second = await A2ATaskProjection.tasks_for_owner_and_total_by_updated_at_desc(
            company_id=company_id,
            owner_user_id=owner_id,
            flow_id=flow_id,
            task_state=None,
            limit=1,
            offset=1,
        )
        assert second.total == 4
        assert [row.task_id for row in second.items] == [newer_id]

        working = await A2ATaskProjection.tasks_for_owner_context_and_total_by_created_at_asc(
            company_id=company_id,
            owner_user_id=owner_id,
            flow_id=flow_id,
            context_id=context_id,
            task_state=int(TaskState.TASK_STATE_WORKING),
            limit=1,
            offset=0,
        )
        assert working.total == 2
        # Хронология ходов ASC по created_at: older создан раньше newer — обратное
        # updated_at DESC ничего не значит, резюм старого хода не переставляет ленту.
        assert [row.task_id for row in working.items] == [older_id]
        empty = await A2ATaskProjection.tasks_for_owner_context_and_total_by_created_at_asc(
            company_id=company_id,
            owner_user_id=owner_id,
            flow_id=flow_id,
            context_id=context_id,
            task_state=int(TaskState.TASK_STATE_WORKING),
            limit=1,
            offset=2,
        )
        assert empty.items == []
        assert empty.total == 2

        context_page = await A2ATaskProjection.tasks_for_context_and_total_by_created_at_asc(
            company_id=company_id,
            flow_id=flow_id,
            context_id=context_id,
            task_state=None,
            limit=1,
            offset=0,
        )
        assert context_page.total == 4
        assert [row.task_id for row in context_page.items] == [older_id]
        context_working = await A2ATaskProjection.tasks_for_context_and_total_by_created_at_asc(
            company_id=company_id,
            flow_id=flow_id,
            context_id=context_id,
            task_state=int(TaskState.TASK_STATE_WORKING),
            limit=10,
            offset=0,
        )
        assert context_working.total == 3
        assert [row.task_id for row in context_working.items] == [
            older_id,
            newer_id,
            other_owner_task_id,
        ]
        with pytest.raises(ValueError, match="limit must be >= 1"):
            _ = await A2ATaskProjection.tasks_for_owner_and_total_by_updated_at_desc(
                company_id=company_id,
                owner_user_id=owner_id,
                flow_id=flow_id,
                task_state=None,
                limit=0,
                offset=0,
            )
        with pytest.raises(ValueError, match="offset must be >= 0"):
            _ = await A2ATaskProjection.tasks_for_context_and_total_by_created_at_asc(
                company_id=company_id,
                flow_id=flow_id,
                context_id=context_id,
                task_state=None,
                limit=1,
                offset=-1,
            )
    finally:
        _ = await A2ATaskProjection.objects.filter(company_id=company_id).delete()
        _ = await A2ATaskProjection.objects.filter(company_id=other_company_id).delete()

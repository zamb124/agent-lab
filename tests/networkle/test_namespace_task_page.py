"""Страница задач namespace: новые раньше, чужая компания и тип не входят."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from apps.networkle.models.task import NetworkleTask


def _task(
    *,
    task_id: str,
    company_id: str,
    namespace: str,
    task_type: str,
    created_at: datetime,
) -> NetworkleTask:
    return NetworkleTask(
        task_id=task_id,
        task_type=task_type,
        company_id=company_id,
        namespace=namespace,
        user_id=f"user-{company_id}",
        created_at=created_at,
        updated_at=created_at,
        payload={},
    )


async def test_namespace_page_is_newest_first_and_filters_type(unique_id: str) -> None:
    """Первая страница — более новая задача того же типа. Другой тип в count не входит."""
    company_id = f"co-{unique_id}"
    namespace = f"ns-{unique_id}"
    now = datetime.now(UTC)
    older = _task(
        task_id=f"old-{unique_id}",
        company_id=company_id,
        namespace=namespace,
        task_type="daily_summary",
        created_at=now - timedelta(hours=2),
    )
    newer = _task(
        task_id=f"new-{unique_id}",
        company_id=company_id,
        namespace=namespace,
        task_type="daily_summary",
        created_at=now - timedelta(hours=1),
    )
    other_type = _task(
        task_id=f"other-{unique_id}",
        company_id=company_id,
        namespace=namespace,
        task_type="period_summary",
        created_at=now,
    )
    other_company = _task(
        task_id=f"foreign-{unique_id}",
        company_id=f"other-{unique_id}",
        namespace=namespace,
        task_type="daily_summary",
        created_at=now,
    )
    rows = [older, newer, other_type, other_company]
    try:
        for row in rows:
            _ = await NetworkleTask.create(row)
        page = await NetworkleTask.list_namespace_by_created_at_desc(
            company_id, namespace, "daily_summary", limit=1, offset=0
        )
        assert [row.task_id for row in page] == [newer.task_id]
        second = await NetworkleTask.list_namespace_by_created_at_desc(
            company_id, namespace, "daily_summary", limit=1, offset=1
        )
        assert [row.task_id for row in second] == [older.task_id]
        assert await NetworkleTask.count_namespace(company_id, namespace, "daily_summary") == 2
        unordered = await NetworkleTask.list_namespace_unordered(
            company_id, namespace, None
        )
        assert {row.task_id for row in unordered} == {
            older.task_id,
            newer.task_id,
            other_type.task_id,
        }
        with pytest.raises(ValueError, match="limit must be positive"):
            _ = await NetworkleTask.list_namespace_by_created_at_desc(
                company_id, namespace, "daily_summary", limit=0, offset=0
            )
    finally:
        for row in rows:
            _ = await NetworkleTask.objects.filter(task_id=row.task_id).delete()

"""Доменное UI-событие о строке networkle_tasks на шине `platform:events`."""

from __future__ import annotations

from apps.networkle.events import NETWORKLE_TASK_UPDATED
from apps.networkle.models.task import NetworkleTask
from core.events import publish_event_to_user


async def broadcast_networkle_task_updated_for_user(*, user_id: str, row: NetworkleTask) -> None:
    await publish_event_to_user(
        user_id=user_id,
        type=NETWORKLE_TASK_UPDATED,
        payload={"task": row.model_dump(mode="json")},
    )


async def publish_networkle_task_snapshot_for_user(
    *,
    user_id: str,
    task_id: str,
    company_id: str,
) -> None:
    row = await NetworkleTask.by_company_and_task_id(company_id, task_id)
    if row is None:
        raise ValueError(f"NetWorkle task not found: {task_id}")
    await broadcast_networkle_task_updated_for_user(user_id=user_id, row=row)

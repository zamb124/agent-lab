"""Взаимоисключающие рабочие выборки очереди при уточнении и повторном ответе."""

from datetime import timedelta

import pytest

from core.utils.time import utcnow
from core.worktracker.models import QueueAssignment, SyncMessageLink, SystemActor, WorkItem
from core.worktracker.models.response import QueueResponse


@pytest.mark.asyncio
async def test_waiting_for_customer_is_not_answered(worktracker_service, unique_id: str) -> None:
    queue = await worktracker_service.ensure_support_queue()
    instant = utcnow()
    item = await worktracker_service.create(
        company_id="system", title="Question", created_by=SystemActor(),
        assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
        source=SyncMessageLink(channel_id=unique_id, message_id=unique_id),
        response=QueueResponse(
            activity_at=instant, first_answered_at=instant, waiting_since=None, waiting_for_customer=True,
        ),
    )

    async def visible(view):
        page = await WorkItem.list_page_by_created_desc(
            "system", limit=1, offset=0, work_item_id=item.work_item_id, work_queue_id=queue.work_queue_id,
            response_filter=view, operator_queue_ids=[queue.work_queue_id],
        )
        return bool(page.items)

    assert await visible("customer")
    assert not await visible("answered")
    assert not await visible("waiting")
    await worktracker_service.record_response(
        "system", item.work_item_id, QueueResponse(
            activity_at=instant + timedelta(seconds=1), first_answered_at=instant, waiting_since=None,
        ),
    )
    assert not await visible("customer")
    assert await visible("answered")
    assert not await visible("waiting")

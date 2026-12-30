"""Закрытая очередь с отдельным владельцем для проверки внешних клиентов."""

from core.worktracker.models import (
    QueueAssignment,
    SyncMessageLink,
    SystemActor,
    UserActor,
    WorkItem,
    WorkQueue,
)
from core.worktracker.service import WorkItemService


async def restricted_question(
    service: WorkItemService, owner: str, unique_id: str, *, namespace: str | None = None,
) -> tuple[WorkQueue, WorkItem]:
    queue = await service.create_queue(
        company_id="system", name="Restricted", slug=f"q-{unique_id}", creator=UserActor(user_id=owner),
    )
    item = await service.create(
        company_id="system", title=f"Sensitive-{unique_id}", created_by=SystemActor(), namespace=namespace,
        assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
        source=SyncMessageLink(channel_id=f"ch_{unique_id}", message_id=f"msg_{unique_id}"),
    )
    return queue, item

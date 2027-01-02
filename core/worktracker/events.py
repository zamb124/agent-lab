"""
Realtime-события ядра задач (server -> client) через шину `platform:events`.

Push-события зеркал REST не имеют (см. `architecture.mdc`). Доменные slice UI
обновляются по этим типам; durable-потребители шины (триггеры flows) получают
те же события at-least-once.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from core.authz.models import AuthzObject
from core.authz.types import AuthzRelation
from core.events import (
    publish_domain_event,
    publish_event,
    register_platform_event,
)
from core.events.contract import DeliveryRequirement, EventDelivery, PlatformEvent
from core.types import JsonObject
from core.worktracker.models import QueueAssignment, WorkItem, WorkItemComment, WorkQueue

WORK_ITEM_CREATED = "worktracker/work_item/created"
WORK_ITEM_UPDATED = "worktracker/work_item/updated"
WORK_ITEM_MOVED = "worktracker/work_item/moved"
WORK_ITEM_COMPLETED = "worktracker/work_item/completed"
WORK_ITEM_COMMENT_CREATED = "worktracker/work_item/comment_created"
WORK_ITEM_ASSIGNED = "worktracker/work_item/assigned"
WORK_QUEUE_ACCESS_CHANGED = "worktracker/work_queue/access_changed"

WorkItemEventType = Literal[
    "worktracker/work_item/created",
    "worktracker/work_item/updated",
    "worktracker/work_item/moved",
    "worktracker/work_item/completed",
    "worktracker/work_item/comment_created",
]


WORK_CATALOG_CHANGED = "worktracker/catalog/changed"


class WorkCatalogChanged(BaseModel):
    collection: Literal["boards", "work_queues"]


register_platform_event(
    WORK_CATALOG_CHANGED,
    WorkCatalogChanged,
    description="Обновить открытый список досок или очередей с правами текущего пользователя.",
)


async def publish_catalog_changed(company_id: str, collection: Literal["boards", "work_queues"]) -> None:
    # The list endpoint enforces visibility. Never broadcast queue names or identifiers.
    payload = WorkCatalogChanged(collection=collection)
    await publish_event(PlatformEvent(
        type=WORK_CATALOG_CHANGED, company_id=company_id,
        payload=payload.model_dump(mode="json"), delivery=EventDelivery(company_id=company_id),
    ))


class WorkQueueAccessChanged(BaseModel):
    work_queue_id: str
    work_queue_slug: str
    user_id: str
    removed: bool


register_platform_event(
    WORK_QUEUE_ACCESS_CHANGED,
    WorkQueueAccessChanged,
    description="Проверить заново доступ к очереди после изменения состава.",
)


async def publish_queue_access_changed(queue: WorkQueue, user_id: str, *, removed: bool) -> None:
    payload = WorkQueueAccessChanged(
        work_queue_id=queue.work_queue_id, work_queue_slug=queue.work_queue_slug, user_id=user_id, removed=removed,
    )
    await publish_event(PlatformEvent(
        type=WORK_QUEUE_ACCESS_CHANGED, company_id=queue.company_id,
        payload=payload.model_dump(mode="json"), delivery=EventDelivery(user_ids=[user_id]),
    ))


class WorkItemEventPayload(BaseModel):
    """Payload `worktracker/work_item/created|updated|moved|completed`."""

    work_item: WorkItem


class WorkItemAssignedEventPayload(BaseModel):
    """Payload `worktracker/work_item/assigned` (чисто доменное, delivery=None)."""

    work_item: WorkItem
    assigned_by_user_id: str


class WorkItemCommentEventPayload(BaseModel):
    """Payload `worktracker/work_item/comment_created`."""

    work_item_id: str
    comment: WorkItemComment


register_platform_event(
    WORK_ITEM_CREATED,
    WorkItemEventPayload,
    description="Создана задача WorkItem.",
)
register_platform_event(
    WORK_ITEM_UPDATED,
    WorkItemEventPayload,
    description="Задача WorkItem изменена (поля/assignment/claim).",
)
register_platform_event(
    WORK_ITEM_MOVED,
    WorkItemEventPayload,
    description="Задача WorkItem перемещена по доске / сменила state.",
)
register_platform_event(
    WORK_ITEM_COMPLETED,
    WorkItemEventPayload,
    description="Задача WorkItem завершена (done/cancelled/failed).",
)
register_platform_event(
    WORK_ITEM_ASSIGNED,
    WorkItemAssignedEventPayload,
    description="Задаче WorkItem назначен исполнитель (create/reassign).",
)
register_platform_event(
    WORK_ITEM_COMMENT_CREATED,
    WorkItemCommentEventPayload,
    description="К задаче WorkItem добавлен комментарий.",
)


async def publish_work_item_assigned(item: WorkItem, *, assigned_by_user_id: str) -> None:
    """Доменное событие о назначении исполнителя (без UI-доставки)."""
    payload = WorkItemAssignedEventPayload(
        work_item=item,
        assigned_by_user_id=assigned_by_user_id,
    )
    await publish_domain_event(
        WORK_ITEM_ASSIGNED,
        payload.model_dump(mode="json"),
        company_id=item.company_id,
        actor_user_id=assigned_by_user_id,
    )


def queue_view_requirement(queue_id: str) -> DeliveryRequirement:
    return DeliveryRequirement(obj=AuthzObject.work_queue(queue_id), relation=AuthzRelation.CAN_VIEW)


def operator_requirement(queue_id: str) -> DeliveryRequirement:
    return DeliveryRequirement(obj=AuthzObject.work_queue(queue_id), relation=AuthzRelation.OPERATOR)


def work_item_platform_event(
    *,
    type: WorkItemEventType,
    item: WorkItem,
    payload: JsonObject,
    recipient_user_ids: list[str] | None,
) -> PlatformEvent:
    if item.queue_only:
        if not isinstance(item.assignment, QueueAssignment) or recipient_user_ids is None:
            raise ValueError("A restricted task requires explicit queue recipients")
        delivery = EventDelivery(
            user_ids=recipient_user_ids, requirements=(operator_requirement(item.assignment.work_queue_id),),
        ) if recipient_user_ids else None
    elif recipient_user_ids is None:
        delivery = EventDelivery(company_id=item.company_id)
    else:
        delivery = EventDelivery(user_ids=recipient_user_ids)
    return PlatformEvent(
        type=type,
        company_id=item.company_id,
        payload=payload,
        delivery=delivery,
    )


async def publish_work_item_events(events: list[PlatformEvent]) -> None:
    for event in events:
        await publish_event(event)

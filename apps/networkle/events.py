"""Типы событий NetWorkle в каталоге платформы: доменные (entity/relationship) и realtime-push для UI."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from apps.networkle.models.api import EntityResponse
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.models.task import NetworkleTask
from core.events import publish_domain_event, publish_event_to_company, register_platform_event
from core.types import JsonObject

NETWORKLE_ENTITY_CREATED = "networkle/entity/created"
NETWORKLE_ENTITY_UPDATED = "networkle/entity/updated"
NETWORKLE_ENTITY_DELETED = "networkle/entity/deleted"


NETWORKLE_CATALOG_CHANGED = "networkle/catalog/changed"


CatalogCollection = Literal["entities", "relationships", "suggests"]


class NetworkleCatalogChanged(BaseModel):
    collection: CatalogCollection


register_platform_event(
    NETWORKLE_CATALOG_CHANGED,
    NetworkleCatalogChanged,
    description="Обновить открытый список карточек, связей или предложений с правами текущего пользователя.",
)


async def publish_catalog_changed(company_id: str, collection: CatalogCollection) -> None:
    # Private entity names and edges stay in the permission-checked reads.
    payload = NetworkleCatalogChanged(collection=collection)
    await publish_event_to_company(company_id, NETWORKLE_CATALOG_CHANGED, payload.model_dump(mode="json"))


class NetworkleEntityEventPayload(BaseModel):
    """Payload событий `networkle/entity/*`."""

    entity_id: str
    entity_type: str
    entity_subtype: str | None
    namespace: str
    name: str
    status: str
    tags: list[str]
    actor_user_id: str


register_platform_event(
    NETWORKLE_ENTITY_CREATED,
    NetworkleEntityEventPayload,
    description="Создана сущность NetWorkle (person/organization/task/note/...).",
)
register_platform_event(
    NETWORKLE_ENTITY_UPDATED,
    NetworkleEntityEventPayload,
    description="Обновлена сущность NetWorkle.",
)
register_platform_event(
    NETWORKLE_ENTITY_DELETED,
    NetworkleEntityEventPayload,
    description="Удалена сущность NetWorkle.",
)


async def publish_networkle_entity_event(event_type: str, entity: NetworkleEntity) -> None:
    """Опубликовать доменное событие по NetWorkle entity."""
    payload = NetworkleEntityEventPayload(
        entity_id=entity.entity_id,
        entity_type=entity.entity_type,
        entity_subtype=entity.entity_subtype,
        namespace=entity.namespace,
        name=entity.name,
        status=entity.status,
        tags=list(entity.tags),
        actor_user_id=entity.user_id,
    )
    await publish_domain_event(
        event_type,
        payload.model_dump(mode="json"),
        company_id=entity.company_id,
        actor_user_id=entity.user_id,
    )
    await publish_catalog_changed(entity.company_id, "entities")


NETWORKLE_NOTE_UPDATED = "networkle/note/updated"
NETWORKLE_TASK_UPDATED = "networkle/task/updated"
NETWORKLE_DAILY_SUMMARY_UPDATED = "networkle/daily_summary/updated"
NETWORKLE_PERIOD_SUMMARY_UPDATED = "networkle/period_summary/updated"


class NetworkleNoteUpdatedEventPayload(BaseModel):
    """Payload `networkle/note/updated`."""

    company_id: str
    namespace: str
    note_id: str
    note_date: str | None = None
    action: Literal["created", "updated", "deleted"]
    note: EntityResponse | None = None
    markdown_format: JsonObject | None = None
    draft_repair: JsonObject | None = None


class NetworkleTaskUpdatedEventPayload(BaseModel):
    """Payload `networkle/task/updated`."""

    task: NetworkleTask


class NetworkleDailySummaryUpdatedEventPayload(BaseModel):
    """Payload `networkle/daily_summary/updated`."""

    company_id: str
    namespace: str
    date: str
    state: JsonObject = Field(default_factory=dict)


class NetworklePeriodSummaryUpdatedEventPayload(BaseModel):
    """Payload `networkle/period_summary/updated`."""

    company_id: str
    namespace: str
    date_from: str
    date_to: str
    state: JsonObject = Field(default_factory=dict)


register_platform_event(
    NETWORKLE_NOTE_UPDATED,
    NetworkleNoteUpdatedEventPayload,
    description="Заметка NetWorkle создана/изменена/удалена (UI slice notes).",
)
register_platform_event(
    NETWORKLE_TASK_UPDATED,
    NetworkleTaskUpdatedEventPayload,
    description="Строка networkle_tasks обновлена (UI slice tasks).",
)
register_platform_event(
    NETWORKLE_DAILY_SUMMARY_UPDATED,
    NetworkleDailySummaryUpdatedEventPayload,
    description="Пересчитана дневная сводка NetWorkle.",
)
register_platform_event(
    NETWORKLE_PERIOD_SUMMARY_UPDATED,
    NetworklePeriodSummaryUpdatedEventPayload,
    description="Пересчитана периодная сводка NetWorkle.",
)

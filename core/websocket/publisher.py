"""
Публикация уведомлений пользователям.

Один факт на группу получателей через notify_users и publish_event_to_users.
Для одного получателя notify_user делегирует тому же пути. Системные
уведомления доставляет PushConsumer из общего потока.

Тип события собирается как `notify/<service>/<kind>_received`, где
service — имя бэкенд-сервиса источника (networkle/sync/office/...), kind —
конкретный подтип (note_updated, message_received и т.п.). Имя
соответствует контракту `<scope>/<entity>/<verb>`.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from core.events import (
    assert_platform_event_type,
    publish_event_to_company,
    publish_event_to_users,
)
from core.events.contract import DeliveryRequirement
from core.logging import get_logger
from core.push.presentation import PushPresentation
from core.types import JsonObject, parse_json_object
from core.utils.time import Instant, utcnow

logger = get_logger(__name__)


class NotificationType(StrEnum):
    ACCESS_REQUEST = "access_request"
    ENTITY_UPDATED = "entity_updated"
    TASK_COMPLETED = "task_completed"
    MENTION = "mention"
    SYSTEM = "system"
    SYNC_NEW_MESSAGE = "sync_new_message"
    NETWORKLE_DAILY_SUMMARY_UPDATED = "networkle_daily_summary_updated"
    NETWORKLE_NOTE_UPDATED = "networkle_note_updated"
    NETWORKLE_TASK_UPDATED = "networkle_task_updated"
    CALENDAR_NEW_EVENT = "calendar_new_event"
    CALENDAR_SYNC_MEETING_REMINDER = "calendar_sync_meeting_reminder"
    MAIL_NEW_MESSAGE = "mail_new_message"
    OFFICE_DOCUMENT_SAVED = "office_document_saved"
    WORK_ITEM_ASSIGNED = "work_item_assigned"
    WORK_ITEM_UPDATED = "work_item_updated"
    WORK_ITEM_COMMENT = "work_item_comment"
    STOCK_TASK_ASSIGNED = "stock_task_assigned"


class NotificationAction(BaseModel):
    """Структурированная ссылка/действие внутри уведомления."""

    label: str = ""
    url: str
    label_i18n_key: str | None = None
    label_i18n_vars: JsonObject = Field(default_factory=dict)
    data: JsonObject = Field(default_factory=dict)


class Notification(BaseModel):
    """Уведомление для пользователя — `PlatformEvent(notify/…)` + системный push."""

    type: NotificationType = Field(serialization_alias="kind")
    title: str
    message: str
    title_i18n_key: str | None = None
    title_i18n_vars: JsonObject = Field(default_factory=dict)
    message_i18n_key: str | None = None
    message_i18n_vars: JsonObject = Field(default_factory=dict)
    data: JsonObject = Field(default_factory=dict)
    service: str
    priority: str = "normal"
    presentation: PushPresentation | None = None
    push_products: list[str] | None = None
    action_url: str | None = None
    action_label: str | None = None
    action_label_i18n_key: str | None = None
    actions: list[NotificationAction] = Field(default_factory=list)
    created_at: Instant = Field(default_factory=utcnow)


def _event_type_for(notification: Notification) -> str:
    candidate = f"notify/{notification.service}/{notification.type.value}_received"
    return assert_platform_event_type(candidate)


def _notification_payload(notification: Notification) -> JsonObject:
    return parse_json_object(notification.model_dump_json(by_alias=True), "Notification")


async def notify_user(user_id: str, notification: Notification, *, company_id: str | None = None) -> None:
    await notify_users([user_id], notification, company_id=company_id)


async def notify_users(
    user_ids: list[str], notification: Notification, *, company_id: str | None = None, event_id: str | None = None,
    requirements: tuple[DeliveryRequirement, ...] = (),
) -> None:
    """Одна публикация для центра уведомлений и подписанных устройств всех адресатов."""
    await publish_event_to_users(
        user_ids, _event_type_for(notification), _notification_payload(notification),
        company_id=company_id, event_id=event_id, requirements=requirements,
    )
    logger.info(
        "websocket.notification.published.user.service.kind",
        recipients=len(user_ids),
        service=notification.service,
        kind=notification.type.value,
    )


async def notify_company(company_id: str, notification: Notification) -> None:
    """
    Доставить уведомление всем сокетам компании (без offline-push fanout).

    Используется когда FGA relation раскрывается в весь roster (`company#member`):
    ``list_users`` + per-user ``notify_user`` даёт deadline_exceeded / зависания.
    """
    if not company_id.strip():
        raise ValueError("notify_company: company_id is required")
    event_type = _event_type_for(notification)
    payload = _notification_payload(notification)
    await publish_event_to_company(company_id, event_type, payload)
    logger.info(
        "websocket.notification.published.company.service.kind",
        company=company_id,
        service=notification.service,
        kind=notification.type.value,
    )

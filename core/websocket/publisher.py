"""
Публикация уведомлений пользователям.

Чисто event-driven: каждый сервис формирует доменное событие через
`publish_event_to_user(user_id, type, payload, ...)` (см.
`core/events/publisher.py`). Этот модуль предоставляет тонкий
адаптер `notify_user(...)`, который дополнительно умеет доставить
системный push на подписанные устройства.

Тип события собирается как `notify/<service>/<kind>_received`, где
service — имя бэкенд-сервиса источника (crm/sync/office/...), kind —
конкретный подтип (note_updated, message_received и т.п.). Имя
соответствует контракту `<scope>/<entity>/<verb>`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from core.events import (
    assert_platform_event_type,
    publish_event_to_company,
    publish_event_to_user,
)
from core.logging import get_logger
from core.types import JsonObject, parse_json_object

logger = get_logger(__name__)


class NotificationType(StrEnum):
    ACCESS_REQUEST = "access_request"
    ENTITY_UPDATED = "entity_updated"
    TASK_COMPLETED = "task_completed"
    MENTION = "mention"
    SYSTEM = "system"
    SYNC_NEW_MESSAGE = "sync_new_message"
    CRM_DAILY_SUMMARY_UPDATED = "crm_daily_summary_updated"
    CRM_NOTE_UPDATED = "crm_note_updated"
    CRM_TASK_UPDATED = "crm_task_updated"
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


class PushPresentation(BaseModel, extra="forbid", frozen=True):
    """Данные для общедоступного баннера. Переход всегда берётся из action_url."""

    image_url: str | None = Field(
        default=None, max_length=256,
        pattern=r"^https://linnex\.io/static/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.(?:png|jpg|jpeg)$",
    )
    countdown_until: AwareDatetime | None = None
    timer_id: str | None = Field(default=None, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    end_timer: bool = False

    @model_validator(mode="after")
    def validate_timer(self) -> "PushPresentation":
        if self.end_timer:
            if not self.timer_id or self.countdown_until is not None:
                raise ValueError("Ending a timer requires its ID and no new deadline")
        elif self.timer_id and self.countdown_until is None:
            raise ValueError("A timer ID needs a deadline or an explicit end")
        return self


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
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def _event_type_for(notification: Notification) -> str:
    candidate = f"notify/{notification.service}/{notification.type.value}_received"
    return assert_platform_event_type(candidate)


def _notification_payload(notification: Notification) -> JsonObject:
    return parse_json_object(notification.model_dump_json(by_alias=True), "Notification")


async def notify_user(user_id: str, notification: Notification, *, company_id: str | None = None) -> None:
    """Одна публикация для центра уведомлений и подписанных устройств."""
    event_type = _event_type_for(notification)
    payload = _notification_payload(notification)
    await publish_event_to_user(user_id, event_type, payload, company_id=company_id)
    logger.info(
        "websocket.notification.published.user.service.kind",
        user=user_id,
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

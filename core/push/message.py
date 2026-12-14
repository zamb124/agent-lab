"""Публичная часть уведомления для системного баннера на любом устройстве."""

from dataclasses import dataclass
from enum import StrEnum

from core.types import JsonObject
from core.websocket.publisher import Notification


class PushOutcome(StrEnum):
    ACCEPTED = "accepted"
    EXPIRED = "expired"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class PushMessage:
    event_id: str
    title: str
    message: str
    url: str
    priority: str
    service: str
    kind: str
    products: tuple[str, ...] | None = None

    @classmethod
    def from_notification(cls, event_id: str, notification: Notification) -> "PushMessage":
        return cls(
            event_id=event_id,
            title=notification.title,
            message=notification.message,
            url=notification.action_url or "/",
            priority=notification.priority,
            service=notification.service,
            kind=notification.type.value,
            products=tuple(notification.push_products) if notification.push_products is not None else None,
        )

    @property
    def urgent(self) -> bool:
        return self.priority in {"high", "urgent"}

    def metadata(self) -> dict[str, str]:
        # Не пересылаем провайдерам произвольные доменные data и actions.
        return {
            "event_id": self.event_id,
            "tag": self.event_id,
            "url": self.url,
            "priority": self.priority,
            "service": self.service,
            "kind": self.kind,
        }

    def web_payload(self) -> JsonObject:
        return {**self.metadata(), "title": self.title, "message": self.message}

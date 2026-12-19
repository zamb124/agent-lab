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
    company_id: str | None = None
    recipient_id: str | None = None

    @classmethod
    def from_notification(
        cls, event_id: str, notification: Notification, *, company_id: str, recipient_id: str,
    ) -> "PushMessage":
        return cls(
            event_id=event_id,
            company_id=company_id,
            recipient_id=recipient_id,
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

    def native_metadata(self) -> dict[str, str]:
        metadata = self.metadata()
        if self.company_id and self.recipient_id:
            metadata.update(company_id=self.company_id, recipient_id=self.recipient_id)
        return metadata

    def apns_payload(self) -> JsonObject:
        return {
            **self.native_metadata(),
            "aps": {"alert": {"title": self.title, "body": self.message}, "sound": "default"},
        }

    def web_payload(self) -> JsonObject:
        return {**self.metadata(), "title": self.title, "message": self.message}

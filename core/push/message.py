"""Публичная часть уведомления для системного баннера на любом устройстве."""

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum

from core.push.presentation import PushPresentation
from core.types import JsonObject
from core.utils.time import Instant, epoch_microseconds, epoch_seconds, parse_utc_input, utcnow
from core.websocket.publisher import Notification

PUSH_LIFETIME_SECONDS = 3600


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
    presentation: PushPresentation | None = None
    expires_at: int | None = None
    created_at: Instant | None = None

    def __post_init__(self) -> None:
        if self.created_at is not None:
            _ = parse_utc_input(self.created_at)
        if self.presentation and self.presentation.timer_id:
            if self.created_at is None:
                raise ValueError("A timer requires its original creation time")
            if not (self.recipient_id and self.company_id and self.service):
                raise ValueError("A timer requires a recipient, company and service")

    def ttl(self) -> int:
        if self.expires_at is None:
            return PUSH_LIFETIME_SECONDS
        return max(0, min(PUSH_LIFETIME_SECONDS, self.expires_at - epoch_seconds(utcnow())))

    @classmethod
    def from_notification(
        cls, event_id: str, notification: Notification, *, company_id: str, recipient_id: str,
    ) -> "PushMessage":
        expires_at = epoch_seconds(notification.created_at) + PUSH_LIFETIME_SECONDS
        if notification.presentation and notification.presentation.countdown_until:
            expires_at = min(expires_at, epoch_seconds(notification.presentation.countdown_until))
        return cls(
            presentation=notification.presentation,
            expires_at=expires_at,
            created_at=notification.created_at,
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
        if self.presentation and (timer := self.timer_thread()):
            metadata["timer_thread"] = timer
            metadata["timer_version"] = str(self.timer_version())
            if self.presentation.end_timer:
                metadata["timer_end"] = "1"
        return metadata

    def presentation_fields(self) -> dict[str, str]:
        fields: dict[str, str] = {}
        if self.presentation:
            if self.presentation.image_url:
                fields["image"] = self.presentation.image_url
            if self.presentation.countdown_until:
                fields["countdown"] = str(epoch_seconds(self.presentation.countdown_until))
        return fields

    def timer_version(self) -> int:
        """Упорядоченная версия для нативной доставки. Отмена замыкает свою ревизию."""
        visual = self.presentation
        if visual is None or visual.timer_revision is None:
            raise ValueError("A timer requires a revision")
        return 2 * epoch_microseconds(visual.timer_revision) + int(visual.end_timer)

    def timer_thread(self) -> str | None:
        if not self.presentation or not self.presentation.timer_id:
            return None
        scope = (self.recipient_id, self.company_id, self.service, self.presentation.timer_id)
        return hashlib.sha256(json.dumps(scope, separators=(",", ":")).encode()).hexdigest()

    def activity_payload(self, now: int) -> JsonObject | None:
        visual = self.presentation
        if not visual or not visual.timer_id:
            return None
        if self.created_at is None:
            raise ValueError("A timer requires its original creation time")
        timestamp = epoch_seconds(self.created_at)
        if visual.end_timer:
            return {"aps": {"event": "end", "timestamp": timestamp, "dismissal-date": now - 1,
                            "content-state": {"deadlineUnix": now, "timerVersion": self.timer_version()}}}
        if not visual.countdown_until:
            return None
        deadline = epoch_seconds(visual.countdown_until)
        if not now < deadline <= now + 8 * 3600:
            return None
        return {"aps": {"event": "update", "timestamp": timestamp, "stale-date": deadline,
                        "content-state": {"deadlineUnix": deadline, "timerVersion": self.timer_version()}}}

    def apns_payload(self) -> JsonObject:
        aps: JsonObject = {"alert": {"title": self.title, "body": self.message}, "sound": "default"}
        visual = self.presentation_fields()
        if self.presentation:
            thread = f"{self.recipient_id}/{self.company_id}/{self.service}/{self.url}"
            aps["thread-id"] = self.timer_thread() or hashlib.sha256(thread.encode()).hexdigest()
            if self.url != "/":
                aps["category"] = "LINNEX_OPEN"
            if visual:
                aps["mutable-content"] = 1
        return {**self.native_metadata(), **visual, "aps": aps}

    def web_payload(self) -> JsonObject:
        return {**self.metadata(), **self.presentation_fields(), "title": self.title, "message": self.message}

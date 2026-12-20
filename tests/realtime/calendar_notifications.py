"""One temporary meeting, real Sync link, private Realtime events and optional native receipts."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from core.events.contract import PlatformEvent
from core.models.calendar_models import CalendarEvent
from core.push.message import PushMessage
from core.push.models import PushSubscription
from core.types import require_json_object
from core.utils.time import format_instant
from core.utils.tokens import get_token_service
from core.websocket.publisher import Notification
from tests.core.push.receipts import require_provider_acceptance
from tests.realtime.centrifugo_ws import (
    CentrifugoWsClient,
    assert_no_platform_event,
    connect_centrifugo,
    wait_platform_event,
)
from tests.realtime.flow_notifications import private_snapshot

IMAGE = "https://linnex.io/static/core/pwa/icons/icon-192x192.png"
EVENTS = "/frontend/api/calendar/events"
KIND = "notify/calendar/calendar_sync_meeting_reminder_received"


@dataclass(repr=False)
class CalendarRun:
    frontend: FrontendDi
    http: AsyncClient
    realtime: AsyncClient
    socket: CentrifugoWsClient
    token: str
    denied: tuple[str, ...]
    meeting: CalendarEvent
    subscription: PushSubscription | None
    requested_start: datetime
    deadline: datetime
    deleted: bool = False
    events: set[str] = field(default_factory=set)
    version: int | None = None

    @property
    def path(self) -> str:
        return f"{EVENTS}/{self.meeting.event_id}"

    async def _read(self, title: str, deadline: datetime | None) -> PushMessage:
        frame = await wait_platform_event(self.socket, type_=KIND, where={"title": title}, timeout=30)
        assert "delivery" not in frame
        user = self.meeting.created_by_user_id
        assert user
        event = await private_snapshot(
            PlatformEvent.model_validate(frame), self.realtime, token=self.token, denied_tokens=self.denied, user_id=user,
        )
        assert event.company_id == self.meeting.company_id and event.event_id not in self.events
        self.events.add(event.event_id)
        payload = require_json_object(event.payload)
        assert "preview_jpeg" not in payload
        notice = Notification.model_validate({**payload, "type": payload["kind"]})
        assert notice.push_products is None and notice.presentation
        assert notice.presentation.end_timer == (deadline is None)
        assert notice.presentation.countdown_until == deadline
        assert notice.presentation.timer_revision and "start_at" not in notice.data
        if deadline:
            assert notice.message == self.meeting.title and notice.data["event_id"] == self.meeting.event_id
            assert notice.presentation.image_url == IMAGE and notice.action_url and "/l/" in notice.action_url
        else:
            assert not notice.data and not notice.action_url and not notice.presentation.image_url
            assert self.meeting.title not in notice.message
        message = PushMessage.from_notification(event.event_id, notice, company_id=event.company_id, recipient_id=user)
        version = message.timer_version()
        assert self.version is None or version > self.version
        self.version = version
        if self.subscription:
            await require_provider_acceptance(
                self.frontend.redis_client, event.event_id, self.subscription.push_subscription_id, timeout=30,
            )
        return message

    async def check_lifecycle(self) -> None:
        start = await self.start()
        update = await self.change(False)
        end = await self.change(True)
        assert start.timer_thread() and start.timer_thread() == update.timer_thread() == end.timer_thread()
        assert self.deleted and len(self.events) == 3
        await assert_no_platform_event(self.socket, type_=KIND)

    async def start(self) -> PushMessage:
        # Use the tick's actual query and dispatch only this meeting, never the rest of the shared test batch.
        now = datetime.now(UTC)
        pending = await CalendarEvent.list_unsent_platform_meeting_reminders_by_start_at_asc(
            window_start=now + timedelta(minutes=14), window_end=now + timedelta(minutes=16), limit=100,
        )
        meeting, = [row for row in pending if row.event_id == self.meeting.event_id]
        assert meeting.start_at == self.requested_start and meeting.start_at.utcoffset() is not None
        assert meeting.deep_link and not meeting.attendees
        assert await self.frontend.calendar_service.send_sync_meeting_reminder(meeting, meeting.deep_link) == 1
        saved = await CalendarEvent.by_event_id(meeting.company_id, meeting.event_id)
        assert saved and saved.sync_join_reminder_sent_at == saved.updated_at
        assert await self.frontend.calendar_service.send_sync_meeting_reminder(meeting, meeting.deep_link) == 0
        assert await self.frontend.calendar_service.send_sync_meeting_reminder(saved, meeting.deep_link) == 0
        return await self._read("Скоро встреча Sync", self.requested_start)

    async def remove(self) -> None:
        response = await self.http.delete(self.path, headers={"Authorization": f"Bearer {self.token}"})
        assert response.status_code == 200
        self.deleted = True

    async def change(self, end: bool) -> PushMessage:
        if end:
            await self.remove()
            return await self._read("Таймер остановлен", None)
        response = await self.http.put(
            self.path, headers={"Authorization": f"Bearer {self.token}"},
            json=_payload(self.meeting.title, self.deadline, self.meeting.mailbox_binding_id),
        )
        assert response.status_code == 200
        return await self._read("Встреча перенесена", self.deadline)


def _payload(title: str, start: datetime, binding: str | None) -> dict[str, object]:
    return {
        "kind": "meeting", "timezone": "UTC", "title": title, "mailbox_binding_id": binding, "source": "platform",
        "start_at": format_instant(start), "end_at": format_instant(start + timedelta(minutes=30)),
        "metadata": {"reminder_image_url": IMAGE},
    }


@asynccontextmanager
async def calendar_run(
    di: FrontendDi, http: AsyncClient, realtime: AsyncClient, token: str, denied: tuple[str, ...],
    subscription: PushSubscription | None = None,
) -> AsyncGenerator[CalendarRun]:
    identity = get_token_service().validate_token(token)
    assert identity and identity.company_id
    rows = await PushSubscription.list_by_last_used_at_desc(identity.user_id)
    if subscription:
        assert identity.user_id.startswith("member_") and subscription.user_id == identity.user_id
        assert [row.push_subscription_id for row in rows] == [subscription.push_subscription_id]
    else:
        assert not rows
    async with connect_centrifugo(token) as socket:
        start = (datetime.now(UTC) + timedelta(minutes=15)).replace(microsecond=0)
        response = await http.post(
            EVENTS, headers={"Authorization": f"Bearer {token}"},
            json=_payload("План на день", start, "mailbind_cal_" + uuid4().hex),
        )
        assert response.status_code == 200
        meeting = CalendarEvent.model_validate_json(response.content)
        assert meeting.company_id == identity.company_id and meeting.created_by_user_id == identity.user_id
        run = CalendarRun(di, http, realtime, socket, token, denied, meeting, subscription, start, start + timedelta(minutes=22))
        try:
            assert meeting.start_at == start
            yield run
        finally:
            if not run.deleted:
                await run.remove()

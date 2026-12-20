"""Публичная проекция одного реального события во все каналы."""

import base64
import json
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from PIL import Image
from pydantic import ValidationError

from core.push.fcm_service import FcmPushService
from core.push.message import PushMessage
from core.push.models import PushSubscription
from core.push.presentation import PushPresentation
from core.push.preview import inline_preview
from core.push.schemas import TestPushRequest as PreviewRequest
from core.websocket.publisher import (
    Notification,
    NotificationAction,
    NotificationType,
)

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.real_taskiq]

IMAGE = "https://linnex.io/static/core/pwa/icons/icon-192x192.png"


def _project(presentation: PushPresentation, company: str = "a") -> PushMessage:
    notification = Notification(
        service="flows", type=NotificationType.TASK_COMPLETED, title="Готово", message="Откройте диалог",
        action_url="/flows/1/session/2", presentation=presentation,
        data={"secret": "not-public", "recipient_id": "wrong"},
        actions=[NotificationAction(label="Не отправлять", url="/private", data={"token": "not-public"})],
    )
    wire = notification.model_dump(mode="json", by_alias=True)
    restored = Notification.model_validate({**wire, "type": wire["kind"]})
    assert restored == notification
    return PushMessage.from_notification("event1", restored, company_id=company, recipient_id="alice")


def test_same_event_projects_to_one_visible_banner_per_transport() -> None:
    end = datetime.now(timezone.utc) + timedelta(minutes=12)
    visual = PushPresentation(image_url=IMAGE, countdown_until=end)
    message = _project(visual)
    deadline = str(int(end.timestamp()))
    apns = message.apns_payload()
    aps = apns["aps"]
    assert isinstance(aps, dict)
    assert aps["category"] == "LINNEX_OPEN" and aps["mutable-content"] == 1
    assert aps["alert"] == {"title": message.title, "body": message.message}
    other = _project(visual, "b").apns_payload()["aps"]
    assert isinstance(other, dict) and aps["thread-id"] != other["thread-id"]
    subscription = PushSubscription(
        push_subscription_id="android", user_id="alice", endpoint="fcm:installation",
        keys={"app_id": "io.linnex.app"}, user_agent="LinnexFCM/1 LinnexRichPush/1",
    )
    fcm = FcmPushService.payload(subscription, message)
    assert "notification" not in fcm and "notification" not in fcm["android"]
    assert fcm["android"]["priority"] == "high"
    assert 0 < int(fcm["android"]["ttl"].removesuffix("s")) <= 720
    assert fcm["data"] == {
        **message.native_metadata(), "title": message.title, "body": message.message, "image": IMAGE, "countdown": deadline,
    }
    web = message.web_payload()
    assert "company_id" not in web and "recipient_id" not in web
    for payload in (apns, fcm["data"], web):
        assert payload["image"] == IMAGE and payload["countdown"] == deadline
        assert payload["event_id"] == "event1" and payload["url"] == "/flows/1/session/2"
        serialized = json.dumps(payload, ensure_ascii=False)
        assert "not-public" not in serialized and "/private" not in serialized and "wrong" not in serialized
    # Without a native renderer the Google SDK must still show an alert.
    subscription.user_agent = "LinnexFCM/1"
    basic = FcmPushService.payload(subscription, message)
    assert basic.get("notification") == {"title": message.title, "body": message.message}
    assert basic["android"].get("notification") == {"tag": "event1", "sound": "default", "image": IMAGE}
    assert basic["data"] == message.native_metadata()


@pytest.mark.parametrize("url", [
    "http://linnex.io/static/a.png", "https://linnex.io.evil.test/static/a.png",
    "https://linnex.io/static/../private/a.png", "https://linnex.io/static/a.png?token=secret",
    "https://linnex.io/static/%2e%2e/a.png", "https://linnex.io/static/a.svg", "file:///private/a.png",
])
def test_preview_rejects_private_or_untrusted_image(url: str) -> None:
    with pytest.raises(ValidationError):
        _ = PreviewRequest.model_validate({"presentation": {"image_url": url}})


def test_countdown_uses_an_absolute_instant_and_does_not_extend_delivery() -> None:
    with pytest.raises(ValidationError):
        _ = PreviewRequest.model_validate({"presentation": {"countdown_until": "2030-01-01T12:00:00"}})
    with pytest.raises(ValidationError):
        _ = PreviewRequest.model_validate({"presentation": {"url": "https://external.test"}})
    now = datetime.now(timezone.utc)
    assert _project(PushPresentation(countdown_until=now - timedelta(seconds=2))).ttl() == 0
    later = _project(PushPresentation(countdown_until=now + timedelta(days=1)))
    assert 0 < later.ttl() <= 3600
    assert later.expires_at is not None and later.expires_at <= int(time.time()) + 3600


def test_timer_updates_are_scoped_and_never_send_notification_text_to_the_widget() -> None:
    now = int(time.time())
    end = datetime.fromtimestamp(now + 3600, timezone.utc)
    revision = datetime.fromtimestamp(now, timezone.utc)
    timer = PushPresentation(timer_id="meeting-1", timer_revision=revision, countdown_until=end)
    message = replace(_project(timer), created_at=revision)
    thread = message.timer_thread()
    assert thread and thread == message.apns_payload()["timer_thread"]
    assert "meeting-1" not in json.dumps(message.apns_payload())
    assert "timer_thread" not in message.web_payload()
    assert len({thread, _project(timer, "b").timer_thread(),
                replace(message, recipient_id="bob").timer_thread(),
                replace(message, service="calendar").timer_thread(),
                _project(PushPresentation(timer_id="meeting-2", timer_revision=revision, countdown_until=end)).timer_thread()}) == 5
    assert replace(message, url="/new-route").timer_thread() == thread
    for missing in (None, ""):
        with pytest.raises(ValueError, match="recipient, company and service"):
            _ = replace(message, recipient_id=missing)
        with pytest.raises(ValueError, match="recipient, company and service"):
            _ = replace(message, company_id=missing)
    with pytest.raises(ValueError, match="recipient, company and service"):
        _ = replace(message, service="")
    for invalid in (None, datetime(2026, 10, 25), revision.astimezone(timezone(timedelta(hours=1)))):
        with pytest.raises(ValueError):
            _ = replace(message, created_at=invalid)
    assert message.activity_payload(now) == {"aps": {
        "event": "update", "timestamp": now, "stale-date": now + 3600,
        "content-state": {"deadlineUnix": now + 3600, "timerVersion": message.timer_version()},
    }}
    assert message.activity_payload(now + 3600) is None
    assert message.activity_payload(now - 8 * 3600) is None
    assert _project(PushPresentation(countdown_until=end)).activity_payload(now) is None
    stop = replace(_project(PushPresentation(timer_id="meeting-1", timer_revision=revision, end_timer=True)), created_at=revision)
    assert stop.timer_thread() == thread
    for item in (message, replace(message, url="/other"), stop):
        alert = item.apns_payload()
        aps = alert["aps"]
        assert isinstance(aps, dict) and aps["thread-id"] == thread
        assert alert["timer_version"] == str(item.timer_version())
    device = PushSubscription(push_subscription_id="android", user_id="alice", endpoint="fcm:installation",
                              keys={"app_id": "io.linnex.app"}, user_agent="LinnexRichPush/1")
    update = FcmPushService.payload(device, message)
    terminal = FcmPushService.payload(device, stop)
    assert "notification" not in update and "notification" not in terminal
    assert update["data"]["timer_thread"] == terminal["data"]["timer_thread"] == thread
    assert update["data"]["timer_version"] == str(2 * now * 1_000_000)
    assert terminal["data"]["timer_version"] == str(message.timer_version() + 1)
    assert terminal["data"]["timer_end"] == "1" and "countdown" not in terminal["data"]
    assert "timer_end" not in update["data"]
    later = message.activity_payload(now + 5)
    assert later == message.activity_payload(now)
    assert stop.activity_payload(now) == {"aps": {
        "event": "end", "timestamp": now, "dismissal-date": now - 1,
        "content-state": {"deadlineUnix": now, "timerVersion": stop.timer_version()},
    }}
    with pytest.raises(ValidationError):
        _ = PushPresentation(timer_id="meeting-1", timer_revision=revision, countdown_until=end, end_timer=True)
    with pytest.raises(ValidationError):
        _ = PushPresentation(end_timer=True)
    with pytest.raises(ValidationError):
        _ = PushPresentation(timer_id="meeting-1", timer_revision=revision)
    with pytest.raises(ValidationError):
        _ = PushPresentation(timer_id="meeting-1", countdown_until=end)
    with pytest.raises(ValidationError):
        _ = PushPresentation(timer_id="meeting-1", end_timer=True)
    with pytest.raises(ValidationError):
        _ = PushPresentation(timer_revision=revision, countdown_until=end)
    for raw in ("2026-10-25T01:30:00", "2026-10-25T02:30:00+01:00", "2026-10-25T01:30:00-00:00", 123456):
        with pytest.raises(ValidationError):
            _ = PushPresentation.model_validate({"timer_id": "meeting-1", "timer_revision": raw, "end_timer": True})
    later_revision = revision + timedelta(microseconds=1)
    resumed = _project(PushPresentation(timer_id="meeting-1", timer_revision=later_revision, countdown_until=end))
    assert message.timer_version() < stop.timer_version() < resumed.timer_version()
    assert replace(message, created_at=end).timer_version() == message.timer_version()


@pytest.mark.asyncio
async def test_native_preview_uses_only_published_assets_and_fits_the_actual_alert() -> None:
    message = _project(PushPresentation(image_url=IMAGE))
    alert = message.apns_payload()
    encoded = await inline_preview(alert)
    assert encoded and len(encoded) <= 2048
    with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as thumbnail:
        _ = thumbnail.load()
        assert thumbnail.format == "JPEG" and thumbnail.size == (96, 96)
        assert not thumbnail.getexif()
    assert "preview_jpeg" not in alert and "preview_jpeg" not in message.web_payload()
    for image in (None, IMAGE + "?token=x", IMAGE.replace("linnex.io", "example.com"),
                  IMAGE.replace("pwa", "../pwa"), IMAGE.replace("icon-", "missing-")):
        assert await inline_preview({"image": image}) is None
    assert await inline_preview({**alert, "body": "Ж" * 1200}) is None

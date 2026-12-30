"""Доставка push идёт только в каналы, которые стоят на процессе."""

from typing import override

import pytest

from apps.frontend.di import FrontendDi
from apps.realtime.services.notifications import PushConsumer
from core.events.contract import EventDelivery, PlatformEvent
from core.push.apns_service import ApnsPushService
from core.push.channels import PushChannels, install_push_channels, reset_push_channels
from core.push.delivery import PushReport, deliver_push
from core.push.message import PushMessage, PushOutcome
from core.push.models import PushSubscription
from core.push.service import WebPushService

MESSAGE = PushMessage("id", "t", "m", "/", "normal", "test", "system")


class _RecordingWebPush(WebPushService):
    def __init__(self, vapid_keys: dict[str, str]) -> None:
        super().__init__(
            vapid_private_key=vapid_keys["private_key"],
            vapid_public_key=vapid_keys["public_key"],
            vapid_email=vapid_keys["email"],
        )
        self.endpoints: list[str] = []

    @override
    async def send(self, subscription: PushSubscription, message: PushMessage) -> PushOutcome:
        assert message.title == MESSAGE.title
        self.endpoints.append(subscription.endpoint)
        return PushOutcome.ACCEPTED


@pytest.mark.asyncio
async def test_deliver_push_sends_only_web_when_mobile_channels_absent(
    frontend_di: FrontendDi,
    vapid_keys: dict[str, str],
    unique_id: str,
) -> None:
    _ = frontend_di
    user_id = f"u-{unique_id}"
    web_endpoint = f"https://fcm.googleapis.com/w-{unique_id}"
    apns_endpoint = f"apns:{unique_id}"
    fcm_endpoint = f"fcm:{unique_id}"
    web_push = _RecordingWebPush(vapid_keys)
    install_push_channels(PushChannels(web_push=web_push, apns_push=None, fcm_push=None))
    web_sub = await PushSubscription.upsert_by_endpoint(
        user_id=user_id,
        endpoint=web_endpoint,
        keys={"p256dh": "k", "auth": "a"},
        platform="desktop",
    )
    _ = await PushSubscription.upsert_by_endpoint(
        user_id=user_id,
        endpoint=apns_endpoint,
        keys={"device_token": unique_id},
        platform="ios_native",
    )
    _ = await PushSubscription.upsert_by_endpoint(
        user_id=user_id,
        endpoint=fcm_endpoint,
        keys={"registration_token": unique_id},
        platform="android",
    )
    try:
        assert await deliver_push(user_id, MESSAGE) == PushReport(accepted=1, skipped=2)
        assert web_push.endpoints == [web_sub.endpoint]
        remaining = await PushSubscription.list_by_last_used_at_desc(user_id)
        assert {subscription.endpoint for subscription in remaining} == {
            web_endpoint,
            apns_endpoint,
            fcm_endpoint,
        }
    finally:
        reset_push_channels()
        _ = await PushSubscription.delete_by_user_and_endpoint(user_id, web_endpoint)
        _ = await PushSubscription.delete_by_user_and_endpoint(user_id, apns_endpoint)
        _ = await PushSubscription.delete_by_user_and_endpoint(user_id, fcm_endpoint)


@pytest.mark.asyncio
async def test_deliver_without_channels_keeps_subscription(
    frontend_di: FrontendDi, unique_id: str
) -> None:
    _ = frontend_di
    user_id = f"u-empty-{unique_id}"
    endpoint = f"https://push.example/{unique_id}"
    install_push_channels(PushChannels(web_push=None, apns_push=None, fcm_push=None))
    _ = await PushSubscription.upsert_by_endpoint(
        user_id=user_id,
        endpoint=endpoint,
        keys={"p256dh": "k", "auth": "a"},
        platform="desktop",
    )
    try:
        assert await deliver_push(user_id, MESSAGE) == PushReport()
        remaining = await PushSubscription.list_by_last_used_at_desc(user_id)
        assert [subscription.endpoint for subscription in remaining] == [endpoint]
    finally:
        reset_push_channels()
        _ = await PushSubscription.delete_by_user_and_endpoint(user_id, endpoint)


@pytest.mark.asyncio
async def test_deliver_apns_channel_signs_and_does_not_drop_on_bad_key(
    frontend_di: FrontendDi, unique_id: str
) -> None:
    _ = frontend_di
    user_id = f"u-apns-{unique_id}"
    endpoint = f"apns:{unique_id}"
    install_push_channels(
        PushChannels(
            web_push=None,
            apns_push=ApnsPushService(
                team_id="TEAMID1234",
                key_id="KEYID12345",
                private_key_pem="not-a-key",
                bundle_id="io.example.app",
                use_sandbox=True,
            ),
            fcm_push=None,
        )
    )
    _ = await PushSubscription.upsert_by_endpoint(
        user_id=user_id,
        endpoint=endpoint,
        keys={"device_token": unique_id},
        platform="ios_native",
    )
    try:
        assert await deliver_push(user_id, MESSAGE) == PushReport(failed=1)
        remaining = await PushSubscription.list_by_last_used_at_desc(user_id)
        assert [subscription.endpoint for subscription in remaining] == [endpoint]
    finally:
        reset_push_channels()
        _ = await PushSubscription.delete_by_user_and_endpoint(user_id, endpoint)


@pytest.mark.asyncio
async def test_deliver_web_subscription_is_not_sent_on_apns_only_channel(
    frontend_di: FrontendDi, unique_id: str
) -> None:
    _ = frontend_di
    user_id = f"u-web-skip-{unique_id}"
    endpoint = f"https://push.example/web-{unique_id}"
    install_push_channels(
        PushChannels(
            web_push=None,
            apns_push=ApnsPushService(
                team_id="TEAMID1234",
                key_id="KEYID12345",
                private_key_pem="not-a-key",
                bundle_id="io.example.app",
                use_sandbox=True,
            ),
            fcm_push=None,
        )
    )
    _ = await PushSubscription.upsert_by_endpoint(
        user_id=user_id,
        endpoint=endpoint,
        keys={"p256dh": "k", "auth": "a"},
        platform="desktop",
    )
    try:
        assert await deliver_push(user_id, MESSAGE) == PushReport(skipped=1)
        remaining = await PushSubscription.list_by_last_used_at_desc(user_id)
        assert [subscription.endpoint for subscription in remaining] == [endpoint]
    finally:
        reset_push_channels()
        _ = await PushSubscription.delete_by_user_and_endpoint(user_id, endpoint)


@pytest.mark.asyncio
async def test_retry_skips_successful_devices_and_preserves_invalid_key_subscription(
    frontend_di: FrontendDi, vapid_keys: dict[str, str], unique_id: str,
) -> None:
    """Два прохода группы по одному notify, сбой APNs не дублирует Web Push."""
    web = _RecordingWebPush(vapid_keys)
    ios = ApnsPushService(
        team_id="team", key_id="key", private_key_pem="invalid", bundle_id="io.linnex.app",
        use_sandbox=True,
    )
    user = f"retry-{unique_id}"
    event = PlatformEvent(
        event_id=unique_id, type="notify/test/system_received",
        delivery=EventDelivery(user_ids=[user]),
        payload={"kind": "system", "service": "test", "title": "t", "message": "m"},
    )
    endpoint = f"https://push.example/{unique_id}"
    stale = await PushSubscription.upsert_by_endpoint(
        user, endpoint, {"p256dh": "p", "auth": "a"},
    )
    mobile = await PushSubscription.upsert_by_endpoint(
        user, f"apns:{unique_id}", {"device_token": unique_id},
    )
    install_push_channels(PushChannels(web_push=web, apns_push=ios, fcm_push=None))
    try:
        consumer = PushConsumer(frontend_di.redis_client, frontend_di.authz_service)
        for _ in range(2):
            with pytest.raises(RuntimeError, match="incomplete for 1 subscriptions"):
                await consumer.handle_event(event)
        assert web.endpoints == [endpoint]
        assert {s.endpoint for s in await PushSubscription.list_by_last_used_at_desc(user)} == {
            endpoint, mobile.endpoint,
        }
        refreshed = await PushSubscription.upsert_by_endpoint(user, endpoint, stale.keys)
        assert await stale.delete_if_unchanged() is False
        assert await PushSubscription.delete_by_user_and_id("other", refreshed.push_subscription_id) is False
        assert await PushSubscription.delete_by_user_and_id(user, refreshed.push_subscription_id) is True
    finally:
        reset_push_channels()
        _ = await PushSubscription.delete_by_user_and_endpoint(user, endpoint)
        _ = await PushSubscription.delete_by_user_and_endpoint(user, mobile.endpoint)

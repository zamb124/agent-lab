"""Доставка офлайн-push идёт только в каналы, которые стоят на процессе."""

from typing import override

import pytest

from apps.frontend.di import FrontendDi
from core.push.apns_service import ApnsPushService
from core.push.channels import PushChannels, install_push_channels, reset_push_channels
from core.push.delivery import deliver_offline_push
from core.push.models import PushSubscription
from core.push.service import WebPushService
from core.types import JsonObject


class _RecordingWebPush(WebPushService):
    def __init__(self, vapid_keys: dict[str, str]) -> None:
        super().__init__(
            vapid_private_key=vapid_keys["private_key"],
            vapid_public_key=vapid_keys["public_key"],
            vapid_email=vapid_keys["email"],
        )
        self.endpoints: list[str] = []

    @override
    async def send_to_user(
        self,
        subscriptions: list[PushSubscription],
        title: str,
        message: str,
        url: str | None = None,
        tag: str | None = None,
        priority: str = "normal",
        data: JsonObject | None = None,
    ) -> list[str]:
        del title, message, url, tag, priority, data
        self.endpoints = [subscription.endpoint for subscription in subscriptions]
        return []


@pytest.mark.asyncio
async def test_deliver_offline_push_sends_only_web_when_mobile_channels_absent(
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
        removed = await deliver_offline_push(
            user_id,
            title="t",
            message="m",
            action_url=None,
            tag="system",
            priority="normal",
            data={},
        )
        assert removed == []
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
        removed = await deliver_offline_push(
            user_id,
            title="t",
            message="m",
            action_url=None,
            tag="system",
            priority="normal",
            data={},
        )
        assert removed == []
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
        with pytest.raises(ValueError, match="Unable to load PEM file"):
            _ = await deliver_offline_push(
                user_id,
                title="t",
                message="m",
                action_url=None,
                tag="system",
                priority="normal",
                data={},
            )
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
        removed = await deliver_offline_push(
            user_id,
            title="t",
            message="m",
            action_url=None,
            tag="system",
            priority="normal",
            data={},
        )
        assert removed == []
        remaining = await PushSubscription.list_by_last_used_at_desc(user_id)
        assert [subscription.endpoint for subscription in remaining] == [endpoint]
    finally:
        reset_push_channels()
        _ = await PushSubscription.delete_by_user_and_endpoint(user_id, endpoint)

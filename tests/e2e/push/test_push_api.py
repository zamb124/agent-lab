"""
E2E тесты для Push Notifications API.

РЕАЛЬНЫЕ тесты:
- Запускается frontend сервис на порту 9004
- HTTP запросы идут в реальные endpoints
- Данные реально сохраняются в PostgreSQL

Запуск:
    make test-up
    pytest tests/e2e/push/ -v -m e2e
"""

from secrets import token_hex
from typing import TypedDict

import httpx2
import pytest

from core.push.models import PushSubscription
from core.push.schemas import SubscribeResponse, VapidPublicKeyResponse

FRONTEND_URL = "http://localhost:9004"
pytestmark = [
    pytest.mark.e2e, pytest.mark.usefixtures("frontend_service"),
    pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.real_taskiq,
]


class WebSubscription(TypedDict):
    transport: str
    endpoint: str
    keys: dict[str, str]
    platform: str
    user_agent: str


def _subscription_id(response: httpx2.Response) -> str:
    assert response.status_code == 200
    data = SubscribeResponse.model_validate_json(response.content)
    assert data.success and data.subscription_id
    return data.subscription_id


class TestPushAPIEndpoints:
    def test_get_vapid_public_key(self) -> None:
        with httpx2.Client(base_url=FRONTEND_URL, timeout=30.0, trust_env=False) as client:
            response = client.get("/frontend/api/push/vapid-public-key")
            assert response.status_code == 200
            key = VapidPublicKeyResponse.model_validate_json(response.content)
            assert len(key.publicKey) > 50

    def test_subscribe_requires_auth(self, push_subscription_data: WebSubscription) -> None:
        with httpx2.Client(base_url=FRONTEND_URL, timeout=30.0, trust_env=False) as client:
            payload = {k: v for k, v in push_subscription_data.items() if k != "user_agent"}
            response = client.post("/frontend/api/push/subscribe", json=payload)
            assert response.status_code == 401

    @pytest.mark.parametrize("by_id", [True, False])
    def test_subscribe_and_unsubscribe_cycle(
        self, push_subscription_data: WebSubscription, auth_token_system: str, unique_id: str, by_id: bool,
    ) -> None:
        endpoint = f"{push_subscription_data['endpoint']}_cycle_{unique_id}"
        payload = {
            "transport": push_subscription_data["transport"],
            "endpoint": endpoint,
            "keys": push_subscription_data["keys"],
            "platform": push_subscription_data["platform"],
        }
        headers = {"Authorization": f"Bearer {auth_token_system}", "User-Agent": push_subscription_data["user_agent"]}
        with httpx2.Client(base_url=FRONTEND_URL, headers=headers, timeout=30.0, trust_env=False) as client:
            url = "/frontend/api/push/subscribe"
            subscription_id = _subscription_id(client.post(url, json=payload))
            try:
                assert _subscription_id(client.post(url, json=payload)) == subscription_id
            finally:
                if by_id:
                    removed = client.delete(f"/frontend/api/push/subscriptions/{subscription_id}")
                else:
                    removed = client.delete("/frontend/api/push/unsubscribe", params={"endpoint": endpoint})
                assert removed.status_code == 200 and removed.json() == {"success": True}

    def test_subscribe_multiple_devices(self, auth_token_system: str, unique_id: str) -> None:
        devices = [
            {"endpoint": f"https://fcm.googleapis.com/desktop-{unique_id}", "platform": "desktop"},
            {"endpoint": f"https://web.push.apple.com/ios-{unique_id}", "platform": "ios"},
            {"endpoint": f"https://fcm.googleapis.com/android-{unique_id}", "platform": "android"},
        ]

        with httpx2.Client(base_url=FRONTEND_URL, timeout=30.0, trust_env=False) as client:
            headers = {"Authorization": f"Bearer {auth_token_system}"}
            subscription_ids: list[str] = []
            try:
                for device in devices:
                    response = client.post(
                        "/frontend/api/push/subscribe", headers=headers,
                        json={**device, "transport": "web_vapid", "keys": {"p256dh": "key", "auth": "auth"}},
                    )
                    subscription_ids.append(_subscription_id(response))
                assert len(set(subscription_ids)) == len(devices)
            finally:
                for subscription_id in subscription_ids:
                    removed = client.delete(f"/frontend/api/push/subscriptions/{subscription_id}", headers=headers)
                    assert removed.status_code == 200 and removed.json() == {"success": True}


class TestPushAPIValidation:
    """Тесты валидации входных данных."""

    @pytest.mark.parametrize("presentation", [
        {"image_url": "https://linnex.io/static/banner.png?token=private"},
        {"countdown_until": "2030-01-01T12:30:00"},
        {"url": "https://external.test"},
    ])
    def test_reject_unsafe_preview_before_delivery(
        self, auth_token_system: str, presentation: dict[str, str],
    ) -> None:
        with httpx2.Client(base_url=FRONTEND_URL, timeout=30.0, trust_env=False) as client:
            response = client.post(
                "/frontend/api/push/test-send", json={"presentation": presentation},
                headers={"Authorization": f"Bearer {auth_token_system}"},
            )
            assert response.status_code == 422

    def test_subscribe_missing_keys(self, auth_token_system: str) -> None:
        """Отсутствующие keys должны вернуть 422."""
        with httpx2.Client(base_url=FRONTEND_URL, timeout=30.0, trust_env=False) as client:
            response = client.post(
                "/frontend/api/push/subscribe",
                json={
                    "transport": "web_vapid",
                    "endpoint": "https://fcm.googleapis.com/valid"
                },
                headers={"Authorization": f"Bearer {auth_token_system}"}
            )

            assert response.status_code == 422

    @pytest.mark.asyncio
    @pytest.mark.parametrize("app_id", ["io.linnex.app", "io.linnex.agents.app"])
    async def test_subscribe_ios_apns(
        self, auth_token_system: str, auth_token_system_user2: str, app_id: str,
    ) -> None:
        """Устройство меняет активность и владельца без дубликатов и старых ключей."""
        device = {"device_token": token_hex(32), "app_id": app_id}
        activity = {**device, "activity_token": token_hex(32), "timer_thread": token_hex(32)}
        endpoint = "apns:" + device["device_token"]
        headers = {"Authorization": f"Bearer {auth_token_system}"}
        other = {"Authorization": f"Bearer {auth_token_system_user2}"}
        url = "/frontend/api/push/subscribe"

        async def stored() -> PushSubscription:
            subscription, = await PushSubscription.objects.filter(endpoint=endpoint).all()
            return subscription

        async with httpx2.AsyncClient(base_url=FRONTEND_URL, timeout=30.0, trust_env=False) as client:
            response = await client.post(url, headers=headers, json={"transport": "ios_apns", "keys": device})
            subscription_id = _subscription_id(response)
            remove = f"/frontend/api/push/subscriptions/{subscription_id}"
            owner = headers
            try:
                initial = await stored()
                assert initial.keys == device and initial.push_subscription_id == subscription_id
                for keys in (activity, activity, {**activity, "activity_token": token_hex(32)}, device, activity):
                    response = await client.post(url, headers=headers, json={"transport": "ios_apns", "keys": keys})
                    assert response.status_code == 200
                    assert response.json() == {"success": True, "subscription_id": subscription_id}
                    row = await stored()
                    assert row.keys == keys and row.user_id == initial.user_id
                invalid = {**device, "timer_thread": activity["timer_thread"]}
                response = await client.post(url, headers=headers, json={"transport": "ios_apns", "keys": invalid})
                assert response.status_code == 422 and (await stored()).keys == activity
                response = await client.post(url, headers=other, json={"transport": "ios_apns", "keys": device})
                assert response.status_code == 200
                owner = other
                assert response.json()["subscription_id"] == subscription_id
                denied = await client.delete(remove, headers=headers)
                assert denied.status_code == 200 and denied.json() == {"success": True}
                rebound = await stored()
                assert rebound.user_id != initial.user_id and rebound.keys == device
            finally:
                removed = await client.delete(remove, headers=owner)
                assert removed.status_code == 200 and removed.json() == {"success": True}
            assert await PushSubscription.objects.filter(endpoint=endpoint).count() == 0

    def test_android_subscription_requires_correct_platform_app_id(
        self, auth_token_system: str, unique_id: str,
    ) -> None:
        """Android принимает package из каталога и отклоняет незарегистрированный пакет."""
        token = "device-" + unique_id.replace(".", "-") + "abcdef0123456789"
        headers = {"Authorization": f"Bearer {auth_token_system}"}
        with httpx2.Client(base_url=FRONTEND_URL, headers=headers, timeout=30.0, trust_env=False) as client:
            url = "/frontend/api/push/subscribe"
            response = client.post(url, json={
                "transport": "android_fcm",
                "keys": {"device_token": token, "app_id": "io.test.unknown.app"},
            })
            assert response.status_code == 422
            response = client.post(url, json={
                "transport": "android_fcm",
                "keys": {"device_token": token, "app_id": "io.linnex.agents.app"},
            })
            subscription_id = _subscription_id(response)
            removed = client.delete(f"/frontend/api/push/subscriptions/{subscription_id}")
            assert removed.status_code == 200 and removed.json() == {"success": True}

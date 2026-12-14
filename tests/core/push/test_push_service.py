"""
Интеграционные тесты для Push Notifications.

Тестируют реальную работу с БД через di.
webpush мокается т.к. нет реального FCM сервера.

Запуск:
    make test-up
    pytest tests/core/push/ -v
"""

from unittest.mock import MagicMock, patch

import pytest

from core.push.channels import PushChannels, install_push_channels, reset_push_channels
from core.push.delivery import PushReport, deliver_push
from core.push.message import PushMessage, PushOutcome
from core.push.models import PushSubscription

MESSAGE = PushMessage("evt-1", "Test Title", "Test Message", "/test/path", "normal", "test", "system")


class TestPushSubscriptionModel:
    """
    Тесты модели PushSubscription с реальной PostgreSQL.
    """

    @pytest.mark.asyncio
    async def test_create_subscription(self, unique_id):
        """Создание подписки в реальной БД."""
        user_id = f"user_{unique_id}"
        endpoint = f"https://fcm.googleapis.com/{unique_id}"

        subscription = await PushSubscription.upsert_by_endpoint(
            user_id=user_id,
            endpoint=endpoint,
            keys={"p256dh": "test_key", "auth": "test_auth"},
            platform="desktop",
            user_agent="Test Browser"
        )

        assert subscription is not None
        assert subscription.user_id == user_id
        assert subscription.platform == "desktop"

        # Cleanup
        await PushSubscription.delete_by_user_and_endpoint(user_id, endpoint)

    @pytest.mark.asyncio
    async def test_upsert_updates_existing(self, unique_id):
        """Upsert обновляет существующую подписку."""
        endpoint = f"https://fcm.googleapis.com/upsert-{unique_id}"
        user_id = f"user_{unique_id}"

        # Первое создание
        sub1 = await PushSubscription.upsert_by_endpoint(
            user_id=user_id,
            endpoint=endpoint,
            keys={"p256dh": "key1", "auth": "auth1"},
            platform="ios"
        )

        # Обновление с новыми keys
        sub2 = await PushSubscription.upsert_by_endpoint(
            user_id=user_id,
            endpoint=endpoint,
            keys={"p256dh": "key2", "auth": "auth2"},
            platform="android"
        )

        # Та же строка подписки
        assert sub1.push_subscription_id == sub2.push_subscription_id
        # Platform обновился
        assert sub2.platform == "android"

        # Cleanup
        await PushSubscription.delete_by_user_and_endpoint(user_id, endpoint)

    @pytest.mark.asyncio
    async def test_list_for_user_returns_that_users_rows(self, unique_id):
        """Получение всех подписок пользователя."""
        user_id = f"user_multi_{unique_id}"

        # Создаем 3 подписки
        endpoints = []
        for i in range(3):
            endpoint = f"https://fcm.googleapis.com/multi-{unique_id}-{i}"
            endpoints.append(endpoint)
            await PushSubscription.upsert_by_endpoint(
                user_id=user_id,
                endpoint=endpoint,
                keys={"p256dh": f"key{i}", "auth": f"auth{i}"},
                platform=["desktop", "ios", "android"][i]
            )

        # Получаем все подписки
        subscriptions = await PushSubscription.list_by_last_used_at_desc(user_id)

        assert len(subscriptions) == 3

        platforms = {s.platform for s in subscriptions}
        assert platforms == {"desktop", "ios", "android"}

        # Cleanup
        for endpoint in endpoints:
            await PushSubscription.delete_by_user_and_endpoint(user_id, endpoint)

    @pytest.mark.asyncio
    async def test_delete_subscription(self, unique_id):
        """Удаление подписки."""
        user_id = f"user_delete_{unique_id}"
        endpoint = f"https://fcm.googleapis.com/delete-{unique_id}"

        # Создаем
        await PushSubscription.upsert_by_endpoint(
            user_id=user_id,
            endpoint=endpoint,
            keys={"p256dh": "key", "auth": "auth"},
            platform="desktop"
        )

        # Удаляем
        deleted = await PushSubscription.delete_by_user_and_endpoint(user_id, endpoint)
        assert deleted is True

        # Проверяем что удалено
        subs = await PushSubscription.list_by_last_used_at_desc(user_id)
        assert len(subs) == 0


class TestWebPushService:
    """
    Тесты сервиса отправки push.
    webpush мокается, остальное реальное.
    """

    @pytest.mark.asyncio
    @patch('core.push.service.webpush')
    async def test_send_calls_webpush(self, mock_webpush, vapid_keys):
        """send вызывает pywebpush с правильными параметрами."""
        import json

        from core.push.service import WebPushService

        mock_webpush.return_value = MagicMock(status_code=201)

        service = WebPushService(
            vapid_private_key=vapid_keys["private_key"],
            vapid_public_key=vapid_keys["public_key"],
            vapid_email=vapid_keys["email"]
        )

        # Создаем мок подписки
        subscription = MagicMock(spec=PushSubscription)
        subscription.endpoint = "https://fcm.googleapis.com/test"
        subscription.keys = {"p256dh": "test_p256dh", "auth": "test_auth"}
        subscription.platform = "desktop"

        result = await service.send(subscription, MESSAGE)

        assert result == PushOutcome.ACCEPTED
        mock_webpush.assert_called_once()

        # Проверяем payload
        call_kwargs = mock_webpush.call_args.kwargs
        payload = json.loads(call_kwargs["data"])

        assert payload["title"] == "Test Title"
        assert payload["message"] == "Test Message"
        assert payload["url"] == "/test/path"
        assert payload["tag"] == payload["event_id"] == "evt-1"

    @pytest.mark.asyncio
    @patch('core.push.service.webpush')
    async def test_deliver_push_sends_to_all_devices(
        self,
        mock_webpush,
        test_push_subscriptions_multi_device,
        vapid_keys
    ):
        """deliver_push отправляет на все устройства из БД."""
        from core.push.service import WebPushService

        mock_webpush.return_value = MagicMock(status_code=201)

        user_id, subscriptions = test_push_subscriptions_multi_device

        service = WebPushService(
            vapid_private_key=vapid_keys["private_key"],
            vapid_public_key=vapid_keys["public_key"],
            vapid_email=vapid_keys["email"]
        )

        install_push_channels(PushChannels(web_push=service, apns_push=None, fcm_push=None))
        try:
            report = await deliver_push(user_id, MESSAGE)
            assert mock_webpush.call_count == len(subscriptions) == 3
            assert report == PushReport(accepted=3)
        finally:
            reset_push_channels()

    @pytest.mark.parametrize("status,expected", [
        (404, PushOutcome.EXPIRED), (410, PushOutcome.EXPIRED),
        (429, PushOutcome.FAILED), (500, PushOutcome.FAILED),
    ])
    @pytest.mark.asyncio
    @patch('core.push.service.webpush')
    async def test_only_gone_subscriptions_expire(self, mock_webpush, vapid_keys, status, expected):
        """Временная ошибка оставляет подписку активной."""
        from pywebpush import WebPushException

        from core.push.service import WebPushService

        mock_response = MagicMock()
        mock_response.status_code = status
        mock_response.__bool__.return_value = False
        mock_webpush.side_effect = WebPushException("Gone", response=mock_response)  # pyright: ignore[reportCallIssue]

        service = WebPushService(
            vapid_private_key=vapid_keys["private_key"],
            vapid_public_key=vapid_keys["public_key"],
            vapid_email=vapid_keys["email"]
        )

        subscription = MagicMock(spec=PushSubscription)
        subscription.endpoint = "https://fcm.googleapis.com/expired"
        subscription.keys = {"p256dh": "key", "auth": "auth"}
        subscription.platform = "ios"

        assert await service.send(subscription, MESSAGE) == expected

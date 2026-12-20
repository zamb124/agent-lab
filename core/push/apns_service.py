"""
Отправка уведомлений через Apple Push Notification service (HTTP/2).
"""

from __future__ import annotations

import time
from typing import Literal

import httpx2
import jwt
from jwt import PyJWTError

from core.logging import get_logger
from core.push.message import PushMessage, PushOutcome
from core.push.models import PushSubscription
from core.push.preview import inline_preview
from core.types import JsonObject

logger = get_logger(__name__)

APNS_PROD_HOST = "https://api.push.apple.com"
APNS_SANDBOX_HOST = "https://api.sandbox.push.apple.com"


class ApnsPushService:
    """HTTP/2 клиент APNs с JWT (.p8, ES256)."""

    def __init__(
        self,
        team_id: str,
        key_id: str,
        private_key_pem: str,
        bundle_id: str,
        use_sandbox: bool,
        additional_bundle_ids: tuple[str, ...] = (),
    ) -> None:
        pem = private_key_pem.strip()
        if not team_id or not key_id or not pem or not bundle_id:
            raise ValueError(
                'APNs: apns_team_id, apns_key_id, apns_private_key and apns_bundle_id are required'
            )
        self._team_id: str = team_id
        self._key_id: str = key_id
        self._private_key_pem: str = pem
        self._bundle_id: str = bundle_id
        self._topics: frozenset[str] = frozenset((bundle_id, *additional_bundle_ids))
        self._base_url: str = APNS_SANDBOX_HOST if use_sandbox else APNS_PROD_HOST
        self._jwt_token: str | None = None
        self._jwt_expires_at: float = 0.0
        # HTTP/2 клиент на жизнь сервиса: APNs построен на HTTP/2 с
        # мультиплексированием запросов в одно подключение — один TLS handshake
        # на пакет устройств критичен для пропускной способности push.
        self._http_client: httpx2.AsyncClient | None = None

    def _get_http_client(self) -> httpx2.AsyncClient:
        client = self._http_client
        if client is None:
            client = httpx2.AsyncClient(http2=True, timeout=30.0)
            self._http_client = client
        return client

    async def aclose(self) -> None:
        """Закрывает удерживаемый HTTP/2 клиент."""
        client = self._http_client
        if client is not None:
            await client.aclose()
            self._http_client = None

    def _ensure_jwt(self) -> str:
        now = time.time()
        if self._jwt_token and now < self._jwt_expires_at - 60:
            return self._jwt_token
        headers: dict[str, str] = {"kid": self._key_id, "alg": "ES256"}
        payload: dict[str, str | int] = {"iss": self._team_id, "iat": int(now)}
        try:
            self._jwt_token = jwt.encode(
                payload,
                self._private_key_pem,
                algorithm="ES256",
                headers=headers,
            )
        except PyJWTError as e:
            raise ValueError(f"APNs: failed to sign JWT: {e}") from e
        self._jwt_expires_at = now + 3500
        return self._jwt_token

    def topic_for(self, subscription: PushSubscription) -> str | None:
        topic = subscription.keys.get("app_id", self._bundle_id)
        return topic if topic in self._topics else None

    async def send(self, subscription: PushSubscription, message: PushMessage) -> PushOutcome:
        topic = self.topic_for(subscription)
        if topic is None:
            logger.warning("push.apns.unknown_topic")
            return PushOutcome.SKIPPED
        activity = subscription.keys.get("activity_token")
        if (activity and message.recipient_id == subscription.user_id
                and subscription.keys.get("timer_thread") == message.timer_thread()
                and (payload := message.activity_payload(int(time.time()))) is not None):
            result = await self._post(activity, topic + ".push-type.liveactivity", message, "liveactivity", payload)
            # ActivityKit tokens expire independently. Never delete the device subscription.
            if result != PushOutcome.EXPIRED:
                return result
        token = subscription.endpoint.removeprefix("apns:")
        alert = message.apns_payload()
        if preview := await inline_preview(alert):
            alert["preview_jpeg"] = preview
        return await self._post(token, topic, message, "alert", alert)

    async def _post(
        self, token: str, topic: str, message: PushMessage, kind: Literal["alert", "liveactivity"], payload: JsonObject,
    ) -> PushOutcome:
        bearer = self._ensure_jwt()
        response = await self._get_http_client().post(
            f"{self._base_url}/3/device/{token}",
            headers={
                "authorization": f"bearer {bearer}",
                "apns-topic": topic,
                "apns-expiration": str(int(time.time()) + message.ttl()),
                "apns-collapse-id": message.event_id,
                "apns-push-type": kind,
                "apns-priority": "10" if message.urgent or kind == "liveactivity" else "5",
                "content-type": "application/json",
            },
            json=payload,
        )
        if response.status_code == 200:
            return PushOutcome.ACCEPTED
        if response.status_code == 410:
            return PushOutcome.EXPIRED
        logger.warning("push.apns.failed", status=response.status_code)
        return PushOutcome.FAILED

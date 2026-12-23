"""
Отправка уведомлений через Firebase Cloud Messaging (HTTP v1 API).

Аутентификация — service account .json (ключ из Firebase Console → Project settings →
Service accounts → Generate new private key). JWT (RS256) обменивается на короткий
access_token у oauth2.googleapis.com, токен кешируется.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Literal, NotRequired, Required, TypedDict

import httpx2
import jwt
from jwt import PyJWTError

from core.logging import get_logger
from core.models import StrictBaseModel
from core.push.message import PushMessage, PushOutcome
from core.push.models import PushSubscription
from core.push.preview import inline_preview
from core.types import (
    parse_json_object,
    require_json_array,
    require_json_object,
)

logger = get_logger(__name__)

FCM_HOST = "https://fcm.googleapis.com"
FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


class FcmAccessTokenResponse(StrictBaseModel):
    access_token: str
    expires_in: int
    token_type: str


class FcmNotification(TypedDict):
    title: str
    body: str


class FcmAndroidNotification(TypedDict, total=False):
    sound: Required[Literal["default"]]
    tag: NotRequired[str]
    image: NotRequired[str]


class FcmAndroidConfig(TypedDict):
    priority: Literal["high", "normal"]
    ttl: str
    notification: NotRequired[FcmAndroidNotification]


class FcmMessage(TypedDict, total=False):
    token: Required[str]
    notification: NotRequired[FcmNotification]
    android: Required[FcmAndroidConfig]
    data: Required[dict[str, str]]


class FcmSendRequest(TypedDict):
    message: FcmMessage


class FcmPushService:
    """HTTP v1 клиент FCM с OAuth 2.0 service account JWT."""

    def __init__(
        self,
        project_id: str,
        client_email: str,
        private_key_pem: str,
        token_uri: str,
        client_factory: Callable[[], httpx2.AsyncClient],
    ) -> None:
        if not project_id or not client_email or not private_key_pem or not token_uri:
            raise ValueError(
                'FCM: project_id, client_email, private_key_pem and token_uri are required'
            )
        self._project_id: str = project_id
        self._client_email: str = client_email
        self._private_key_pem: str = private_key_pem
        self._token_uri: str = token_uri
        self._send_url: str = f"{FCM_HOST}/v1/projects/{project_id}/messages:send"
        self._client_factory: Callable[[], httpx2.AsyncClient] = client_factory
        self._token_lock: asyncio.Lock = asyncio.Lock()
        self._access_token: str | None = None
        self._access_token_expires_at: float = 0.0
        # Переиспользуемый async HTTP-клиент: FCM поддерживает keepalive,
        # и для push-нагрузки это критично — иначе на каждый алерт идёт
        # полный TLS-handshake к fcm.googleapis.com.
        self._http_client: httpx2.AsyncClient | None = None

    @property
    def project_id(self) -> str:
        return self._project_id

    def _get_http_client(self) -> httpx2.AsyncClient:
        client = self._http_client
        if client is None:
            client = self._client_factory()
            self._http_client = client
        return client

    async def aclose(self) -> None:
        """Закрывает удерживаемый HTTP-клиент."""
        client = self._http_client
        if client is not None:
            await client.aclose()
            self._http_client = None

    async def check_authorization(self) -> None:
        """Проверить обмен с Google без отправки сообщения или возврата токена."""
        if self._token_uri != "https://oauth2.googleapis.com/token":
            raise ValueError("Unexpected Google token endpoint")
        token = await self._ensure_access_token()
        response = await self._get_http_client().post(
            self._send_url,
            headers={"Authorization": "Bearer " + token},
            json={"validate_only": True, "message": {
                "topic": "linnex-config-check", "data": {"check": "1"},
            }},
        )
        if response.status_code != 200:
            raise PermissionError(f"FCM validation status={response.status_code}")

    async def _ensure_access_token(self) -> str:
        # Only token acquisition is exclusive. Deliveries share the resulting token.
        async with self._token_lock:
            now = time.time()
            if self._access_token and now < self._access_token_expires_at - 60:
                return self._access_token
            return await self._refresh_access_token(now)

    async def _refresh_access_token(self, now: float) -> str:
        iat = int(now)
        exp = iat + 3600
        claims: dict[str, str | int] = {
            "iss": self._client_email,
            "scope": FCM_SCOPE,
            "aud": self._token_uri,
            "iat": iat,
            "exp": exp,
        }
        try:
            assertion = jwt.encode(
                claims,
                self._private_key_pem,
                algorithm="RS256",
            )
        except PyJWTError as e:
            raise ValueError(f"FCM: failed to sign JWT: {e}") from e

        response = await self._get_http_client().post(
            self._token_uri,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        if response.status_code != 200:
            # Не выводим в журналы тело ответа OAuth.
            raise ValueError(f"FCM: failed to obtain access_token status={response.status_code}")
        token_data = FcmAccessTokenResponse.model_validate_json(response.text)
        self._access_token = token_data.access_token
        self._access_token_expires_at = now + token_data.expires_in
        return self._access_token

    @staticmethod
    def payload(subscription: PushSubscription, message: PushMessage) -> FcmMessage:
        android: FcmAndroidConfig = {
            "priority": "high" if message.urgent else "normal",
            "ttl": f"{message.ttl()}s",
        }
        data = message.native_metadata()
        payload: FcmMessage = {
            "token": subscription.endpoint.removeprefix("fcm:"),
            "android": android,
            "data": data,
        }
        if message.presentation and "LinnexRichPush/1" in (subscription.user_agent or "").split():
            # A notification block would bypass our renderer in the background.
            android["priority"] = "high"
            data.update(title=message.title, body=message.message, **message.presentation_fields())
        else:
            payload["notification"] = {"title": message.title, "body": message.message}
            notice: FcmAndroidNotification = {"sound": "default", "tag": message.event_id}
            if message.presentation and message.presentation.image_url:
                notice["image"] = message.presentation.image_url
            android["notification"] = notice
        return payload

    async def send(self, subscription: PushSubscription, message: PushMessage) -> PushOutcome:
        payload = self.payload(subscription, message)
        if preview := await inline_preview(payload["data"]):
            payload["data"]["preview_jpeg"] = preview
        access_token = await self._ensure_access_token()
        response = await self._get_http_client().post(
            self._send_url,
            headers={
                "authorization": f"Bearer {access_token}",
                "content-type": "application/json",
            },
            json=FcmSendRequest(message=payload),
        )
        if response.status_code == 200:
            return PushOutcome.ACCEPTED
        if response.status_code == 404 and _error_status_from_body(response.text) == "UNREGISTERED":
            return PushOutcome.EXPIRED
        logger.warning("push.fcm.failed", status=response.status_code)
        return PushOutcome.FAILED


def _error_status_from_body(body: str) -> str | None:
    parsed = parse_json_object(body, "fcm error response")
    error = require_json_object(parsed["error"], "fcm error response.error")
    details_value = error.get("details")
    if details_value is not None:
        details = require_json_array(details_value, "fcm error response.error.details")
        for detail_value in details:
            detail = require_json_object(detail_value, "fcm error response.error.details[]")
            error_code = detail.get("errorCode")
            if isinstance(error_code, str) and error_code:
                return error_code
    status = error.get("status")
    if isinstance(status, str) and status:
        return status
    return None

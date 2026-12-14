"""
FcmPushService: успешная доставка, истекший токен, серверная ошибка.

Внешние зависимости (oauth2 token endpoint и FCM HTTP v1 send) подменяются
через httpx2.MockTransport — ключ Google не нужен. JWT-подпись считает pyjwt
с тестовым RSA-ключом, сгенерированным на лету.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import httpx2
import pytest
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from core.push.fcm_service import FcmPushService
from core.push.message import PushMessage, PushOutcome
from core.push.models import PushSubscription

MESSAGE = PushMessage("evt-2", "Привет", "Сообщение", "/sync/c/abc", "high", "sync", "sync_new_message")


def _subscription(token: str) -> PushSubscription:
    return PushSubscription(push_subscription_id="id", user_id="u", endpoint="fcm:" + token, keys={"device_token": token})



@pytest.fixture(scope="module")
def rsa_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem.decode("utf-8")


_ORIGINAL_ASYNC_CLIENT = httpx2.AsyncClient


def _make_async_client_factory(handler):
    transport = httpx2.MockTransport(handler)

    def factory(*args, **kwargs):
        kwargs.setdefault("transport", transport)
        return _ORIGINAL_ASYNC_CLIENT(*args, **kwargs)

    return factory


def _build_service(rsa_pem: str) -> FcmPushService:
    return FcmPushService(
        project_id="linnex-app",
        client_email="firebase-adminsdk-x@linnex-app.iam.gserviceaccount.com",
        private_key_pem=rsa_pem,
        token_uri="https://oauth2.googleapis.com/token",
    )


@pytest.mark.asyncio
async def test_send_alert_delivers_via_fcm(rsa_pem):
    calls: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        if "oauth2.googleapis.com" in str(request.url):
            return httpx2.Response(
                200,
                json={"access_token": "ya29.fake", "expires_in": 3600, "token_type": "Bearer"},
            )
        if "fcm.googleapis.com" in str(request.url):
            assert request.headers.get("authorization") == "Bearer ya29.fake"
            payload = json.loads(request.content)
            assert payload["message"]["token"] == "fake-token-aaaaaaaaaaaaaaaaaa"
            assert payload["message"]["notification"]["title"] == "Привет"
            assert payload["message"]["data"] == MESSAGE.metadata()
            assert payload["message"]["android"]["notification"] == {"tag": "evt-2", "sound": "default"}
            return httpx2.Response(200, json={"name": "projects/linnex-app/messages/123"})
        raise AssertionError(f"unexpected url {request.url}")

    service = _build_service(rsa_pem)
    with patch("core.push.fcm_service.httpx2.AsyncClient", _make_async_client_factory(handler)):
        result = await service.send(_subscription("fake-token-aaaaaaaaaaaaaaaaaa"), MESSAGE)
    assert result == PushOutcome.ACCEPTED
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_send_alert_drops_unregistered_token(rsa_pem):
    def handler(request: httpx2.Request) -> httpx2.Response:
        if "oauth2.googleapis.com" in str(request.url):
            return httpx2.Response(
                200,
                json={"access_token": "ya29.fake", "expires_in": 3600, "token_type": "Bearer"},
            )
        return httpx2.Response(
            404,
            json={
                "error": {
                    "code": 404,
                    "status": "NOT_FOUND",
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError",
                            "errorCode": "UNREGISTERED",
                        }
                    ],
                }
            },
        )

    service = _build_service(rsa_pem)
    with patch("core.push.fcm_service.httpx2.AsyncClient", _make_async_client_factory(handler)):
        result = await service.send(_subscription("dead-token-aaaaaaaaaaaaaaaaaa"), MESSAGE)
    assert result == PushOutcome.EXPIRED


@pytest.mark.asyncio
@pytest.mark.parametrize("code,status", [(500, "INTERNAL"), (400, "INVALID_ARGUMENT"), (404, "NOT_FOUND")])
async def test_send_alert_keeps_subscription_on_server_error(rsa_pem, code, status):
    def handler(request: httpx2.Request) -> httpx2.Response:
        if "oauth2.googleapis.com" in str(request.url):
            return httpx2.Response(
                200,
                json={"access_token": "ya29.fake", "expires_in": 3600, "token_type": "Bearer"},
            )
        return httpx2.Response(code, json={"error": {"code": code, "status": status}})

    service = _build_service(rsa_pem)
    with patch("core.push.fcm_service.httpx2.AsyncClient", _make_async_client_factory(handler)):
        result = await service.send(_subscription("another-token-aaaaaaaaaaaaaaaaaa"), MESSAGE)
    assert result == PushOutcome.FAILED

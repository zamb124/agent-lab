"""
FcmPushService: успешная доставка, истекший токен, серверная ошибка.

Внешние зависимости (oauth2 token endpoint и FCM HTTP v1 send) подменяются
через httpx2.MockTransport — ключ Google не нужен. JWT-подпись считает pyjwt
с тестовым RSA-ключом, сгенерированным на лету.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field

import httpx2
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import TypeAdapter

from core.push.fcm_service import FcmPushService, FcmSendRequest
from core.push.message import PushMessage, PushOutcome
from core.push.models import PushSubscription
from core.types import parse_json_object

_SEND = TypeAdapter(FcmSendRequest)
MESSAGE = PushMessage("evt-2", "Привет", "Сообщение", "/sync/c/abc", "high", "sync", "sync_new_message")


def _subscription(token: str) -> PushSubscription:
    return PushSubscription(push_subscription_id="id", user_id="u", endpoint="fcm:" + token, keys={"device_token": token})


@pytest.fixture(scope="module")
def rsa_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem.decode("utf-8")


@dataclass
class FcmExchange:
    response: httpx2.Response
    deliveries: list[httpx2.Request] = field(default_factory=list)
    authorizations: int = 0
    simultaneous: asyncio.Barrier | None = None

    async def request(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "oauth2.googleapis.com":
            self.authorizations += 1
            # Let all concurrent callers reach the cold token cache.
            await asyncio.sleep(0)
            return httpx2.Response(
                200, json={"access_token": "ya29.fake", "expires_in": 3600, "token_type": "Bearer"},
            )
        assert request.url.host == "fcm.googleapis.com"
        assert request.headers["authorization"] == "Bearer ya29.fake"
        self.deliveries.append(request)
        if self.simultaneous is not None:
            _ = await self.simultaneous.wait()
        return httpx2.Response(self.response.status_code, content=self.response.content)


@asynccontextmanager
async def _service(rsa_pem: str, exchange: FcmExchange) -> AsyncGenerator[FcmPushService]:
    service = FcmPushService(
        project_id="linnex-app",
        client_email="firebase-adminsdk-x@linnex-app.iam.gserviceaccount.com",
        private_key_pem=rsa_pem,
        token_uri="https://oauth2.googleapis.com/token",
        transport=httpx2.MockTransport(exchange.request),
    )
    async with aclosing(service):
        yield service


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 401, 403, 429])
async def test_check_authorization_validates_once_without_delivery(rsa_pem: str, status: int) -> None:
    exchange = FcmExchange(httpx2.Response(status))
    async with _service(rsa_pem, exchange) as service:
        if status == 200:
            await service.check_authorization()
        else:
            with pytest.raises(PermissionError, match=f"^FCM validation status={status}$"):
                await service.check_authorization()
    assert exchange.authorizations == 1
    request, = exchange.deliveries
    assert request.method == "POST"
    assert request.url.path == "/v1/projects/linnex-app/messages:send"
    assert parse_json_object(request.content) == {
        "validate_only": True, "message": {"topic": "linnex-config-check", "data": {"check": "1"}},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 3])
async def test_send_alert_delivers_via_fcm(rsa_pem: str, count: int) -> None:
    exchange = FcmExchange(
        httpx2.Response(200, json={"name": "projects/linnex-app/messages/123"}),
        simultaneous=asyncio.Barrier(count),
    )
    tokens = ["fake-token-aaaaaaaaaaaaaaaaaa", "second-token-aaaaaaaaaaaaaaaaaa", "third-token-aaaaaaaaaaaaaaaaaa"][:count]
    async with _service(rsa_pem, exchange) as service, asyncio.timeout(5):
        results = await asyncio.gather(*(service.send(_subscription(token), MESSAGE) for token in tokens))
    assert results == [PushOutcome.ACCEPTED] * count
    assert exchange.authorizations == 1
    messages = [_SEND.validate_json(request.content, strict=True)["message"] for request in exchange.deliveries]
    assert sorted(message["token"] for message in messages) == tokens
    for message in messages:
        assert message.get("notification") == {"title": "Привет", "body": "Сообщение"}
        assert message["data"] == MESSAGE.metadata()
        assert message["android"].get("notification") == {"tag": "evt-2", "sound": "default"}


@pytest.mark.asyncio
async def test_send_alert_drops_unregistered_token(rsa_pem: str) -> None:
    exchange = FcmExchange(httpx2.Response(404, json={"error": {
        "code": 404, "status": "NOT_FOUND",
        "details": [{"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": "UNREGISTERED"}],
    }}))
    async with _service(rsa_pem, exchange) as service:
        result = await service.send(_subscription("dead-token-aaaaaaaaaaaaaaaaaa"), MESSAGE)
    assert result == PushOutcome.EXPIRED


@pytest.mark.asyncio
@pytest.mark.parametrize("code,status", [(500, "INTERNAL"), (400, "INVALID_ARGUMENT"), (404, "NOT_FOUND")])
async def test_send_alert_keeps_subscription_on_server_error(rsa_pem: str, code: int, status: str) -> None:
    exchange = FcmExchange(httpx2.Response(code, json={"error": {"code": code, "status": status}}))
    async with _service(rsa_pem, exchange) as service:
        result = await service.send(_subscription("another-token-aaaaaaaaaaaaaaaaaa"), MESSAGE)
    assert result == PushOutcome.FAILED

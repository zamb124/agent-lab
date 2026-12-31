"""
Webhook для приёма уведомлений от Т-Банка (JSON NotificationPayment).

Два эквивалентных пути (см. `apps/frontend/main.py`):

- `https://<host>/api/v1/payments/webhook/<provider_name>`
- `https://<host>/frontend/api/v1/payments/webhook/<provider_name>`

Т-Банк отправляет POST application/json и ожидает HTTP 200 с телом `OK`.
При неверной подписи возвращаем OK без записи. Подписанное событие с неизвестным
заказом сохраняем для повторной сверки до ответа банку.
"""

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse

from apps.frontend.di import Di
from core.clients.payment import PaymentProviderFactory
from core.logging import get_logger
from core.types import parse_json_object
from core.websocket import WsCommandError

logger = get_logger(__name__)
router = APIRouter(prefix="/api/v1/payments", tags=["payments-webhook"])


@router.post("/webhook/{provider_name}")
async def payment_webhook(
    provider_name: str,
    di: Di,
    request: Request,
) -> PlainTextResponse:
    try:
        raw_body = parse_json_object(await request.body(), "Tinkoff webhook")
    except ValueError as exc:
        raise WsCommandError(
            "ws_invalid_payload",
            "Tinkoff webhook must be a JSON object",
            error_code="ws_invalid_payload",
        ) from exc
    provider = PaymentProviderFactory.get_provider(provider_name)
    if not provider:
        logger.error("payments.webhook_provider_missing")
        raise WsCommandError(
            "not_found",
            f"Provider {provider_name} not found",
            error_code="not_found",
        )

    accepted = await di.payment_service.process_webhook(provider, raw_body)
    if accepted:
        logger.info("payments.webhook_received", provider=provider_name)
    else:
        logger.warning("payments.webhook_invalid", provider=provider_name)
    return PlainTextResponse("OK")

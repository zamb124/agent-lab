"""Test acquiring terminal and signed callback fixtures."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi import Response as HttpResponse
from fastapi.responses import JSONResponse
from httpx2 import AsyncClient, Response

from core.clients.payment.factory import PaymentProviderFactory
from core.clients.payment.tinkoff_provider import TinkoffProvider
from core.clients.payment.tinkoff_token import compute_tinkoff_token, rubles_to_kopecks
from core.config import get_settings
from core.models.identity_models import Company
from core.models.payment_models import PaymentProviderType
from core.models.payment_transaction import PaymentTransaction
from core.payments.service import generate_payment_transaction_id
from core.types import JsonObject, parse_json_object
from core.utils.time import utcnow


def require_configured_provider() -> TinkoffProvider:
    if not PaymentProviderFactory.get_available_providers():
        PaymentProviderFactory.initialize(get_settings().payment_providers)
    provider = PaymentProviderFactory.get_default_provider()
    if provider is None:
        pytest.skip("платёжный провайдер Tinkoff не сконфигурирован")
    return provider


async def signed_event(
    client: AsyncClient,
    transaction: PaymentTransaction,
    status: str,
    *,
    amount: int | None = None,
    extra: JsonObject | None = None,
) -> Response:
    """Deliver a real signed HTTP notification to the test application."""
    bank = require_configured_provider()
    payload: JsonObject = {
        "TerminalKey": bank.config.terminal_key,
        "OrderId": transaction.transaction_id,
        "PaymentId": transaction.external_payment_id,
        "Success": True,
        "Status": status,
        "ErrorCode": "0",
        "Amount": rubles_to_kopecks(transaction.amount) if amount is None else amount,
        **(extra or {}),
    }
    payload["Token"] = compute_tinkoff_token(payload, bank.config.password)
    return await client.post(
        "/frontend/api/v1/payments/webhook/" + bank.registry_name, json=payload
    )


_DEFAULT_AMOUNT = Decimal(100)


async def pending_card(
    company: Company,
    *,
    hours: int = 0,
    bank_id: str | None = None,
    receipt_terms: bool = False,
    amount: Decimal = _DEFAULT_AMOUNT,
) -> PaymentTransaction:
    bank = require_configured_provider()
    assert company.owner_user_id
    metadata: JsonObject = {"provider": bank.registry_name}
    if receipt_terms:
        metadata["order_id"] = f"order:{uuid4().hex}"
    return await PaymentTransaction.reserve(
        PaymentTransaction(
            transaction_id=generate_payment_transaction_id(company.company_id),
            company_id=company.company_id,
            user_id=company.owner_user_id,
            amount=amount,
            payment_provider=PaymentProviderType.TINKOFF,
            external_payment_id=bank_id or str(uuid4().int % 10**14),
            created_at=utcnow() - timedelta(hours=hours),
            metadata=metadata,
        )
    )


class AcquiringTerminal:
    """Loopback bank verifies the actual provider client's signed wire requests."""

    def __init__(self, provider: TinkoffProvider) -> None:
        self.provider: TinkoffProvider = provider
        self.calls: list[str] = []
        self.errors: list[Exception] = []
        self.reply: Callable[[TinkoffProvider, str, JsonObject], Awaitable[JsonObject]] | None = None
        self.app: FastAPI = FastAPI()
        self.app.add_api_route("/{method}", self.receive, methods=["POST"])

    async def receive(self, method: str, request: Request) -> HttpResponse:
        self.calls.append(method)
        try:
            payload = parse_json_object(await request.body())
            config = self.provider.config
            assert payload["TerminalKey"] == config.terminal_key
            assert payload["Token"] == compute_tinkoff_token(payload, config.password)
            assert self.reply is not None, f"Unexpected request to {method}"
            return JSONResponse(await self.reply(self.provider, method, payload))
        except TimeoutError:
            return HttpResponse(status_code=504)
        except Exception as exc:
            self.errors.append(exc)
            return HttpResponse(status_code=500)

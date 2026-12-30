"""Фикстуры и хелперы живой DEMO-сюиты Т-Банка (без моков HTTP)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
import pytest_asyncio
from httpx2 import AsyncClient
from playwright.async_api import Locator, Page

from core.clients.payment.base_provider import PaymentRequest
from core.clients.payment.factory import PaymentProviderFactory
from core.clients.payment.tinkoff_provider import (
    TINKOFF_CONFIRMED,
    TINKOFF_FAILED_STATUSES,
    TINKOFF_REFUNDED_STATUSES,
    TinkoffProvider,
)
from core.clients.payment.tinkoff_token import compute_tinkoff_token
from core.config import get_settings
from core.models.identity_models import Company, User
from core.models.payment_models import CreatePaymentResponse, PaymentSyncStats, ReceiptTerms
from core.payments.sync_service import PaymentSyncService
from core.short_links.service import require_platform_public_base_url
from core.types import JsonObject
from core.utils.tokens import get_token_service
from tests.fixtures.agreements import allow_test_checkout, checkout_request, workspace_request
from tests.fixtures.chromium import Browsers

TINKOFF_LIVE_AMOUNT = 100.0
TEST_RECEIPT = ReceiptTerms(name="Пополнение баланса", method="full_prepayment", subject="service", tax="none")
DEMO_CARD_SUCCESS = "4300000000000777"
DEMO_CARD_REJECTED = "5000000000000009"
DEMO_CARD_RECEIPT = "4000000000000101"
DEMO_CARD_CANCEL = "5000000000000108"
DEMO_EXPIRY = "12/30"
DEMO_CVV = "111"
_PLACEHOLDER_PREFIX = "YOUR_"
_CARD_NUMBER_SELECTOR = (
    '[automation-id="tui-input-card-group__card"], '
    'input[autocomplete="cc-number"], input[name="cardNumber"], input[name="pan"], '
    'input[name="CardNumber"], input#pan, input#cardNumber'
)
_EXPIRY_SELECTOR = (
    '[automation-id="tui-input-card-group__expire"], input[name="ccexpiryyear"], '
    'input[autocomplete="cc-exp"], input[name="expDate"], input[name="expiry"], '
    'input[name="ExpDate"], input#expDate, input#expiry'
)
_CVV_SELECTOR = (
    '[automation-id="tui-input-card-group__cvc"], '
    'input[autocomplete="cc-csc"], input[name="cvv"], input[name="cvc"], '
    'input[name="CVV"], input#cvv, input#cvc'
)
_POLL_INTERVAL_SEC = 1.5
_GET_STATE_TIMEOUT_SEC = 90.0
_FORM_GOTO_TIMEOUT_MS = 60_000
_FORM_PAID_TIMEOUT_SEC = 90.0


@dataclass(frozen=True, slots=True)
class TinkoffLiveCompany:
    company_id: str
    user_id: str
    email: str
    token: str


def tinkoff_notification_url(provider: TinkoffProvider) -> str:
    public_base = require_platform_public_base_url()
    return f"{public_base}/api/v1/payments/webhook/{provider.registry_name}"


def require_tinkoff_live_provider() -> TinkoffProvider:
    if not PaymentProviderFactory.get_available_providers():
        PaymentProviderFactory.initialize(get_settings().payment_providers)
    provider = PaymentProviderFactory.get_default_provider()
    if provider is None:
        pytest.skip("платёжный провайдер Tinkoff не сконфигурирован")
    terminal_key = provider.config.terminal_key.strip()
    password = provider.config.password.strip()
    if terminal_key.startswith(_PLACEHOLDER_PREFIX) or password.startswith(_PLACEHOLDER_PREFIX):
        pytest.skip("Tinkoff DEMO credentials are placeholders")
    if "DEMO" not in terminal_key:
        pytest.fail(f"Tinkoff live terminal_key must contain DEMO, got {terminal_key!r}")
    if not provider.config.receipt_enabled:
        pytest.fail("Tinkoff live suite requires receipt_enabled=true for Receipt / Test 7")
    return provider


def make_tinkoff_payment_request(
    *,
    transaction_id: str,
    amount: float,
    customer_email: str | None,
    provider: TinkoffProvider,
) -> PaymentRequest:
    if transaction_id.strip() == "":
        raise ValueError("transaction_id is required")
    company_id = transaction_id.split(":", 1)[0]
    return PaymentRequest(
        receipt=TEST_RECEIPT,
        amount=amount,
        company_id=company_id,
        user_id="tinkoff-live",
        transaction_id=transaction_id,
        success_url="https://example.com/billing?payment=success",
        fail_url="https://example.com/billing?payment=fail",
        notification_url=tinkoff_notification_url(provider),
        customer_email=customer_email,
        language="ru",
    )


def signed_tinkoff_notification(
    provider: TinkoffProvider,
    *,
    order_id: str,
    payment_id: str,
    amount_kopecks: int,
    status: str,
    token: str | None = None,
) -> JsonObject:
    payload: JsonObject = {
        "TerminalKey": provider.config.terminal_key,
        "OrderId": order_id,
        "Success": True,
        "Status": status,
        "PaymentId": payment_id,
        "ErrorCode": "0",
        "Amount": amount_kopecks,
    }
    if token is None:
        payload["Token"] = compute_tinkoff_token(payload, provider.config.password)
    else:
        payload["Token"] = token
    return payload


async def poll_bank_status(
    provider: TinkoffProvider,
    payment_id: str,
    *,
    wanted: frozenset[str],
    timeout_sec: float = _GET_STATE_TIMEOUT_SEC,
) -> str:
    clean_payment_id = payment_id.strip()
    if clean_payment_id == "":
        raise ValueError("payment_id is required")
    if not wanted:
        raise ValueError("wanted statuses must not be empty")

    async def _loop() -> str:
        while True:
            status = await provider.check_payment_status(clean_payment_id)
            if status in wanted:
                return status
            await asyncio.sleep(_POLL_INTERVAL_SEC)

    return await asyncio.wait_for(_loop(), timeout=timeout_sec)


async def create_billing_topup(
    frontend_client: AsyncClient,
    token: str,
    amount: float = TINKOFF_LIVE_AMOUNT,
) -> CreatePaymentResponse:
    if token.strip() == "":
        raise ValueError("token is required")
    headers = {"Authorization": f"Bearer {token}"}
    command = await checkout_request(frontend_client, headers, amount, "card")
    response = await frontend_client.post("/frontend/api/billing/topup", headers=headers, json=command)
    if response.status_code != 200:
        raise AssertionError(
            f"topup failed: status={response.status_code} body={response.text}"
        )
    return CreatePaymentResponse.model_validate(response.json())


async def require_external_payment_id(
    frontend_di,
    transaction_id: str,
) -> str:
    transaction = await frontend_di.payment_service.get_transaction(transaction_id)
    if transaction is None:
        raise AssertionError(f"transaction not found: {transaction_id}")
    if transaction.external_payment_id is None or transaction.external_payment_id.strip() == "":
        raise AssertionError(f"transaction missing external_payment_id: {transaction_id}")
    return transaction.external_payment_id


async def sync_company_payments(
    frontend_di,
    company_id: str,
) -> PaymentSyncStats:
    sync_service = PaymentSyncService(
        frontend_di.payment_service,
        get_settings().payment_providers,
    )
    return await sync_service.sync_pending_transactions(company_id)


async def resolve_tinkoff_form_locator(page: Page, selector: str) -> Locator:
    async def _find() -> Locator | None:
        page_locator = page.locator(selector)
        if await page_locator.count() > 0:
            return page_locator.first
        iframe_count = await page.locator("iframe").count()
        for index in range(iframe_count):
            frame_locator = page.frame_locator("iframe").nth(index).locator(selector)
            if await frame_locator.count() > 0:
                return frame_locator.first
        return None

    async def _loop() -> Locator:
        while True:
            found = await _find()
            if found is not None:
                return found
            await asyncio.sleep(0.3)

    try:
        return await asyncio.wait_for(_loop(), timeout=25)
    except TimeoutError as exc:
        body = await page.inner_text("body")
        raise AssertionError(
            "Tinkoff payment form field not found: "
            + f"selector={selector!r} url={page.url} text={body[:1500]}"
        ) from exc


async def current_status_after_wait(
    provider: TinkoffProvider,
    payment_id: str,
    *,
    timeout_sec: float,
) -> str:
    terminal = frozenset({TINKOFF_CONFIRMED}) | TINKOFF_FAILED_STATUSES | TINKOFF_REFUNDED_STATUSES

    async def _loop() -> str:
        while True:
            status = await provider.check_payment_status(payment_id)
            if status in terminal:
                return status
            await asyncio.sleep(_POLL_INTERVAL_SEC)

    try:
        return await asyncio.wait_for(_loop(), timeout=timeout_sec)
    except TimeoutError:
        return await provider.check_payment_status(payment_id)


async def open_tinkoff_payment_form(page: Page, payment_url: str) -> None:
    if payment_url.strip() == "":
        raise ValueError("payment_url is required")
    await page.goto(payment_url, wait_until="load", timeout=_FORM_GOTO_TIMEOUT_MS)
    await page.wait_for_selector("input, button, iframe", timeout=30_000)


async def _type_tinkoff_field(field: Locator, value: str) -> None:
    # TUI card-group после PAN сдвигает CVC поверх expiry — click перехватывается.
    await field.focus()
    await field.fill("")
    await field.press_sequentially(value, delay=40)


async def fill_tinkoff_card(
    page: Page,
    *,
    pan: str,
    expiry: str,
    cvv: str,
) -> None:
    if pan.strip() == "" or expiry.strip() == "" or cvv.strip() == "":
        raise ValueError("pan, expiry and cvv are required")
    card_number = await resolve_tinkoff_form_locator(page, _CARD_NUMBER_SELECTOR)
    await _type_tinkoff_field(card_number, pan)
    expiry_field = await resolve_tinkoff_form_locator(page, _EXPIRY_SELECTOR)
    await _type_tinkoff_field(expiry_field, expiry)
    cvv_field = await resolve_tinkoff_form_locator(page, _CVV_SELECTOR)
    await _type_tinkoff_field(cvv_field, cvv)


async def submit_tinkoff_payment_form(page: Page) -> None:
    pay_button = page.get_by_role("button", name=re.compile(r"Оплатить|Pay"))
    if await pay_button.count() == 0:
        iframe_count = await page.locator("iframe").count()
        for index in range(iframe_count):
            frame_button = page.frame_locator("iframe").nth(index).get_by_role(
                "button", name=re.compile(r"Оплатить|Pay")
            )
            if await frame_button.count() > 0:
                await frame_button.first.click()
                return
        body = await page.inner_text("body")
        raise AssertionError(
            "Tinkoff pay button not found. "
            + f"url={page.url} text={body[:1500]}"
        )
    await pay_button.first.click()


async def wait_tinkoff_form_paid(
    page: Page,
    provider: TinkoffProvider,
    payment_id: str,
) -> None:
    clean_payment_id = payment_id.strip()
    if clean_payment_id == "":
        raise ValueError("payment_id is required")

    async def _loop() -> None:
        while True:
            if "payment=fail" in page.url:
                body = await page.inner_text("body")
                raise AssertionError(
                    "Tinkoff payment form redirected to FailURL. "
                    + f"url={page.url} text={body[:1500]}"
                )
            if "payment=success" in page.url:
                return
            paid = page.get_by_text("Оплачено")
            if await paid.count() > 0:
                return
            status = await provider.check_payment_status(clean_payment_id)
            if status == TINKOFF_CONFIRMED:
                return
            if status in TINKOFF_FAILED_STATUSES | TINKOFF_REFUNDED_STATUSES:
                body = await page.inner_text("body")
                raise AssertionError(
                    f"Tinkoff payment ended with {status}. "
                    + f"url={page.url} text={body[:1500]}"
                )
            await asyncio.sleep(_POLL_INTERVAL_SEC)

    try:
        await asyncio.wait_for(_loop(), timeout=_FORM_PAID_TIMEOUT_SEC)
    except TimeoutError as exc:
        status = await provider.check_payment_status(clean_payment_id)
        body = await page.inner_text("body")
        raise AssertionError(
            "Tinkoff payment was not CONFIRMED. "
            + f"status={status} url={page.url} text={body[:1500]}"
        ) from exc


async def pay_tinkoff_demo_card(
    page: Page,
    payment_url: str,
    *,
    pan: str,
    provider: TinkoffProvider,
    payment_id: str,
    expiry: str = DEMO_EXPIRY,
    cvv: str = DEMO_CVV,
) -> None:
    await open_tinkoff_payment_form(page, payment_url)
    await fill_tinkoff_card(page, pan=pan, expiry=expiry, cvv=cvv)
    await submit_tinkoff_payment_form(page)
    await wait_tinkoff_form_paid(page, provider, payment_id)


@pytest.fixture
def tinkoff_live_provider(frontend_di) -> TinkoffProvider:
    _ = frontend_di
    return require_tinkoff_live_provider()


@pytest.fixture
def tinkoff_wrong_password_provider(tinkoff_live_provider: TinkoffProvider) -> TinkoffProvider:
    config = tinkoff_live_provider.config.model_copy(
        update={"password": "definitely-wrong-tinkoff-password"}
    )
    return TinkoffProvider(config)


@pytest.fixture
def tinkoff_unreachable_provider(tinkoff_live_provider: TinkoffProvider) -> TinkoffProvider:
    config = tinkoff_live_provider.config.model_copy(
        update={"api_url": "https://tinkoff-live-test.invalid/v2"}
    )
    return TinkoffProvider(config)


@pytest_asyncio.fixture
async def tinkoff_pay_company(
    frontend_client: AsyncClient, auth_headers: dict[str, str], tinkoff_live_provider: TinkoffProvider,
    unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> TinkoffLiveCompany:
    assert "DEMO" in tinkoff_live_provider.config.terminal_key
    _ = allow_test_checkout(monkeypatch, "linnex.io", personal_card=TEST_RECEIPT)
    slug = f"tf-{unique_id}"[:46]
    request = await workspace_request(frontend_client, auth_headers, "Test checkout", slug)
    response = await frontend_client.post("/frontend/api/companies", headers=auth_headers, json=request)
    assert response.status_code == 200, response.text
    company = await Company.by_subdomain(slug)
    assert company and company.owner_user_id
    company_id, user_id = company.company_id, company.owner_user_id
    # Assertions for the bank suite measure only the funds credited by the acquiring provider.
    company.balance = 0.0
    _ = await company.save(update_fields=["balance"])
    user = await User.get(user_id)
    assert user and user.emails
    email = user.emails[0]
    token = get_token_service().create_token(user_id, company_id=company_id, roles=["owner"])
    return TinkoffLiveCompany(
        company_id=company_id,
        user_id=user_id,
        email=email,
        token=token,
    )


@pytest_asyncio.fixture
async def tinkoff_payment_page(browsers: Browsers) -> AsyncIterator[Page]:
    browser = await browsers.get("chromium-no-media")
    # Chromium не содержит НУЦ Минцифры; extra server-CA в Playwright нет
    context = await browser.new_context(ignore_https_errors=True)
    try:
        yield await context.new_page()
    finally:
        await context.close()

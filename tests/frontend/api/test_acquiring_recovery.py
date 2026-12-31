"""Card settlement under disconnects, out-of-order events and concurrent delivery."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import uuid4

import pytest
from httpx2 import AsyncClient
from oxyde import atomic

from apps.frontend.di import FrontendDi
from core.clients.payment.tinkoff_provider import TinkoffProvider
from core.config import get_settings
from core.models.identity_models import Company
from core.models.payment_models import PaymentStatus, PaymentSyncOperation
from core.models.payment_transaction import PaymentTransaction
from core.payments.sync_service import PaymentSyncService
from core.types import JsonObject
from tests.fixtures.agreements import business_workspace, checkout_request
from tests.fixtures.payments import pending_card, require_configured_provider, signed_event

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def account(system_user_id: str, unique_id: str) -> AsyncIterator[Company]:
    company = Company(
        company_id=f"pay_{unique_id}", owner_user_id=system_user_id, name="Тест", balance=50.0
    )
    await Company.set(company)
    try:
        yield company
    finally:
        await PaymentTransaction.delete_for_company(company.company_id)
        await Company.delete_by_id(company.company_id)


async def balance(company: Company) -> float:
    current = await Company.get(company.company_id)
    assert current
    return current.balance


def check_response(t: PaymentTransaction, status: str = "CONFIRMED") -> JsonObject:
    return {
        "Success": True,
        "ErrorCode": "0",
        "OrderId": t.transaction_id,
        "TerminalKey": require_configured_provider().config.terminal_key,
        "Payments": [
            {
                "Status": status,
                "PaymentId": t.external_payment_id,
                "Amount": 10000,
                "Success": True,
            },
        ],
    }


async def test_http_parallel_and_reverse_order(
    account: Company, frontend_client: AsyncClient
) -> None:
    t = await pending_card(account)
    responses = await asyncio.gather(
        *(signed_event(frontend_client, t, "CONFIRMED") for _ in range(12))
    )
    assert all(r.status_code == 200 and r.text == "OK" for r in responses)
    assert (await signed_event(frontend_client, t, "AUTHORIZED")).text == "OK"
    assert await balance(account) == 150
    for status in ("REFUNDED", "REFUNDED", "CONFIRMED"):
        assert (await signed_event(frontend_client, t, status)).text == "OK"
    second = await pending_card(account)
    for status in ("REFUNDED", "CONFIRMED"):
        assert (await signed_event(frontend_client, second, status)).text == "OK"
    assert await balance(account) == 50


async def test_rollback_replay_and_same_bank_id(account: Company, frontend_di: FrontendDi) -> None:
    service = frontend_di.payment_service
    t = await pending_card(account)
    op = PaymentSyncOperation(
        transaction_id=t.transaction_id,
        operation_id=t.external_payment_id,
        amount=100,
        status=PaymentStatus.SUCCESS,
    )
    with pytest.raises(ConnectionResetError):
        async with atomic(using="shared"):
            assert await service.apply_sync_operation(t, op)
            raise ConnectionResetError
    current = await service.get_transaction(t.transaction_id)
    assert current and current.status == PaymentStatus.PENDING and not current.balance_applied
    assert await balance(account) == 50
    assert await service.apply_sync_operation(current, op)
    duplicate = await pending_card(account, bank_id=t.external_payment_id)
    with pytest.raises(ValueError, match="already linked"):
        await service.apply_sync_operation(
            duplicate, op.model_copy(update={"transaction_id": duplicate.transaction_id})
        )
    assert await balance(account) == 150


@pytest.mark.parametrize(
    "reason",
    ["error", "authorized", "empty", "wrong_sum", "other_order", "other_terminal", "timeout"],
)
async def test_delayed_confirmation(
    account: Company,
    frontend_di: FrontendDi,
    frontend_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
) -> None:
    t = await pending_card(account, hours=25)

    async def lookup(self: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
        assert method == "CheckOrder" and fields["OrderId"] == t.transaction_id
        if reason == "timeout":
            raise TimeoutError
        data = check_response(t, "AUTHORIZED" if reason == "authorized" else "CONFIRMED")
        if reason == "error":
            data.update(Success=False, ErrorCode="9999")
        if reason == "empty":
            data["Payments"] = []
        if reason == "wrong_sum":
            data["Payments"] = [
                {"Status": "CONFIRMED", "Amount": 1, "PaymentId": t.external_payment_id}
            ]
        if reason == "other_order":
            data["OrderId"] = "other"
        if reason == "other_terminal":
            data["TerminalKey"] = "other"
        return data

    monkeypatch.setattr(TinkoffProvider, "_post_json", lookup)
    sync = PaymentSyncService(frontend_di.payment_service, get_settings().payment_providers)
    stats = await sync.sync_pending_transactions(account.company_id)
    assert stats.checked == 1 and stats.updated == 0
    assert await balance(account) == 50
    assert (await signed_event(frontend_client, t, "CONFIRMED")).text == "OK"
    assert await balance(account) == 150


async def test_backlog_and_fault_isolation(
    account: Company,
    frontend_di: FrontendDi,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    offline = await pending_card(account, hours=3)
    target = await pending_card(account, hours=2)
    last = await pending_card(account, hours=1)
    received: list[str] = []

    async def lookup(self: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
        assert method == "CheckOrder"
        key = str(fields["OrderId"])
        received.append(key)
        if key == offline.transaction_id:
            raise TimeoutError
        if key == last.transaction_id:
            return check_response(last)
        result = check_response(target)
        attempts = result["Payments"]
        assert isinstance(attempts, list)
        attempts.insert(0, {"PaymentId": "00001", "Amount": 10000, "Status": "REJECTED"})
        return result

    monkeypatch.setattr(TinkoffProvider, "_post_json", lookup)
    config = get_settings().payment_providers.model_copy(update={"sync_check_order_limit": 2})
    sync = PaymentSyncService(frontend_di.payment_service, config)
    first = await sync.sync_pending_transactions(account.company_id)
    assert first.checked == 2 and first.updated == 1
    assert await balance(account) == 150
    second = await sync.sync_pending_transactions(account.company_id)
    assert second.checked <= 2 and second.updated == 1
    assert await balance(account) == 250 and last.transaction_id in received


async def test_lost_refund_notice(
    account: Company,
    frontend_client: AsyncClient,
    frontend_di: FrontendDi,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = await pending_card(account)
    assert (await signed_event(frontend_client, t, "CONFIRMED")).text == "OK"

    async def lookup(self: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
        assert method == "CheckOrder" and fields["OrderId"] == t.transaction_id
        return check_response(t, "REFUNDED")

    monkeypatch.setattr(TinkoffProvider, "_post_json", lookup)
    sync = PaymentSyncService(frontend_di.payment_service, get_settings().payment_providers)
    assert (await sync.sync_pending_transactions(account.company_id)).updated == 1
    assert (await signed_event(frontend_client, t, "REFUNDED")).text == "OK"
    assert await balance(account) == 50


async def test_receipt_delivery(
    frontend_client: AsyncClient,
    auth_headers: dict[str, str],
    unique_id: str,
) -> None:
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    owner = {
        "Authorization": f"Bearer {workspace.token}",
        "Host": f"{workspace.company.subdomain}.linnex.io",
    }
    t = await pending_card(workspace.company)
    target = "https://receipts.example.test/view/1021"
    fiscal: JsonObject = {
        "Url": target,
        "Type": "Income",
        "FnNumber": "123",
        "FiscalDocumentNumber": 1021,
        "Receipt": {"Email": "private@example.test"},
    }
    path = "/frontend/api/billing/history"
    for _ in range(2):
        rsp = await signed_event(frontend_client, t, "RECEIPT", extra=fiscal)
        assert rsp.status_code == 200 and rsp.text == "OK"
    assert await balance(workspace.company) == workspace.company.balance
    assert target not in (await frontend_client.get(path, headers=owner)).text
    assert (await signed_event(frontend_client, t, "CONFIRMED")).text == "OK"
    result = await frontend_client.get(path, headers=owner)
    assert result.status_code == 200, result.text
    assert "private@example.test" not in result.text
    assert result.json()["items"][0]["receipts"] == [{"url": target, "refund": False}]
    assert (
        await signed_event(
            frontend_client,
            t,
            "RECEIPT",
            extra={
                **fiscal,
                "Url": "javascript:alert(1)",
                "FiscalDocumentNumber": 1022,
            },
        )
    ).text == "OK"
    assert (await frontend_client.get(path, headers=owner)).json()["items"][0]["receipts"] == [
        {"url": target, "refund": False}
    ]
    other = await business_workspace(frontend_client, auth_headers, "other" + unique_id)
    headers = {
        "Authorization": f"Bearer {other.token}",
        "Host": f"{other.company.subdomain}.linnex.io",
    }
    response = await frontend_client.get(path, headers=headers)
    assert response.status_code == 200 and target not in response.text
    assert await balance(workspace.company) == workspace.company.balance + 100


async def test_lost_init_response(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    owner = {
        "Authorization": f"Bearer {workspace.token}",
        "Host": f"{workspace.company.subdomain}.linnex.io",
    }
    bank_id = str(uuid4().int % 10**14)
    body = await checkout_request(frontend_client, owner, 100, "card")
    orders: list[str] = []

    async def lookup(self: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
        if method == "Init":
            orders.append(str(fields["OrderId"]))
            raise TimeoutError
        assert method == "CheckOrder" and fields["OrderId"] == orders[0]
        return {
            "TerminalKey": self.config.terminal_key,
            "OrderId": orders[0], "ErrorCode": "0", "Success": True,
            "Payments": [{"PaymentId": bank_id, "Status": "CONFIRMED", "Amount": 10000}],
        }

    monkeypatch.setattr(TinkoffProvider, "_post_json", lookup)
    for _ in range(2):
        result = await frontend_client.post("/frontend/api/billing/topup", headers=owner, json=body)
        assert result.status_code == 409, result.text
        assert result.json()["error_code"] == "order_in_progress"
    assert len(orders) == 1
    assert await balance(workspace.company) == workspace.company.balance
    sync = PaymentSyncService(frontend_di.payment_service, get_settings().payment_providers)
    assert (await sync.sync_pending_transactions(workspace.company.company_id)).updated == 1
    stored = await PaymentTransaction.by_transaction_id(orders[0])
    assert stored and stored.external_payment_id == bank_id
    assert (await signed_event(frontend_client, stored, "CONFIRMED")).text == "OK"
    assert await balance(workspace.company) == workspace.company.balance + 100


async def test_pending_survives_refund_backlog(
    account: Company, frontend_client: AsyncClient
) -> None:
    for age in range(1, 5):
        previous_card = await pending_card(account, hours=age)
        assert (await signed_event(frontend_client, previous_card, "CONFIRMED")).text == "OK"
    unconfirmed = await pending_card(account)
    batch = await PaymentTransaction.due_for_reconciliation_by_due_at_asc(
        account.company_id, unconfirmed.created_at, 2
    )
    assert [row.status for row in batch] == [PaymentStatus.PENDING, PaymentStatus.SUCCESS]
    assert batch[0].transaction_id == unconfirmed.transaction_id


async def test_worker_lease_expires_and_old_worker_cannot_reschedule(account: Company) -> None:
    card = await pending_card(account)
    now = card.created_at
    lease = now + timedelta(minutes=5)
    assert await card.reserve_bank_check(lease)
    assert not await card.reserve_bank_check(lease)
    due = PaymentTransaction.due_for_reconciliation_by_due_at_asc
    assert not await due(account.company_id, now, 1)
    (retry,) = await due(account.company_id, lease, 1)
    assert await retry.reserve_bank_check(lease + timedelta(minutes=5))
    await PaymentTransaction.reschedule_bank_check(card.transaction_id, lease, now)
    assert not await due(account.company_id, lease, 1)


async def test_receipt_recovery_after_error(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
) -> None:
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    headers = {
        "Authorization": f"Bearer {workspace.token}",
        "Host": f"{workspace.company.subdomain}.linnex.io",
    }
    path = "/frontend/api/billing/history"
    card = await pending_card(workspace.company)
    assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
    bad: JsonObject = {"ErrorCode": "72", "Success": False, "Url": "https://receipts.example.test/broken"}
    assert (await signed_event(frontend_client, card, "RECEIPT", extra=bad)).text == "OK"
    row = (await frontend_client.get(path, headers=headers)).json()["items"][0]
    assert row["receipt_status"] == "error" and not row["receipts"]
    url = "https://receipts.example.test/return"
    receipt: JsonObject = {"Type": "IncomeReturn", "Url": url, "FnNumber": "100", "FiscalDocumentNumber": 1}
    deliveries = await asyncio.gather(*(
        signed_event(frontend_client, card, "RECEIPT", extra={**receipt, "FiscalDocumentNumber": number})
        for number in (1, "1", 1)
    ))
    assert all(r.status_code == 200 and r.text == "OK" for r in deliveries)
    row = (await frontend_client.get(path, headers=headers)).json()["items"][0]
    assert row["receipt_status"] == "ready" and row["receipts"] == [{"url": url, "refund": True}]
    assert row["status"] == "success"
    assert await balance(workspace.company) == workspace.company.balance + 100

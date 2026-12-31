"""Card settlement under disconnects, out-of-order events and concurrent delivery."""

import asyncio
import sys
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx2 import AsyncClient
from oxyde import atomic

from apps.frontend.di import FrontendDi
from apps.frontend.realtime import company_operations
from core.clients.payment.tinkoff_provider import TinkoffProvider
from core.clients.payment.tinkoff_token import compute_tinkoff_token
from core.config import get_settings
from core.models.identity_models import Company
from core.models.payment_models import PaymentStatus, PaymentSyncOperation
from core.models.payment_notification import PaymentNotification
from core.models.payment_transaction import PaymentTransaction
from core.payments.sync_service import PaymentSyncService
from core.types import JsonObject
from tests.fixtures.agreements import business_workspace, checkout_request
from tests.fixtures.auth import seed_principal
from tests.fixtures.financial import post_test_movement
from tests.fixtures.payments import (
    AcquiringTerminal,
    pending_card,
    require_configured_provider,
    signed_event,
)
from tests.fixtures.process import spawn_tool

pytestmark = pytest.mark.asyncio


async def balance(company: Company) -> Decimal:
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
        *(signed_event(frontend_client, t, "CONFIRMED") for _ in range(100))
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
        amount=Decimal(100),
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
    bank_http: AcquiringTerminal,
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

    bank_http.reply = lookup
    sync = PaymentSyncService(frontend_di.payment_service, get_settings().payment_providers)
    stats = await sync.sync_pending_transactions(account.company_id)
    assert stats.checked == 1 and stats.updated == 0
    assert await balance(account) == 50
    assert (await signed_event(frontend_client, t, "CONFIRMED")).text == "OK"
    assert await balance(account) == 150


async def test_backlog_and_fault_isolation(
    account: Company,
    frontend_di: FrontendDi,
    bank_http: AcquiringTerminal,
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

    bank_http.reply = lookup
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
    bank_http: AcquiringTerminal,
) -> None:
    t = await pending_card(account)
    assert (await signed_event(frontend_client, t, "CONFIRMED")).text == "OK"

    async def lookup(self: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
        assert method == "CheckOrder" and fields["OrderId"] == t.transaction_id
        return check_response(t, "REFUNDED")

    bank_http.reply = lookup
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
    unique_id: str, bank_http: AcquiringTerminal,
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

    bank_http.reply = lookup
    for _ in range(2):
        result = await frontend_client.post("/frontend/api/billing/topup", headers=owner, json=body)
        assert result.status_code == 409, result.text
        assert result.json()["error_code"] == "order_in_progress"
    assert len(orders) == 1
    assert await balance(workspace.company) == workspace.company.balance
    sync = PaymentSyncService(frontend_di.payment_service, get_settings().payment_providers)
    assert (await sync.sync_pending_transactions(workspace.company.company_id)).updated == 1
    stored = await PaymentTransaction.by_transaction_id(orders[0])
    assert stored and stored.external_payment_id == bank_id and stored.receipt_check_at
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
    bad: JsonObject = {"Type": "Income", "ErrorCode": "72", "Success": False, "Url": "https://receipts.example.test/broken"}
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
    assert row["receipt_status"] == "error" and row["receipts"] == [{"url": url, "refund": True}]
    assert row["status"] == "success"
    income = "https://receipts.example.test/income"
    assert (await signed_event(frontend_client, card, "RECEIPT", extra={
        "Type": "Income", "Url": income, "FnNumber": "100", "FiscalDocumentNumber": 2,
    })).text == "OK"
    row = (await frontend_client.get(path, headers=headers)).json()["items"][0]
    assert row["receipt_status"] == "ready"
    assert row["receipts"] == [{"url": url, "refund": True}, {"url": income, "refund": False}]
    assert await balance(workspace.company) == workspace.company.balance + 100


@pytest.mark.parametrize("event", ["CONFIRMED", "REFUNDED"])
async def test_settings_vs_card(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
    monkeypatch: pytest.MonkeyPatch, event: str,
) -> None:
    """Pause PATCH after auth so it holds the company as it was before settlement."""
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    headers = {"Authorization": f"Bearer {workspace.token}", "Host": f"{workspace.company.subdomain}.linnex.io"}
    card = await pending_card(workspace.company)
    if event == "REFUNDED":
        assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
    read_done = asyncio.Event()
    proceed = asyncio.Event()
    check_admin = company_operations.require_company_admin

    async def pause_after_authorization(*args, **kwargs):
        granted = await check_admin(*args, **kwargs)
        read_done.set()
        await asyncio.wait_for(proceed.wait(), 10)
        return granted

    monkeypatch.setattr(company_operations, "require_company_admin", pause_after_authorization)
    request = asyncio.create_task(frontend_client.patch(
        "/frontend/api/settings/company", headers=headers, json={"name": "Edited", "monthly_budget": 150, "metadata": {"label": "ok"}},
    ))
    try:
        await asyncio.wait_for(read_done.wait(), 8)
        assert (await signed_event(frontend_client, card, event)).text == "OK"
        paid = await Company.get(card.company_id)
    finally:
        proceed.set()
        result = await request
    assert result.status_code == 200 and result.json()["success"]
    saved = await Company.get(card.company_id)
    assert saved and paid
    assert saved.name == "Edited" and saved.monthly_budget == 150 and saved.metadata["label"] == "ok"
    assert (await signed_event(frontend_client, card, event)).text == "OK"
    after_replay = await Company.get(card.company_id)
    txn = await PaymentTransaction.by_transaction_id(card.transaction_id)
    expected = workspace.company.balance + (100 if event == "CONFIRMED" else 0)
    assert txn and after_replay
    assert txn.status.value == ("success" if event == "CONFIRMED" else "refunded")
    assert paid.balance == saved.balance == after_replay.balance == expected



async def test_stale_company_set_preserves_ledger(account: Company) -> None:
    stale = account.model_copy(deep=True)
    async with atomic(using="shared"):
        _ = await post_test_movement(account.company_id, 50)
        current = await post_test_movement(account.company_id, -13.25)
    account.billing_period_start += timedelta(days=31)
    account.name = "Changed"
    await Company.set(account)
    stored = await Company.get(account.company_id)
    assert stored and stored.name == account.name
    assert (stored.balance, stored.current_month_spent) == (86.75, 13.25)
    assert stored.billing_period_start == current.billing_period_start
    with pytest.raises(ValueError, match="financial state changed"):
        await stale.post_locked_balance_delta(50, kind="grant", reference="stale", actor_id="test")


@pytest.mark.parametrize("field", ["balance", "current_month_spent", "billing_period_start", "balance_version"])
async def test_profile_cannot_write_financial_fields(account: Company, field: str) -> None:
    metadata = Company.model_fields[field].json_schema_extra
    assert isinstance(metadata, dict) and metadata.get("readonly") is True
    account.balance = Decimal(9999)
    account.current_month_spent = Decimal(100)
    account.billing_period_start += timedelta(days=31)
    account.name = "Untrusted"
    with pytest.raises(ValueError, match="Financial fields"):
        _ = await account.save(update_fields=iter(["name", field]))
    stored = await Company.get(account.company_id)
    assert stored and stored.name != account.name and stored.balance == 50 and stored.current_month_spent == 0
    assert stored.billing_period_start != account.billing_period_start


@pytest.mark.parametrize("amount", [float("inf"), float("-inf"), float("nan")])
async def test_invalid_movements_are_rolled_back(account: Company, amount: float) -> None:
    with pytest.raises(ValueError, match="Non-finite"):
        _ = await Company.add_balance(account.company_id, amount, kind="grant", reference="bad", actor_id="test")
    assert await balance(account) == 50


@pytest.mark.parametrize("bank_status", ["CONFIRMED", "REJECTED"])
async def test_conflicting_notifications_require_bank_confirmation(
    account: Company, frontend_client: AsyncClient, frontend_di: FrontendDi,
    bank_http: AcquiringTerminal, bank_status: str,
) -> None:
    card = await pending_card(account)
    for status in ("REJECTED", "CONFIRMED", "CONFIRMED"):
        assert (await signed_event(frontend_client, card, status)).text == "OK"
    stored = await PaymentTransaction.by_transaction_id(card.transaction_id)
    assert stored and stored.status == PaymentStatus.FAILED and not stored.balance_applied
    assert await balance(account) == 50
    checks: list[str] = []

    async def lookup(self: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
        assert method == "CheckOrder" and fields["OrderId"] == card.transaction_id
        checks.append(method)
        return check_response(card, bank_status)

    bank_http.reply = lookup
    sync = PaymentSyncService(frontend_di.payment_service, get_settings().payment_providers)
    result = await sync.sync_pending_transactions(account.company_id)
    confirmed = bank_status == "CONFIRMED"
    assert result.checked == 1 and result.updated == int(confirmed)
    assert (await sync.sync_pending_transactions(account.company_id)).checked == 0
    assert checks == ["CheckOrder"]
    assert await balance(account) == (150 if confirmed else 50)


async def test_receipt_private_even_from_company_admin(
    frontend_client: AsyncClient, frontend_di: FrontendDi, auth_headers: dict[str, str], unique_id: str,
) -> None:
    workspace = await business_workspace(frontend_client, auth_headers, unique_id, personal=True)
    company = workspace.company
    admin = await seed_principal(frontend_di, unique_id=unique_id, company_id=company.company_id, roles=["admin"])
    card = await pending_card(company, hours=2)
    url = "https://receipts.example.test/payer/1"
    host = {"Host": f"{company.subdomain}.linnex.io"}
    path = "/frontend/api/billing/history"
    for status in ("CONFIRMED", "RECEIPT"):
        assert (await signed_event(frontend_client, card, status, extra=(
            {"Url": url, "Type": 1, "PaymentId": int(str(card.external_payment_id)), "ErrorCode": 0}
            if status == "RECEIPT" else {}
        ))).text == "OK"
    await pending_card(company)
    owner = {**host, "Authorization": f"Bearer {workspace.token}"}
    result = await frontend_client.get(path, headers=owner, params={"offset": 1})
    assert result.status_code == 200 and result.json()["total"] == 2
    assert result.json()["items"][0]["receipts"] == [{"url": url, "refund": False}]
    for query in ("", "?offset=1"):
        other = await frontend_client.get(path + query, headers={**host, **admin.headers})
        assert other.status_code == 200 and url not in other.text
        row = other.json()["items"][-1]
        assert row["transaction_id"] == card.transaction_id
        assert row["receipts"] == [] and row["receipt_status"] is None
    assert (await frontend_client.get(path + "?offset=-1", headers=owner)).status_code == 422


@pytest.mark.parametrize("url", [
    "http://example.test/a", "javascript:alert(1)", "https://localhost/a", "https://127.0.0.1/",
    "https://account:secret@example.test/", "https://example.test:444/", "https://example.test/ a",
    "https://[malformed", "https://example.test/" + "a" * 4096,
], ids=["http", "script", "local", "ip", "credentials", "port", "space", "broken", "oversize"])
async def test_unsafe_receipt_is_not_exposed(account: Company, frontend_client: AsyncClient, url: str) -> None:
    card = await pending_card(account)
    assert card.external_payment_id
    event = await signed_event(frontend_client, card, "RECEIPT", extra={"Url": url, "Type": "Income"})
    assert event.status_code == 200 and event.text == "OK"
    orders = {card.transaction_id: card}
    copies = await PaymentNotification.receipts_for_orders_by_created_at_asc(orders)
    assert not copies[card.transaction_id].links and copies[card.transaction_id].failed == {False}
    assert await balance(account) == 50


async def test_tampered_receipt_and_wrong_terminal_cannot_replace_link(
    account: Company, frontend_client: AsyncClient,
) -> None:
    bank = require_configured_provider()
    card = await pending_card(account)
    assert card.external_payment_id
    url = "https://receipts.example.test/actual"
    original: JsonObject = {
        "TerminalKey": bank.config.terminal_key, "OrderId": card.transaction_id, "Success": True,
        "Status": "RECEIPT", "PaymentId": card.external_payment_id, "ErrorCode": "0", "Amount": 10000,
        "Url": url, "FiscalDocumentNumber": 73, "FnNumber": "123", "Type": "Income",
        "Receipt": {"Email": "private@example.test"}, "QrCodeUrl": "https://receipts.example.test/qr",
    }
    original["Token"] = compute_tinkoff_token(original, bank.config.password)
    path = "/frontend/api/v1/payments/webhook/" + bank.registry_name
    assert (await frontend_client.post(path, json=original)).text == "OK"
    other = "https://receipts.example.test/forged"
    assert (await frontend_client.post(path, json={**original, "Url": other})).text == "OK"
    assert (await signed_event(frontend_client, card, "RECEIPT", extra={
        "Url": other, "TerminalKey": "another",
    })).text == "OK"
    orders = {card.transaction_id: card}
    receipts = await PaymentNotification.receipts_for_orders_by_created_at_asc(orders)
    assert [item.url for item in receipts[card.transaction_id].links] == [url]
    assert not await PaymentNotification.receipts_for_orders_by_created_at_asc({card.transaction_id: card.model_copy(update={"external_payment_id": "another"})})
    assert await balance(account) == 50


async def test_small_credits_preserve_sub_kopeck_usage(account: Company) -> None:
    await post_test_movement(account.company_id, -0.00005)
    for _ in range(20):
        await post_test_movement(account.company_id, 0.01)
    assert await balance(account) == Decimal("50.19995")


# Only this isolated child deliberately exits without running Python cleanup.
_SETTLEMENT_WORKER = """
import asyncio
import os
import sys
from decimal import Decimal
from urllib.parse import urlparse
from tests.fixtures.test_database_env import TEST_POSTGRES_PORT, configure_test_process
configure_test_process()
from oxyde import atomic
from core.config import get_settings
from core.db.migration_manifest import bootstrap_migration_registry
from core.db.oxyde_runtime import oxyde_databases
from core.models.payment_models import PaymentStatus, PaymentSyncOperation
from core.models.payment_transaction import PaymentTransaction
from core.payments.service import PaymentService


async def run():
    bootstrap_migration_registry()
    url = str(get_settings().database.shared_url)
    db = urlparse(url)
    assert db.hostname == "127.0.0.1" and db.port == TEST_POSTGRES_PORT and db.path == "/platform_shared"
    async with oxyde_databases(default_url=url, shared_url=url):
        mode, order = sys.argv[1:]
        txn = await PaymentTransaction.by_transaction_id(order)
        assert txn and txn.company_id.startswith("pay_") and txn.status == PaymentStatus.PENDING
        op = PaymentSyncOperation(
            transaction_id=order, operation_id=txn.external_payment_id, amount=Decimal(100), status=PaymentStatus.SUCCESS,
        )
        async with atomic(using="shared"):
            assert await PaymentService().apply_sync_operation(txn, op)
            if mode == "before":
                os._exit(81)
        os._exit(82)


asyncio.run(run())
"""


@pytest.mark.parametrize("when", ["before", "after"])
async def test_worker_stops_at_commit(account: Company, frontend_client: AsyncClient, when: str) -> None:
    card = await pending_card(account)
    child = await spawn_tool(
        sys.executable, "-B", "-c", _SETTLEMENT_WORKER, when, card.transaction_id,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, error = await asyncio.wait_for(child.communicate(), timeout=30)
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()
    committed = when == "after"
    assert child.returncode == (82 if committed else 81), error.decode()[-800:]
    current = await PaymentTransaction.by_transaction_id(card.transaction_id)
    assert current and current.balance_applied is committed
    assert current.status == (PaymentStatus.SUCCESS if committed else PaymentStatus.PENDING)
    assert await balance(account) == (150 if committed else 50)
    for _ in range(2):
        assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
    assert await balance(account) == 150


@pytest.mark.parametrize(("code", "shown"), [("72", "72"), ("payer@example.test", "unknown")])
async def test_bank_failure_does_not_echo_buyer_data(bank_http: AcquiringTerminal, code: str, shown: str) -> None:
    async def lookup(_provider: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
        assert method == "GetState" and fields["PaymentId"] == "123"
        return {"Success": False, "ErrorCode": code, "Message": "payer@example.test", "Details": "private"}

    bank_http.reply = lookup
    with pytest.raises(ValueError) as error:
        _ = await bank_http.provider.check_payment_status("123")
    assert str(error.value) == f"Tinkoff GetState failed (ErrorCode={shown})"

"""Authenticated bank events survive missing orders, application restarts and Worktracker failures."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient

from apps.frontend.di import FrontendDi
from apps.idle.di import IdleDi
from apps.idle.tasks.payment_sync_tasks import check_receipts, payment_inbox, recover_notification
from core.models.identity_models import Company
from core.models.payment_models import PaymentStatus, TinkoffNotificationPayload
from core.models.payment_notification import PaymentNotification
from core.models.payment_transaction import PaymentTransaction
from core.payments.notifications import payment_case, verified_event
from core.payments.service import PaymentService
from core.types import JsonObject
from core.utils.time import utcnow
from core.worktracker.models import (
    UserActor,
    WorkItem,
    WorkItemResolution,
    WorkItemState,
    WorkQueue,
)
from core.worktracker.models.work_item import WorkItemNotFound
from tests.fixtures.payments import pending_card, require_configured_provider, signed_event
from tests.fixtures.service_processes import ServiceProcesses

pytestmark = pytest.mark.asyncio


async def events(order: PaymentTransaction) -> list[PaymentNotification]:
    return await PaymentNotification.objects.filter(transaction_id=order.transaction_id).all()


async def test_crash_after_accept_before_settlement(account: Company, frontend_di: FrontendDi) -> None:
    card = await pending_card(account)
    assert card.external_payment_id
    event = verified_event(require_configured_provider().registry_name, TinkoffNotificationPayload(
        TerminalKey="secret", OrderId=card.transaction_id, PaymentId=card.external_payment_id, Amount=10000,
        Token="secret", Success=True, ErrorCode="0", Status="CONFIRMED", Url="https://example.test/secret",
    ))
    accepted = await PaymentNotification.accept(event)
    assert accepted.next_attempt_at and not accepted.processed
    rows = await PaymentNotification.due_by_next_attempt_at_and_notification_id_asc(utcnow(), 10000)
    saved = next(e for e in rows if e.notification_id == accepted.notification_id)
    assert "secret" not in saved.model_dump_json()
    assert not any(await asyncio.gather(*(
        recover_notification(saved, PaymentService(), frontend_di.work_items) for _ in range(5)
    )))
    assert (await PaymentNotification.accept(event)).processed
    current = await Company.get(account.company_id)
    assert current and current.balance == 150
    (completed,) = await events(card)
    assert completed.processed and not completed.next_attempt_at and not completed.issue


@pytest.mark.parametrize("fiscal", [False, True])
async def test_orphan_recovered_when_order_reappears(
    account: Company, frontend_client: AsyncClient, frontend_di: FrontendDi, fiscal: bool,
) -> None:
    card = await pending_card(account)
    assert card.external_payment_id
    _ = await PaymentTransaction.delete_by_id(card.transaction_id)
    status = "RECEIPT" if fiscal else "CONFIRMED"
    url = "https://receipts.example.test/copy/42"
    data: JsonObject = {"Url": url, "Type": "Income"} if fiscal else {}
    for _ in range(2):
        response = await signed_event(frontend_client, card, status, extra=data)
        assert response.status_code == 200 and response.text == "OK"
    (event,) = await events(card)
    assert not event.processed and event.issue == "missing_order" and event.next_attempt_at
    assert event.raw_data.Token == event.raw_data.TerminalKey == "[redacted]"
    assert not await recover_notification(event, frontend_di.payment_service, frontend_di.work_items)
    before = await Company.get(account.company_id)
    assert before and before.balance == 50
    _ = await PaymentTransaction.reserve(card)
    assert not await recover_notification(event, frontend_di.payment_service, frontend_di.work_items)
    (completed,) = await events(card)
    assert completed.processed and not completed.issue and not completed.work_item_id
    assert completed.created_at == event.created_at and completed.next_attempt_at is None
    if fiscal:
        links = await PaymentNotification.receipts_for_orders_by_created_at_asc(
            {card.transaction_id: card},
        )
        assert links[card.transaction_id].links[0].url == url
    current = await Company.get(account.company_id)
    assert current and current.balance == (50 if fiscal else 150)


@pytest.mark.parametrize(("status", "amount", "issue"), [
    ("CONFIRMED", 9999, "amount_mismatch"),
    ("BANK_NEW_STATE", 10000, "unknown_status"),
    ("PARTIAL_REFUNDED", 0, "amount_mismatch"),
    ("PARTIAL_REFUNDED", 1000, "partial_return"),
    ("RECEIPT", 10001, "amount_mismatch"),
])
async def test_divergence_is_recorded_without_changing_money(
    account: Company, frontend_client: AsyncClient, status: str, amount: int, issue: str,
) -> None:
    card = await pending_card(account)
    for _ in range(2):
        assert (await signed_event(frontend_client, card, status, amount=amount)).text == "OK"
    (event,) = await events(card)
    assert event.issue == issue and event.next_attempt_at
    current = await Company.get(account.company_id)
    assert current and current.balance == 50
    order = await PaymentTransaction.get(card.transaction_id)
    assert order and not order.balance_applied
    assert order.status == (PaymentStatus.REVIEW if issue == "partial_return" else PaymentStatus.PENDING)


async def test_duplicate_external_id_gets_one_exception(
    account: Company, frontend_client: AsyncClient,
) -> None:
    first = await pending_card(account)
    other = await pending_card(account, bank_id=first.external_payment_id)
    for order in [first, other, other]:
        assert (await signed_event(frontend_client, order, "CONFIRMED")).text == "OK"
    (event,) = await events(other)
    assert event.issue == "duplicate_claim" and not event.processed
    current = await Company.get(account.company_id)
    assert current and current.balance == 150


@pytest.mark.parametrize("identified", [False, True])
async def test_recovered_receipt_does_not_open_stale_case(
    account: Company, frontend_client: AsyncClient, frontend_di: FrontendDi, identified: bool,
) -> None:
    card = await pending_card(account)
    info: JsonObject = {"FnNumber": "123", "FiscalDocumentNumber": 7, "Type": "Income"}
    assert (await signed_event(frontend_client, card, "RECEIPT", extra=info if identified else {"Type": "Income"})).text == "OK"
    (bad,) = await events(card)
    assert bad.processed and bad.issue == "receipt_unavailable"
    url = "https://receipts.example.test/view/7"
    assert (await signed_event(frontend_client, card, "RECEIPT", extra={**info, "Url": url})).text == "OK"
    assert not await recover_notification(bad, frontend_di.payment_service, frontend_di.work_items)
    rows = await events(card)
    assert len(rows) == 2 and all(r.processed and not r.issue and not r.next_attempt_at for r in rows)


async def test_one_private_system_case_even_after_ack_loss(
    account: Company, frontend_client: AsyncClient, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
) -> None:
    card = await pending_card(account)
    bank_id = str(uuid4().int % 10**14)
    extra: JsonObject = {"PaymentId": bank_id, "Url": "https://secret.example.test/42", "Receipt": {"Email": "secret@example.test"}}
    assert (await signed_event(frontend_client, card, "RECEIPT", extra=extra)).text == "OK"
    (event,) = await events(card)
    assert event.issue == "operation_mismatch"
    event.created_at = utcnow() - timedelta(minutes=6)
    _ = await event.save(update_fields=["created_at"])
    payments, work = frontend_di.payment_service, frontend_di.work_items

    async def lost_ack(*_args: object, **_kwargs: object) -> bool:
        raise ConnectionResetError

    with monkeypatch.context() as patch:
        patch.setattr(PaymentNotification, "mark_reported", lost_ack)
        with pytest.raises(ConnectionResetError):
            _ = await recover_notification(event, payments, work)
    (retry,) = await events(card)
    assert retry.next_attempt_at and not retry.work_item_id
    assert sum(await asyncio.gather(*(recover_notification(retry, payments, work) for _ in range(3)))) == 1
    (filed,) = await events(card)
    assert filed.work_item_id and not filed.next_attempt_at and not filed.processed
    queue = await WorkQueue.by_id("system", WorkQueue.PAYMENTS_ID)
    assert queue
    item = await work.require_visible("system", filed.work_item_id, queue.owner_user_id)
    assert item.queue_only and item.state == WorkItemState.OPEN and item.due_date
    assert bank_id in item.description and "secret" not in item.model_dump_json()
    with pytest.raises(WorkItemNotFound):
        _ = await work.require_visible("system", filed.work_item_id, uuid4().hex)
    _ = await work.claim(company_id="system", work_item_id=item.work_item_id, user_id=queue.owner_user_id)
    _ = await work.complete(
        company_id="system", work_item_id=item.work_item_id, actor_user_id=queue.owner_user_id,
        resolution=WorkItemResolution(resolved_by=UserActor(user_id=queue.owner_user_id), text="Сверено по выписке"),
    )
    assert (await signed_event(frontend_client, card, "RECEIPT", extra=extra)).text == "OK"
    assert not await recover_notification(event, payments, work)
    assert (await WorkItem.require_in_company("system", item.work_item_id)).state == WorkItemState.DONE
    current = await Company.get(account.company_id)
    assert current and current.balance == 50


async def with_receipt_terms(account: Company, client: AsyncClient) -> PaymentTransaction:
    order = await pending_card(account, receipt_terms=True)
    assert (await signed_event(client, order, "CONFIRMED")).text == "OK"
    stored = await PaymentTransaction.by_transaction_id(order.transaction_id)
    assert stored and stored.receipt_check_at and stored.receipt_check_at > utcnow() + timedelta(minutes=14)
    return stored


async def test_worker_detects_missing_receipt_and_accepts_late_copy(
    account: Company, frontend_client: AsyncClient, frontend_di: FrontendDi, service_processes: ServiceProcesses,
) -> None:
    order = await with_receipt_terms(account, frontend_client)
    assert order.external_payment_id
    key = order.transaction_id
    idle = await service_processes.di(IdleDi)
    reference, _, _ = payment_case(
        order_id=key, payment_id=order.external_payment_id, amount_kopecks=10000,
        issue="receipt_unavailable", refund_receipt=False,
    )
    ticket_id = f"wi_payment_{reference}"
    with pytest.raises(WorkItemNotFound):
        _ = await WorkItem.require_in_company("system", ticket_id)
    order.receipt_check_at = utcnow() - timedelta(seconds=1)
    _ = await order.save(update_fields=["receipt_check_at"])
    result = await payment_inbox(di=idle)
    assert result["missing_receipts"] >= 1
    item = await WorkItem.require_in_company("system", ticket_id)
    assert item.queue_only and key in item.description
    stored = await PaymentTransaction.by_transaction_id(key)
    assert stored and stored.receipt_check_at is None and stored.status == PaymentStatus.SUCCESS
    assert (await signed_event(frontend_client, order, "RECEIPT", extra={"Success": False, "Type": "Income"})).text == "OK"
    broken = next(e for e in await events(order) if e.issue == "receipt_unavailable")
    broken.created_at = utcnow() - timedelta(minutes=6)
    _ = await broken.save(update_fields=["created_at"])
    assert await recover_notification(broken, frontend_di.payment_service, frontend_di.work_items)
    saved = await PaymentNotification.get(broken.notification_id)
    assert saved and saved.work_item_id == ticket_id
    url = "https://receipts.example.test/late"
    assert (await signed_event(frontend_client, order, "RECEIPT", extra={"Url": url, "Type": "Income"})).text == "OK"
    copies = await PaymentNotification.receipts_for_orders_by_created_at_asc({key: order})
    assert [link.url for link in copies[key].links] == [url]
    reported = await PaymentService().handle_notification(broken.notification_id)
    assert reported.work_item_id == ticket_id and not reported.next_attempt_at
    current = await Company.get(account.company_id)
    assert current and current.balance == 150


@pytest.mark.parametrize("has_return", [True, False])
async def test_refund_retains_separate_receipt_deadline(
    account: Company, frontend_client: AsyncClient, frontend_di: FrontendDi, has_return: bool,
) -> None:
    order = await with_receipt_terms(account, frontend_client)
    assert order.external_payment_id
    key = order.transaction_id
    assert (await signed_event(frontend_client, order, "REFUNDED")).text == "OK"
    assert not await order.finish_receipt_check()
    returned = await PaymentTransaction.by_transaction_id(key)
    assert returned and returned.receipt_check_at and returned.status == PaymentStatus.REFUNDED
    for kind in (["Income", "IncomeReturn"] if has_return else ["Income"]):
        response = await signed_event(frontend_client, order, "RECEIPT", extra={
            "Type": kind, "Url": f"https://receipts.example.test/{kind}",
        })
        assert response.text == "OK"
    copies = await PaymentNotification.receipts_for_orders_by_created_at_asc({key: order})
    assert await check_receipts(returned, copies[key], frontend_di.work_items) == (0 if has_return else 1)
    after = await PaymentTransaction.by_transaction_id(key)
    assert after and after.receipt_check_at is None
    current = await Company.get(account.company_id)
    assert current and current.balance == 50


async def test_inbox_recovers_after_one_handler_fails(
    account: Company, frontend_di: FrontendDi, service_processes: ServiceProcesses, monkeypatch: pytest.MonkeyPatch,
) -> None:
    idle = await service_processes.di(IdleDi)
    assert frontend_di.payment_service
    first, second = [await pending_card(account) for _ in range(2)]
    rows: list[PaymentNotification] = []
    for order in (first, second):
        assert order.external_payment_id
        rows.append(await PaymentNotification.accept(verified_event(
            require_configured_provider().registry_name,
            TinkoffNotificationPayload(
                TerminalKey="secret", OrderId=order.transaction_id, PaymentId=order.external_payment_id, Amount=10000,
                Token="secret", Success=True, ErrorCode="0", Status="CONFIRMED",
            ),
        )))
    handler = PaymentService.handle_notification

    async def fail_one(self: PaymentService, notification_id: str) -> PaymentNotification:
        if notification_id == rows[0].notification_id:
            raise ConnectionResetError
        return await handler(self, notification_id)

    with monkeypatch.context() as patch:
        patch.setattr(PaymentService, "handle_notification", fail_one)
        assert (await payment_inbox(di=idle))["failed"] >= 1
    first_event, second_event = (await events(first))[0], (await events(second))[0]
    assert first_event.next_attempt_at and first_event.next_attempt_at > utcnow() and not first_event.processed
    assert second_event.processed and second_event.next_attempt_at is None
    current = await Company.get(account.company_id)
    assert current and current.balance == 150
    assert (await idle.payment_service.handle_notification(rows[0].notification_id)).processed
    current = await Company.get(account.company_id)
    assert current and current.balance == 250


async def test_untyped_fiscal_failure_cannot_poison_a_future_refund(
    account: Company, frontend_client: AsyncClient,
) -> None:
    order = await with_receipt_terms(account, frontend_client)
    key = order.transaction_id
    assert (await signed_event(frontend_client, order, "RECEIPT", extra={"Success": False})).text == "OK"
    assert (await signed_event(frontend_client, order, "RECEIPT", extra={
        "Type": "Income", "Url": "https://receipts.example.test/income",
    })).text == "OK"
    assert (await signed_event(frontend_client, order, "REFUNDED")).text == "OK"
    returned = await PaymentTransaction.by_transaction_id(key)
    assert returned and returned.status == PaymentStatus.REFUNDED
    copies = await PaymentNotification.receipts_for_orders_by_created_at_asc({key: returned})
    assert returned.missing_receipts(copies[key]) == {True}
    assert returned.receipt_status(copies[key]) == "waiting"
    assert (await signed_event(frontend_client, order, "RECEIPT", extra={
        "Type": "Unknown", "FnNumber": "123", "FiscalDocumentNumber": 2,
    })).text == "OK"
    copies = await PaymentNotification.receipts_for_orders_by_created_at_asc({key: returned})
    assert returned.receipt_status(copies[key]) == "error" and len(copies[key].links) == 1


async def test_refund_copy_cannot_clear_purchase_issue(
    account: Company, frontend_client: AsyncClient, frontend_di: FrontendDi,
) -> None:
    card = await pending_card(account)
    assert (await signed_event(frontend_client, card, "RECEIPT", extra={"Type": "Income"})).text == "OK"
    (event,) = await events(card)
    assert (await signed_event(frontend_client, card, "RECEIPT", extra={
        "Url": "https://receipts.example.test/return", "Type": "IncomeReturn",
    })).text == "OK"
    checked = await frontend_di.payment_service.handle_notification(event.notification_id)
    assert checked.issue == "receipt_unavailable" and checked.next_attempt_at


@pytest.mark.parametrize("status", ["PARTIAL_REFUNDED", "REJECTED"])
async def test_full_refund_prevents_stale_review(
    account: Company, frontend_client: AsyncClient, frontend_di: FrontendDi, status: str,
) -> None:
    card = await pending_card(account)
    if status == "REJECTED":
        assert (await signed_event(frontend_client, card, status)).text == "OK"
        assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
    else:
        assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
        assert (await signed_event(frontend_client, card, status, amount=3000)).text == "OK"
    problem = next(event for event in await events(card) if event.issue)
    assert problem.issue == ("confirmation_conflict" if status == "REJECTED" else "partial_return")
    assert (await signed_event(frontend_client, card, "REFUNDED")).text == "OK"
    checked = await frontend_di.payment_service.handle_notification(problem.notification_id)
    assert checked.processed and not checked.issue and not checked.next_attempt_at
    company = await Company.get(account.company_id)
    assert company and company.balance == 50


@pytest.mark.parametrize("cut", ["before_inbox", "before_ack"])
async def test_http_failure_never_acknowledges_uncommitted_work(
    account: Company, frontend_app: FastAPI, frontend_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, cut: str,
) -> None:
    card = await pending_card(account)
    attempted = False

    async def disconnect(*_args: object, **_kwargs: object) -> None:
        nonlocal attempted
        attempted = True
        raise ConnectionResetError("test storage unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(PaymentNotification, "accept" if cut == "before_inbox" else "record_result", disconnect)
        async with AsyncClient(
            transport=ASGITransport(app=frontend_app, raise_app_exceptions=False), base_url="http://linnex.io",
        ) as client:
            response = await signed_event(client, card, "CONFIRMED")
            assert attempted and response.status_code >= 500 and response.text != "OK"
    saved = await events(card)
    if cut == "before_inbox":
        assert not saved
    else:
        assert len(saved) == 1 and not saved[0].processed and saved[0].next_attempt_at
    stored = await PaymentTransaction.by_transaction_id(card.transaction_id)
    current = await Company.get(account.company_id)
    assert stored and stored.status == PaymentStatus.PENDING and not stored.balance_applied
    assert current and current.balance == 50
    for _ in range(2):
        assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
    (processed,) = await events(card)
    assert processed.processed and processed.next_attempt_at is None
    current = await Company.get(account.company_id)
    assert current and current.balance == 150


@pytest.mark.parametrize(("amount", "kind", "issue"), [
    (0, "Income", "amount_mismatch"), (9999, "Income", "amount_mismatch"),
    (10001, "Income", "amount_mismatch"), (10000, "NotAReturn", "unknown_receipt_type"),
    (10000, "Expense", "unknown_receipt_type"), (10000, "", "unknown_receipt_type"),
])
async def test_invalid_fiscal_copy_never_satisfies_full_order(
    account: Company, frontend_client: AsyncClient, amount: int, kind: str, issue: str,
) -> None:
    order = await with_receipt_terms(account, frontend_client)
    key = order.transaction_id
    url = "https://receipts.example.test/copy"
    fiscal: JsonObject = {"Url": url, "FnNumber": "123", "FiscalDocumentNumber": 42}
    for _ in range(2):
        response = await signed_event(frontend_client, order, "RECEIPT", amount=amount, extra={
            **fiscal, "Type": kind,
        })
        assert response.status_code == 200 and response.text == "OK"
    broken = [r for r in await events(order) if r.raw_data.Status == "RECEIPT"]
    assert len(broken) == 1 and broken[0].issue == issue and broken[0].next_attempt_at
    copies = await PaymentNotification.receipts_for_orders_by_created_at_asc({key: order})
    assert not copies[key].links and order.missing_receipts(copies[key]) == {False}
    assert order.receipt_status(copies[key]) == "error"
    # Same fiscal number, corrected notification. Replay cannot create another copy or credit.
    for _ in range(2):
        assert (await signed_event(frontend_client, order, "RECEIPT", extra={**fiscal, "Type": "Income"})).text == "OK"
    copies = await PaymentNotification.receipts_for_orders_by_created_at_asc({key: order})
    assert order.receipt_status(copies[key]) == "ready"
    assert [link.url for link in copies[key].links] == [url]
    recovered = await PaymentService().handle_notification(broken[0].notification_id)
    assert recovered.processed and not recovered.issue and not recovered.next_attempt_at
    current = await Company.get(account.company_id)
    assert current and current.balance == 150 and current.balance_version == 1

"""Financial invariants against real PostgreSQL, including multi-connection settlement."""

import asyncio
import random
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from httpx2 import AsyncClient
from oxyde import atomic, execute_raw

from apps.idle.di import IdleDi
from apps.idle.tasks.payment_sync_tasks import ledger_audit
from core.config.models import PaymentProviderConfigEntry, PaymentProvidersConfig
from core.models.balance_entry import BalanceEntry
from core.models.identity_models import Company
from core.models.identity_models.legal_record import LegalRecord, document_digest
from core.models.payment_models import PaymentProviderType, PaymentStatus, PaymentSyncOperation
from core.models.payment_transaction import PaymentTransaction
from core.payments.register_audit import RegisterSource, audit_registers, invoice_gaps
from core.payments.reimbursement import RegisterControl, reconcile_registers
from core.payments.service import PaymentService
from core.utils.time import utcnow
from core.worktracker.models import WorkItem, WorkItemState
from tests.fixtures.financial import post_test_movement
from tests.fixtures.payments import pending_card, require_configured_provider, signed_event
from tests.fixtures.service_processes import ServiceProcesses


@pytest.mark.parametrize("seed", [31, 1267, 5437])
async def test_delivery_order_against_independent_balance(
    account: Company, frontend_client: AsyncClient, seed: int,
) -> None:
    """Compare every prefix, including transient credits that a final refund would hide."""
    cards = [await pending_card(account) for _ in range(8)]
    events = [(i, status) for i in range(len(cards)) for status in ("CONFIRMED", "CONFIRMED", "AUTHORIZED")]
    events.extend((i, "REFUNDED") for i in range(6) for _ in range(2))
    random.Random(seed).shuffle(events)
    confirmed: set[int] = set()
    returned: set[int] = set()
    expected: list[tuple[str, str, Decimal]] = []
    for step, (index, status) in enumerate(events):
        card = cards[index]
        before = confirmed - returned
        if status == "CONFIRMED":
            confirmed.add(index)
        if status == "REFUNDED":
            returned.add(index)
        paid = confirmed - returned
        if before != paid:
            change = Decimal(100) * (len(paid) - len(before))
            expected.append((card.transaction_id, "tinkoff" if change > 0 else "refund", change))
        response = await signed_event(frontend_client, card, status)
        assert response.status_code == 200 and response.text == "OK", (seed, step)
        current = await Company.get(account.company_id)
        assert current and current.balance == 50 + 100 * len(paid), (seed, step)
        assert current.balance_version == len(expected), (seed, step)
    entries = await BalanceEntry.for_company_by_position_asc(account.company_id)
    assert [(row.reference, row.kind, row.delta) for row in entries[1:]] == expected
    assert not await BalanceEntry.discrepancies_by_company_id_asc(account.company_id)


async def test_lost_ack_replay_and_new_period(
    system_user_id: str, unique_id: str, frontend_client: AsyncClient,
) -> None:
    previous = (utcnow().replace(day=1) - timedelta(days=1)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    company = Company(
        company_id=f"pay_{unique_id}", owner_user_id=system_user_id, name="Тест", balance=Decimal(50),
        billing_period_start=previous,
    )
    _ = await Company.set(company)
    key = company.company_id
    try:
        card = await pending_card(company, amount=Decimal("100.01"), receipt_terms=True)
        assert card.external_payment_id
        _ = await signed_event(frontend_client, card, "CONFIRMED")
        op = PaymentSyncOperation(
            transaction_id=card.transaction_id, operation_id=card.external_payment_id,
            amount=card.amount, status=PaymentStatus.SUCCESS,
        )
        sync, *replays = await asyncio.gather(
            PaymentService().apply_sync_operation(card.model_copy(), op),
            *(signed_event(frontend_client, card, "CONFIRMED") for _ in range(100)),
        )
        assert sync is False and all(getattr(reply, "text", None) == "OK" for reply in replays)
        posted = await Company.get(key)
        assert posted and posted.balance == Decimal("150.01") and posted.balance_version == 1
        _ = await post_test_movement(key, Decimal("-0.0001"))
        for _ in range(2):
            assert (await signed_event(frontend_client, card, "REFUNDED")).text == "OK"
        for kind in ("Income", "IncomeReturn"):
            assert (await signed_event(frontend_client, card, "RECEIPT", extra={
                "Type": kind, "Url": f"https://receipts.example.test/{kind}",
            })).text == "OK"
        returned = await Company.get(key)
        assert returned and returned.balance == Decimal("49.9999") and returned.balance_version == 3
        assert returned.current_month_spent == Decimal("0.0001")
        assert sum(await asyncio.gather(*(Company.start_billing_period(key) for _ in range(4)))) == 1
        rolled = await Company.get(key)
        assert rolled and rolled.balance == returned.balance and rolled.balance_version == 4
        assert rolled.current_month_spent == 0
        history = await BalanceEntry.for_company_by_position_asc(key)
        assert [row.kind for row in history] == ["opening", "tinkoff", "usage", "refund", "period"]
        assert not await BalanceEntry.discrepancies_by_company_id_asc(key)
        assert await execute_raw(
            "SELECT count(*) AS legs FROM balance_postings WHERE company_id=$1 HAVING sum(amount)=0",
            [key], using="shared",
        ) == [{"legs": 8}]
    finally:
        _ = await Company.delete_by_id(key)


async def test_exact_concurrent_postings_and_reversal(account: Company, frontend_client: AsyncClient) -> None:
    card = await pending_card(account)
    responses = await asyncio.gather(
        *(signed_event(frontend_client, card, "CONFIRMED") for _ in range(12)),
        *(post_test_movement(account.company_id, Decimal("-0.00000000000001")) for _ in range(31)),
    )
    assert all(getattr(item, "text", "OK") == "OK" for item in responses)
    company = await Company.get(account.company_id)
    assert company and company.balance == Decimal("149.99999999999969")
    assert company.current_month_spent == Decimal("0.00000000000031")
    assert company.balance_version == 32
    refunds = await asyncio.gather(*(signed_event(frontend_client, card, "REFUNDED") for _ in range(6)))
    assert all(reply.text == "OK" for reply in refunds)
    history = await BalanceEntry.for_company_by_position_asc(account.company_id)
    assert [entry.position for entry in history] == list(range(34))
    assert history[0].kind == "opening"
    assert history[-1].kind == "refund"
    assert history[-1].reference == card.transaction_id
    assert history[-1].balance_after == sum(row.delta for row in history) == Decimal("49.99999999999969")
    assert not await BalanceEntry.discrepancies_by_company_id_asc(account.company_id)
    rows = await execute_raw(
        """SELECT count(*) AS legs FROM balance_postings WHERE company_id=$1
           HAVING count(DISTINCT entry_id)=34 AND SUM(amount)=0""", [account.company_id], using="shared",
    )
    assert rows == [{"legs": 68}]


@pytest.mark.parametrize("command", [
    "UPDATE companies SET balance=balance+1 WHERE company_id=$1",
    "UPDATE companies SET balance_version=balance_version+1 WHERE company_id=$1",
    "UPDATE balance_entries SET balance_after=0 WHERE company_id=$1",
    "DELETE FROM balance_entries WHERE company_id=$1",
])
async def test_database_rejects_rewrites(account: Company, command: str) -> None:
    with pytest.raises(RuntimeError, match="matching ledger entry|append-only"):
        async with atomic(using="shared"):
            _ = await execute_raw(command, [account.company_id], using="shared")
    assert not await BalanceEntry.discrepancies_by_company_id_asc(account.company_id)
    assert len(await BalanceEntry.for_company_by_position_asc(account.company_id)) == 1


async def test_unbacked_movement_and_stale_replay(account: Company) -> None:
    with pytest.raises(RuntimeError, match="Missing payment evidence"):
        _ = await Company.add_balance(
            account.company_id, 200, kind="grant", actor_id="operator", reference="nonexistent",
        )
    with pytest.raises(ConnectionResetError):
        async with atomic(using="shared"):
            current = await post_test_movement(account.company_id, 20)
            assert current.balance_version == 1
            raise ConnectionResetError
    assert len(await BalanceEntry.for_company_by_position_asc(account.company_id)) == 1
    assert not await BalanceEntry.discrepancies_by_company_id_asc(account.company_id)


async def test_replay_can_detect_orphan_without_repair(account: Company, service_processes: ServiceProcesses) -> None:
    idle = await service_processes.di(IdleDi)
    changed = await post_test_movement(account.company_id, -5)
    assert not await BalanceEntry.discrepancies_by_company_id_asc(account.company_id)
    # A missing document has to be detectable independently of the cached balance.
    with pytest.raises(ConnectionResetError):
        async with atomic(using="shared"):
            _ = await execute_raw(
                "DELETE FROM usage WHERE company_id=$1", [account.company_id], using="shared",
            )
            assert await BalanceEntry.discrepancies_by_company_id_asc(account.company_id) == {account.company_id: 1}
            assert await ledger_audit(company_id=account.company_id, di=idle) == {"affected_companies": 1, "issues": 1}
            unchanged = await Company.get(account.company_id)
            assert unchanged and unchanged.balance == changed.balance
            raise ConnectionResetError
    assert await ledger_audit(company_id=account.company_id, di=idle) == {"affected_companies": 0, "issues": 0}


async def test_bank_file_against_signed_delivery(
    account: Company, frontend_client: AsyncClient, tmp_path: Path,
) -> None:
    card = await pending_card(account)
    assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
    stored = await PaymentTransaction.by_transaction_id(card.transaction_id)
    assert stored and stored.status == PaymentStatus.SUCCESS
    at = utcnow().astimezone(ZoneInfo("Europe/Moscow"))
    test_file = tmp_path / "payments.txt"
    raw = (
        f"1;MASK;Mir;{stored.transaction_id};{at:%d.%m.%Y};00:00:00;MSK;123;T1;"
        + f"{at:%d.%m.%Y};{at:%d.%m.%Y};100.00;1.50;98.50;Debit;321;{stored.external_payment_id};"
        + "Shop;Dom;Email:test@example.org;Оплата\r\n"
    ).encode("cp1251")
    _ = test_file.write_bytes(raw)
    control = RegisterControl(
        provider=require_configured_provider().registry_name, terminal="T1", first=at.date()-timedelta(days=1),
        last=at.date(), gross=10000, net=9850, rows=1, zero_days=frozenset({at.date()-timedelta(days=1)}),
    )
    result = await reconcile_registers(control, [test_file, test_file])
    assert result.rows == result.matched == 1
    assert len(result.file_digests) == 1 and not result.control_errors
    assert not any(d.order == stored.transaction_id for d in result.differences)
    assert "example.org" not in result.model_dump_json()
    _ = test_file.write_bytes(raw.replace(stored.transaction_id.encode(), b"lost:123"))
    broken = await reconcile_registers(control, [test_file])
    assert any(d.reason == "missing_in_register" and d.order == stored.transaction_id for d in broken.differences)
    assert any(d.reason == "missing_in_ledger" and d.order == "lost:123" for d in broken.differences)
    assert not await BalanceEntry.discrepancies_by_company_id_asc(account.company_id)
    current = await Company.get(account.company_id)
    assert current and current.balance == 150


@pytest.mark.parametrize("first", ["REFUNDED", "PARTIAL_REFUNDED"])
async def test_return_before_credit_cannot_fund_another_order(
    account: Company, frontend_client: AsyncClient, first: str,
) -> None:
    card = await pending_card(account)
    second = await pending_card(account, bank_id=card.external_payment_id)
    notice = await signed_event(frontend_client, card, first, amount=10000 if first == "REFUNDED" else 3700)
    assert notice.text == "OK"
    for order, status in ((second, "CONFIRMED"), (card, "REFUNDED"), (card, "CONFIRMED")):
        assert (await signed_event(frontend_client, order, status)).text == "OK"
    first_row = await PaymentTransaction.by_transaction_id(card.transaction_id)
    second_row = await PaymentTransaction.by_transaction_id(second.transaction_id)
    assert first_row and first_row.status == PaymentStatus.REFUNDED and not first_row.balance_applied
    assert second_row and second_row.status == PaymentStatus.PENDING and not second_row.balance_applied
    with pytest.raises(RuntimeError, match="Cannot change a settled payment"):
        _ = await execute_raw(
            "UPDATE payment_transactions SET external_payment_id='other' WHERE transaction_id=$1",
            [card.transaction_id], using="shared",
        )
    with pytest.raises(RuntimeError, match="Invalid state for a settled payment"):
        _ = await execute_raw(
            "UPDATE payment_transactions SET status='pending' WHERE transaction_id=$1",
            [card.transaction_id], using="shared",
        )
    history = await BalanceEntry.for_company_by_position_asc(account.company_id)
    assert len(history) == 1 and history[0].balance_after == 50


async def test_deleted_company_does_not_release_id(account: Company, frontend_client: AsyncClient) -> None:
    card = await pending_card(account)
    assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
    assert await Company.delete_by_id(account.company_id)
    with pytest.raises(RuntimeError, match="Cannot remove a settled payment"):
        _ = await PaymentTransaction.delete_by_id(card.transaction_id)
    with pytest.raises(RuntimeError, match="append-only"):
        _ = await execute_raw(
            "DELETE FROM external_payment_claims WHERE transaction_id=$1", [card.transaction_id], using="shared",
        )
    history = await BalanceEntry.for_company_by_position_asc(account.company_id)
    assert len(history) == 2 and history[1].reference == card.transaction_id
    assert not await BalanceEntry.discrepancies_by_company_id_asc(account.company_id)


async def test_register_gap_is_persistent_until_confirmed_and_does_not_duplicate_case(
    tmp_path: Path, account: Company, service_processes: ServiceProcesses,
) -> None:
    idle = await service_processes.di(IdleDi)
    provider = "test_" + account.company_id.replace("-", "")[:26]
    config = PaymentProvidersConfig(register_directory=str(tmp_path), providers={
        provider: PaymentProviderConfigEntry(provider_type="tinkoff", terminal_key="test", password="test"),
    })
    folder = tmp_path / provider
    folder.mkdir()
    today = utcnow().astimezone(ZoneInfo("Europe/Moscow")).date()
    first, last = today - timedelta(days=4), today - timedelta(days=3)
    source = RegisterSource(terminal="T1", first=first, delay_days=3, window_days=7)
    _ = (folder / "source.json").write_text(source.model_dump_json())
    assert list(source.due(today)) == [first, last]
    for day in (last, first):
        package = folder / day.isoformat()
        package.mkdir()
        control = RegisterControl(
            provider=provider, terminal="T1", first=day, last=day, rows=0, gross=0, net=0,
            zero_days=frozenset({day}), statement={},
        )
        _ = (package / "control.json").write_text(control.model_dump_json())
        if day == last:
            assert await asyncio.gather(*(audit_registers(config, idle.work_items) for _ in range(2))) == [1, 1]
            for _ in range(8):
                assert await audit_registers(config, idle.work_items) == 1
            key = document_digest(f"register|{provider}|{first}|missing_package")[:32]
            ticket = await WorkItem.require_in_company("system", f"wi_payment_{key}")
            assert ticket.queue_only and ticket.state == WorkItemState.OPEN
            assert "missing_package" in ticket.description
    # The unresolved first day must still be retried after it falls outside the rolling window.
    _ = (folder / "source.json").write_text(source.model_copy(update={"window_days": 1}).model_dump_json())
    assert await audit_registers(config, idle.work_items) == 0
    assert await audit_registers(config, idle.work_items) == 0
    history = await LegalRecord.for_subject_by_recorded_at_asc(f"register:{provider}", "acquiring_daily")
    assert len(history) == 3
    revisions = [r for r in history if r.verified_data()["day"] == first.isoformat()]
    assert len(revisions) == 2 and revisions[0].verified_data()["issues"] == ["missing_package"]
    assert revisions[1].verified_data()["previous"] == revisions[0].digest
    assert revisions[1].verified_data()["issues"] == []
    assert len(await BalanceEntry.for_company_by_position_asc(account.company_id)) == 1

    # Requiring invoice reconciliation must not treat a missing feed as a zero-activity day.
    required = source.model_copy(update={"invoices": True, "window_days": 1})
    _ = (folder / "source.json").write_text(required.model_dump_json())
    # Both the older card-only package and the current one lack wire evidence.
    assert await audit_registers(config, idle.work_items) == 2
    latest = folder / last.isoformat()
    certified = RegisterControl(
        provider=provider, terminal="T1", first=last, last=last, rows=0, gross=0, net=0,
        zero_days=frozenset({last}), statement={}, incoming_rows=0, incoming_gross=0,
    )
    _ = (latest / "control.json").write_text(certified.model_dump_json())
    earlier = certified.model_copy(update={"first": first, "last": first, "zero_days": frozenset({first})})
    _ = (folder / first.isoformat() / "control.json").write_text(earlier.model_dump_json())
    _ = (folder / first.isoformat() / "incoming.json").write_text("[]")
    assert await audit_registers(config, idle.work_items) == 1
    _ = (latest / "incoming.json").write_text("[]")
    assert await audit_registers(config, idle.work_items) == 0
    # Explicitly revisit a previously successful package outside the rolling window.
    _ = (folder / first.isoformat() / "incoming.json").write_text("[")
    recheck = required.model_copy(update={"recheck_days": frozenset({first, last})})
    _ = (folder / "source.json").write_text(recheck.model_dump_json())
    assert await audit_registers(config, idle.work_items) == 1
    _ = (folder / first.isoformat() / "incoming.json").write_text("[]")
    _ = (folder / "source.json").write_text(required.model_dump_json())
    assert await audit_registers(config, idle.work_items) == 0
    assert len(await BalanceEntry.for_company_by_position_asc(account.company_id)) == 1


async def test_invoice_coverage_accepts_late_posting_but_requires_exactly_one_statement_day(account: Company) -> None:
    posted_at = utcnow().replace(year=2011, month=3, day=5, hour=22)
    posted = posted_at.astimezone(ZoneInfo("Europe/Moscow")).date()
    paid = posted - timedelta(days=2)
    number = "LX-" + document_digest(account.company_id)[:32].upper()
    proof = LegalRecord.compose(
        record_id="coverage", actor_id="idle", purpose="acquiring_daily", subject_id="test", host="idle",
        data={"matched_invoices": [document_digest(number)]},
    )
    class Rollback(Exception):
        pass

    with pytest.raises(Rollback):
        async with atomic(using="shared"):
            invoice = await PaymentTransaction.reserve(PaymentTransaction(
                transaction_id=number, company_id=account.company_id, user_id="payer", amount=Decimal("125.01"),
                payment_provider=PaymentProviderType.INVOICE, created_at=posted_at - timedelta(days=3),
            ))
            invoice.external_payment_id = "BANK-" + number
            invoice.completed_at = posted_at
            assert await PaymentTransaction.finalize_credit(invoice, actor_id="operator")
            assert await invoice_gaps(paid, posted, {}) == {posted: {"invoice_missing_in_statement"}}
            assert not await invoice_gaps(paid, posted - timedelta(days=1), {})
            assert not await invoice_gaps(paid, posted, {paid: proof})
            assert await invoice_gaps(paid, posted, {paid: proof, posted: proof}) == {
                paid: {"duplicate_statement_days"}, posted: {"duplicate_statement_days"},
            }
            raise Rollback

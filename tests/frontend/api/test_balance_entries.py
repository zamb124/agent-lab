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
from core.models.balance_entry import BalanceEntry
from core.models.identity_models import Company
from core.models.payment_models import PaymentStatus
from core.models.payment_transaction import PaymentTransaction
from core.payments.reimbursement import RegisterControl, reconcile_registers
from core.utils.time import utcnow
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
        last=at.date(), gross=10000, net=9850, rows=1,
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

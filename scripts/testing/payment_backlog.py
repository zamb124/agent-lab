"""Replay a synthetic day of committed notifications in payment_restore.sh's disposable database."""

import asyncio
import os
import re
import sys
from decimal import Decimal
from time import monotonic

from oxyde import db, execute_raw

from core.models.balance_entry import BalanceEntry
from core.models.identity_models import Company
from core.models.payment_notification import PaymentNotification
from core.payments.service import PaymentService
from core.utils.time import utcnow


async def seed(start: int, count: int, age_hours: int) -> None:
    """The queue starts after durable ingestion. No network, webhook signature or customer data."""
    _ = await execute_raw(
        """
        WITH orders AS (
          INSERT INTO payment_transactions(transaction_id,company_id,user_id,amount,payment_provider,created_at,
                                           metadata,external_payment_id,status,balance_applied)
          SELECT 'load:'||i, 'probe','payer',100.01,'tinkoff',now()-$3::int*interval '1 hour',
                 '{"provider":"demo"}', (500000+i)::text,'pending',false
          FROM generate_series($1::int,$1::int+$2::int-1) i
          RETURNING transaction_id, external_payment_id, created_at
        )
        INSERT INTO payment_notifications(notification_id,provider,provider_name,transaction_id,
                                           external_payment_id,raw_data,processed,created_at,next_attempt_at)
        SELECT 'bank_'||transaction_id,'tinkoff','demo',transaction_id,external_payment_id,
               jsonb_build_object('OrderId',transaction_id,'PaymentId',external_payment_id,
                                  'Status','CONFIRMED','Amount',10001,'Success',true,'ErrorCode','0',
                                  'TerminalKey','[redacted]','Token','[redacted]'),false,created_at,created_at
        FROM orders
        """,
        [start, count, age_hours], using="shared",
    )


async def exercise() -> None:
    before = await Company.get("probe")
    if not before or before.balance_version != 1 or before.balance != Decimal("150.01000000000001"):
        raise RuntimeError("Requires the clean restore fixture")
    payments = PaymentService()
    await seed(0, 10000, 24)
    remaining = {f"load:{i}" for i in range(10000)}
    start = monotonic()
    for cycle in range(101):
        fresh = f"load:{10000 + cycle}"
        if cycle < 100:
            await seed(10000 + cycle, 1, 0)
            remaining.add(fresh)
        due = await PaymentNotification.recovery_batch_by_priority_asc(utcnow())
        assert len(due) == 100
        if cycle < 100:
            assert any(row.transaction_id == fresh for row in due)
        for row in due:
            event = await payments.handle_notification(row.notification_id)
            assert event.transaction_id and event.processed and not event.issue and not event.next_attempt_at
            remaining.remove(event.transaction_id)
        # Re-delivery of a committed event must leave both the projection and journal intact.
        _ = await payments.handle_notification(due[0].notification_id)
        company = await Company.get("probe")
        done = 100 * (cycle + 1)
        assert company and company.balance_version == 1 + done
        assert company.balance == before.balance + done * Decimal("100.01")
        if cycle % 10 == 0:
            oldest = await PaymentNotification.oldest_due_by_created_at_asc(utcnow())
            age = int((utcnow() - oldest.created_at).total_seconds()) if oldest else 0
            print(f"elapsed={monotonic()-start:.1f}s posted={done} pending={len(remaining)} oldest={age}s", flush=True)
    assert not remaining and not await PaymentNotification.recovery_batch_by_priority_asc(utcnow())
    entries = await BalanceEntry.for_company_by_position_asc("probe", after=1, limit=10101)
    assert len(entries) == 10100 and all(entry.delta == Decimal("100.01") for entry in entries)
    assert {e.reference for e in entries} == {f"load:{i}" for i in range(10100)}
    assert not await BalanceEntry.discrepancies_by_company_id_asc()


async def run(address: str) -> None:
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", address) or os.getenv("PAYMENT_RESTORE_LOAD") != "1":
        raise RuntimeError("Use PAYMENT_RESTORE_LOAD=1 bash scripts/testing/payment_restore.sh")
    await db.init(shared=f"postgresql://platform_user:{os.environ['POSTGRES_PASSWORD']}@{address}/platform_shared")
    try:
        await exercise()
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1]))

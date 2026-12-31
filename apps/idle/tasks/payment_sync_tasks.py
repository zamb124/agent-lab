"""
Периодическая сверка карточных пополнений и возвратов с банком.
"""

from __future__ import annotations

from datetime import timedelta

from apps.idle.di import Di
from apps.idle.tasks.task_names import TASK_LEDGER_AUDIT, TASK_PAYMENT_INBOX, TASK_PAYMENT_SYNC_TICK
from core.clients.payment.tinkoff_token import rubles_to_kopecks
from core.logging import get_logger
from core.models.balance_entry import BalanceEntry
from core.models.payment_models import ReceiptCopies
from core.models.payment_notification import PaymentNotification
from core.models.payment_transaction import PaymentTransaction
from core.payments.notifications import payment_case
from core.payments.service import PaymentService
from core.tasks import platform_task
from core.utils.time import utcnow
from core.worktracker.service import WorkItemService

logger = get_logger(__name__)


async def recover_notification(
    event: PaymentNotification, payments: PaymentService, work_items: WorkItemService,
) -> bool:
    """Recheck first. A transient gap between databases should not create a support case."""
    current = await payments.handle_notification(event.notification_id)
    if current.work_item_id or not current.issue:
        return False
    if current.created_at + timedelta(minutes=5) > utcnow():
        return False
    data = current.raw_data
    expected = None
    if current.issue in ("amount_mismatch", "partial_return"):
        order = await PaymentTransaction.by_transaction_id(data.OrderId)
        if order:
            expected = rubles_to_kopecks(order.amount)
    reference, title, description = payment_case(
        order_id=data.OrderId, payment_id=data.PaymentId, amount_kopecks=data.Amount, issue=current.issue,
        refund_receipt=current.is_return_receipt() if data.Status == "RECEIPT" else None,
        expected_kopecks=expected,
    )
    ticket = await work_items.open_payment_case(
        reference=reference, title=title, description=description,
        due_date=current.created_at + timedelta(hours=1),
    )
    return await PaymentNotification.mark_reported(current.notification_id, current.issue, ticket.work_item_id)


async def check_receipts(
    order: PaymentTransaction, copies: ReceiptCopies, work_items: WorkItemService,
) -> int:
    """Income and return copies are independent. Neither can settle or reverse a payment."""
    if not order.external_payment_id or order.receipt_check_at is None:
        raise ValueError("Missing receipt check details")
    missing = order.missing_receipts(copies)
    for refund in sorted(missing):
        reference, title, description = payment_case(
            order_id=order.transaction_id, payment_id=order.external_payment_id,
            amount_kopecks=rubles_to_kopecks(order.amount), issue="receipt_unavailable", refund_receipt=refund,
        )
        _ = await work_items.open_payment_case(
            reference=reference, title=title, description=description,
            due_date=order.receipt_check_at + timedelta(hours=1),
        )
    return len(missing) if await order.finish_receipt_check() else 0


@platform_task(TASK_PAYMENT_INBOX)
async def payment_inbox(
    schedule_task_id: str | None = None, company_id: str | None = None, *, di: Di,
) -> dict[str, int]:
    """Drain committed deliveries even when bank polling is disabled or Redis was restarted."""
    _ = schedule_task_id, company_id
    due = await PaymentNotification.due_by_next_attempt_at_and_notification_id_asc(utcnow(), 100)
    reported = 0
    failures = 0
    for event in due:
        try:
            if await recover_notification(event, di.payment_service, di.work_items):
                reported += 1
        except Exception as exc:
            failures += 1
            logger.error("payments.inbox_retry", notification_id=event.notification_id, reason=type(exc).__name__)
            await PaymentNotification.defer_failed_attempt(event)
    orders = await PaymentTransaction.due_receipts_by_receipt_check_at_and_transaction_id_asc(utcnow(), 100)
    receipts = await PaymentNotification.receipts_for_orders_by_created_at_asc({
        row.transaction_id: row.external_payment_id for row in orders if row.external_payment_id
    })
    missing = 0
    for order in orders:
        try:
            missing += await check_receipts(order, receipts.get(order.transaction_id, ReceiptCopies()), di.work_items)
        except Exception as exc:
            failures += 1
            logger.error("payments.inbox_retry", reason=type(exc).__name__)
            _ = await order.finish_receipt_check(retry=True)
    stats = {
        "checked": len(due), "reported": reported, "receipt_checks": len(orders),
        "missing_receipts": missing, "failed": failures,
    }
    logger.info("idle.payment_inbox", **stats)
    return stats


@platform_task(TASK_LEDGER_AUDIT)
async def ledger_audit(
    schedule_task_id: str | None = None, company_id: str | None = None, *, di: Di,
) -> dict[str, int]:
    """Inform the on-call engineer. Never automatically repair money from either side of a mismatch."""
    _ = schedule_task_id, di
    try:
        problems = await BalanceEntry.discrepancies_by_company_id_asc(company_id)
    except Exception as exc:
        logger.error("payments.ledger_error", reason=type(exc).__name__)
        raise
    for company, count in problems.items():
        logger.error("payments.ledger_conflict", company_id=company, count=count)
    stats = {"affected_companies": len(problems), "issues": sum(problems.values())}
    logger.info("idle.ledger_audit", **stats)
    return stats


@platform_task(TASK_PAYMENT_SYNC_TICK)
async def payment_sync_tick(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> dict[str, int]:
    _ = schedule_task_id, company_id
    if not di.payment_sync_service.sync_enabled:
        logger.debug("idle.payment_sync_tick")
        return {"companies_checked": 0, "total_updated": 0}
    stats = await di.payment_sync_service.sync_all_companies()

    logger.info(
        "idle.payment_sync_tick",
        companies=stats.companies_checked,
        pending=stats.total_pending,
        updated=stats.total_updated,
    )

    return {
        "companies_checked": stats.companies_checked,
        "total_pending": stats.total_pending,
        "total_updated": stats.total_updated,
    }

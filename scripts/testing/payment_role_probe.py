"""Transactional role probe for payment_restore.sh's synthetic cluster only."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from oxyde import atomic, execute_raw

from core.models.balance_entry import BalanceEntry
from core.models.billing_models import UsageRecord, UsageType
from core.models.identity_models import Company
from core.models.payment_models import PaymentProviderType, TinkoffNotificationPayload
from core.models.payment_notification import PaymentNotification
from core.models.payment_transaction import PaymentTransaction
from core.payments.notifications import verified_event
from core.payments.service import PaymentService
from core.utils.time import utcnow


class _RollbackProbe(Exception):
    pass


async def exercise() -> None:
    company_id = "probe:restricted"
    service = PaymentService()
    try:
        async with atomic(using="shared"):
            previous = (utcnow().replace(day=1) - timedelta(days=1)).replace(day=1)
            _ = await Company.objects.create(instance=Company(
                company_id=company_id, name="Synthetic", balance=Decimal(50), billing_period_start=previous,
            ))
            _ = await execute_raw("SET LOCAL ROLE payment_poster", [], using="shared")
            card = await PaymentTransaction.reserve(PaymentTransaction(
                transaction_id="role:card", company_id=company_id, user_id="payer", amount=Decimal("100.01"),
                payment_provider=PaymentProviderType.TINKOFF, metadata={"provider": "demo", "order_id": "order:role"},
            ))
            _ = await PaymentTransaction.bind_checkout(card.transaction_id, "345678", "https://example.test/checkout")
            for status in ("CONFIRMED", "REFUNDED"):
                event = await PaymentNotification.accept(verified_event("demo", TinkoffNotificationPayload(
                    TerminalKey="demo", Token="demo", OrderId=card.transaction_id, PaymentId="345678",
                    Success=True, ErrorCode="0", Status=status, Amount=10001,
                )))
                for _ in range(2):
                    saved = await service.handle_notification(event.notification_id)
                    assert saved.processed and not saved.issue
            # This exercises the posting step only. The HTTP suite covers invoice authorization and PDF checks.
            invoice = await PaymentTransaction.reserve(PaymentTransaction(
                transaction_id="role:invoice", company_id=company_id, user_id="payer", amount=Decimal(120),
                payment_provider=PaymentProviderType.INVOICE,
            ))
            invoice.external_payment_id = "BANK-101"
            invoice.completed_at = utcnow()
            assert await PaymentTransaction.finalize_credit(invoice, actor_id="operator")
            operation = uuid4()
            for _ in range(2):
                _ = await service.apply_balance_grant(
                    company_id=company_id, grantor_user_id="operator", amount=5.0, operation_id=operation,
                )
            usage = await UsageRecord.objects.create(instance=UsageRecord(
                usage_id="role:usage", user_id="payer", company_id=company_id, cost=Decimal("0.0001"),
                usage_type=UsageType.TOOL_CALL, resource_name="probe",
            ))
            company = await Company.lock_by_id(company_id)
            await company.post_locked_balance_delta(-usage.cost, kind="usage", reference=usage.usage_id, actor_id="payer")
            assert await Company.start_billing_period(company_id)
            assert not await Company.start_billing_period(company_id)
            _ = await execute_raw("SET CONSTRAINTS ALL IMMEDIATE", [], using="shared")
            current = await Company.get(company_id)
            assert current and current.balance == Decimal("174.9999") and current.current_month_spent == 0
            assert current.balance_version == 6 and not await BalanceEntry.discrepancies_by_company_id_asc(company_id)
            raise _RollbackProbe
    except _RollbackProbe:
        assert not await Company.get(company_id)

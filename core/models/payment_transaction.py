"""Транзакция пополнения баланса. Глобальная таблица: webhook без сессии плательщика."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import ClassVar, Literal, Self

from oxyde import Field as DbField
from oxyde import Index, Q, atomic
from oxyde.exceptions import UniqueViolationError

from core.models.external_payment_claim import ExternalPaymentClaim, PaymentAlreadyClaimed
from core.models.identity_models import Company
from core.models.payment_models import PaymentProviderType, PaymentStatus, ReceiptCopies
from core.models.platform_model import PlatformModel, instant_field, numeric_field
from core.pagination import OffsetPage
from core.types import JsonObject
from core.utils.time import utcnow

_HISTORY_MAX_LIMIT = 200


class PaymentTransaction(PlatformModel):
    """Карты и гранты — ``{company_id}:{suffix}``, счета — ``LX-{quote_id}``."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    transaction_id: str = DbField(db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "payment_transactions"
        indexes: list[Index] = [
            Index(["company_id", "created_at"]),
            Index(["status", "created_at"]),
            Index(["payment_provider", "status", "next_check_at"]),
            Index(["receipt_check_at", "transaction_id"]),
        ]

    company_id: str = DbField(db_index=True)
    user_id: str = DbField()
    amount: Decimal = numeric_field()
    status: PaymentStatus = DbField(default=PaymentStatus.PENDING, db_index=True)
    payment_provider: PaymentProviderType = DbField()
    external_payment_id: str | None = DbField(default=None)
    payment_url: str | None = DbField(default=None)
    created_at: datetime = instant_field(
        default_factory=utcnow,
        db_index=True,
    )
    completed_at: datetime | None = instant_field(default=None)
    next_check_at: datetime | None = instant_field(default=None)
    receipt_check_at: datetime | None = instant_field(default=None)
    metadata: JsonObject = DbField(default_factory=dict)
    balance_applied: bool = DbField(default=False)

    @classmethod
    async def lock_by_transaction_id(cls, transaction_id: str) -> Self | None:
        return await cls.objects.filter(transaction_id=transaction_id).for_update().get_or_none()

    @classmethod
    async def by_transaction_id(cls, transaction_id: str) -> Self | None:
        if transaction_id.strip() == "":
            raise ValueError("transaction_id is required")
        return await cls.get(transaction_id)

    @classmethod
    async def settled_invoices_by_completed_at_asc(cls, start: datetime, end: datetime) -> list[Self]:
        """Independent selection for the consolidated bank statement, including pre-ledger credits."""
        return await cls.objects.filter(
            payment_provider=PaymentProviderType.INVOICE, balance_applied=True,
            completed_at__gte=start, completed_at__lt=end,
        ).order_by("completed_at", "transaction_id").all()

    @classmethod
    async def page_for_company_by_created_at_desc(
        cls,
        company_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        payment_provider: PaymentProviderType | None = None,
    ) -> OffsetPage[PaymentTransaction]:
        """Страница истории компании, ORDER BY created_at DESC."""
        if company_id.strip() == "":
            raise ValueError("company_id is required")
        if limit < 1 or limit > _HISTORY_MAX_LIMIT:
            raise ValueError(f"limit must be between 1 and {_HISTORY_MAX_LIMIT}")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        query = cls.objects.filter(company_id=company_id).order_by("-created_at", "-transaction_id")
        if payment_provider is not None:
            query = query.filter(payment_provider=payment_provider)
        total = await query.count()
        items = await query.offset(offset).limit(limit).all()
        return OffsetPage[PaymentTransaction].model_validate(
            {
                "items": items,
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        )

    @classmethod
    async def platform_page_by_created_at_and_transaction_id_desc(
        cls, *, provider: PaymentProviderType | None, status: PaymentStatus | None,
        reference: str, offset: int, limit: int, company_id: str | None = None,
    ) -> OffsetPage[PaymentTransaction]:
        query = cls.objects.order_by("-created_at", "-transaction_id")
        if company_id is not None:
            query = query.filter(company_id=company_id)
        if provider:
            query = query.filter(payment_provider=provider)
        if status:
            query = query.filter(status=status)
        if reference:
            query = query.filter(
                Q(transaction_id=reference) | Q(external_payment_id=reference)
                | Q(payment_provider=PaymentProviderType.INVOICE, external_payment_id=reference.upper()),
            )
        return OffsetPage[PaymentTransaction].model_validate({
            "items": await query.offset(offset).limit(limit).all(), "total": await query.count(),
            "limit": limit, "offset": offset,
        })

    def has_receipt_terms(self) -> bool:
        reference = self.metadata.get("order_id")
        return (
            self.payment_provider == PaymentProviderType.TINKOFF
            and isinstance(reference, str) and reference.startswith("order:")
        )

    def missing_receipts(self, copies: ReceiptCopies) -> set[bool]:
        """A refund receipt cannot replace the original receipt or vice versa."""
        expected = set[bool]()
        if self.balance_applied:
            expected.add(False)
        if self.status == PaymentStatus.REFUNDED:
            expected.add(True)
        return expected.difference(link.refund for link in copies.links)

    def receipt_status(self, copies: ReceiptCopies) -> Literal["waiting", "error", "ready"]:
        missing = self.missing_receipts(copies)
        if not missing:
            return "ready"
        if missing & copies.failed or (self.has_receipt_terms() and self.receipt_check_at is None):
            return "error"
        return "waiting"

    def _schedule_receipt_check(self) -> None:
        if self.has_receipt_terms():
            self.receipt_check_at = utcnow() + timedelta(minutes=15)

    @classmethod
    async def due_receipts_by_receipt_check_at_and_transaction_id_asc(cls, now: datetime, limit: int) -> list[Self]:
        return await cls.objects.filter(
            payment_provider=PaymentProviderType.TINKOFF, receipt_check_at__lte=now,
        ).order_by("receipt_check_at", "transaction_id").limit(limit).all()

    async def finish_receipt_check(self, *, retry: bool = False) -> bool:
        # Do not clear the new deadline if the payment was refunded during inspection.
        updated = await type(self).objects.filter(
            transaction_id=self.transaction_id, receipt_check_at=self.receipt_check_at, status=self.status,
        ).update(receipt_check_at=utcnow() + timedelta(minutes=1) if retry else None)
        return updated == 1

    @classmethod
    async def due_for_reconciliation_by_due_at_asc(
        cls, company_id: str | None, now: datetime, limit: int,
    ) -> list[Self]:
        """Give pending orders priority without starving checks for missed refunds."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if company_id is not None and not company_id.strip():
            raise ValueError("company_id is required")

        async def batch_by_due_at_asc(pending: bool) -> list[Self]:
            query = cls.objects.filter(payment_provider=PaymentProviderType.TINKOFF)
            if company_id is not None:
                query = query.filter(company_id=company_id)
            if pending:
                query = query.filter(
                    Q(status=PaymentStatus.PENDING) | Q(status=PaymentStatus.FAILED, next_check_at__isnull=False),
                )
            else:
                query = query.filter(status__in=[PaymentStatus.SUCCESS, PaymentStatus.REVIEW], external_payment_id__isnull=False)
            fresh = await query.filter(next_check_at__isnull=True).order_by("created_at", "transaction_id").limit(limit).all()
            retries = await query.filter(next_check_at__lte=now).order_by("next_check_at", "transaction_id").limit(limit).all()
            rows = {item.transaction_id: item for item in [*fresh, *retries]}
            return sorted(rows.values(), key=lambda t: (t.next_check_at or t.created_at, t.transaction_id))[:limit]

        pending = await batch_by_due_at_asc(True)
        settled = await batch_by_due_at_asc(False)
        if limit == 1:
            return sorted(pending + settled, key=lambda t: t.next_check_at or t.created_at)[:1]
        reserved = min(len(settled), max(1, limit // 5))
        selected = pending[:limit - reserved]
        ids = {row.transaction_id for row in selected}
        return selected + [row for row in settled if row.transaction_id not in ids][:limit - len(selected)]

    async def reserve_bank_check(self, until: datetime) -> bool:
        """Lease a single order. A lost worker releases it through the deadline."""
        async with atomic(using="shared"):
            stored = await self.lock_by_transaction_id(self.transaction_id)
            if not stored or stored.next_check_at != self.next_check_at or stored.status != self.status:
                return False
            stored.next_check_at = until
            _ = await stored.save(update_fields=["next_check_at"])
            return True

    @classmethod
    async def reschedule_bank_check(cls, order_id: str, lease: datetime, due: datetime | None) -> None:
        _ = await cls.objects.filter(transaction_id=order_id, next_check_at=lease).update(next_check_at=due)

    @classmethod
    async def reserve(cls, order: Self) -> Self:
        return await cls.objects.create(instance=order)

    @classmethod
    async def bind_checkout(cls, order_id: str, external_id: str, url: str) -> Self:
        """A callback may already have won the race with Init."""
        async with atomic(using="shared"):
            row = await cls.objects.filter(transaction_id=order_id).for_update().get()
            if not external_id or (row.external_payment_id and row.external_payment_id != external_id):
                raise ValueError("Payment identifier mismatch")
            if row.status == PaymentStatus.PENDING:
                row.external_payment_id = external_id
                row.payment_url = url
                _ = await row.save(update_fields=["external_payment_id", "payment_url"])
            return row

    @classmethod
    async def apply_return(cls, payment: Self, *, full: bool, reported_kopecks: int) -> bool:
        """Only a matched full return cancels the credit. Partial events are not cumulative."""
        if not payment.external_payment_id or payment.payment_provider != PaymentProviderType.TINKOFF:
            raise ValueError("Missing bank reference")
        async with atomic(using="shared"):
            row = await cls.objects.filter(transaction_id=payment.transaction_id).for_update().get()
            row.verify_payment(payment)
            if row.status == PaymentStatus.REFUNDED or (row.status == PaymentStatus.REVIEW and not full):
                return False
            if reported_kopecks <= 0 or (full and row.amount * 100 != reported_kopecks):
                raise ValueError("Invalid bank refund amount")
            # A return can arrive before capture. The ID is still consumed even when
            # no balance adjustment is due. A later capture cannot fund a second order.
            if not row.balance_applied:
                claim = await ExternalPaymentClaim.get(f"{row.payment_provider.value}:{payment.external_payment_id}")
                if claim is None:
                    await ExternalPaymentClaim.claim(
                        payment_provider=row.payment_provider, external_payment_id=payment.external_payment_id,
                        transaction_id=row.transaction_id,
                    )
                elif claim.transaction_id != row.transaction_id:
                    raise PaymentAlreadyClaimed("Bank refund belongs to another order")
            row.external_payment_id = payment.external_payment_id
            row.payment_url = None
            row.completed_at = utcnow()
            row.metadata = {**row.metadata, "return_reported_kopecks": reported_kopecks}
            if full:
                row.status = PaymentStatus.REFUNDED
                row._schedule_receipt_check()
            else:
                row.status = PaymentStatus.REVIEW
            _ = await row.save(update_fields=[
                "external_payment_id", "payment_url", "completed_at", "metadata", "status", "receipt_check_at",
            ])
            if full and row.balance_applied:
                _ = await Company.add_balance(
                    row.company_id, -row.amount, kind="refund", reference=row.transaction_id, actor_id="bank",
                )
            return True

    @classmethod
    async def close_pending(cls, payment: Self) -> bool:
        async with atomic(using="shared"):
            row = await cls.objects.filter(transaction_id=payment.transaction_id).for_update().get()
            if row.status != PaymentStatus.PENDING or row.balance_applied:
                return False
            row.verify_payment(payment)
            row.status = payment.status
            row.next_check_at = None
            row.external_payment_id = payment.external_payment_id
            row.completed_at = payment.completed_at
            _ = await row.save(update_fields=["status", "next_check_at", "external_payment_id", "completed_at"])
            return True

    def verify_payment(self, incoming: Self) -> None:
        if (self.company_id != incoming.company_id or self.amount != incoming.amount
                or self.payment_provider != incoming.payment_provider
                or self.external_payment_id and self.external_payment_id != incoming.external_payment_id):
            raise ValueError("Payment does not match the stored order")

    @classmethod
    async def finalize_credit(
        cls, transaction: Self, *, bank_reconciled: bool = False, actor_id: str | None = None,
    ) -> Company | None:
        """Ставит success, claim внешней операции и зачисление в одной транзакции shared.

        Повтор после ``balance_applied`` возвращает None. Строки ещё нет (грант) — вставка.
        """
        if transaction.balance_applied:
            return None
        async with atomic(using="shared"):
            stored = await cls.lock_by_transaction_id(transaction.transaction_id)
            if stored is not None:
                if stored.balance_applied or stored.status not in (PaymentStatus.PENDING, PaymentStatus.FAILED):
                    return None
                stored.verify_payment(transaction)
                if stored.status == PaymentStatus.FAILED:
                    # Contradictory callbacks cannot post money. Only a matching
                    # CheckOrder capture can resolve a previous rejection.
                    if stored.payment_provider != PaymentProviderType.TINKOFF:
                        return None
                    if not bank_reconciled:
                        stored.next_check_at = utcnow()
                        _ = await stored.save(update_fields=["next_check_at"])
                        return None
            elif transaction.payment_provider != PaymentProviderType.GRANT:
                raise ValueError("Missing payment order")
            effective = stored if stored is not None else transaction
            effective.status = PaymentStatus.SUCCESS
            effective.external_payment_id = transaction.external_payment_id
            effective.completed_at = transaction.completed_at
            effective.balance_applied = True
            effective._schedule_receipt_check()
            external_payment_id = effective.external_payment_id
            if external_payment_id == "":
                raise ValueError("external_payment_id must be non-empty")
            if external_payment_id is not None:
                await ExternalPaymentClaim.claim(
                    payment_provider=effective.payment_provider,
                    external_payment_id=external_payment_id,
                    transaction_id=effective.transaction_id,
                )
            if stored is None:
                try:
                    _ = await cls.objects.create(instance=effective)
                except UniqueViolationError:
                    raced = (
                        await cls.objects.filter(transaction_id=transaction.transaction_id)
                        .for_update()
                        .get()
                    )
                    if raced.balance_applied:
                        return None
                    raise
            else:
                _ = await effective.save(update_fields=[
                    "status", "external_payment_id", "completed_at", "balance_applied", "receipt_check_at",
                ])
            return await Company.add_balance(
                effective.company_id, effective.amount, kind=effective.payment_provider.value,
                reference=effective.transaction_id, actor_id=actor_id or effective.user_id,
            )

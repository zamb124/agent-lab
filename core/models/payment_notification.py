"""Webhook платёжного провайдера."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import ClassVar, Self
from urllib.parse import urlsplit

from oxyde import Field as DbField
from oxyde import Index, atomic
from oxyde.exceptions import UniqueViolationError

from core.models.payment_models import (
    FiscalReceiptLink,
    PaymentProviderType,
    PaymentStatus,
    ReceiptCopies,
    TinkoffNotificationPayload,
)
from core.models.payment_transaction import PaymentTransaction
from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow


class PaymentNotification(PlatformModel):
    """Сохранённое уведомление провайдера. Повторная обработка читает ту же строку."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    notification_id: str = DbField(db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "payment_notifications"
        indexes: list[Index] = [Index(["next_attempt_at", "notification_id"])]

    provider: PaymentProviderType = DbField()
    transaction_id: str | None = DbField(default=None, db_index=True)
    external_payment_id: str | None = DbField(default=None)
    raw_data: TinkoffNotificationPayload = DbField(db_type="JSONB")
    processed: bool = DbField(default=False)
    created_at: datetime = instant_field(default_factory=utcnow)
    provider_name: str | None = DbField(default=None)
    next_attempt_at: datetime | None = instant_field(default=None)
    issue: str | None = DbField(default=None)
    work_item_id: str | None = DbField(default=None)

    @classmethod
    async def accept(cls, event: Self) -> Self:
        """Insert once. Delivery retries must never reset a completed event or its age."""
        existing = await cls.get(event.notification_id)
        if existing is not None:
            return existing
        try:
            async with atomic(using="shared"):
                return await cls.objects.create(instance=event)
        except UniqueViolationError:
            return await cls.objects.filter(notification_id=event.notification_id).get()

    @classmethod
    async def lock_by_notification_id(cls, notification_id: str) -> Self:
        return await cls.objects.filter(notification_id=notification_id).for_update().get()

    @classmethod
    async def due_by_next_attempt_at_and_notification_id_asc(cls, now: datetime, limit: int) -> list[Self]:
        return await cls.objects.filter(next_attempt_at__lte=now).order_by(
            "next_attempt_at", "notification_id",
        ).limit(limit).all()

    @classmethod
    async def recovery_batch_by_priority_asc(cls, now: datetime, limit: int = 100) -> list[Self]:
        """Reserve up to 10% for recent deliveries when replaying an older backlog."""
        due = await cls.due_by_next_attempt_at_and_notification_id_asc(now, limit)
        cutoff = now - timedelta(minutes=5)
        if len(due) < limit or limit < 10 or any(item.created_at >= cutoff for item in due):
            return due
        fresh = await cls.objects.filter(next_attempt_at__lte=now, created_at__gte=cutoff).order_by(
            "next_attempt_at", "notification_id",
        ).limit(limit // 10).all()
        return fresh + due[:limit - len(fresh)]

    @classmethod
    async def oldest_due_by_created_at_asc(cls, now: datetime) -> Self | None:
        return await cls.objects.filter(next_attempt_at__lte=now).order_by("created_at").first()

    async def record_result(self, issue: str | None, *, processed: bool) -> None:
        """Only the locked handler may acknowledge a payment or schedule its recovery."""
        self.issue = issue
        self.processed = processed
        self.next_attempt_at = None
        if issue and not self.work_item_id:
            self.next_attempt_at = utcnow() + timedelta(minutes=1)
        _ = await self.save(update_fields=["issue", "processed", "next_attempt_at"])

    @classmethod
    async def mark_reported(cls, notification_id: str, issue: str, work_item_id: str) -> bool:
        updated = await cls.objects.filter(notification_id=notification_id, issue=issue, work_item_id__isnull=True).update(
            work_item_id=work_item_id, next_attempt_at=None,
        )
        return updated == 1

    async def has_replacement_receipt(self, order: PaymentTransaction) -> bool:
        """A corrected link for this document can arrive before escalation."""
        data = self.raw_data
        matches = await type(self).objects.filter(
            transaction_id=self.transaction_id, external_payment_id=self.external_payment_id,
            provider_name=self.provider_name, processed=True, notification_id__startswith="fiscal_",
        ).all()
        for other in matches:
            if other.raw_data.OrderId != order.transaction_id or other.raw_data.PaymentId != order.external_payment_id:
                continue
            link, _ = other.checked_receipt(order)
            if not link or other.issue:
                continue
            kind = self.receipt_refund()
            if link.refund != self.failed_receipt_target(order):
                continue
            if (kind is None or data.Amount != other.raw_data.Amount) and not (data.FnNumber and data.FiscalDocumentNumber):
                continue
            if data.FnNumber and str(other.raw_data.FnNumber) != str(data.FnNumber):
                continue
            if data.FiscalDocumentNumber and str(other.raw_data.FiscalDocumentNumber) != str(data.FiscalDocumentNumber):
                continue
            return True
        return False

    @classmethod
    async def defer_failed_attempt(cls, event: Self) -> None:
        _ = await cls.objects.filter(
            notification_id=event.notification_id, next_attempt_at=event.next_attempt_at,
        ).update(next_attempt_at=utcnow() + timedelta(minutes=1))

    def receipt_refund(self) -> bool | None:
        """Only recognized full-sale and return types can satisfy a receipt expectation."""
        kind = str(self.raw_data.Type).strip().lower().replace("_", "")
        if kind in {"1", "income", "sell"}:
            return False
        if kind in {"2", "incomereturn", "sellreturn", "refund"}:
            return True
        return None

    def failed_receipt_target(self, order: PaymentTransaction) -> bool:
        """An untyped failure can only affect the document already due at delivery time."""
        kind = self.receipt_refund()
        if kind is not None:
            return kind
        return (order.status == PaymentStatus.REFUNDED and order.completed_at is not None
                and self.created_at >= order.completed_at)

    def checked_receipt(self, order: PaymentTransaction) -> tuple[FiscalReceiptLink | None, str | None]:
        if self.raw_data.Amount <= 0 or self.raw_data.Amount != order.amount * 100:
            return None, "amount_mismatch"
        if self.receipt_refund() is None:
            return None, "unknown_receipt_type"
        link = self.receipt_link()
        return link, None if link else "receipt_unavailable"

    def receipt_link(self) -> FiscalReceiptLink | None:
        data = self.raw_data
        url = data.Url
        refund = self.receipt_refund()
        if refund is None or data.Status != "RECEIPT" or not data.Success or data.ErrorCode != "0" or not url:
            return None
        if len(url) > 4096 or "\\" in url or any(ord(char) <= 32 for char in url):
            return None
        try:
            target = urlsplit(url)
            host = target.hostname
            if (target.scheme != "https" or not host or "." not in host or not host.isascii()
                    or not host.rsplit(".", 1)[-1].isalpha() or host.endswith((".local", ".localhost"))
                    or target.username is not None or target.port not in (None, 443)):
                return None
        except ValueError:
            return None
        return FiscalReceiptLink(url=url, refund=refund)

    @classmethod
    async def receipts_for_orders_by_created_at_asc(cls, orders: dict[str, PaymentTransaction]) -> dict[str, ReceiptCopies]:
        """Only signed receipts matching both identifiers of the viewer's own orders."""
        if not orders:
            return {}
        rows = await cls.objects.filter(
            transaction_id__in=list(orders), provider=PaymentProviderType.TINKOFF, processed=True,
            notification_id__startswith="fiscal_",
        ).order_by("created_at", "notification_id").all()
        result: dict[str, ReceiptCopies] = {}
        for row in rows:
            key = row.transaction_id
            if not key or (order := orders.get(key)) is None:
                continue
            if (not order.external_payment_id or row.external_payment_id != order.external_payment_id
                    or row.provider_name != order.metadata.get("provider", row.provider_name)
                    or row.raw_data.OrderId != key or row.raw_data.PaymentId != order.external_payment_id):
                continue
            copies = result.setdefault(key, ReceiptCopies())
            link, _ = row.checked_receipt(order)
            if not link:
                copies.failed.add(row.failed_receipt_target(order))
            elif link not in copies.links:
                copies.links.append(link)
        return result

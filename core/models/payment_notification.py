"""Webhook платёжного провайдера."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar
from urllib.parse import urlsplit

from oxyde import Field as DbField

from core.models.payment_models import (
    FiscalReceiptLink,
    PaymentProviderType,
    TinkoffNotificationPayload,
)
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

    provider: PaymentProviderType = DbField()
    transaction_id: str | None = DbField(default=None, db_index=True)
    external_payment_id: str | None = DbField(default=None)
    raw_data: TinkoffNotificationPayload = DbField(db_type="JSONB")
    processed: bool = DbField(default=False)
    created_at: datetime = instant_field(default_factory=utcnow)

    def receipt_link(self) -> FiscalReceiptLink | None:
        data = self.raw_data
        url = data.Url
        if data.Status != "RECEIPT" or not data.Success or data.ErrorCode != "0" or not url:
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
        kind = str(data.Type).lower().replace("_", "")
        return FiscalReceiptLink(url=url, refund="return" in kind or "refund" in kind or kind == "2")

    @classmethod
    async def receipts_for_orders_by_created_at_asc(cls, orders: dict[str, str]) -> dict[str, list[FiscalReceiptLink]]:
        """Only signed receipts matching both identifiers of the viewer's own orders."""
        if not orders:
            return {}
        rows = await cls.objects.filter(
            transaction_id__in=list(orders), provider=PaymentProviderType.TINKOFF, processed=True,
            notification_id__startswith="fiscal_",
        ).order_by("created_at", "notification_id").all()
        result: dict[str, list[FiscalReceiptLink]] = {}
        for row in rows:
            key = row.transaction_id
            if not key or row.external_payment_id != orders.get(key) or row.raw_data.Status != "RECEIPT":
                continue
            links = result.setdefault(key, [])
            link = row.receipt_link()
            if link and link not in links:
                links.append(link)
        return result

    @classmethod
    async def delete_for_transaction(cls, transaction_id: str) -> int:
        return await cls.objects.filter(transaction_id=transaction_id).delete()

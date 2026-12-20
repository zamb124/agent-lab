"""Webhook платёжного провайдера."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from oxyde import Field as DbField

from core.models.payment_models import PaymentProviderType, TinkoffNotificationPayload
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

    @classmethod
    async def delete_for_transaction(cls, transaction_id: str) -> int:
        return await cls.objects.filter(transaction_id=transaction_id).delete()

"""Транзакция пополнения баланса. Глобальная таблица: webhook без сессии плательщика."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, atomic
from oxyde.exceptions import UniqueViolationError

from core.models.external_payment_claim import ExternalPaymentClaim
from core.models.identity_models import Company
from core.models.payment_models import PaymentProviderType, PaymentStatus
from core.models.payment_notification import PaymentNotification
from core.models.platform_model import PlatformModel, instant_field
from core.pagination import OffsetPage
from core.types import JsonObject
from core.utils.time import utcnow

_HISTORY_MAX_LIMIT = 200


class PaymentTransaction(PlatformModel):
    """Пополнение баланса компании. ``transaction_id`` — ``{company_id}:{suffix}``."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    transaction_id: str = DbField(db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "payment_transactions"
        indexes: list[Index] = [
            Index(["company_id", "created_at"]),
            Index(["status", "created_at"]),
        ]

    company_id: str = DbField(db_index=True)
    user_id: str = DbField()
    amount: float = DbField()
    status: PaymentStatus = DbField(default=PaymentStatus.PENDING, db_index=True)
    payment_provider: PaymentProviderType = DbField()
    external_payment_id: str | None = DbField(default=None)
    payment_url: str | None = DbField(default=None)
    created_at: datetime = instant_field(
        default_factory=utcnow,
        db_index=True,
    )
    completed_at: datetime | None = instant_field(default=None)
    metadata: JsonObject = DbField(default_factory=dict)
    balance_applied: bool = DbField(default=False)

    @classmethod
    async def by_transaction_id(cls, transaction_id: str) -> Self | None:
        if transaction_id.strip() == "":
            raise ValueError("transaction_id is required")
        return await cls.get(transaction_id)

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
        query = cls.objects.filter(company_id=company_id).order_by("-created_at")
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
    async def list_pending_by_created_at_asc(
        cls,
        *,
        company_id: str | None,
        created_before: datetime,
        limit: int,
    ) -> list[Self]:
        """Pending старше границы, ORDER BY created_at ASC. company_id=None — все компании."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        query = cls.objects.filter(
            status=PaymentStatus.PENDING,
            created_at__lt=created_before,
        )
        if company_id is not None:
            if company_id.strip() == "":
                raise ValueError("company_id is required")
            query = query.filter(company_id=company_id)
        return await query.order_by("created_at").limit(limit).all()

    @classmethod
    async def list_pending_by_created_at_desc(
        cls,
        *,
        company_id: str | None,
        created_after: datetime,
        limit: int,
    ) -> list[Self]:
        """Pending не старше границы, ORDER BY created_at DESC. company_id=None — все компании."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        query = cls.objects.filter(
            status=PaymentStatus.PENDING,
            created_at__gte=created_after,
        )
        if company_id is not None:
            if company_id.strip() == "":
                raise ValueError("company_id is required")
            query = query.filter(company_id=company_id)
        return await query.order_by("-created_at").limit(limit).all()

    @classmethod
    async def finalize_credit(cls, transaction: Self) -> Company | None:
        """Ставит success, claim внешней операции и зачисление в одной транзакции shared.

        Повтор после ``balance_applied`` возвращает None. Строки ещё нет (грант) — вставка.
        """
        if transaction.balance_applied:
            return None
        async with atomic(using="shared"):
            stored = (
                await cls.objects.filter(transaction_id=transaction.transaction_id)
                .for_update()
                .get_or_none()
            )
            if stored is not None and stored.balance_applied:
                return None
            effective = stored if stored is not None else transaction
            effective.status = PaymentStatus.SUCCESS
            effective.external_payment_id = transaction.external_payment_id
            effective.completed_at = transaction.completed_at
            effective.balance_applied = True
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
                _ = await effective.save()
            return await Company.add_balance(effective.company_id, effective.amount)

    @classmethod
    async def delete_for_company(cls, company_id: str) -> int:
        rows = await cls.objects.filter(company_id=company_id).all()
        for row in rows:
            _ = await PaymentNotification.delete_for_transaction(row.transaction_id)
            _ = await ExternalPaymentClaim.delete_for_transaction(row.transaction_id)
        return await cls.objects.filter(company_id=company_id).delete()

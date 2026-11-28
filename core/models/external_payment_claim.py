"""Привязка внешней операции провайдера к одной транзакции платформы."""

from __future__ import annotations

from typing import ClassVar

from oxyde import Field as DbField
from oxyde.exceptions import UniqueViolationError

from core.models.payment_models import PaymentProviderType
from core.models.platform_model import PlatformModel


class ExternalPaymentClaim(PlatformModel):
    """Одна внешняя операция провайдера принадлежит одной транзакции."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    claim_id: str = DbField(db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "external_payment_claims"

    payment_provider: PaymentProviderType = DbField()
    external_payment_id: str = DbField(db_type="TEXT")
    transaction_id: str = DbField(db_index=True)

    @classmethod
    async def claim(
        cls,
        *,
        payment_provider: PaymentProviderType,
        external_payment_id: str,
        transaction_id: str,
    ) -> None:
        """Фиксирует пару (провайдер, внешний id). Повтор другой транзакции — ошибка."""
        if external_payment_id == "":
            raise ValueError("external_payment_id must be non-empty")
        try:
            _ = await cls.objects.create(
                instance=cls(
                    claim_id=f"{payment_provider.value}:{external_payment_id}",
                    payment_provider=payment_provider,
                    external_payment_id=external_payment_id,
                    transaction_id=transaction_id,
                )
            )
        except UniqueViolationError as exc:
            raise ValueError(
                "External payment operation is already linked to another transaction: "
                + external_payment_id
            ) from exc

    @classmethod
    async def delete_for_transaction(cls, transaction_id: str) -> int:
        return await cls.objects.filter(transaction_id=transaction_id).delete()

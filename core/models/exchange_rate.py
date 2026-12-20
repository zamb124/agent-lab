"""Курс валюты, снятый с внешнего источника. История не перезаписывается."""

from __future__ import annotations

from datetime import date, datetime
from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index

from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow


class ExchangeRate(PlatformModel):
    """Пара валют и курс на дату источника. ``latest_for_pair_by_fetched_at_desc`` — последний съём."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    rate_id: str = DbField(db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "exchange_rates"
        indexes: list[Index] = [
            Index(["base_currency", "quote_currency", "fetched_at"]),
        ]

    base_currency: str = DbField(max_length=3)
    quote_currency: str = DbField(max_length=3)
    rate: float = DbField()
    effective_on: date = DbField()
    fetched_at: datetime = instant_field(db_index=True)

    @classmethod
    async def latest_for_pair_by_fetched_at_desc(
        cls,
        base_currency: str,
        quote_currency: str,
    ) -> Self | None:
        """Последний съём пары. Нет строки — None."""
        if len(base_currency) != 3 or len(quote_currency) != 3:
            raise ValueError("currency code must be 3 letters")
        rows = await (
            cls.objects.filter(
                base_currency=base_currency,
                quote_currency=quote_currency,
            )
            .order_by("-fetched_at")
            .limit(1)
            .all()
        )
        if not rows:
            return None
        return rows[0]

    @classmethod
    async def record(
        cls,
        *,
        base_currency: str,
        quote_currency: str,
        rate: float,
        effective_on: date,
    ) -> Self:
        if rate <= 0:
            raise ValueError("exchange rate must be positive")
        row = cls(
            rate_id=str(uuid4()),
            base_currency=base_currency,
            quote_currency=quote_currency,
            rate=rate,
            effective_on=effective_on,
            fetched_at=utcnow(),
        )
        _ = await cls.set(row)
        return row

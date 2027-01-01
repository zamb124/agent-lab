"""Расчёт Managed по подтверждённой цене поставщика или зафиксированным ставкам токенов."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from typing import Annotated, Literal

from linnex_native import (
    charge_units,
    charge_usd,
    quote_tokens,
    remaining_amount,
    token_rates,
    validate_prompt,
)
from pydantic import Field, StrictInt

from core.models.base import StrictBaseModel
from core.models.billing_models import TariffPlan
from core.models.exchange_rate import ExchangeRate


def remaining_rub(limit: Decimal | float, *charges: Decimal) -> Decimal:
    """Compare prices and holds without rounding to the Python decimal context."""
    return Decimal(remaining_amount(str(limit), [str(charge) for charge in charges]))


def unit_total(price: Decimal, quantity: int) -> Decimal:
    """One exact total for the preview, hold, settlement and transaction history."""
    try:
        return Decimal(charge_units(str(price), quantity))
    except OverflowError as error:
        raise ValueError("Invalid resource quantity") from error


@dataclass(frozen=True, slots=True)
class ModelTariff:
    plan: TariffPlan
    multiplier: Decimal
    rate_id: str
    rate_date: str
    rub_per_usd: Decimal

    @classmethod
    def capture(cls, plan: TariffPlan, multiplier: float, rate: ExchangeRate) -> ModelTariff:
        if not isfinite(multiplier) or multiplier < 0:
            raise ValueError("Invalid model tariff multiplier")
        if (rate.base_currency, rate.quote_currency) != ("USD", "RUB"):
            raise ValueError("Expected USD/RUB rate")
        if not isfinite(rate.rate) or rate.rate <= 0:
            raise ValueError("Invalid USD/RUB rate")
        return cls(
            plan,
            Decimal(str(multiplier)),
            rate.rate_id,
            rate.effective_on.isoformat(),
            Decimal(str(rate.rate)),
        )

    def charge(self, usd: float | Decimal) -> Decimal:
        return Decimal(charge_usd(str(usd), str(self.rub_per_usd), str(self.multiplier)))


type _CacheCount = Annotated[StrictInt, Field(ge=0, le=2**64 - 1)]


class ResponseWrites(StrictBaseModel):
    ttl_30m_tokens: _CacheCount
    ttl_12h_tokens: _CacheCount


class PromptCacheCounts(StrictBaseModel):
    cached_tokens: _CacheCount | None = None
    cache_write_tokens: _CacheCount | None = None
    cache_write_5m_tokens: _CacheCount | None = None
    cache_write_1h_tokens: _CacheCount | None = None
    cache_write_tokens_details: ResponseWrites | None = None

    def validate_prompt(self, prompt: int) -> None:
        writes = self.cache_write_tokens_details
        validate_prompt(prompt, (
            self.cached_tokens, self.cache_write_tokens, self.cache_write_5m_tokens, self.cache_write_1h_tokens,
            writes.ttl_30m_tokens if writes else None, writes.ttl_12h_tokens if writes else None,
        ))


type TokenCategory = Literal["input", "output", "read", "write", "5m", "1h", "30m", "12h"]


@dataclass(frozen=True, slots=True)
class TokenChargeLine:
    category: TokenCategory
    tokens: int
    rate_rub: Decimal
    subtotal_rub: Decimal


@dataclass(frozen=True, slots=True)
class TokenCharge:
    lines: list[TokenChargeLine]
    total: Decimal


@dataclass(frozen=True, slots=True)
class TokenTariff:
    """Effective RUB per token captured once, shared by Router and span settlement."""

    plan: TariffPlan
    input_rub: Decimal
    output_rub: Decimal
    cache_read_rub: Decimal
    cache_write_rub: Decimal
    cache_write_5m_rub: Decimal | None = None
    cache_write_1h_rub: Decimal | None = None
    cache_write_30m_rub: Decimal | None = None
    cache_write_12h_rub: Decimal | None = None

    @classmethod
    def from_catalog(cls, plan: TariffPlan, prices: dict[str, float], multipliers: dict[str, float]) -> TokenTariff:
        values = token_rates(
            {key: str(n) for key, n in prices.items()}, {key: str(n) for key, n in multipliers.items()},
        )
        base, output, read, write, short, long, half_hour, half_day = (
            Decimal(n) if n is not None else None for n in values
        )
        if base is None or output is None or read is None or write is None:
            raise ValueError("Incomplete token price")
        return cls(plan, base, output, read, write, short, long, half_hour, half_day)

    @property
    def _prices(self) -> tuple[Decimal | None, ...]:
        return (
            self.input_rub, self.output_rub, self.cache_read_rub, self.cache_write_rub,
            self.cache_write_5m_rub, self.cache_write_1h_rub, self.cache_write_30m_rub, self.cache_write_12h_rub,
        )

    def __post_init__(self) -> None:
        if any(value is not None and (not value.is_finite() or value < 0) for value in self._prices):
            raise ValueError("Invalid token price")

    def quote(
        self, prompt: int, output: int, read: int | None, write: int | None, *,
        write_5m: int | None = None, write_1h: int | None = None,
        write_30m: int | None = None, write_12h: int | None = None,
    ) -> TokenCharge:
        try:
            total, lines = quote_tokens(
                prompt, output, (read, write, write_5m, write_1h, write_30m, write_12h),
                tuple(str(price) if price is not None else None for price in self._prices),
            )
        except OverflowError as error:
            raise ValueError("Invalid token quantities") from error
        return TokenCharge(
            [TokenChargeLine(category, count, Decimal(price), Decimal(cost)) for category, count, price, cost in lines],
            Decimal(total),
        )

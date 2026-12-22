"""Расчёт Managed по подтверждённой цене поставщика или зафиксированным ставкам токенов."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from typing import Annotated

from pydantic import Field, StrictInt

from core.models.base import StrictBaseModel
from core.models.billing_models import TariffPlan
from core.models.exchange_rate import ExchangeRate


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
        amount = Decimal(str(usd))
        if not amount.is_finite() or amount < 0:
            raise ValueError("Invalid provider USD cost")
        return amount * self.rub_per_usd * self.multiplier


class MissingCacheEvidence(ValueError):
    """The tariff distinguishes cache categories not established by the provider."""


def validate_cache_counts(
    prompt: int, read: int | None, write: int | None, short: int | None, long: int | None,
    write_30m: int | None = None, write_12h: int | None = None,
) -> None:
    if any(n is not None and n < 0 for n in (read, write, short, long, write_30m, write_12h)) or (
        (read or 0) + (write or 0) > prompt
    ):
        raise ValueError("Invalid prompt cache counts")
    if write_30m is not None or write_12h is not None:
        if short is not None or long is not None or write_30m is None or write_12h is None or write_30m + write_12h != write:
            raise ValueError("Invalid Responses cache lifetime counters")
    if (short is not None or long is not None) and (short or 0) + (long or 0) != write:
        raise ValueError("Inconsistent cache lifetime counters")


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
        validate_cache_counts(
            prompt, self.cached_tokens, self.cache_write_tokens, self.cache_write_5m_tokens, self.cache_write_1h_tokens,
            writes.ttl_30m_tokens if writes else None, writes.ttl_12h_tokens if writes else None,
        )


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

    def __post_init__(self) -> None:
        prices = (self.input_rub, self.output_rub, self.cache_read_rub, self.cache_write_rub,
                  self.cache_write_5m_rub, self.cache_write_1h_rub, self.cache_write_30m_rub, self.cache_write_12h_rub)
        if any(value is not None and (not value.is_finite() or value < 0) for value in prices):
            raise ValueError("Invalid token price")

    def charge(
        self, prompt: int, output: int, read: int | None, write: int | None, *,
        write_5m: int | None = None, write_1h: int | None = None,
        write_30m: int | None = None, write_12h: int | None = None,
    ) -> Decimal:
        if output < 0:
            raise ValueError("Invalid token quantities")
        counts = (write_5m, write_1h, write_30m, write_12h)
        validate_cache_counts(prompt, read, write, *counts)
        rates = tuple(self.cache_write_rub if rate is None else rate for rate in (
            self.cache_write_5m_rub, self.cache_write_1h_rub, self.cache_write_30m_rub, self.cache_write_12h_rub,
        ))
        if read is None and self.cache_read_rub != self.input_rub:
            raise MissingCacheEvidence("Missing cache read count")
        if write is None and any(rate != self.input_rub for rate in rates):
            raise MissingCacheEvidence("Missing cache write count")
        if all(count is None for count in counts):
            if write and len(set(rates)) != 1:
                raise MissingCacheEvidence("Missing cache write lifetime")
            writes = rates[0] * (write or 0)
        else:
            writes = sum((rate * (count or 0) for rate, count in zip(rates, counts, strict=True)), Decimal(0))
        return (
            self.input_rub * (prompt - (read or 0) - (write or 0))
            + self.cache_read_rub * (read or 0)
            + writes
            + self.output_rub * output
        )

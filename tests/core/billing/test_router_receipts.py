"""The financial boundary accepts only internally consistent, normalized evidence."""

from decimal import Decimal
from itertools import product
from uuid import uuid4

import pytest
from pydantic import ValidationError

from core.billing.model_pricing import ModelTariff, TokenTariff
from core.billing.router import (
    RouterCacheWrite,
    RouterDecision,
    RouterImageUsage,
    RouterReceipt,
    RouterTokenPrice,
    RouterUnitPrice,
    RouterUsage,
    RouterUsdPrice,
    captured_charge,
    settled_pricing,
    snapshot,
)
from core.models.billing_models import TariffPlan
from core.types import JsonObject


@pytest.mark.parametrize("invalid", [
    {"prompt_tokens": True},
    {"prompt_tokens": 2**64 - 1, "completion_tokens": 1},
    {"total_tokens": 100},
    {"prompt_tokens_details": {"cached_tokens": 31, "cache_write_tokens": 70}},
    {"prompt_tokens_details": {"cache_write_tokens": 10, "cache_write_1h_tokens": 9}},
    {"prompt_tokens_details": {"cache_write_5m_tokens": 9}},
    {"prompt_tokens_details": {"cache_write_tokens": 5, "cache_write_tokens_details": {"ttl_30m_tokens": 5}}},
    {"prompt_tokens_details": {
        "cache_write_tokens": 5, "cache_write_tokens_details": {"ttl_30m_tokens": 5, "ttl_12h_tokens": 1},
    }},
    {"prompt_tokens_details": {
        "cache_write_tokens": 5, "cache_write_1h_tokens": 5,
        "cache_write_tokens_details": {"ttl_30m_tokens": 5, "ttl_12h_tokens": 0},
    }},
    {"completion_tokens_details": {"reasoning_tokens": 21}},
    {"completion_tokens": None, "completion_tokens_details": {"reasoning_tokens": 1}},
    {"cost": "0.1"}, {"cost": -1}, {"cost": float("nan")}, {"cost": float("inf")},
    {"search_units": -1}, {"payer": "company"},
])
def test_corrupt_usage_rejected(invalid: JsonObject) -> None:
    with pytest.raises(ValidationError):
        _ = RouterUsage.model_validate({"prompt_tokens": 100, "completion_tokens": 20, **invalid})


@pytest.mark.parametrize("invalid", [
    {"outcome": "completed", "usage": None},
    {"outcome": "rejected", "usage": {"prompt_tokens": 3}},
    {"proxy_connect_us": -1}, {"proxy_connect_us": True},
    {"proxy_connect_us": 100, "proxy_connect_failed": True},
    {"proxy_connect_failed": False}, {"proxy_connect_failed": 1},
    {"network_path": {}}, {"reservation_id": "wrong"},
    {"proxy_attempt": "not_sent"},
    {"outcome": "completed", "proxy_attempt": "not_sent", "usage": {"prompt_tokens": 3, "completion_tokens": 1}},
    {"outcome": "rejected", "proxy_attempt": "not_sent", "provider_retry_after": 10},
    {"outcome": "rejected", "proxy_attempt": "not_sent", "proxy_connect_us": 0},
])
def test_untrusted_receipt_rejected(invalid: JsonObject) -> None:
    with pytest.raises(ValidationError):
        _ = RouterReceipt.model_validate({
            "operation_id": uuid4(), "outcome": "unknown", "usage": None, **invalid,
        })


@pytest.mark.parametrize("invalid", [
    {"outcome": "unknown"}, {"proxy_connect_us": 10}, {"proxy_connect_failed": True}, {"proxy_attempt": "not_sent"},
])
def test_audit_requires_conclusive_evidence_without_network_metrics(invalid: JsonObject) -> None:
    receipt = RouterReceipt.model_validate({
        "operation_id": uuid4(), "outcome": "rejected", "usage": None, **invalid,
    })
    with pytest.raises(ValidationError):
        _ = RouterDecision(
            receipt=receipt, request_digest="c" * 64, authority_id="export",
            connection_revision="rev", evidence_digest="d" * 64,
        )


@pytest.mark.parametrize("changes", [
    {"prompt_tokens_details": None}, {"prompt_tokens_details": {"cached_tokens": 1}},
    {"prompt_tokens_details": {"cache_write_tokens": 10}}, {"cost": 0}, {"search_units": 1},
    {"completion_tokens": None},
])
def test_token_price_cannot_guess_discount_or_switch_units(changes: JsonObject) -> None:
    prices = TokenTariff(TariffPlan.BASIC, Decimal(1), Decimal(2), Decimal(0), Decimal(3))
    usage = RouterUsage.model_validate({
        "prompt_tokens": 100, "completion_tokens": 20,
        "prompt_tokens_details": {"cached_tokens": 80, "cache_write_tokens": 5},
        **changes,
    })
    assert captured_charge(snapshot(prices), usage) is None
    assert settled_pricing(snapshot(prices), usage, Decimal(0)) is None


def test_no_double_counting_reasoning_or_ttl() -> None:
    prices = TokenTariff(TariffPlan.BASIC, Decimal(1), Decimal(2), Decimal(0), Decimal(3))
    usage = RouterUsage.model_validate({
        "prompt_tokens": 100, "completion_tokens": 20,
        "prompt_tokens_details": {
            "cached_tokens": 80, "cache_write_tokens": 5, "cache_write_5m_tokens": 3, "cache_write_1h_tokens": 2,
        },
        "completion_tokens_details": {"reasoning_tokens": 18},
    })
    assert captured_charge(snapshot(prices), usage) == 70


@pytest.mark.parametrize(("short", "long", "expected"), [
    (None, None, None), (3, 2, 63), (0, 5, 75), (5, None, 55), (None, 5, 75),
])
def test_cache_lifetime_tariffs(short: int | None, long: int | None, expected: int | None) -> None:
    prices = TokenTariff(
        TariffPlan.BASIC, Decimal(1), Decimal(2), Decimal(0), Decimal(3),
        cache_write_5m_rub=Decimal(0), cache_write_1h_rub=Decimal(4),
    )
    usage = RouterUsage.model_validate({
        "prompt_tokens": 100, "completion_tokens": 20,
        "prompt_tokens_details": {
            "cached_tokens": 80, "cache_write_tokens": 5, "cache_write_5m_tokens": short, "cache_write_1h_tokens": long,
        },
    })
    assert captured_charge(snapshot(prices), usage) == expected


def test_cache_saving_retains_all_digits_of_the_frozen_price() -> None:
    baseline = Decimal("1.1234567890123456789012345678")
    prices = snapshot(TokenTariff(TariffPlan.BASIC, baseline, Decimal(1), Decimal(0), Decimal(1)))
    usage = RouterUsage.model_validate({
        "prompt_tokens": 1, "completion_tokens": 0, "total_tokens": 1,
        "prompt_tokens_details": {"cached_tokens": 1, "cache_write_tokens": 0},
    })
    price = settled_pricing(prices, usage, Decimal(0))
    assert isinstance(price, RouterTokenPrice) and price.comparison
    assert price.comparison.effect == "saving" and price.comparison.difference_rub == baseline


@pytest.mark.parametrize(("read", "write", "amount", "effect"), [
    (80, 5, 70, "saving"), (0, 0, 140, "unchanged"), (0, 5, 150, "premium"),
])
def test_cache_comparison_requires_settled_token_price(read: int, write: int, amount: int, effect: str) -> None:
    prices = snapshot(TokenTariff(TariffPlan.BASIC, Decimal(1), Decimal(2), Decimal(0), Decimal(3)))
    usage = RouterUsage.model_validate({
        "prompt_tokens": 100, "completion_tokens": 20,
        "prompt_tokens_details": {"cached_tokens": read, "cache_write_tokens": write},
    })
    price = settled_pricing(prices, usage, Decimal(amount))
    assert isinstance(price, RouterTokenPrice)
    assert sum(line.subtotal_rub for line in price.lines) == amount
    assert all(line.tokens * line.rate_rub == line.subtotal_rub for line in price.lines)
    comparison = price.comparison
    assert comparison and comparison.without_cache_rub == 140
    assert comparison.effect == effect and comparison.difference_rub == abs(140 - amount)
    assert settled_pricing(prices, usage, Decimal(amount + 1)) is None
    assert settled_pricing(None, usage, Decimal(0)) is None
    assert settled_pricing({"source": "platform_free"}, usage, Decimal(0)) is None


@pytest.mark.parametrize("extended", [False, True])
def test_settled_lines_match_capture_across_cache_lifetimes(extended: bool) -> None:
    prices = snapshot(TokenTariff(
        TariffPlan.BASIC, Decimal("0.001"), Decimal("0.01"), Decimal(0), Decimal("0.001"),
        cache_write_5m_rub=Decimal("0.002"), cache_write_1h_rub=Decimal("0.003"),
        cache_write_30m_rub=Decimal("0.004"), cache_write_12h_rub=Decimal("0.005"),
    ))
    for fresh, read, short, long, output in product(range(4), repeat=5):
        details: JsonObject = {"cached_tokens": read, "cache_write_tokens": short + long}
        if extended:
            details["cache_write_tokens_details"] = {"ttl_30m_tokens": short, "ttl_12h_tokens": long}
            write = 4 * short + 5 * long
        else:
            details.update(cache_write_5m_tokens=short, cache_write_1h_tokens=long)
            write = 2 * short + 3 * long
        prompt = fresh + read + short + long
        usage = RouterUsage.model_validate({
            "prompt_tokens": prompt, "completion_tokens": output, "prompt_tokens_details": details,
        })
        amount = Decimal(fresh + write + 10 * output) / 1000
        price = settled_pricing(prices, usage, amount)
        assert isinstance(price, RouterTokenPrice) and price.comparison is not None
        assert sum(line.subtotal_rub for line in price.lines) == amount == captured_charge(prices, usage)
        assert price.comparison.without_cache_rub == Decimal(prompt + 10 * output) / 1000
        assert settled_pricing(prices, usage, amount + 1) is None


def test_local_breakdown_requires_matching_quantity_and_amount() -> None:
    tariff: JsonObject = {"source": "inference", "units": 4, "unit_rub": "0.25", "resource": "tts:inference"}
    price = settled_pricing(tariff, None, Decimal(1), inference_units=4)
    assert isinstance(price, RouterUnitPrice)
    assert price.total == 1 and "resource" not in price.model_dump()
    assert settled_pricing(tariff, None, Decimal(1), inference_units=3) is None
    assert settled_pricing(tariff, None, Decimal(2), inference_units=4) is None
    assert settled_pricing(tariff, None, Decimal(1)) is None


def test_cache_activity_preserves_partial_evidence_and_mixed_writes() -> None:
    for details in (None, {"cached_tokens": 7}, {"cache_write_tokens": 2}):
        usage = RouterUsage.model_validate({"prompt_tokens": 10, "prompt_tokens_details": details})
        assert usage.uncached_tokens is None
        assert RouterCacheWrite.breakdown(usage.prompt_tokens_details) == []
    usage = RouterUsage.model_validate({
        "prompt_tokens": 10,
        "prompt_tokens_details": {
            "cached_tokens": 3, "cache_write_tokens": 6, "cache_write_5m_tokens": 2, "cache_write_1h_tokens": 4,
        },
    })
    assert usage.uncached_tokens == 1
    assert [(part.lifetime, part.tokens) for part in RouterCacheWrite.breakdown(usage.prompt_tokens_details)] == [
        ("5m", 2), ("1h", 4),
    ]


@pytest.mark.parametrize("counters", ["", '"prompt_tokens":4,'])
def test_decimal_receipt_roundtrip(counters: str) -> None:
    cost = "0.0123456789012345678912345"
    text = ('{"operation_id":"' + str(uuid4()) + '","outcome":"completed","usage":{'
            + counters + '"cost":' + cost + '}}')
    receipt = RouterReceipt.from_wire(text.encode())
    assert receipt.usage and receipt.usage.cost == Decimal(cost)
    stored = receipt.model_dump(mode="json", exclude_none=True)
    assert RouterReceipt.model_validate(stored, context="stored") == receipt
    with pytest.raises(ValidationError):
        _ = RouterReceipt.from_wire(text.replace(cost, '"' + cost + '"').encode())


@pytest.mark.parametrize("price", ["-1", "1e-5000", "1e9999999999999999999999", "NaN", "true", '1,"cost":2'])
def test_invalid_or_ambiguous_evidence_is_never_billable(price: str) -> None:
    text = ('{"operation_id":"' + str(uuid4()) + '","outcome":"completed","usage":{"cost":' + price + '}}')
    with pytest.raises(ValueError):
        _ = RouterReceipt.from_wire(text.encode())


def test_image_cost_only_uses_captured_usd_without_synthetic_tokens() -> None:
    rate = snapshot(ModelTariff(TariffPlan.BASIC, Decimal("1.25"), "rate", "2026-12-21", Decimal("80")))
    receipt = RouterReceipt.model_validate({
        "operation_id": uuid4(), "outcome": "completed", "usage": {"cost": 0.0123},
    })
    assert isinstance(receipt.usage, RouterImageUsage)
    charge = captured_charge(rate, receipt.usage)
    assert charge == Decimal("1.23")
    assert isinstance(settled_pricing(rate, receipt.usage, charge), RouterUsdPrice)
    assert captured_charge(rate, RouterImageUsage(cost=Decimal(0))) == 0
    for invalid in [{"cost": -1}, {"cost": None}, {"cost": "0.1"}, {"cost": 1, "output_tokens": 3}]:
        with pytest.raises(ValidationError):
            _ = RouterReceipt.model_validate({"operation_id": uuid4(), "outcome": "completed", "usage": invalid})

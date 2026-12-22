"""The financial boundary accepts only internally consistent, normalized evidence."""

from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from core.billing.model_pricing import TokenTariff
from core.billing.router import (
    RouterDecision,
    RouterReceipt,
    RouterUsage,
    captured_charge,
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
])
def test_untrusted_receipt_rejected(invalid: JsonObject) -> None:
    with pytest.raises(ValidationError):
        _ = RouterReceipt.model_validate({
            "operation_id": uuid4(), "outcome": "unknown", "usage": None, **invalid,
        })


@pytest.mark.parametrize("invalid", [
    {"outcome": "unknown"}, {"proxy_connect_us": 10}, {"proxy_connect_failed": True}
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

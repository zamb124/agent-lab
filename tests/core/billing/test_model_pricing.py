"""Долларовые расходы Managed и фиксация условий до начала вызова."""

from datetime import date, timedelta
from decimal import Decimal, localcontext

import pytest

import core.tracing.attributes as attr
from core.billing.cbr_rate_provider import validate_usd_to_rub_rate
from core.billing.default_settlement_rules import default_settlement_rules_document
from core.billing.model_pricing import ModelTariff, unit_total
from core.billing.service import BillingService
from core.billing.settlement_rules import (
    SettlementApplicationMode,
    resolve_matched_rules_by_priority_asc,
)
from core.clients.llm.billing import LLMCallMeter, LLMClientBilling, record_llm_client_response
from core.clients.llm.openai_compat import merge_openai_compatible_usage_into_usage_data
from core.config.models import BillingConfig
from core.models.billing_models import TariffPlan
from core.models.exchange_rate import ExchangeRate
from core.tracing.tracer import PlatformTracer
from core.types import JsonObject
from core.utils.time import utcnow
from tests.core.billing.builders import settlement_span
from tests.core.tracing.spans import sdk_span, span_attr


def test_partial_tariff_change_preserves_other_plans_and_dimensions() -> None:
    config = BillingConfig(tariff_prices={"basic": {"billing": {"rub": 1.18}}})
    assert config.tariff_prices["basic"]["billing"]["rub"] == 1.18
    defaults = BillingConfig().tariff_prices
    assert "rub" not in defaults["basic"]["billing"]
    assert config.tariff_prices["basic"]["llm"] == defaults["basic"]["llm"]
    assert config.tariff_prices["premium"] == defaults["premium"]
    with pytest.raises(ValueError, match="Invalid multiplier"):
        _ = BillingConfig(tariff_prices={"basic": {"billing": {"rub": -1}}})


def rate(value: float = 92.1234) -> ExchangeRate:
    return ExchangeRate(
        rate_id="quote-a",
        base_currency="USD",
        quote_currency="RUB",
        rate=value,
        effective_on=date(2026, 12, 20),
        fetched_at=utcnow(),
    )


@pytest.mark.parametrize("coefficient", [0, 0.9, 1, 1.15, 2])
def test_fractional_cost_exact_once(coefficient: float) -> None:
    tariff = ModelTariff.capture(TariffPlan.BASIC, coefficient, rate())
    assert tariff.charge(0.000001) == Decimal("0.0000921234") * Decimal(str(coefficient))


@pytest.mark.parametrize("bad", [-1.0, float("nan"), float("inf")])
def test_invalid_money_rejected(bad: float) -> None:
    with pytest.raises(ValueError):
        _ = ModelTariff.capture(TariffPlan.BASIC, bad, rate())
    with pytest.raises(ValueError):
        _ = ModelTariff.capture(TariffPlan.BASIC, 1, rate(bad))
    with pytest.raises(ValueError):
        _ = ModelTariff.capture(TariffPlan.BASIC, 1, rate()).charge(bad)


def test_native_rates_retain_missing_zero_and_inherited_values() -> None:
    plan = TariffPlan.BASIC
    service = BillingService(
        tariff_prices={plan: {"llm": {"*": 1.25, "cache_read": 0.0}}}, resource_base_prices={},
    )
    with pytest.raises(ValueError, match="Missing default"):
        _ = service.token_tariff(plan, {"llm": {"output": 1.0}})
    catalog = {"llm": {"*": 0.2, "cache_write": 0.8, "cache_write_5m": 0.0}}
    with localcontext() as context:
        context.prec = 2
        tariff = service.token_tariff(plan, catalog)
        assert tariff.input_rub == tariff.output_rub == tariff.cache_read_rub == Decimal("0.25")
        assert tariff.cache_write_5m_rub == 0 and tariff.cache_write_1h_rub is None
        assert tariff.quote(4, 0, None, 4, write_5m=1, write_1h=3).total == 3
        assert unit_total(Decimal("0.12345678901234567890123456789"), 1001) == Decimal("123.58024580135802458013580245789")
        assert service.catalog_unit(catalog, plan, "llm", "cache_read") == 0
        assert service.catalog_unit(catalog, plan, "other", "none") is None


def test_tariff_by_plan_and_stale_rate() -> None:
    row = rate()
    service = BillingService(
        tariff_prices={
            TariffPlan.BASIC: {"billing": {"*": 1.2}},
            TariffPlan.PREMIUM: {"billing": {"*": 1.2, "rub": 1.05}},
        },
        resource_base_prices={},
    )
    age = timedelta(hours=12)
    quote = validate_usd_to_rub_rate(row, max_age=age)
    basic = ModelTariff.capture(TariffPlan.BASIC, service.managed_usd_multiplier(TariffPlan.BASIC), quote)
    premium = ModelTariff.capture(TariffPlan.PREMIUM, service.managed_usd_multiplier(TariffPlan.PREMIUM), quote)
    row.rate = 100
    assert basic.charge(0.01) == Decimal("1.1054808")
    assert premium.charge(0.01) == Decimal("0.9672957")
    with pytest.raises(ValueError, match="multiplier"):
        _ = service.managed_usd_multiplier(TariffPlan.ENTERPRISE)
    with pytest.raises(ValueError, match="not loaded"):
        _ = validate_usd_to_rub_rate(None, max_age=age)
    row.fetched_at = utcnow() - timedelta(days=2)
    with pytest.raises(ValueError, match="stale"):
        _ = validate_usd_to_rub_rate(row, max_age=age)


@pytest.mark.parametrize("amount", [0.0, 0.000001])
def test_historical_quote_has_priority_even_in_all_matching_mode(amount: float) -> None:
    tariff = ModelTariff.capture(TariffPlan.BASIC, 1.2, rate())
    quoted = str(tariff.charge(amount))
    assert Decimal(quoted) == Decimal(str(amount)) * Decimal("92.1234") * Decimal("1.2")
    assert tariff.rate_id == "quote-a" and tariff.plan == TariffPlan.BASIC
    document = default_settlement_rules_document()
    document.application_mode = SettlementApplicationMode.ALL_MATCHING
    original = next(rule for rule in document.rules if rule.rule_id == "llm_openrouter_usd_to_rub")
    document.rules.append(original.model_copy(update={"rule_id": "duplicate", "priority": original.priority + 1}))
    pending = settlement_span(
        operation_name="llm.test/model",
        attributes={
            attr.ATTR_LLM_PROVIDER: "openrouter",
            attr.ATTR_LLM_TOTAL_TOKENS: 112,
            attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB: quoted,
        },
    )
    token_rule = next(rule for rule in document.rules if rule.rule_id == "llm_tracer_tokens")
    document.rules.append(token_rule.model_copy(update={
        "rule_id": "old_quantity", "priority": 1,
        "quantity_from": f"attr:{attr.ATTR_BILLING_QUANTITY}",
    }))
    assert [rule.rule_id for rule in resolve_matched_rules_by_priority_asc(document, pending)] == [
        "llm_openrouter_usd_to_rub"
    ]
    document.rules = [token_rule]
    assert resolve_matched_rules_by_priority_asc(document, pending) == []
    _ = pending.attributes.pop(attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB)
    pending.attributes[attr.ATTR_BILLING_RECONCILIATION_REASON] = "invalid_cache_counts"
    assert resolve_matched_rules_by_priority_asc(document, pending) == []


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"prompt_tokens_details": {"cached_tokens": 6, "cache_write_tokens": 5}}, "invalid_cache_counts"),
        ({"prompt_tokens_details": {"cached_tokens": False}}, "invalid_cache_counts"),
        ({"prompt_tokens": 10.5}, "unconfirmed_usage"),
        ({"completion_tokens": None}, "unconfirmed_usage"),
        ({"prompt_tokens_details": {"cache_write_tokens": 5, "cache_write_1h_tokens": 3}}, "invalid_cache_counts"),
        ({"input_tokens_details": {"cache_write_tokens": 5, "cache_write_tokens_details": {
            "ttl_30m_tokens": 2, "ttl_12h_tokens": 4,
        }}}, "invalid_cache_counts"),
        ({"total_tokens": 15}, "unconfirmed_usage"),
        ({"input_tokens": 11}, "unconfirmed_usage"),
        ({"output_tokens": 1}, "unconfirmed_usage"),
        ({"output_tokens": True}, "unconfirmed_usage"),
        ({"prompt_tokens": -1}, "unconfirmed_usage"),
        ({"cost": None}, "missing_usd_cost"),
    ],
)
async def test_inconsistent_usage_never_creates_a_second_settlement(fields: JsonObject, reason: str) -> None:
    usage: JsonObject = {"prompt_tokens": 10, "completion_tokens": 2, "cost": 0.01, **fields}
    normalized: JsonObject = {"provider_reported_cost": 5.0}
    merge_openai_compatible_usage_into_usage_data(usage, normalized)
    meter = LLMCallMeter(
        resolved_provider="openrouter",
        router_operation_id="receipt",
    )
    meter.apply_usage(normalized)
    with sdk_span() as span:
        await record_llm_client_response(
            tracer=PlatformTracer(service_name="test"), span=span, meter=meter,
            duration_ms=1.0, billing=LLMClientBilling(), fallback_provider="openrouter",
        )
        if reason == "missing_usd_cost":
            assert meter.provider_reported_cost is None
        else:
            assert meter.usage_issue == reason
        assert span_attr(span, attr.ATTR_ROUTER_OPERATION_ID) == "receipt"
        assert span_attr(span, attr.ATTR_BILLING_RATE_ID) is None
        assert span_attr(span, attr.ATTR_BILLING_RECONCILIATION_REASON) is None
        assert span_attr(span, attr.ATTR_BILLING_PENDING_SETTLEMENT) is False
        assert span_attr(span, attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB) is None


@pytest.mark.parametrize("responses", [False, True])
async def test_cache_lifetimes_survive_client_and_tracing(responses: bool) -> None:
    normalized: JsonObject = {}
    details: JsonObject = {"cache_write_tokens": 5}
    if responses:
        details["cache_write_tokens_details"] = {"ttl_30m_tokens": 3.0, "ttl_12h_tokens": 2.0}
    else:
        details.update({"cache_write_5m_tokens": 3, "cache_write_1h_tokens": 2})
    merge_openai_compatible_usage_into_usage_data({
        "prompt_tokens": 10, "completion_tokens": 2, "cost": 0.01,
        "input_tokens_details" if responses else "prompt_tokens_details": details,
    }, normalized)
    meter = LLMCallMeter(
        resolved_provider="openrouter",
        router_operation_id="receipt",
    )
    meter.apply_usage(normalized)
    with sdk_span() as span:
        await record_llm_client_response(
            tracer=PlatformTracer(service_name="test"), span=span, meter=meter,
            duration_ms=1.0, billing=LLMClientBilling(), fallback_provider="openrouter",
        )
        assert span_attr(span, attr.ATTR_LLM_CACHE_WRITE_30M_TOKENS if responses else attr.ATTR_LLM_CACHE_WRITE_5M_TOKENS) == 3
        assert span_attr(span, attr.ATTR_LLM_CACHE_WRITE_12H_TOKENS if responses else attr.ATTR_LLM_CACHE_WRITE_1H_TOKENS) == 2

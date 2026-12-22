"""
Интеграция: составной ключ settlement, правила, per-company прайс (реальные репозитории и storage).
"""


from __future__ import annotations

from datetime import datetime, timezone

import pytest

import core.tracing.attributes as attr
from apps.frontend.di import FrontendDi
from core.authz.company_sync import sync_company_member_roles
from core.billing.default_settlement_rules import default_settlement_rules_document
from core.billing.settlement_rules import (
    SettlementApplicationMode,
    SettlementRule,
    SettlementRuleMatch,
    SettlementRulesDocument,
)
from core.billing.span_billing_settlement import SpanBillingSettlement
from core.models.billing_models import DEFAULT_TARIFF_PRICES, TariffPlan, UsageRecord, UsageType
from core.models.billing_resource_price import BillingResourcePrice
from core.models.identity_models import Company
from core.tracing.models import Span
from core.types import JsonObject


async def _save_company(di: FrontendDi, company: Company) -> None:
    _ = await Company.set(company)
    for user_id, roles in company.members.items():
        await sync_company_member_roles(
            di.authz_service, company_id=company.company_id, user_id=user_id, roles=roles,
        )


def _settlement_span(
    *,
    span_id: str,
    trace_id: str,
    operation_name: str,
    company_id: str | None,
    user_id: str | None,
    service_name: str = "flows",
    attributes: JsonObject | None = None,
) -> Span:
    return Span(
        span_id=span_id,
        trace_id=trace_id,
        operation_name=operation_name,
        start_time=datetime(2026, 1, 1, tzinfo=timezone.utc),
        service_name=service_name,
        company_id=company_id,
        user_id=user_id,
        attributes=attributes if attributes is not None else {},
    )


@pytest.mark.asyncio
async def test_settle_span_rule_charge_idempotent(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str,
) -> None:
    company_id = f"bill_co_{unique_id}"
    company = Company(
        company_id=company_id,
        name="Billing test co",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        balance=500.0,
        monthly_budget=0.0,
        current_month_spent=0.0,
    )
    await _save_company(frontend_di, company)

    span_id = f"sp_{unique_id}"
    rule_id = f"rule_{unique_id}"
    span = _settlement_span(
        span_id=span_id,
        trace_id=f"tr_{unique_id}",
        operation_name=f"op.{unique_id}.run",
        company_id=company_id,
        user_id=system_user_id,
    )
    rule = SettlementRule(
        rule_id=rule_id,
        priority=1,
        resource_name="llm:*",
        usage_type=UsageType.LLM_REQUEST,
        quantity_from="const:1",
        match=SettlementRuleMatch(operation_name_prefix=f"op.{unique_id}."),
    )
    settlement = SpanBillingSettlement()
    billing = frontend_di.billing_service

    uid1 = await billing.settle_span_rule_charge(
        span=span,
        rule=rule,
        settlement=settlement,
    )
    uid2 = await billing.settle_span_rule_charge(
        span=span,
        rule=rule,
        settlement=settlement,
    )
    assert uid1 == uid2

    stored = await UsageRecord.by_span_and_rule(span_id, rule_id)
    assert stored is not None
    assert stored.usage_id == uid1


@pytest.mark.asyncio
async def test_settle_pending_two_rules_two_usages(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str,
) -> None:
    company_id = f"bill_co2_{unique_id}"
    company = Company(
        company_id=company_id,
        name="Billing test co2",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        balance=500.0,
        monthly_budget=0.0,
        current_month_spent=0.0,
    )
    await _save_company(frontend_di, company)

    span_id = f"sp2_{unique_id}"
    span = _settlement_span(
        span_id=span_id,
        trace_id=f"tr2_{unique_id}",
        operation_name=f"multi.{unique_id}.x",
        company_id=company_id,
        user_id=system_user_id,
    )
    doc = SettlementRulesDocument(
        application_mode=SettlementApplicationMode.ALL_MATCHING,
        rules=[
            SettlementRule(
                rule_id=f"r1_{unique_id}",
                priority=1,
                resource_name="llm:*",
                usage_type=UsageType.LLM_REQUEST,
                quantity_from="const:1",
                match=SettlementRuleMatch(operation_name_prefix=f"multi.{unique_id}."),
            ),
            SettlementRule(
                rule_id=f"r2_{unique_id}",
                priority=2,
                resource_name="embedding:*",
                usage_type=UsageType.EMBEDDING_REQUEST,
                quantity_from="const:1",
                match=SettlementRuleMatch(operation_name_prefix=f"multi.{unique_id}."),
            ),
        ],
    )
    settlement = SpanBillingSettlement()
    billing = frontend_di.billing_service

    n = await billing.settle_pending_span_in_job(
        span=span,
        settlement=settlement,
        rules_doc=doc,
    )
    assert n == 2

    n2 = await billing.settle_pending_span_in_job(
        span=span,
        settlement=settlement,
        rules_doc=doc,
    )
    assert n2 == 0


@pytest.mark.asyncio
async def test_company_price_override_changes_unit_cost(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str,
) -> None:
    company_id = f"bill_co3_{unique_id}"
    company = Company(
        company_id=company_id,
        name="Pricing co",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        balance=0.0,
        monthly_budget=0.0,
        current_month_spent=0.0,
    )
    await _save_company(frontend_di, company)

    billing = frontend_di.billing_service
    global_only = await billing.get_effective_resource_base_prices()
    base_llm = float(global_only.get("llm", {}).get("*", 0.0))
    target = base_llm + 123.45

    await BillingResourcePrice.replace_catalog(company_id, {"llm": {"*": target}})

    merged = await billing.get_effective_resource_base_prices_for_company(company_id)
    assert merged["llm"]["*"] == pytest.approx(target)
    mult = float(DEFAULT_TARIFF_PRICES[company.tariff_plan]["llm"]["*"])
    unit = await billing.get_resource_cost_for_company(company, "llm:any")
    assert unit == pytest.approx(target * mult)


@pytest.mark.asyncio
async def test_settle_span_rule_charge_missing_user_id_raises(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str
) -> None:
    company_id = f"bill_co7_{unique_id}"
    company = Company(
        company_id=company_id,
        name="Co7",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        balance=500.0,
        monthly_budget=0.0,
        current_month_spent=0.0,
    )
    await _save_company(frontend_di, company)
    rule = SettlementRule(
        rule_id=f"fb_{unique_id}",
        priority=1,
        resource_name="llm:*",
        usage_type=UsageType.LLM_REQUEST,
        quantity_from="const:1",
        match=SettlementRuleMatch(operation_name_prefix=f"fb.{unique_id}."),
    )
    span = _settlement_span(
        span_id=f"sp7_{unique_id}",
        trace_id="t",
        operation_name=f"fb.{unique_id}.x",
        company_id=company_id,
        user_id=None,
    )
    settlement = SpanBillingSettlement()
    billing = frontend_di.billing_service
    with pytest.raises(ValueError, match="user_id"):
        _ = await billing.settle_span_rule_charge(
            span=span,
            rule=rule,
            settlement=settlement,
        )


@pytest.mark.asyncio
async def test_settle_pending_empty_rules_document_raises(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str
) -> None:
    company_id = f"bill_co8_{unique_id}"
    company = Company(
        company_id=company_id,
        name="Co8",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        balance=500.0,
        monthly_budget=0.0,
        current_month_spent=0.0,
    )
    await _save_company(frontend_di, company)

    span = _settlement_span(
        span_id=f"sp8_{unique_id}",
        trace_id="t",
        operation_name="empty_rules",
        company_id=company_id,
        user_id=system_user_id,
    )
    settlement = SpanBillingSettlement()
    billing = frontend_di.billing_service
    doc = SettlementRulesDocument()
    with pytest.raises(ValueError, match="at least one enabled rule"):
        _ = await billing.settle_pending_span_in_job(
            span=span,
            settlement=settlement,
            rules_doc=doc,
        )


@pytest.mark.asyncio
async def test_settle_pending_rules_no_match_returns_zero(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str
) -> None:
    company_id = f"bill_co9_{unique_id}"
    company = Company(
        company_id=company_id,
        name="Co9",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        balance=500.0,
        monthly_budget=0.0,
        current_month_spent=0.0,
    )
    await _save_company(frontend_di, company)
    span = _settlement_span(
        span_id=f"sp9_{unique_id}",
        trace_id="t",
        operation_name="nomatch.op",
        company_id=company_id,
        user_id=system_user_id,
    )
    doc = SettlementRulesDocument(
        rules=[
            SettlementRule(
                rule_id="only_other",
                resource_name="llm:*",
                usage_type=UsageType.LLM_REQUEST,
                match=SettlementRuleMatch(operation_name_prefix="other.prefix."),
            ),
        ],
    )
    settlement = SpanBillingSettlement()
    billing = frontend_di.billing_service
    n = await billing.settle_pending_span_in_job(
        span=span,
        settlement=settlement,
        rules_doc=doc,
    )
    assert n == 0


@pytest.mark.asyncio
async def test_two_companies_same_resource_different_override_unit_cost(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str
) -> None:
    billing = frontend_di.billing_service
    mult = float(DEFAULT_TARIFF_PRICES[TariffPlan.FREE]["llm"]["*"])
    c_low = f"bill_low_{unique_id}"
    c_high = f"bill_high_{unique_id}"
    for cid in (c_low, c_high):
        co = Company(
            company_id=cid,
            name=cid,
            owner_user_id=system_user_id,
            members={system_user_id: ["owner"]},
            balance=0.0,
            monthly_budget=0.0,
            current_month_spent=0.0,
        )
        await _save_company(frontend_di, co)
    await BillingResourcePrice.replace_catalog(c_low, {"llm": {"*": 1.0}})
    await BillingResourcePrice.replace_catalog(c_high, {"llm": {"*": 10.0}})
    cl = await Company.get(c_low)
    ch = await Company.get(c_high)
    assert cl is not None and ch is not None
    low_u = await billing.get_resource_cost_for_company(cl, "llm:x")
    high_u = await billing.get_resource_cost_for_company(ch, "llm:x")
    assert low_u == pytest.approx(1.0 * mult)
    assert high_u == pytest.approx(10.0 * mult)
    await BillingResourcePrice.replace_catalog(c_low, {})
    await BillingResourcePrice.replace_catalog(c_high, {})


@pytest.mark.parametrize(("origin", "quantity"), [("company", 0), ("company", 12), ("platform", 12)])
async def test_embedding_settlement_preserves_payer_on_repeated_delivery(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str, origin: str, quantity: int,
) -> None:
    company_id = f"emb_{unique_id}"
    company = Company(
        company_id=company_id,
        name="Embedding settlement",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        balance=500.0,
        current_month_spent=0.0,
    )
    await _save_company(frontend_di, company)
    span = _settlement_span(
        span_id=f"sp_{unique_id}",
        trace_id=f"tr_{unique_id}",
        operation_name="rag.embed.batch",
        company_id=company_id,
        user_id=system_user_id,
        attributes={
            attr.ATTR_BILLING_COST_ORIGIN: origin,
            attr.ATTR_BILLING_RESOURCE_NAME: "embedding:byok" if origin == "company" else "embedding:test",
            attr.ATTR_BILLING_QUANTITY: quantity,
        },
    )
    billing = frontend_di.billing_service
    rules = default_settlement_rules_document()
    settlement = SpanBillingSettlement()
    for expected_count in (1, 0):
        count = await billing.settle_pending_span_in_job(span=span, settlement=settlement, rules_doc=rules)
        assert count == expected_count
    usage = await UsageRecord.by_span_and_rule(span.span_id, "rag_embed_tokens")
    assert usage is not None
    assert usage.metadata["cost_origin"] == origin
    assert usage.quantity == quantity
    if origin == "company":
        assert usage.cost == 0.0
    else:
        assert usage.cost > 0.0
    updated = await Company.get(company_id)
    assert updated is not None
    assert updated.balance == pytest.approx(500.0 - usage.cost)
    assert updated.current_month_spent == pytest.approx(usage.cost)

@pytest.mark.parametrize(("origin", "amount"), [("platform", "0.000099"), ("platform", "0"), ("company", "0.000099")])
async def test_model_quote_settles_once_without_repricing(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str, origin: str, amount: str,
) -> None:
    company_id = f"quote_{unique_id}"
    company = Company(
        company_id=company_id, name="Quote settlement", owner_user_id=system_user_id,
        members={system_user_id: ["owner"]}, balance=100.0, current_month_spent=0.0,
        tariff_plan=TariffPlan.FREE,
    )
    await _save_company(frontend_di, company)
    span = _settlement_span(
        span_id=f"sp_{unique_id}", trace_id=f"tr_{unique_id}", operation_name="llm.test/model",
        company_id=company_id, user_id=system_user_id,
        attributes={
            attr.ATTR_LLM_PROVIDER: "openrouter",
            attr.ATTR_LLM_TOTAL_TOKENS: 12000,
            attr.ATTR_LLM_CACHE_READ_TOKENS: 10000,
            attr.ATTR_BILLING_COST_ORIGIN: origin,
            attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB: amount,
            attr.ATTR_LLM_PROVIDER_REPORTED_COST: 0.000001 if amount != "0" else 0,
            attr.ATTR_BILLING_RUB_PER_USD: "90",
            attr.ATTR_BILLING_TARIFF_MULTIPLIER: "1.1",
            attr.ATTR_BILLING_TARIFF_PLAN: "premium",
            attr.ATTR_BILLING_RATE_ID: "snapshot",
        },
    )
    billing = frontend_di.billing_service
    settlement = SpanBillingSettlement()
    rules = default_settlement_rules_document()
    for expected in (1, 0):
        assert await billing.settle_pending_span_in_job(
            span=span, settlement=settlement, rules_doc=rules,
        ) == expected
    usage = await UsageRecord.by_span_and_rule(span.span_id, "llm_openrouter_usd_to_rub")
    assert usage is not None
    assert usage.metadata[attr.ATTR_BILLING_RATE_ID] == "snapshot"
    assert await UsageRecord.by_span_and_rule(span.span_id, "llm_tracer_tokens") is None
    cost = float(amount) if origin == "platform" else 0.0
    assert usage.cost == pytest.approx(cost, abs=1e-12)
    updated = await Company.get(company_id)
    assert updated is not None
    assert updated.balance == pytest.approx(100 - cost, abs=1e-10)
    assert updated.current_month_spent == pytest.approx(cost, abs=1e-12)


@pytest.mark.parametrize(("origin", "read_unit"), [("platform", 0.025), ("platform", 0.0), ("company", 0.025)])
@pytest.mark.parametrize("responses", [False, True])
async def test_cached_prompt_is_split_once_at_configured_prices(
    frontend_di: FrontendDi, unique_id: str, system_user_id: str, origin: str, read_unit: float,
    responses: bool,
) -> None:
    short = attr.ATTR_LLM_CACHE_WRITE_30M_TOKENS if responses else attr.ATTR_LLM_CACHE_WRITE_5M_TOKENS
    long = attr.ATTR_LLM_CACHE_WRITE_12H_TOKENS if responses else attr.ATTR_LLM_CACHE_WRITE_1H_TOKENS
    company_id = f"cache_{unique_id}"
    company = Company(
        company_id=company_id, name="Cache settlement", owner_user_id=system_user_id,
        members={system_user_id: ["owner"]}, balance=0.0 if origin == "company" else 100.0,
        current_month_spent=0.0, tariff_plan=TariffPlan.BASIC,
    )
    await _save_company(frontend_di, company)
    await BillingResourcePrice.replace_catalog(
        company_id, {"llm": {
            "*": 0.1, "cache_read": read_unit, "cache_write": 0.15, "cache_write_1h": 0.45, "output": 0.2,
            "cache_write_12h": 0.45,
        }},
    )
    span = _settlement_span(
        span_id=f"sp_{unique_id}", trace_id=f"tr_{unique_id}", operation_name="llm.test/model",
        company_id=company_id, user_id=system_user_id,
        attributes={
            attr.ATTR_LLM_PROVIDER: "custom",
            attr.ATTR_LLM_TOTAL_TOKENS: 110,
            attr.ATTR_LLM_INPUT_TOKENS: 100,
            attr.ATTR_LLM_OUTPUT_TOKENS: 10,
            attr.ATTR_LLM_CACHE_READ_TOKENS: 80,
            attr.ATTR_LLM_CACHE_WRITE_TOKENS: 5,
            short: 3,
            long: 2,
            attr.ATTR_BILLING_COST_ORIGIN: origin,
        },
    )
    rules = default_settlement_rules_document()
    rules.application_mode = SettlementApplicationMode.ALL_MATCHING
    rules.rules.append(SettlementRule(
        rule_id="read_again", priority=1, resource_name="llm:cache_read", usage_type=UsageType.LLM_REQUEST,
        quantity_from=f"attr:{attr.ATTR_LLM_CACHE_READ_TOKENS}",
        match=SettlementRuleMatch(operation_name_prefix="llm."),
    ))
    billing = frontend_di.billing_service
    settlement = SpanBillingSettlement()
    for expected in (1, 0):
        assert await billing.settle_pending_span_in_job(
            span=span, settlement=settlement, rules_doc=rules,
        ) == expected
    usage = await UsageRecord.by_span_and_rule(span.span_id, "llm_tracer_tokens")
    assert usage is not None
    assert usage.metadata[attr.ATTR_LLM_CACHE_READ_TOKENS] == 80
    assert usage.metadata[short] == 3
    assert usage.metadata[long] == 2
    assert usage.quantity == 110
    assert await UsageRecord.by_span_and_rule(span.span_id, "read_again") is None
    factor = DEFAULT_TARIFF_PRICES[company.tariff_plan]["llm"]["*"]
    cost = (15 * 0.1 + 80 * read_unit + 3 * 0.15 + 2 * 0.45 + 10 * 0.2) * factor if origin == "platform" else 0
    assert usage.cost == pytest.approx(cost)
    saved = await Company.get(company_id)
    assert saved is not None
    assert saved.balance == pytest.approx(company.balance - cost)

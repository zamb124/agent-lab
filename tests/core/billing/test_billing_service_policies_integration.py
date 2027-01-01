"""
BillingService: can_use_resource, stats, reset_monthly_billing, ошибки merge прайса.
Общий BillingService и реальные репозитории PostgreSQL.
"""


from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from oxyde import atomic

from core.billing.default_settlement_rules import default_settlement_rules_document
from core.billing.service import (
    BillingService,
    UsagePrecisionError,
)
from core.models.balance_entry import BalanceEntry
from core.models.billing_models import DEFAULT_TARIFF_PRICES, UsageRecord, UsageType
from core.models.billing_resource_price import BillingResourcePrice
from core.models.billing_settlement_rules import (
    PLATFORM_SETTLEMENT_RULES_ID,
    BillingSettlementRules,
)
from core.models.identity_models import Company, User
from core.types import JsonObject
from core.utils.time import utcnow
from tests.fixtures.billing import make_test_billing_service
from tests.fixtures.financial import post_test_movement


@pytest.mark.asyncio
async def test_billing_service_init_requires_resource_base_prices() -> None:
    with pytest.raises(ValueError, match="resource_base_prices"):
        _ = BillingService(
            tariff_prices=DEFAULT_TARIFF_PRICES,
            resource_base_prices=None,
        )


@pytest.mark.asyncio
async def test_can_use_resource_quantity_below_one(system_user_id: str) -> None:
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    user = await User.get(system_user_id)
    company = await Company.get("system")
    assert user is not None and company is not None
    ok, reason = await billing.can_use_resource(user, company, "llm:x", quantity=0)
    assert ok is False
    assert "quantity" in reason.lower()


@pytest.mark.asyncio
async def test_can_use_resource_company_missing_in_db(system_user_id: str) -> None:
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    user = await User.get(system_user_id)
    assert user is not None
    ghost = Company(
        company_id="no_such_company_ever_12345",
        name="Ghost",
        owner_user_id=system_user_id,
        balance=Decimal("100.0"),
    )
    ok, reason = await billing.can_use_resource(user, ghost, "llm:*")
    assert ok is False
    assert "не найдена" in reason


@pytest.mark.asyncio
async def test_can_use_resource_insufficient_balance(unique_id: str, system_user_id: str) -> None:
    """Изолированный BillingService со своим прайсом (shared_storage=None):
    без записи глобального billing:resource_base_prices_json — parallel-safe."""
    billing = BillingService(
        tariff_prices=DEFAULT_TARIFF_PRICES,
        resource_base_prices={"llm": {"*": 9999.0}},
    )
    cid = f"poor_{unique_id}"
    company = Company(
        company_id=cid,
        name="Poor",
        owner_user_id=system_user_id,
        balance=Decimal("0.01"),
        monthly_budget=0.0,
        current_month_spent=Decimal("0.0"),
    )
    _ = await Company.set(company)
    user = await User.get(system_user_id)
    assert user is not None
    # Глобальный platform price-catalog в shared БД перекрывает статик-прайс
    # конструктора (merge static → platform DB → company DB): компания-уровень
    # — единственный детерминированный слой под параллельным прогоном.
    await BillingResourcePrice.replace_catalog(cid, {"llm": {"*": 9999.0}})
    ok, reason = await billing.can_use_resource(user, company, "llm:any", quantity=1)
    assert ok is False
    assert "Недостаточно" in reason or "недостаточно" in reason
    await BillingResourcePrice.replace_catalog(cid, {})


@pytest.mark.asyncio
async def test_can_use_resource_monthly_budget_block(unique_id: str, system_user_id: str) -> None:
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    cid = f"budget_{unique_id}"
    company = Company(
        company_id=cid,
        name="Budgeted",
        owner_user_id=system_user_id,
        balance=Decimal("1000000.0"),
        monthly_budget=1.0,
        current_month_spent=Decimal("0.5"),
    )
    _ = await Company.set(company)
    user = await User.get(system_user_id)
    assert user is not None
    await BillingResourcePrice.replace_catalog(cid, {"llm": {"*": 10.0}})
    ok, reason = await billing.can_use_resource(user, company, "llm:x", quantity=1)
    assert ok is False
    assert "лимит" in reason.lower() or "Превышен" in reason
    await BillingResourcePrice.replace_catalog(cid, {})


@pytest.mark.asyncio
async def test_get_resource_cost_invalid_resource_name_format() -> None:
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    company = await Company.get("system")
    assert company is not None
    with pytest.raises(ValueError, match="Invalid resource_name format"):
        _ = await billing.get_resource_cost_for_company(company, "no_colon")


@pytest.mark.asyncio
async def test_tool_billing_category_always_zero_even_with_storage_override(
    unique_id: str, system_user_id: str
) -> None:
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    cid = f"toolm_{unique_id}"
    company = Company(
        company_id=cid,
        name="Tool free",
        owner_user_id=system_user_id,
        balance=Decimal("0.0"),
    )
    _ = await Company.set(company)
    await BillingResourcePrice.replace_catalog(cid, {"tool": {"*": 10.0}})
    unit = await billing.get_resource_cost_for_company(company, "tool:calc")
    assert unit == 0.0
    await BillingResourcePrice.replace_catalog(cid, {})


def test_parse_settlement_rules_invalid_root_raises() -> None:
    """Парсер правил settlement валится на не-объекте (тот же путь, что
    load_settlement_rules_document): без записи глобального storage-ключа."""
    from core.billing.settlement_rules import parse_settlement_rules_json

    with pytest.raises(ValueError, match="root must be an object"):
        _ = parse_settlement_rules_json("[]")


@pytest.mark.asyncio
async def test_record_usage_then_get_company_usage_stats(
    unique_id: str, system_user_id: str
) -> None:
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    cid = f"stats_{unique_id}"
    company = Company(
        company_id=cid,
        name="Stats co",
        owner_user_id=system_user_id,
        balance=Decimal("10000.0"),
        monthly_budget=0.0,
        current_month_spent=Decimal("0.0"),
    )
    _ = await Company.set(company)
    user = await User.get(system_user_id)
    assert user is not None

    usage_id = await billing.record_usage(
        user,
        company,
        "llm:test",
        cost=3.5,
        usage_type=UsageType.LLM_REQUEST,
        quantity=2,
        metadata={"span_id": f"sp_{unique_id}", "rule_id": "r1"},
    )

    stats = await billing.get_company_usage_stats(cid)
    assert stats["total_cost"] == pytest.approx(3.5)
    assert stats["total_calls"] == 2
    assert stats["by_resource"]["llm:test"]["cost"] == pytest.approx(3.5)
    assert stats["by_user"][system_user_id]["cost"] == pytest.approx(3.5)

    rec = (await UsageRecord.admin_search_by_timestamp_desc(
        company_id=cid, limit=50
    )).items
    ids = {r.usage_id for r in rec}
    assert usage_id in ids


@pytest.mark.asyncio
async def test_usage_balance_and_ledger_keep_all_digits(unique_id: str, system_user_id: str) -> None:
    company = Company(
        company_id=f"precision_{unique_id}", name="Precision", owner_user_id=system_user_id,
        balance=Decimal("2"), monthly_budget=0, current_month_spent=Decimal("0"),
    )
    _ = await Company.set(company)
    user = await User.get(system_user_id)
    assert user is not None
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    for overflow in ("0.12345678901234567890123456789123", "1e-29"):
        with pytest.raises(UsagePrecisionError):
            _ = await billing.record_usage(user, company, "llm:test", Decimal(overflow))
    assert await UsageRecord.objects.filter(company_id=company.company_id).count() == 0
    # 29 significant digits fit in the adapter but exceed the Python decimal context.
    price = Decimal("1.1234567890123456789012345678")
    usage_id = await billing.record_usage(user, company, "llm:test", price)
    usage = await UsageRecord.get(usage_id)
    updated = await Company.get(company.company_id)
    entries = await BalanceEntry.for_company_by_position_asc(company.company_id)
    debit, = [entry for entry in entries if entry.kind == "usage"]
    assert usage and usage.cost == price
    assert debit.reference == usage_id and debit.delta == price.copy_negate()
    assert updated and updated.current_month_spent == debit.spent_after == price
    assert updated.balance == debit.balance_after == Decimal("0.8765432109876543210987654322")


@pytest.mark.asyncio
async def test_reset_monthly_billing(unique_id: str, system_user_id: str) -> None:
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    cid = f"reset_{unique_id}"
    company = Company(
        company_id=cid,
        name="Reset co",
        owner_user_id=system_user_id,
        balance=Decimal("100.0"),
        monthly_budget=0.0,
        current_month_spent=Decimal("42.0"),
        billing_period_start=utcnow() - timedelta(days=35),
    )
    _ = await Company.set(company)
    await billing.reset_monthly_billing(cid)
    updated = await Company.get(cid)
    assert updated is not None
    assert updated.current_month_spent == 0.0
    async with atomic(using="shared"):
        _ = await post_test_movement(cid, -2.50)
    await billing.reset_monthly_billing(cid)
    after = await Company.get(cid)
    assert after and after.current_month_spent == 2.50 and after.balance == 97.50


@pytest.mark.asyncio
async def test_reset_monthly_billing_unknown_company_raises() -> None:
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    with pytest.raises(ValueError, match="not found"):
        await billing.reset_monthly_billing("company_does_not_exist_xyz")


@pytest.mark.asyncio
async def test_load_settlement_rules_empty_company_json_materializes_code_default(
    unique_id: str, system_user_id: str
) -> None:
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    cid = f"empty_rules_{unique_id}"
    company = Company(
        company_id=cid,
        name="Empty rules co",
        owner_user_id=system_user_id,
        balance=Decimal("100.0"),
        monthly_budget=0.0,
        current_month_spent=Decimal("0.0"),
    )
    _ = await Company.set(company)
    await BillingSettlementRules.save_document(cid, cid, {})
    try:
        doc = await billing.load_settlement_rules_document_for_company(cid)
        assert len(doc.rules) >= 1
        stored = await BillingSettlementRules.for_scope(cid)
        assert stored is not None
        rules = stored.document.get("rules")
        assert isinstance(rules, list)
        assert len(rules) >= 1
    finally:
        _ = await BillingSettlementRules.delete_by_id(cid)


@pytest.mark.asyncio
async def test_load_settlement_rules_for_company_ignores_legacy_global_json(
    unique_id: str, system_user_id: str
) -> None:
    """Per-company пустой каталог не копирует billing:settlement_rules_json — только кодовый дефолт."""
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    cid = f"no_migrate_sr_{unique_id}"
    company = Company(
        company_id=cid,
        name="No global migrate",
        owner_user_id=system_user_id,
        balance=Decimal("100.0"),
        monthly_budget=0.0,
        current_month_spent=Decimal("0.0"),
    )
    _ = await Company.set(company)
    _ = await BillingSettlementRules.delete_by_id(cid)
    global_doc: JsonObject = {
        "version": 1,
        "application_mode": "first_win",
        "rules": [
            {
                "rule_id": f"g_{unique_id}",
                "resource_name": "llm:*",
                "usage_type": "llm_request",
                "quantity_from": "const:1",
                "match": {"operation_name_prefix": "z."},
            }
        ],
    }
    expected_n = len(default_settlement_rules_document().rules)
    prev_global = await BillingSettlementRules.for_scope(PLATFORM_SETTLEMENT_RULES_ID)
    try:
        await BillingSettlementRules.save_document(PLATFORM_SETTLEMENT_RULES_ID, "", global_doc)
        doc = await billing.load_settlement_rules_document_for_company(cid)
        assert len(doc.rules) == expected_n
        assert doc.rules[0].rule_id != f"g_{unique_id}"
        stored = await BillingSettlementRules.for_scope(cid)
        assert stored is not None
        rules = stored.document.get("rules")
        assert isinstance(rules, list)
        assert all(isinstance(rule, dict) and rule["rule_id"] != f"g_{unique_id}" for rule in rules)
    finally:
        _ = await BillingSettlementRules.delete_by_id(cid)
        if prev_global is None:
            _ = await BillingSettlementRules.delete_by_id(PLATFORM_SETTLEMENT_RULES_ID)
        else:
            await BillingSettlementRules.save_document(
                PLATFORM_SETTLEMENT_RULES_ID,
                prev_global.company_id,
                prev_global.document,
            )

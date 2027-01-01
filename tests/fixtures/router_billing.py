"""Isolated Router accounts with a known tariff in the test stack."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from core.billing.router import RouterAdmission
from core.billing.service import BillingService
from core.config.models import FreeProviderQuota
from core.models.billing_models import BillingCostOrigin, TariffPlan
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.utils.time import utcnow
from tests.fixtures.shared_setup import SharedFixture, SharedSetup
from tests.timing.contention import resource_lock

AGE = timedelta(hours=1)


def free_turn(
    account: RouterAdmission, provider: str, quota: FreeProviderQuota | None, *, project: str = "same",
) -> RouterAdmission:
    return RouterAdmission(
        company_id=account.company_id, project_id=project, operation_id=uuid4(), user_id=account.user_id,
        principal_id=uuid4().hex, request_digest="d" * 64, connection_revision=uuid4().hex,
        endpoint="chat/completions", model_id=uuid4().hex, cost_origin="platform",
        free_provider=provider, free_quota=quota,
    )


async def admit(billing: BillingService, request: RouterAdmission, *, max_age: timedelta) -> RouterOperation:
    operation, _ = await billing.admit_router_operation(request.company_id, lambda _: (request, None), max_age=max_age)
    return operation


def service(multiplier: float = 1.25) -> BillingService:
    return BillingService(
        tariff_prices={TariffPlan.BASIC: {"billing": {"rub": multiplier}}},
        resource_base_prices={"llm": {"*": 1}},
        balance_enforcement_exempt_company_ids=[],
    )


@pytest.fixture
async def usd_rub_rate(shared_setup: SharedSetup, setup_database_before_tests: None) -> ExchangeRate:
    """Refresh the shared test quote before the real billing freshness limit."""
    rate_id = "test-usd-rub"

    async def publish() -> None:
        now = utcnow()
        _ = await ExchangeRate.set(ExchangeRate(
            rate_id=rate_id, base_currency="USD", quote_currency="RUB", rate=80,
            effective_on=now.date(), fetched_at=now,
        ))

    await shared_setup.once(SharedFixture.usd_rub_rate, publish)
    return await fresh_test_quote(rate_id, shared_setup.directory / "usd-rub-refresh.lock")


async def fresh_test_quote(rate_id: str, lock: Path) -> ExchangeRate:
    """Revalidate under the cross-worker lock so one worker renews the test quote."""
    rate = await ExchangeRate.get(rate_id)
    if rate is None:
        raise RuntimeError("Published test rate is missing")
    if utcnow() - rate.fetched_at < AGE / 2:
        return rate
    async with resource_lock(lock, timeout=30):
        current = await ExchangeRate.get(rate_id)
        if current is None:
            raise RuntimeError("Published test rate disappeared")
        now = utcnow()
        if now - current.fetched_at < AGE / 2:
            return current
        current.fetched_at = now
        current.effective_on = now.date()
        await current.save()
        return current


async def admission(
    user: str, *, balance: float = 10, budget: float = 0, origin: BillingCostOrigin = "platform"
) -> RouterAdmission:
    company = Company(
        company_id=str(uuid4()), name="Router budget", owner_user_id=user, members={user: ["owner"]},
        balance=balance, monthly_budget=budget, current_month_spent=0, tariff_plan=TariffPlan.BASIC,
    )
    _ = await Company.set(company)
    return RouterAdmission(
        operation_id=uuid4(), request_digest="d" * 64, idempotency_digest="a" * 64,
        company_id=company.company_id, user_id=user, project_id="test", principal_id="app-key",
        connection_revision="rev-1", endpoint="chat/completions", model_id="openrouter:test",
        cost_origin=origin, maximum_usd=Decimal("0.1") if origin == "platform" else None,
    )

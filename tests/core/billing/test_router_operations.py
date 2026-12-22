"""Billing admission and finalization against PostgreSQL with independent callers."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from core.billing.exceptions import BillingBalanceBlockedError
from core.billing.router import (
    RouterAdmission,
    RouterConflictError,
    RouterDecision,
    RouterReceipt,
    RouterUsage,
)
from core.billing.service import BillingService
from core.models.billing_models import TariffPlan, UsageRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.models.router_reconciliation import RouterReconciliation
from core.utils.time import utcnow
from tests.fixtures.router_billing import AGE, admission, admit, router_rate, service

__all__ = ["router_rate"]


def completed(request: RouterAdmission, cost: float | None) -> RouterReceipt:
    return RouterReceipt(
        operation_id=request.operation_id, outcome="completed",
        usage=RouterUsage.model_validate({
            "prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
            "prompt_tokens_details": {"cached_tokens": 80, "cache_write_tokens": 5},
            "completion_tokens_details": {"reasoning_tokens": 11}, "cost": cost,
        }),
    )


async def test_authorization_cannot_move_a_hold_to_another_company(system_user_id: str) -> None:
    request = await admission(system_user_id, balance=0, origin="company")
    other = request.model_copy(update={"company_id": str(uuid4())})
    with pytest.raises(ValueError, match="company mismatch"):
        _ = await service().admit_router_operation(request.company_id, lambda _: (other, None), max_age=AGE)
    assert await RouterOperation.get(str(request.operation_id)) is None


async def test_byok_zero_without_rate_or_reservation(system_user_id: str) -> None:
    request = await admission(system_user_id, balance=0, origin="company")
    op = await admit(service(), request, max_age=timedelta(0))
    assert not op.tariff and op.reservation_id is None and op.held_rub == 0
    result, fresh = await service().settle_router_operation(request.company_id, completed(request, 100))
    assert fresh and result.state == "settled" and result.charged_rub == 0
    usage = await UsageRecord.by_span_and_rule(op.operation_id, "router:inference")
    assert usage and usage.cost == 0 and usage.metadata["cost_origin"] == "company"
    assert usage.metadata["receipt"] == result.receipt
    company = await Company.get(request.company_id)
    assert company and company.balance == company.current_month_spent == 0


async def test_racing_reservations_and_ack_loss(system_user_id: str, rate: ExchangeRate) -> None:
    request = await admission(system_user_id)
    other = request.model_copy(update={"operation_id": uuid4(), "idempotency_digest": "b" * 64})
    results = await asyncio.gather(
        *(admit(service(), req, max_age=AGE) for req in (request, other)), return_exceptions=True
    )
    assert sum(isinstance(result, BillingBalanceBlockedError) for result in results) == 1, results
    winner, = [result for result in results if isinstance(result, RouterOperation)]
    assert winner.reservation_id and winner.held_rub == Decimal("10")
    assert winner.tariff and winner.tariff["rate_id"] == rate.rate_id
    assert not await service().company_may_incur_billable_operation_charge(request.company_id)
    if str(request.operation_id) != winner.operation_id:
        request = other
    receipt = completed(request, 0.00125)
    (first, won), (second, replayed) = await asyncio.gather(
        *(service(multiplier).settle_router_operation(request.company_id, receipt) for multiplier in (2, 3))
    )
    assert won != replayed
    assert first.usage_id and first.usage_id == second.usage_id
    assert first.charged_rub == Decimal("0.125") and first.held_rub == 0
    company = await Company.get(request.company_id)
    assert company and company.balance == 9.875 and company.current_month_spent == 0.125
    with pytest.raises(RouterConflictError):
        _ = await service().settle_router_operation(request.company_id, completed(request, 0))
    with pytest.raises(RouterConflictError) as duplicate:
        _ = await admit(service(), request.model_copy(update={"operation_id": uuid4()}), max_age=AGE)
    assert not duplicate.value.changed and duplicate.value.operation_id == winner.operation_id
    for change in ({"cost_origin": "company", "maximum_usd": None}, {"connection_revision": "rev-2"},
                   {"request_digest": "f" * 64}):
        with pytest.raises(RouterConflictError) as changed:
            _ = await admit(service(), request.model_copy(update=change), max_age=AGE)
        assert changed.value.changed


@pytest.mark.parametrize("case", ["unknown", "above", "no-price", "rejected", "zero"])
async def test_reserve_release_and_reconciliation(system_user_id: str, rate: ExchangeRate, case: str) -> None:
    request = await admission(system_user_id)
    op = await admit(service(), request, max_age=AGE)
    assert op.tariff and op.tariff["rate_id"] == rate.rate_id
    receipt = completed(request, {"above": 0.11, "zero": 0.0}.get(case))
    if case in ("unknown", "rejected"):
        receipt = RouterReceipt.model_validate({"operation_id": request.operation_id, "usage": None, "outcome": case})
    with pytest.raises(ValueError):
        _ = await service().settle_router_operation("system", receipt)
    result, fresh = await service().settle_router_operation(request.company_id, receipt)
    assert fresh
    if case in ("unknown", "above", "no-price"):
        assert result.state == "reconciliation" and result.held_rub == 10 and result.usage_id is None
    elif case == "zero":
        assert result.state == "settled" and result.held_rub == 0 and result.charged_rub == 0 and result.usage_id
    else:
        assert result.state == "rejected" and result.held_rub == 0 and result.usage_id is None
    company = await Company.get(request.company_id)
    assert company and company.balance == 10 and company.current_month_spent == 0


async def test_daily_and_company_limits_include_open_holds(system_user_id: str, rate: ExchangeRate) -> None:
    request = await admission(system_user_id, balance=100, budget=15)
    request.daily_limit_rub = Decimal("10")
    op = await admit(service(), request, max_age=AGE)
    assert op.tariff and op.tariff["rate_id"] == rate.rate_id
    another = request.model_copy(update={"operation_id": uuid4(), "idempotency_digest": "b" * 64})
    with pytest.raises(BillingBalanceBlockedError, match="company_budget_exceeded"):
        _ = await admit(service(), another, max_age=AGE)
    another.maximum_usd = Decimal("0.01")
    with pytest.raises(BillingBalanceBlockedError, match="key_daily_limit_exceeded"):
        _ = await admit(service(), another, max_age=AGE)
    another.principal_id = "independent"
    _ = await admit(service(), another, max_age=AGE)
    assert await RouterOperation.held_for_company(request.company_id) == 11


@pytest.mark.parametrize("lost", [False, True])
async def test_reconciliation_is_audited_and_idempotent(system_user_id: str, rate: ExchangeRate, lost: bool) -> None:
    req = await admission(system_user_id, balance=25)
    op = await admit(service(), req, max_age=AGE)
    assert op.tariff and op.tariff["rate_id"] == rate.rate_id
    unknown = RouterReceipt(operation_id=req.operation_id, outcome="unknown", usage=None)
    if not lost:
        op, _ = await service().settle_router_operation(req.company_id, unknown)
    original = op.receipt
    assert (original is None) == lost
    due = await RouterOperation.pending_by_created_at_asc(req.company_id, utcnow(), limit=1)
    assert len(due) == 1 and due[0].operation_id == op.operation_id
    decision = RouterDecision(
        receipt=completed(req, 0.05), authority_id="provider-export", evidence_digest=uuid4().hex + uuid4().hex,
        request_digest=req.request_digest, connection_revision=req.connection_revision,
    )
    with pytest.raises(RouterConflictError):
        _ = await service().reconcile_router_operation(
            req.company_id, decision.model_copy(update={"connection_revision": "wrong"})
        )
    with pytest.raises(ValueError, match="reserve"):
        _ = await service().reconcile_router_operation(
            req.company_id, decision.model_copy(update={"receipt": completed(req, 1)})
        )
    assert await RouterReconciliation.get(op.operation_id) is None
    first, second = await asyncio.gather(
        *(service().reconcile_router_operation(req.company_id, decision) for _attempt in range(2))
    )
    assert first.usage_id and first.usage_id == second.usage_id and first.charged_rub == 5
    assert first.receipt == original and first.held_rub == 0
    assert not await RouterOperation.pending_by_created_at_asc(req.company_id, utcnow(), limit=1)
    audit = await RouterReconciliation.get(op.operation_id)
    assert audit and audit.evidence_digest == decision.evidence_digest
    if lost:
        with pytest.raises(RouterConflictError):
            _ = await service().settle_router_operation(req.company_id, completed(req, 0.04))
    else:
        repeated, fresh = await service().settle_router_operation(req.company_id, unknown)
        assert not fresh and repeated.usage_id == first.usage_id
    another = req.model_copy(update={"operation_id": uuid4(), "idempotency_digest": "c" * 64})
    _ = await admit(service(), another, max_age=AGE)
    with pytest.raises(RouterConflictError):
        _ = await service().reconcile_router_operation(
            req.company_id, decision.model_copy(update={"receipt": completed(another, 0.05)})
        )
    company = await Company.get(req.company_id)
    assert company and company.balance == 20 and company.current_month_spent == 5


async def test_budget_window_by_admission_day(system_user_id: str, rate: ExchangeRate) -> None:
    request = await admission(system_user_id, balance=50)
    billing = service()
    first = await admit(billing, request, max_age=AGE)
    assert first.tariff and first.tariff["rate_id"] == rate.rate_id
    limits = {request.principal_id: Decimal("15"), "another": None}
    budgets = await billing.router_key_budgets(request.company_id, limits, at=first.created_at)
    assert budgets["another"].remaining_rub is None and budgets["another"].held_rub == 0
    today = budgets[request.principal_id]
    assert today.held_rub == 10 and today.charged_rub == 0 and today.remaining_rub == 5
    reset = today.resets_at
    assert reset.hour == reset.minute == reset.second == reset.microsecond == 0
    tomorrow = await billing.router_key_budgets(request.company_id, limits, at=reset)
    assert tomorrow[request.principal_id].remaining_rub == 15
    assert await RouterOperation.held_for_company(request.company_id) == 10
    _ = await billing.settle_router_operation(request.company_id, completed(request, 0.05))
    previous = await billing.router_key_budgets(request.company_id, limits, at=reset - timedelta(microseconds=1))
    assert previous[request.principal_id].charged_rub == 5 and previous[request.principal_id].held_rub == 0
    assert previous[request.principal_id].remaining_rub == 10
    assert await billing.router_key_budgets(request.company_id, limits, at=reset) == tomorrow


@pytest.mark.parametrize("byok", [False, True])
async def test_project_limit_is_atomic_across_keys_and_does_not_reset_on_edit(
    system_user_id: str, byok: bool, rate: ExchangeRate,
) -> None:
    from core.billing.router import RouterProjectLimits, RouterProjectQuotaExceeded
    from core.errors.boundary import PlatformConflictError

    _ = rate
    request = await admission(system_user_id, balance=0 if byok else 100, origin="company" if byok else "platform")
    company, project = request.company_id, request.project_id
    change = RouterProjectLimits(
        project_id=project, revision=0, managed_daily_limit_rub=Decimal("10"), byok_daily_requests=1,
    )
    budget = await service().update_router_project_limits(company, system_user_id, change)
    assert budget.revision == 1 and budget.managed.remaining_rub == 10 and budget.byok_remaining == 1
    with pytest.raises(PlatformConflictError):
        _ = await service().update_router_project_limits(company, system_user_id, change)
    other = request.model_copy(update={"operation_id": uuid4(), "principal_id": "other-key"})
    attempts = await asyncio.gather(
        *(admit(service(), req, max_age=AGE) for req in (request, other)), return_exceptions=True,
    )
    error, = [item for item in attempts if isinstance(item, Exception)]
    assert str(error) == ("project_byok_quota_exceeded" if byok else "project_daily_limit_exceeded")
    winner, = [item for item in attempts if isinstance(item, RouterOperation)]
    first = request if winner.principal_id == request.principal_id else other
    with pytest.raises(RouterConflictError):
        _ = await admit(service(), first.model_copy(update={"operation_id": uuid4()}), max_age=AGE)
    blocked = first.model_copy(update={"operation_id": uuid4(), "principal_id": "replacement"})
    reduced = change.model_copy(update={"revision": 1, "managed_daily_limit_rub": Decimal("0.1")})
    snapshot = await service().update_router_project_limits(company, system_user_id, reduced)
    assert snapshot.revision == 2 and snapshot.byok_admissions == int(byok)
    assert snapshot.byok_remaining == int(not byok)
    assert snapshot.managed.held_rub == (0 if byok else 10)
    assert snapshot.managed.remaining_rub == (Decimal("0.1") if byok else 0)
    with pytest.raises(RouterProjectQuotaExceeded if byok else BillingBalanceBlockedError):
        _ = await admit(service(), blocked, max_age=AGE)
    assert await RouterOperation.get(str(blocked.operation_id)) is None
    # Different project, same company and same key fingerprint.
    separate = blocked.model_copy(update={"project_id": "unrelated"})
    _ = await admit(service(), separate, max_age=AGE)
    settled, fresh = await service().settle_router_operation(company, completed(first, 0.00125))
    assert fresh and settled.held_rub == 0
    assert settled.charged_rub == (0 if byok else Decimal("0.125"))
    again = await service().router_project_budgets(company, [project], at=winner.created_at + timedelta(days=1))
    assert again[project].byok_remaining == 1 and again[project].managed.remaining_rub == Decimal("0.1")
    assert again[project].managed.charged_rub == 0


async def test_byok_project_quota_without_rate_or_balance(system_user_id: str) -> None:
    from core.billing.router import RouterProjectLimits, RouterProjectQuotaExceeded

    first = await admission(system_user_id, balance=0, origin="company")
    second = await admission(system_user_id, balance=0, origin="company")
    op = await admit(service(), first, max_age=timedelta(0))
    policy = RouterProjectLimits(
        project_id=first.project_id, revision=0, managed_daily_limit_rub=None, byok_daily_requests=1,
    )
    usage = await service().update_router_project_limits(first.company_id, system_user_id, policy)
    assert usage.byok_remaining == 0 and usage.managed.remaining_rub is None
    with pytest.raises(RouterProjectQuotaExceeded):
        _ = await admit(service(), first.model_copy(update={
            "operation_id": uuid4(), "principal_id": "rotated",
        }), max_age=AGE)
    other = await admit(service(), second, max_age=timedelta(0))
    assert other.held_rub == op.held_rub == 0
    assert other.tariff is op.tariff is None


@pytest.mark.parametrize(("base", "multiplier", "amount"), [(0.1, 1.1, "0.11"), (1e-8, 1.0, "0.00000001")])
@pytest.mark.parametrize("lifetime", ["1h", "30m", "12h"])
async def test_cache_price_at_exact_reservation_boundary(
    system_user_id: str, base: float, multiplier: float, amount: str, lifetime: str,
) -> None:
    request = (await admission(system_user_id)).model_copy(update={
        "maximum_usd": None, "maximum_token_rub": Decimal(amount),
    })
    billing = BillingService(
        tariff_prices={TariffPlan.BASIC: {"llm": {"*": multiplier}}},
        resource_base_prices={"llm": {"*": 1}},
        balance_enforcement_exempt_company_ids=[],
    )
    resource = f"cache_write_{lifetime}"
    await BillingResourcePrice.replace_catalog(request.company_id, {"llm": {resource: base}})
    _ = await admit(billing, request, max_age=AGE)
    await BillingResourcePrice.replace_catalog(request.company_id, {"llm": {resource: 3.0}})
    details = {"cache_write_1h_tokens": 1} if lifetime == "1h" else {
        "cache_write_tokens_details": {"ttl_30m_tokens": int(lifetime == "30m"), "ttl_12h_tokens": int(lifetime == "12h")},
    }
    receipt = RouterReceipt(
        operation_id=request.operation_id, outcome="completed",
        usage=RouterUsage.model_validate({
            "prompt_tokens": 1, "completion_tokens": 0,
            "prompt_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 1, **details},
        }),
    )
    result, fresh = await billing.settle_router_operation(request.company_id, receipt)
    assert fresh and result.state == "settled" and result.charged_rub == Decimal(amount)
    assert result.held_rub == 0
    repeated, fresh = await billing.settle_router_operation(request.company_id, receipt)
    assert not fresh and repeated.usage_id == result.usage_id

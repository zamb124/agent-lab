"""Billing admission and finalization against PostgreSQL with independent callers."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from oxyde import atomic

from core.billing.exceptions import BillingBalanceBlockedError
from core.billing.router import (
    RouterAdmission,
    RouterConflictError,
    RouterDailyBudget,
    RouterDecision,
    RouterReceipt,
    RouterTokenPrice,
    RouterUnitPrice,
    RouterUsage,
    RouterUsdPrice,
)
from core.billing.service import BillingService, UsagePrecisionError
from core.models.billing_models import TariffPlan, UsageRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.models.router_reconciliation import RouterReconciliation
from core.pagination import decode_cursor
from core.types import JsonObject
from core.utils.time import utcnow
from tests.fixtures.router_billing import AGE, admission, admit, service


def completed(request: RouterAdmission, cost: float | Decimal | None) -> RouterReceipt:
    return RouterReceipt(
        operation_id=request.operation_id, outcome="completed",
        usage=RouterUsage.model_validate({
            "prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
            "prompt_tokens_details": {"cached_tokens": 80, "cache_write_tokens": 5},
            "completion_tokens_details": {"reasoning_tokens": 11}, "cost": cost,
        }),
    )


async def test_receipt_must_match_the_locked_network_path(system_user_id: str) -> None:
    billing = service()
    request = await admission(system_user_id, origin="company")
    cid, oid = request.company_id, str(request.operation_id)
    with pytest.raises(ValueError, match="network binding"):
        _ = await RouterOperation.receipt_company_id(oid)
    _ = await billing.admit_router_operation(
        cid, lambda _: (request, None), max_age=AGE, network_path={"proxy": "first"},
    )
    assert await RouterOperation.receipt_company_id(oid) == cid
    # A connection replacement won the race after preflight but before settlement.
    async with atomic(using="shared"):
        _ = await Company.lock_by_id(cid)
        current = await RouterOperation.for_settlement(cid, oid)
        assert current
        await current.replace_network_path({"proxy": "second"})
    receipt = completed(request, None)

    def validate_path(path: JsonObject) -> None:
        if path != expected:
            raise RouterConflictError(oid, changed=True)

    expected = {"proxy": "first"}
    with pytest.raises(RouterConflictError):
        _ = await billing.settle_router_operation(cid, receipt)
    with pytest.raises(RouterConflictError):
        _ = await billing.settle_router_operation(cid, receipt, validate_path=validate_path)
    pending = await RouterOperation.get(oid)
    assert pending and pending.state == "admitted" and pending.receipt is None
    assert await UsageRecord.by_span_and_rule(oid, "router:inference") is None
    expected = {"proxy": "second"}
    settled, fresh = await billing.settle_router_operation(cid, receipt, validate_path=validate_path)
    assert fresh and settled.state == "settled" and settled.charged_rub == 0
    usage = await UsageRecord.by_span_and_rule(oid, "router:inference")
    assert usage and usage.user_id == system_user_id and usage.usage_id == settled.usage_id


async def test_local_charge_requires_matching_quantity_and_preserves_original_price(system_user_id: str) -> None:
    account = await admission(system_user_id)
    billing = service()
    request = RouterAdmission(
        operation_id=uuid4(), request_digest="e" * 64, company_id=account.company_id,
        user_id=system_user_id, project_id="inference", principal_id="actor", connection_revision="g1",
        cost_origin="platform", inference_units=4, endpoint="audio/speech", model_id="speech",
    )
    await BillingResourcePrice.replace_catalog(account.company_id, {"tts": {"inference": 0.25}})
    operation = await admit(billing, request, max_age=AGE)
    assert operation.held_rub == 1
    with pytest.raises(RouterConflictError):
        _ = await admit(billing, request, max_age=AGE)
    wrong = RouterReceipt(operation_id=request.operation_id, outcome="completed", inference_units=3)
    uncertain, fresh = await billing.settle_router_operation(account.company_id, wrong)
    assert fresh and uncertain.state == "reconciliation" and uncertain.held_rub == 1
    assert uncertain.usage_id is None
    await BillingResourcePrice.replace_catalog(account.company_id, {"tts": {"inference": 2.0}})
    proof = RouterDecision(
        authority_id="test", request_digest=request.request_digest, connection_revision="g1",
        receipt=RouterReceipt(operation_id=request.operation_id, outcome="completed", inference_units=4),
        evidence_digest=uuid4().hex + uuid4().hex,
    )
    settled = await billing.reconcile_router_operation(account.company_id, proof)
    assert settled.charged_rub == 1 and settled.held_rub == 0
    usage = await UsageRecord.by_span_and_rule(operation.operation_id, "router:inference")
    assert usage and usage.quantity == 4 and usage.resource_name == "tts:inference"
    row, = (await billing.router_project_activity(request.company_id, request.project_id)).items
    assert isinstance(row.pricing, RouterUnitPrice)
    assert row.pricing.units == 4 and row.pricing.unit_rub == Decimal("0.25")
    assert row.pricing.total == row.charged_rub == 1


async def test_authorization_cannot_move_a_hold_to_another_company(system_user_id: str) -> None:
    request = await admission(system_user_id, balance=0, origin="company")
    other = request.model_copy(update={"company_id": str(uuid4())})
    with pytest.raises(ValueError, match="company mismatch"):
        _ = await service().admit_router_operation(request.company_id, lambda _: (other, None), max_age=AGE)
    assert await RouterOperation.get(str(request.operation_id)) is None


async def test_cancelled_grant_releases_the_hold_and_replay_slot(
    system_user_id: str, usd_rub_rate: ExchangeRate,
) -> None:
    request = await admission(system_user_id)
    billing = service()
    locked = asyncio.Event()

    async def lock_principal() -> None:
        locked.set()

    def authorize(company: Company) -> tuple[RouterAdmission, str]:
        assert locked.is_set() and company.company_id == request.company_id
        return request, "bound"

    async def cancel(operation: RouterOperation, route: str) -> None:
        assert route == "bound" and operation.tariff and operation.tariff["rate_id"] == usd_rub_rate.rate_id
        assert await RouterOperation.held_for_company(request.company_id) == operation.held_rub == 10
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        _ = await billing.admit_router_operation(
            request.company_id, authorize, max_age=AGE, lock_principal=lock_principal, before_commit=cancel,
        )
    assert await RouterOperation.get(str(request.operation_id)) is None
    assert await RouterOperation.held_for_company(request.company_id) == 0
    retry = await admit(billing, request, max_age=AGE)
    assert retry.held_rub == 10


async def test_byok_snapshot_keeps_project_precision_and_skips_unrelated_holds(
    system_user_id: str, usd_rub_rate: ExchangeRate,
) -> None:
    from core.billing.router import RouterProjectLimits

    request = await admission(system_user_id)
    operation = await admit(service(), request, max_age=AGE)
    assert operation.tariff and operation.tariff["rate_id"] == usd_rub_rate.rate_id
    limit = Decimal("1234567890.12345678")
    change = RouterProjectLimits(
        project_id=request.project_id, revision=0, managed_daily_limit_rub=limit, byok_daily_requests=1,
    )
    _ = await service().update_router_project_limits(request.company_id, system_user_id, change)
    for managed in (False, True):
        held, prior, policy = await RouterOperation.admission_snapshot(
            request.company_id, request.scope_digest(), project_id=request.project_id, managed=managed,
        )
        assert policy and policy.managed_daily_limit_rub == limit and policy.byok_daily_requests == 1
        assert prior and prior.operation_id == operation.operation_id
        assert held == (operation.held_rub if managed else 0)


async def test_byok_zero_without_rate_or_reservation(system_user_id: str) -> None:
    request = await admission(system_user_id, balance=0, origin="company")
    op = await admit(service(), request, max_age=timedelta(0))
    assert not op.tariff and op.reservation_id is None and op.held_rub == 0
    result, fresh = await service().settle_router_operation(request.company_id, completed(request, 100))
    assert fresh and result.state == "settled" and result.charged_rub == 0
    usage = await UsageRecord.by_span_and_rule(op.operation_id, "router:inference")
    assert usage and usage.cost == 0 and usage.metadata["cost_origin"] == "company"
    assert usage.metadata["receipt"] == result.receipt
    row, = (await service().router_project_activity(request.company_id, request.project_id)).items
    assert row.pricing is None and row.charged_rub == 0
    assert row.reasoning_tokens == 11 and row.search_units is None and not row.reconciled
    company = await Company.get(request.company_id)
    assert company and company.balance == company.current_month_spent == 0


async def test_activity_cursor_survives_ties_and_concurrent_insert(system_user_id: str) -> None:
    billing = service()
    req = await admission(system_user_id, balance=0, origin="company")

    async def add(index: int) -> str:
        item = req.model_copy(update={"operation_id": uuid4(), "idempotency_digest": f"{index:064x}"})
        return (await admit(billing, item, max_age=AGE)).operation_id

    ids = sorted([await add(i) for i in range(21)], reverse=True)
    _ = await RouterOperation.objects.filter(company_id=req.company_id).update(created_at=utcnow() - timedelta(seconds=1))
    first = await billing.router_project_activity(req.company_id, req.project_id)
    assert [row.operation_id for row in first.items] == ids[:20]
    assert first.has_more and first.next_cursor
    position = decode_cursor(first.next_cursor)
    _ = await add(22)
    last = await billing.router_project_activity(req.company_id, req.project_id, before=position)
    assert [row.operation_id for row in last.items] == ids[20:]
    assert not last.has_more and last.next_cursor is None
    assert not (await billing.router_project_activity(req.company_id, "other", before=position)).items
    assert not (await billing.router_project_activity("other", req.project_id, before=position)).items
    exact = await billing.router_project_activity(req.company_id, req.project_id, operation_id=UUID(ids[-1]))
    assert exact == last


@pytest.mark.parametrize("byok", [True, False])
async def test_usage_balance_and_receipt_roll_back_together(
    system_user_id: str, usd_rub_rate: ExchangeRate, byok: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = await admission(system_user_id, origin="company" if byok else "platform")
    billing = service()
    initial = await admit(billing, request, max_age=AGE)
    if byok:
        assert initial.tariff is None and initial.held_rub == 0
    else:
        assert initial.tariff and initial.tariff["rate_id"] == usd_rub_rate.rate_id
        assert initial.held_rub == 10
    receipt = completed(request, 0.00125)

    async def cancel_after_usage(operation: RouterOperation) -> None:
        assert operation.usage_id and operation.state == "settled"
        raise asyncio.CancelledError

    with monkeypatch.context() as patch:
        patch.setattr(RouterOperation, "save_outcome", cancel_after_usage)
        with pytest.raises(asyncio.CancelledError):
            _ = await billing.settle_router_operation(request.company_id, receipt)
    pending = await RouterOperation.get(initial.operation_id)
    assert pending and pending.state == "admitted" and pending.held_rub == initial.held_rub
    assert pending.receipt is None and pending.usage_id is None
    assert await UsageRecord.by_span_and_rule(initial.operation_id, "router:inference") is None
    account = await Company.get(request.company_id)
    assert account and account.balance == 10 and account.current_month_spent == 0

    settled, fresh = await billing.settle_router_operation(request.company_id, receipt)
    replay, again = await billing.settle_router_operation(request.company_id, receipt)
    assert fresh and not again and settled.usage_id and settled.usage_id == replay.usage_id
    account = await Company.get(request.company_id)
    charged = 0 if byok else 0.125
    assert account and account.balance == 10 - charged and account.current_month_spent == charged


async def test_racing_reservations_and_ack_loss(system_user_id: str, usd_rub_rate: ExchangeRate) -> None:
    request = await admission(system_user_id)
    other = request.model_copy(update={"operation_id": uuid4(), "idempotency_digest": "b" * 64})
    results = await asyncio.gather(
        *(admit(service(), req, max_age=AGE) for req in (request, other)), return_exceptions=True
    )
    assert sum(isinstance(result, BillingBalanceBlockedError) for result in results) == 1, results
    winner, = [result for result in results if isinstance(result, RouterOperation)]
    assert winner.reservation_id and winner.held_rub == Decimal("10")
    assert winner.tariff and winner.tariff["rate_id"] == usd_rub_rate.rate_id
    assert not await service().company_may_incur_billable_operation_charge(request.company_id)
    if str(request.operation_id) != winner.operation_id:
        request = other
    # A duplicate must be identified even when the original hold exhausted the balance.
    assert await RouterOperation.admission_snapshot(
        "other", request.scope_digest(), project_id=request.project_id, managed=True,
    ) == (Decimal(0), None, None)
    for changed in (False, True):
        replay = request.model_copy(update={"model_id": "another/model"}) if changed else request
        with pytest.raises(RouterConflictError) as conflict:
            _ = await admit(service(), replay, max_age=AGE)
        assert conflict.value.operation_id == winner.operation_id and conflict.value.changed is changed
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
async def test_reserve_release_and_reconciliation(system_user_id: str, usd_rub_rate: ExchangeRate, case: str) -> None:
    request = await admission(system_user_id)
    op = await admit(service(), request, max_age=AGE)
    assert op.tariff and op.tariff["rate_id"] == usd_rub_rate.rate_id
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


@pytest.mark.parametrize("exempt", [False, True])
async def test_daily_and_company_limits_include_open_holds(
    system_user_id: str, usd_rub_rate: ExchangeRate, exempt: bool,
) -> None:
    request = await admission(system_user_id, balance=-1 if exempt else 100, budget=15)
    billing = BillingService(
        tariff_prices={TariffPlan.BASIC: {"billing": {"rub": 1.25}}}, resource_base_prices={},
        balance_enforcement_exempt_company_ids=[request.company_id] if exempt else [],
    )
    request.daily_limit_rub = Decimal("10")
    op = await admit(billing, request, max_age=AGE)
    assert op.tariff and op.tariff["rate_id"] == usd_rub_rate.rate_id
    another = request.model_copy(update={"operation_id": uuid4(), "idempotency_digest": "b" * 64})
    with pytest.raises(BillingBalanceBlockedError, match="company_budget_exceeded"):
        _ = await admit(billing, another, max_age=AGE)
    another.maximum_usd = Decimal("0.01")
    with pytest.raises(BillingBalanceBlockedError, match="key_daily_limit_exceeded"):
        _ = await admit(billing, another, max_age=AGE)
    another.principal_id = "independent"
    _ = await admit(billing, another, max_age=AGE)
    assert await RouterOperation.held_for_company(request.company_id) == 11


@pytest.mark.parametrize("lost", [False, True])
async def test_reconciliation_is_audited_and_idempotent(system_user_id: str, usd_rub_rate: ExchangeRate, lost: bool) -> None:
    req = await admission(system_user_id, balance=25)
    op = await admit(service(), req, max_age=AGE)
    assert op.tariff and op.tariff["rate_id"] == usd_rub_rate.rate_id
    unknown = RouterReceipt(operation_id=req.operation_id, outcome="unknown", usage=None)
    if not lost:
        op, _ = await service().settle_router_operation(req.company_id, unknown)
    original = op.receipt
    assert (original is None) == lost
    _ = await RouterOperation.objects.filter(operation_id=op.operation_id).update(created_at=utcnow() - timedelta(minutes=11))
    due, = await RouterOperation.flag_overdue(req.company_id)
    assert due["operation_id"] == op.operation_id and due["review_stage"] == 1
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
    activity = await service().router_project_activity(req.company_id, req.project_id)
    row, = activity.items
    assert row.operation_id == op.operation_id and row.charged_rub == first.charged_rub
    assert (row.cached_tokens, row.cache_write_tokens, row.uncached_tokens) == (80, 5, 15)
    assert row.cache_writes == []
    assert row.reconciled and row.reasoning_tokens == 11 and row.completion_tokens == 20
    assert isinstance(row.pricing, RouterUsdPrice)
    assert row.pricing.cost_usd == Decimal("0.05")
    assert row.pricing.multiplier == Decimal("1.25")
    assert row.pricing.rate_date == usd_rub_rate.effective_on.isoformat()
    assert row.pricing.rub_per_usd == 80
    assert (await service(multiplier=5).router_project_activity(req.company_id, req.project_id)).items == [row]
    assert "rate_id" not in row.model_dump_json()
    assert not (await service().router_project_activity("different-company", req.project_id, operation_id=req.operation_id)).items
    assert not (await service().router_project_activity(req.company_id, req.project_id, operation_id=uuid4())).items
    assert await service().router_project_activity(req.company_id, req.project_id, operation_id=req.operation_id) == activity
    assert not await RouterOperation.flag_overdue(req.company_id)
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


@pytest.mark.parametrize("price", ["1e-31", "0.0012345678901234567890123456789123", "1e-30"])
async def test_unrepresentable_price_or_new_balance_retains_exact_evidence(
    system_user_id: str, usd_rub_rate: ExchangeRate, price: str,
) -> None:
    billing = service()
    request = await admission(system_user_id, balance=20)
    original = await admit(billing, request, max_age=AGE)
    assert original.tariff and original.tariff["rate_id"] == usd_rub_rate.rate_id
    receipt = completed(request, Decimal(price))
    for fresh in (True, False):
        operation, applied = await billing.settle_router_operation(request.company_id, receipt)
        assert fresh == applied and operation.held_rub == 10 and operation.state == "reconciliation"
        assert operation.charged_rub is None and operation.usage_id is None and operation.receipt
        saved = RouterReceipt.model_validate(operation.receipt, context="stored")
        assert saved == receipt
    assert await UsageRecord.by_span_and_rule(original.operation_id, "router:inference") is None
    company = await Company.get(request.company_id)
    assert company and company.balance == 20 and company.current_month_spent == 0


async def test_reservation_must_round_trip_before_admission(system_user_id: str) -> None:
    request = await admission(system_user_id)
    request = request.model_copy(update={"maximum_usd": None, "maximum_token_rub": Decimal("1e-29")})
    with pytest.raises(UsagePrecisionError):
        _ = await admit(service(), request, max_age=AGE)
    assert await RouterOperation.get(str(request.operation_id)) is None
    assert await RouterOperation.held_for_company(request.company_id) == 0


def test_budget_does_not_round_back_up_to_the_next_reservation() -> None:
    budget = RouterDailyBudget.from_totals(Decimal(1), utcnow(), Decimal("1e-31"), Decimal("0.5"))
    assert budget.remaining_rub is not None
    assert budget.remaining_rub == Decimal("0.4999999999999999999999999999999")
    assert budget.remaining_rub < Decimal("0.5")


async def test_budget_window_by_admission_day(system_user_id: str, usd_rub_rate: ExchangeRate) -> None:
    request = await admission(system_user_id, balance=50)
    billing = service()
    first = await admit(billing, request, max_age=AGE)
    assert first.tariff and first.tariff["rate_id"] == usd_rub_rate.rate_id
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
    system_user_id: str, byok: bool, usd_rub_rate: ExchangeRate,
) -> None:
    from core.billing.router import RouterProjectLimits, RouterProjectQuotaExceeded
    from core.errors.boundary import PlatformConflictError

    _ = usd_rub_rate
    request = await admission(system_user_id, balance=0 if byok else 100, origin="company" if byok else "platform")
    company, project = request.company_id, request.project_id
    change = RouterProjectLimits(
        project_id=project, revision=0, managed_daily_limit_rub=Decimal("10"), byok_daily_requests=1,
    )
    initial = (await service().router_project_budgets(company, [project], at=utcnow()))[project]
    assert initial.revision == 0 and initial.updated_by is None and initial.updated_at is None
    budget = await service().update_router_project_limits(company, system_user_id, change)
    assert budget.updated_by == system_user_id and budget.updated_at is not None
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
    assert snapshot.updated_by == system_user_id and snapshot.updated_at is not None
    assert snapshot.updated_at >= budget.updated_at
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
    reset = snapshot.managed.resets_at
    previous = await service().router_project_budgets(company, [project], at=reset - timedelta(microseconds=1))
    assert previous[project].managed.charged_rub == settled.charged_rub
    assert previous[project].byok_remaining == int(not byok)
    again = await service().router_project_budgets(company, [project], at=reset)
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
@pytest.mark.parametrize("lifetime", ["5m", "1h", "30m", "12h"])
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
    await BillingResourcePrice.replace_catalog(request.company_id, {"llm": {"*": 1.0, resource: base}})
    _ = await admit(billing, request, max_age=AGE)
    await BillingResourcePrice.replace_catalog(request.company_id, {"llm": {resource: 3.0}})
    details = {f"cache_write_{lifetime}_tokens": 1} if lifetime in ("5m", "1h") else {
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
    activity = await billing.router_project_activity(request.company_id, request.project_id, operation_id=request.operation_id)
    row = activity.items[0]
    assert row.uncached_tokens == 0 and row.cache_write_tokens == 1
    counts = {item.lifetime: item.tokens for item in row.cache_writes}
    assert counts == ({lifetime: 1} if lifetime in ("5m", "1h") else {
        "30m": int(lifetime == "30m"), "12h": int(lifetime == "12h"),
    })
    assert isinstance(row.pricing, RouterTokenPrice)
    line, = row.pricing.lines
    assert line.category == lifetime and line.rate_rub == line.subtotal_rub == Decimal(amount)
    comparison = row.pricing.comparison
    assert comparison and comparison.effect == "saving"
    assert comparison.without_cache_rub == Decimal(str(multiplier))
    assert comparison.difference_rub == Decimal(str(multiplier)) - Decimal(amount)
    assert result.held_rub == 0
    repeated, fresh = await billing.settle_router_operation(request.company_id, receipt)
    assert not fresh and repeated.usage_id == result.usage_id


@pytest.mark.parametrize("token_price", [False, True])
async def test_model_attempt_freezes_price_and_only_one_child_can_win(
    system_user_id: str, usd_rub_rate: ExchangeRate, token_price: bool,
) -> None:
    request = await admission(system_user_id, balance=100)
    request.selection_digest = "b" * 64
    if token_price:
        request = request.model_copy(update={"maximum_usd": None, "maximum_token_rub": Decimal("10")})
        await BillingResourcePrice.replace_catalog(request.company_id, {"llm": {"*": 0.001}})
    billing = service()
    first = await admit(billing, request, max_age=AGE)
    assert first.model_attempt == 0
    original_hold = first.held_rub
    original_tariff = first.tariff
    if not token_price:
        assert original_tariff and original_tariff["rate_id"] == usd_rub_rate.rate_id
    child = request.model_copy(update={
        "operation_id": uuid4(), "model_id": "backup", "model_attempt": 1, "parent_id": request.operation_id,
        "previous_scope": request.scope_digest(),
    })
    with pytest.raises(ValueError, match="confirmed rejection"):
        _ = await admit(billing, child, max_age=AGE)
    rejected, fresh = await billing.settle_router_operation(request.company_id, RouterReceipt(
        operation_id=request.operation_id, outcome="rejected", usage=None,
    ))
    assert fresh and rejected.held_rub == 0
    with pytest.raises(RouterConflictError):
        _ = await admit(billing, child.model_copy(update={"selection_digest": "c" * 64}), max_age=AGE)
    with pytest.raises(RouterConflictError):
        _ = await admit(billing, child.model_copy(update={
            "maximum_usd": Decimal("0.1") if token_price else None,
            "maximum_token_rub": None if token_price else Decimal("5"),
        }), max_age=AGE)
    if token_price:
        await BillingResourcePrice.replace_catalog(request.company_id, {"llm": {"*": 0.01}})
    attempts = await asyncio.gather(*(
        admit(service(multiplier=3), child.model_copy(update={"operation_id": uuid4()}), max_age=timedelta(0))
        for _ in range(2)
    ), return_exceptions=True)
    assert sum(isinstance(item, RouterConflictError) for item in attempts) == 1
    winner, = [item for item in attempts if isinstance(item, RouterOperation)]
    assert winner.model_attempt == 1 and winner.held_rub == original_hold and winner.tariff == original_tariff
    assert await RouterOperation.held_for_company(request.company_id) == original_hold


@pytest.mark.parametrize("endpoint", ["embeddings", "rerank"])
@pytest.mark.parametrize("balance", [-10, 0, 100])
async def test_local_retrieval_records_units_without_spending(
    system_user_id: str, endpoint: str, balance: int,
) -> None:
    account = await admission(system_user_id, balance=balance, budget=1)
    billing = service()
    await BillingResourcePrice.replace_catalog(account.company_id, {"embedding": {"*": 1}, "rerank": {"*": 1}})
    request = RouterAdmission(
        operation_id=uuid4(), request_digest="e" * 64, company_id=account.company_id,
        user_id=system_user_id, project_id="inference", principal_id=f"inference:{system_user_id}",
        connection_revision="g1", cost_origin="platform", inference_units=4, endpoint=endpoint,
        model_id="local",
    )
    operation = await admit(billing, request, max_age=AGE)
    assert operation.held_rub == 0
    receipt = RouterReceipt(operation_id=request.operation_id, outcome="completed", inference_units=4)
    settled, fresh = await billing.settle_router_operation(account.company_id, receipt)
    assert fresh and settled.state == "settled" and settled.charged_rub == 0
    repeated, fresh = await billing.settle_router_operation(account.company_id, receipt)
    assert not fresh and repeated.usage_id == settled.usage_id
    usage = await UsageRecord.by_span_and_rule(operation.operation_id, "router:inference")
    assert usage and usage.quantity == 4 and usage.cost == 0
    row, = (await billing.router_project_activity(request.company_id, request.project_id)).items
    assert isinstance(row.pricing, RouterUnitPrice) and row.pricing.unit_rub == 0 and row.pricing.units == 4
    company = await Company.get(account.company_id)
    assert company and company.balance == balance and company.current_month_spent == 0

    # An external connection may advertise the very same model ID.
    external = request.model_copy(update={"operation_id": uuid4(), "unit_provider": "external"})
    reason = "insufficient_balance" if balance <= 0 else "company_budget_exceeded"
    with pytest.raises(BillingBalanceBlockedError, match=reason):
        _ = await admit(billing, external, max_age=AGE)


@pytest.mark.parametrize(("endpoint", "category"), [("audio/transcriptions", "stt"), ("audio/speech", "tts")])
@pytest.mark.parametrize("policy", ["exempt", "disabled", "enforced"])
async def test_managed_speech_uses_one_balance_policy_through_settlement(
    system_user_id: str, endpoint: str, category: str, policy: str,
) -> None:
    account = await admission(system_user_id, balance=-2)
    cid = account.company_id
    billing = BillingService(
        tariff_prices={TariffPlan.BASIC: {}}, resource_base_prices={},
        balance_enforcement_enabled=policy != "disabled",
        balance_enforcement_exempt_company_ids=[cid] if policy == "exempt" else ["another-company"],
    )
    await BillingResourcePrice.replace_catalog(cid, {category: {"inference": 0.25}})
    request = RouterAdmission(
        operation_id=uuid4(), request_digest="b" * 64, company_id=cid, user_id=system_user_id,
        project_id="inference", principal_id="voice", connection_revision="g1",
        cost_origin="platform", inference_units=4, endpoint=endpoint, model_id="speech",
    )
    assert await billing.company_may_incur_billable_operation_charge(cid) is (policy != "enforced")
    if policy == "enforced":
        with pytest.raises(BillingBalanceBlockedError, match="^insufficient_balance$"):
            _ = await admit(billing, request, max_age=AGE)
        assert not (await billing.router_project_activity(cid, "inference")).items
        assert await RouterOperation.held_for_company(cid) == 0
        assert await UsageRecord.by_span_and_rule(str(request.operation_id), "router:inference") is None
        return
    op = await admit(billing, request, max_age=AGE)
    assert op.state == "admitted" and op.held_rub == 1
    assert await RouterOperation.held_for_company(cid) == 1
    receipt = RouterReceipt(operation_id=request.operation_id, outcome="completed", inference_units=4)
    settled, fresh = await billing.settle_router_operation(cid, receipt)
    assert fresh and settled.state == "settled" and settled.charged_rub == 1
    repeated, fresh = await billing.settle_router_operation(cid, receipt)
    assert not fresh and repeated.usage_id == settled.usage_id
    usage = await UsageRecord.by_span_and_rule(op.operation_id, "router:inference")
    assert usage and usage.quantity == 4 and usage.resource_name == f"{category}:inference"
    assert await RouterOperation.held_for_company(cid) == 0
    company = await Company.get(cid)
    assert company and company.balance == -3 and company.current_month_spent == 1


async def test_review_is_bounded_skip_locked_and_reversible_on_rollback(system_user_id: str) -> None:
    req = await admission(system_user_id, origin="company")
    cid = req.company_id
    ops = [
        await admit(service(), req.model_copy(update={"operation_id": uuid4(), "idempotency_digest": uuid4().hex * 2}), max_age=AGE)
        for _ in range(19)
    ]
    assert not await RouterOperation.flag_overdue(cid)
    rows = RouterOperation.objects.filter(company_id=cid)
    _ = await rows.update(created_at=utcnow() - timedelta(minutes=11))
    assert not await RouterOperation.flag_overdue(str(uuid4()))
    with pytest.raises(RuntimeError, match="abort review"):
        async with atomic(using="shared"):
            assert len(await RouterOperation.flag_overdue(cid)) == 16
            raise RuntimeError("abort review")

    # Put the blocked row inside the first 16, regardless of UUID ordering.
    _ = await RouterOperation.objects.filter(operation_id=ops[0].operation_id).update(
        created_at=utcnow() - timedelta(minutes=12),
    )
    locked = asyncio.Event()
    release = asyncio.Event()

    async def hold() -> None:
        async with atomic(using="shared"):
            assert await RouterOperation.for_settlement(cid, ops[0].operation_id)
            locked.set()
            _ = await release.wait()

    async with asyncio.TaskGroup() as group:
        _ = group.create_task(hold())
        _ = await asyncio.wait_for(locked.wait(), timeout=3)
        try:
            async with asyncio.timeout(3):
                first = await RouterOperation.flag_overdue(cid)
                second = await RouterOperation.flag_overdue(cid)
                assert len(first) == 15 and len(second) == 3
                assert not await RouterOperation.flag_overdue(cid)
        finally:
            release.set()
    last, = await RouterOperation.flag_overdue(cid)
    assert last == {"operation_id": ops[0].operation_id, "company_id": cid, "review_stage": 1, "reason": "missing_receipt"}
    assert not await RouterOperation.flag_overdue(cid)
    _ = await rows.update(created_at=utcnow() - timedelta(minutes=36))
    groups = await asyncio.gather(*(RouterOperation.flag_overdue(cid) for _ in range(6)))
    alerts = [item for group in groups for item in group] + await RouterOperation.flag_overdue(cid)
    assert len(alerts) == 19 and all(i["review_stage"] == 2 for i in alerts)
    assert {str(i["operation_id"]) for i in alerts} == {op.operation_id for op in ops}
    assert not await RouterOperation.flag_overdue(cid)


@pytest.mark.parametrize("with_unknown", [True, False])
async def test_review_late_receipt_races_external_evidence(
    system_user_id: str, usd_rub_rate: ExchangeRate, with_unknown: bool,
) -> None:
    req = await admission(system_user_id)
    cid = req.company_id
    op = await admit(service(), req, max_age=AGE)
    assert op.tariff and op.tariff["rate_id"] == usd_rub_rate.rate_id
    if with_unknown:
        _ = await service().settle_router_operation(cid, RouterReceipt(operation_id=req.operation_id, outcome="unknown"))
    _ = await RouterOperation.objects.filter(company_id=cid).update(created_at=utcnow() - timedelta(hours=1))
    first, = await RouterOperation.flag_overdue(cid)
    assert first["review_stage"] == 2 and first["reason"] == ("unknown_outcome" if with_unknown else "missing_receipt")
    assert await RouterOperation.held_for_company(cid) == 10
    late = completed(req, 0.05)
    evidence = RouterDecision(
        receipt=late, authority_id="provider-export", evidence_digest=uuid4().hex * 2,
        request_digest=req.request_digest, connection_revision=req.connection_revision,
    )
    results = await asyncio.gather(
        service().settle_router_operation(cid, late),
        service().reconcile_router_operation(cid, evidence),
        return_exceptions=True,
    )
    assert sum(isinstance(item, RouterConflictError) for item in results) == 1
    final = await RouterOperation.get(op.operation_id)
    assert final and final.state == "settled" and final.usage_id and final.held_rub == 0
    decision = await RouterReconciliation.get(op.operation_id)
    if with_unknown:
        assert decision and final.receipt and final.receipt["outcome"] == "unknown"
    assert final.charged_rub == 5 and not await RouterOperation.flag_overdue(cid)
    assert final.usage_id and await UsageRecord.get(final.usage_id)
    company = await Company.get(cid)
    assert company and company.balance == 5 and company.current_month_spent == 5

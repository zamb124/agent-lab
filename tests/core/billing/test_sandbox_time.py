"""Один пакет компании, конкурирующие начисления и повторная доставка settlement."""

import asyncio
from datetime import UTC, datetime

import pytest

import core.tracing.attributes as attr
from apps.frontend.di import FrontendDi
from core.billing.default_settlement_rules import default_settlement_rules_document
from core.billing.span_billing_settlement import SpanBillingSettlement
from core.capabilities import CapabilityManifest, CodeExecutionResponse, CodeValidationRequest
from core.capabilities.models import function_sandbox_policy
from core.clients.sandbox_client import SandboxClient
from core.config import get_settings
from core.db.advisory_lock import try_session_advisory_lock
from core.models.billing_models import TariffPlan, UsageRecord
from core.models.identity_models import Company
from core.models.sandbox_month import COMPUTE_RESOURCE, SandboxMonth
from core.tracing.models import Span
from tests.fixtures.auth import set_test_company_member_roles
from tests.sandbox.publication import signed_invocation, validate_function


@pytest.mark.asyncio
@pytest.mark.usefixtures("frontend_di")
async def test_shared_allowance_renewal(unique_id: str) -> None:
    now = datetime(2026, 12, 31, tzinfo=UTC)
    next_month = datetime(2027, 1, 1, tzinfo=UTC)
    company = f"quota_{unique_id}"
    _ = await SandboxMonth.set(SandboxMonth(sandbox_month_id=SandboxMonth.key(company, now), elapsed_us=599_950_000))
    allowance = await SandboxMonth.allowance(company, now)
    assert allowance.remaining_ms == 50
    assert allowance.renews_at == next_month
    for key, month in [(company, next_month), (company + "_other", now)]:
        allowance = await SandboxMonth.allowance(key, month)
        assert allowance.remaining_ms == allowance.included_ms == 600_000
        assert allowance.price_per_second == 0.01


@pytest.mark.asyncio
async def test_one_price_and_atomic_settlement(frontend_di: FrontendDi, unique_id: str, system_user_id: str) -> None:
    cid = f"compute_{unique_id}"
    company = Company(company_id=cid, name=cid, owner_user_id=system_user_id, balance=100.0)
    _ = await Company.set(company)
    billing = frontend_di.billing_service
    for plan in TariffPlan:
        company.tariff_plan = plan
        assert 1000 * await billing.get_resource_cost_for_company(company, COMPUTE_RESOURCE) == pytest.approx(0.01)
    settlement = SpanBillingSettlement()
    rules = default_settlement_rules_document()

    async def settle(index: int) -> int:
        span = Span(
            span_id=f"{cid}_{index}", trace_id=unique_id, operation_name="sandbox.compute",
            start_time=datetime.now(UTC), service_name="sandbox", company_id=cid, user_id=system_user_id,
            attributes={attr.ATTR_BILLING_QUANTITY: 500, attr.ATTR_BILLING_RESOURCE_NAME: COMPUTE_RESOURCE},
        )
        return await billing.settle_pending_span_in_job(span=span, settlement=settlement, rules_doc=rules)

    _ = await asyncio.gather(*(settle(i) for i in range(10)))
    assert await settle(1) == 0
    actual = await Company.get(cid)
    assert actual is not None
    assert actual.balance == pytest.approx(99.95)
    assert actual.current_month_spent == pytest.approx(0.05)
    records = (await UsageRecord.admin_search_by_timestamp_desc(company_id=cid, limit=20)).items
    assert len(records) == 10
    assert all(r.quantity == 500 and r.resource_name == COMPUTE_RESOURCE for r in records)


@pytest.mark.asyncio
@pytest.mark.timeout(420)
async def test_free_slot_and_hard_stop(
    unique_id: str, system_user_id: str, frontend_di: FrontendDi, sandbox_client: SandboxClient,
) -> None:
    cid = f"limit_{unique_id}"
    _ = await Company.set(Company(
        company_id=cid, name=cid, owner_user_id=system_user_id, balance=0.0,
    ))
    await set_test_company_member_roles(
        frontend_di.authz_service, company_id=cid, user_id=system_user_id, roles=["owner"],
    )
    billing = frontend_di.billing_service
    _, context = signed_invocation(system_user_id, unique_id, [], company_id=cid)
    source = CodeValidationRequest(
        kind="node", language="python", entrypoint=None, context=context,
        code="import time\ndef run(args, state):\n    time.sleep(0.1)\n    return 42\n",
        wall_time_limit_seconds=90, sandbox=function_sandbox_policy(90),
        capability_manifest=CapabilityManifest(version="capabilities.v1", capabilities=[]),
    )
    publication = await validate_function(source)
    assert publication.valid, publication.error

    async def invoke() -> CodeExecutionResponse:
        _, signed = signed_invocation(system_user_id, unique_id, [], company_id=cid)
        request = publication.invocation(
            args={}, state={}, context=signed, timeout_seconds=source.wall_time_limit_seconds,
        )
        return await sandbox_client.execute(request, timeout=100)

    async with try_session_advisory_lock(get_settings().database.shared_url, "sandbox.included", cid) as acquired:
        assert acquired
        blocked = await invoke()
        assert blocked.error and blocked.error.stage == "capacity", blocked
    remaining = (await SandboxMonth.allowance(cid)).remaining_ms
    assert 0 < remaining <= 600_000
    key = SandboxMonth.key(cid, datetime.now(UTC))
    _ = await SandboxMonth.set(SandboxMonth(sandbox_month_id=key, elapsed_us=599_980_000))
    exhausted = await invoke()
    assert exhausted.error and exhausted.error.stage == "billing", exhausted
    assert (await SandboxMonth.allowance(cid)).remaining_ms == 0
    _ = await Company.add_balance(cid, 1)
    completed = await invoke()
    assert completed.status == "completed" and completed.result == 42, completed
    assert (await SandboxMonth.allowance(cid)).remaining_ms == 0
    spans = await Span.list_by_flow_id_desc(unique_id, limit=10)
    paid = [s for s in spans if s.attributes.get(attr.ATTR_BILLING_PENDING_SETTLEMENT)]
    assert len(paid) == 1
    usage = paid[0]
    assert usage.user_id == system_user_id
    assert usage.company_id == cid
    assert usage.operation_name == "sandbox.compute"
    assert usage.attributes[attr.ATTR_BILLING_RESOURCE_NAME] == COMPUTE_RESOURCE
    assert await billing.settle_pending_span_in_job(
        span=usage, settlement=SpanBillingSettlement(), rules_doc=default_settlement_rules_document(),
    ) == 1
    updated = await Company.get(cid)
    assert updated is not None
    assert 0 < updated.balance < 1

"""Monetary values in SQL projections, the operation and its public billing history."""

from decimal import Decimal
from uuid import uuid4

from core.billing.router import RouterReceipt, RouterUsage, RouterUsdPrice
from core.models.api_key import ApiKeyRecord
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from tests.fixtures.router_billing import AGE, admission, admit, service


async def test_router_snapshot_and_activity_match_the_ledger(system_user_id: str, usd_rub_rate: ExchangeRate) -> None:
    billing = service()
    account = await admission(system_user_id, balance=2)
    usd = Decimal("0.011234567890123456789012345678")
    amount = Decimal("1.1234567890123456789012345678")
    key_id = ApiKeyRecord.router_key_id(account.company_id, system_user_id, uuid4())
    request = account.model_copy(update={"maximum_usd": usd, "principal_id": key_id})
    operation = await admit(billing, request, max_age=AGE)
    assert operation.tariff and operation.tariff["rate_id"] == usd_rub_rate.rate_id
    assert operation.held_rub == amount

    async def verify_projection(held: Decimal, charged: Decimal | None) -> None:
        total, previous, _ = await RouterOperation.admission_snapshot(
            request.company_id, request.scope_digest(), project_id=request.project_id, managed=True,
        )
        assert total == held and previous and previous.operation_id == operation.operation_id
        assert previous.held_rub == held and previous.charged_rub == charged
        page = await billing.router_project_activity(
            request.company_id, request.project_id, key_id=request.principal_id, operation_id=request.operation_id,
        )
        item, = page.items
        assert item.held_rub == held and item.charged_rub == charged
        public = item.model_dump(mode="json")
        assert public["held_rub"] == str(held)
        assert public["charged_rub"] == (str(charged) if charged is not None else None)
        if charged is not None:
            assert isinstance(item.pricing, RouterUsdPrice) and item.pricing.cost_usd == usd

    await verify_projection(amount, None)
    receipt = RouterReceipt(
        operation_id=request.operation_id, outcome="completed", usage=RouterUsage(prompt_tokens=5, completion_tokens=2, cost=usd),
    )
    settled, fresh = await billing.settle_router_operation(request.company_id, receipt)
    assert fresh and settled.state == "settled" and settled.charged_rub == amount
    await verify_projection(Decimal(0), amount)
    company = await Company.get(request.company_id)
    assert company and company.current_month_spent == amount and company.balance == Decimal("0.8765432109876543210987654322")

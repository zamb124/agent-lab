"""Synthetic balances with the same evidence required by production PostgreSQL."""

from decimal import Decimal
from uuid import uuid4

from oxyde import atomic

from core.models.billing_models import UsageRecord, UsageType
from core.models.identity_models import Company
from core.models.payment_models import PaymentProviderType, PaymentStatus
from core.models.payment_transaction import PaymentTransaction
from core.utils.time import utcnow


async def post_test_movement(company_id: str, amount: Decimal | float) -> Company:
    delta = Decimal(str(amount))
    key = str(uuid4())
    async with atomic(using="shared"):
        company = await Company.lock_by_id(company_id)
        actor = company.owner_user_id or "test"
        if delta > 0:
            credit = await PaymentTransaction.finalize_credit(PaymentTransaction(
                transaction_id=f"{company_id}:{key}", company_id=company_id, user_id=actor,
                payment_provider=PaymentProviderType.GRANT, amount=delta,
                status=PaymentStatus.SUCCESS, completed_at=utcnow(),
            ))
            assert credit is not None
            return credit
        if delta < 0:
            _ = await UsageRecord.set(UsageRecord(
                usage_id=key, user_id=actor, company_id=company_id, cost=-delta, usage_type=UsageType.TOOL_CALL,
                resource_name="test:usage",
            ))
            await company.post_locked_balance_delta(delta, kind="usage", reference=key, actor_id=actor)
        return company


async def fund_test_company(company_id: str, target: int) -> None:
    async with atomic(using="shared"):
        company = await Company.lock_by_id(company_id)
        funded = await post_test_movement(company_id, target - company.balance)
        assert funded.balance == target

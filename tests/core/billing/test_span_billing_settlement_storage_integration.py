"""SpanBillingSettlement: идемпотентность на UsageRecord."""

from __future__ import annotations

import pytest

from core.billing.span_billing_settlement import SpanBillingSettlement
from core.models.billing_models import UsageRecord, UsageType


@pytest.mark.asyncio
async def test_composite_mark_and_get(frontend_di, unique_id: str) -> None:
    _ = frontend_di
    st = SpanBillingSettlement()
    sid = f"ss_{unique_id}"
    rid = f"rr_{unique_id}"
    uid = f"usage_{unique_id}"
    _ = await UsageRecord.set(
        UsageRecord(
            usage_id=uid,
            user_id=f"user_{unique_id}",
            company_id=f"co_{unique_id}",
            usage_type=UsageType.TOOL_CALL,
            resource_name="llm:x",
            cost=0.0,
            quantity=1,
        )
    )
    assert await st.get_usage_id(sid, rid) is None
    await st.mark(sid, rid, uid)
    assert await st.get_usage_id(sid, rid) == uid
    stored = await UsageRecord.by_span_and_rule(sid, rid)
    assert stored is not None
    assert stored.usage_id == uid


@pytest.mark.asyncio
async def test_missing_pair_is_not_settled(frontend_di, unique_id: str) -> None:
    _ = frontend_di
    st = SpanBillingSettlement()
    assert await st.get_usage_id(f"span_only_{unique_id}", "rule") is None

"""One authoritative sliding window, including concurrent writers and failed transactions."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from oxyde import atomic

from core.billing.router import (
    FreeQuotaExceeded,
    RouterAdmission,
    RouterConflictError,
    RouterReceipt,
)
from core.config.models import FreeProviderQuota
from core.models.router_operation import RouterOperation
from tests.fixtures.router_billing import AGE, admission, admit, service


def free_turn(
    account: RouterAdmission, provider: str, quota: FreeProviderQuota | None, *, project: str = "same",
) -> RouterAdmission:
    return RouterAdmission(
        company_id=account.company_id, project_id=project, operation_id=uuid4(), user_id=account.user_id,
        principal_id=uuid4().hex, request_digest="d" * 64, connection_revision=uuid4().hex,
        endpoint="chat/completions", model_id=uuid4().hex, cost_origin="platform",
        free_provider=provider, free_quota=quota,
    )


async def test_atomic_free_admission_across_projects_and_replicas(system_user_id: str) -> None:
    provider = uuid4().hex
    accounts = [await admission(system_user_id) for _ in range(6)]
    quota = FreeProviderQuota(requests_per_minute=3, requests_per_day=3, project_requests_per_minute=2)

    async def attempt(account: RouterAdmission) -> int:
        try:
            _ = await admit(service(), free_turn(account, provider, quota), max_age=AGE)
        except FreeQuotaExceeded as error:
            return error.retry_after
        return 0

    waits = await asyncio.gather(*(attempt(accounts[0]) for _ in range(10)))
    assert waits.count(0) == 2 and all(0 <= wait <= 60 for wait in waits)
    assert (await RouterOperation.free_waits({provider: quota}))[provider] == 0
    # A company lock cannot serialize these writers. All use distinct keys, connections and models.
    waits = await asyncio.gather(*(attempt(account) for account in accounts[1:]))
    assert waits.count(0) == 1
    assert all(60 < wait <= 86400 for wait in waits if wait)
    other = uuid4().hex
    accounts_wait = await RouterOperation.free_waits({provider: quota, other: quota})
    assert 60 < accounts_wait[provider] <= 86400 and accounts_wait[other] == 0
    assert await RouterOperation.free_waits({}) == {}


async def test_free_rollback_replay_and_rejection(system_user_id: str) -> None:
    provider = uuid4().hex
    quota = FreeProviderQuota(requests_per_minute=1, requests_per_day=2, project_requests_per_minute=1)
    account = await admission(system_user_id)
    turn = free_turn(account, provider, quota)
    billing = service()

    async def fail_after_insert(op: RouterOperation, _: None) -> None:
        assert await RouterOperation.get(op.operation_id) is not None
        raise ConnectionError("grant interrupted")

    with pytest.raises(ConnectionError, match="grant interrupted"):
        _ = await billing.admit_router_operation(
            account.company_id, lambda _: (turn, None), max_age=AGE, before_commit=fail_after_insert,
        )
    assert await RouterOperation.get(str(turn.operation_id)) is None
    assert (await RouterOperation.free_waits({provider: quota}))[provider] == 0
    operation = await admit(billing, turn, max_age=AGE)
    with pytest.raises(RouterConflictError) as conflict:
        _ = await admit(service(), turn, max_age=AGE)
    assert conflict.value.operation_id == operation.operation_id
    receipt = RouterReceipt(operation_id=turn.operation_id, outcome="rejected")
    rejected, fresh = await billing.settle_router_operation(account.company_id, receipt)
    assert fresh and rejected.state == "rejected"
    with pytest.raises(FreeQuotaExceeded) as denied:
        _ = await admit(service(), free_turn(account, provider, quota, project="other"), max_age=AGE)
    assert 0 < denied.value.retry_after <= 60


async def test_free_windows_follow_ledger_time_across_policy_changes(system_user_id: str) -> None:
    provider = uuid4().hex
    quota = FreeProviderQuota(requests_per_minute=1, requests_per_day=1, project_requests_per_minute=1)
    account = await admission(system_user_id)
    with pytest.raises(RuntimeError, match="transaction"):
        _ = await RouterOperation.free_window(provider, quota, project=(account.company_id, "project"))
    operation = await admit(service(), free_turn(account, provider, None), max_age=AGE)
    now = operation.created_at
    wait = (await RouterOperation.free_waits({provider: quota}))[provider]
    assert 86300 < wait <= 86400
    entries = RouterOperation.objects.filter(operation_id=operation.operation_id)
    _ = await entries.update(created_at=now - timedelta(hours=23, minutes=59))
    assert 0 < (await RouterOperation.free_waits({provider: quota}))[provider] <= 60
    _ = await entries.update(created_at=now - timedelta(hours=24))
    assert (await RouterOperation.free_waits({provider: quota}))[provider] == 0
    _ = await admit(service(), free_turn(account, provider, quota), max_age=AGE)


async def test_quota_bind_types_survive_an_unlimited_first_admission() -> None:
    provider = uuid4().hex
    quota = FreeProviderQuota(requests_per_minute=5, requests_per_day=10, project_requests_per_minute=2)
    async with atomic(using="shared"):
        for policy in (None, quota, None, quota):
            _, wait = await RouterOperation.free_window(provider, policy, project=("company", "project"))
            assert wait == 0

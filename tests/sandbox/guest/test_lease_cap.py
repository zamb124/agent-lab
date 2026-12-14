from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from apps.sandbox.guest.services.lease_store import GuestLeaseStore
from core.sandbox.guest.models import (
    GuestExecutorKind,
    GuestInvokeKind,
    GuestLease,
    GuestLeaseCapError,
    GuestLeaseConflictError,
)


def _lease(*, company_id: str, flow_id: str, node_id: str, digest: str) -> GuestLease:
    now = datetime.now(timezone.utc)
    return GuestLease(
        generation=f"generation-{flow_id}",
        guest_lease_id=f"lease-{flow_id}-{node_id}",
        company_id=company_id,
        user_id="user_guest_cap",
        flow_id=flow_id,
        node_id=node_id,
        image_digest=digest,
        invoke_kind=GuestInvokeKind.CLI,
        invoke_argv=["python", "main.py"],
        started_at=now,
        last_completed_at=now,
        in_flight=0,
        idle_ttl_seconds=60,
        executor=GuestExecutorKind.INPROCESS,
        shim_url="http://127.0.0.1:9/shim",
    )


@pytest.mark.asyncio
async def test_lease_cap_two_per_company(
    guest_lease_store: tuple[GuestLeaseStore, list[GuestLease]],
    unique_id: str,
) -> None:
    store, held = guest_lease_store
    company_id = f"co_guest_cap_{unique_id}"
    digest = f"inprocess:{unique_id}"
    first = _lease(company_id=company_id, flow_id=f"f1_{unique_id}", node_id="n1", digest=digest)
    second = _lease(company_id=company_id, flow_id=f"f2_{unique_id}", node_id="n2", digest=digest)
    third = _lease(company_id=company_id, flow_id=f"f3_{unique_id}", node_id="n3", digest=digest)
    await store.acquire_new(first, ttl_seconds=30)
    held.append(first)
    await store.acquire_new(second, ttl_seconds=30)
    held.append(second)
    with pytest.raises(GuestLeaseCapError):
        await store.acquire_new(third, ttl_seconds=30)


@pytest.mark.asyncio
async def test_lease_cap_rebuilds_after_redis_ttl(
    guest_lease_store: tuple[GuestLeaseStore, list[GuestLease]],
    unique_id: str,
) -> None:
    store, held = guest_lease_store
    company_id = f"co_guest_ttl_cap_{unique_id}"
    digest = f"inprocess:{unique_id}"
    first = _lease(company_id=company_id, flow_id=f"ft1_{unique_id}", node_id="n1", digest=digest)
    second = _lease(company_id=company_id, flow_id=f"ft2_{unique_id}", node_id="n2", digest=digest)
    third = _lease(company_id=company_id, flow_id=f"ft3_{unique_id}", node_id="n3", digest=digest)
    await store.acquire_new(first, ttl_seconds=1)
    held.append(first)
    await store.acquire_new(second, ttl_seconds=1)
    held.append(second)
    deadline = datetime.now(timezone.utc).timestamp() + 3
    while datetime.now(timezone.utc).timestamp() < deadline:
        gone = await store.get(first.flow_id, first.node_id)
        if gone is None:
            break
        await asyncio.sleep(0.05)
    else:
        raise AssertionError("guest lease Redis TTL did not drop the key")
    await store.acquire_new(third, ttl_seconds=30)
    held.append(third)


async def test_stale_lease_cannot_replace_or_release_successor(
    guest_lease_store: tuple[GuestLeaseStore, list[GuestLease]], unique_id: str
) -> None:
    store, held = guest_lease_store
    original = _lease(company_id=unique_id, flow_id=unique_id, node_id="worker", digest="a")
    successor = original.model_copy(update={"guest_lease_id": f"new-{unique_id}", "image_digest": "b"})
    await store.acquire_new(original, ttl_seconds=30)
    held.append(original)
    with pytest.raises(GuestLeaseConflictError):
        await store.acquire_new(successor, ttl_seconds=30)
    assert await store.release(original)
    await store.acquire_new(successor, ttl_seconds=30)
    held.append(successor)
    with pytest.raises(GuestLeaseConflictError):
        await store.replace(original, original.model_copy(update={"in_flight": 1}))
    assert not await store.release(original)
    assert await store.get(unique_id, "worker") == successor


async def test_only_one_concurrent_claim_succeeds(
    guest_lease_store: tuple[GuestLeaseStore, list[GuestLease]], unique_id: str
) -> None:
    store, held = guest_lease_store
    lease = _lease(company_id=unique_id, flow_id=unique_id, node_id="worker", digest="image")
    active = lease.model_copy(update={"in_flight": 1})
    await store.acquire_new(lease, ttl_seconds=30)
    held.extend([lease, active])

    async def claim() -> bool:
        try:
            await store.replace(lease, active)
        except GuestLeaseConflictError:
            return False
        return True

    assert sum(await asyncio.gather(*(claim() for _ in range(16)))) == 1
    assert not await store.release(lease)
    assert await store.get(unique_id, "worker") == active


async def test_slot_unlock_requires_current_owner(
    guest_lease_store: tuple[GuestLeaseStore, list[GuestLease]], unique_id: str
) -> None:
    store, _ = guest_lease_store
    first = await store.acquire_slot_lock(unique_id, "worker", ttl_seconds=30)
    assert first is not None
    await store.release_slot_lock(unique_id, "worker", first)
    second = await store.acquire_slot_lock(unique_id, "worker", ttl_seconds=30)
    assert second is not None
    try:
        await store.release_slot_lock(unique_id, "worker", first)
        assert await store.acquire_slot_lock(unique_id, "worker", ttl_seconds=30) is None
    finally:
        await store.release_slot_lock(unique_id, "worker", second)


async def test_task_is_scoped_to_lease_generation(
    guest_lease_store: tuple[GuestLeaseStore, list[GuestLease]], unique_id: str
) -> None:
    store, _ = guest_lease_store
    first, second = f"first-{unique_id}", f"second-{unique_id}"
    await store.store_task(first, "task", "result-one", ttl_seconds=30)
    assert await store.get_task(second, "task") is None
    await store.store_task(second, "task", "result-two", ttl_seconds=30)
    assert await store.get_task(first, "task") == "result-one"
    assert await store.get_task(second, "task") == "result-two"

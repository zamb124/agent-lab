from __future__ import annotations

from collections.abc import AsyncIterator

import pytest_asyncio

from apps.sandbox.guest.services.farm_service import GuestFarmService
from apps.sandbox.guest.services.lease_store import GuestLeaseStore
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.config.models import SandboxGuestConfig
from core.sandbox.guest.models import GuestLease


@pytest_asyncio.fixture
async def guest_farm_service(
    sandbox_di,
) -> AsyncIterator[tuple[GuestFarmService, list[tuple[str, str]]]]:
    if not await sandbox_di.redis_client.ping():
        raise RuntimeError("guest farm tests require Redis")
    farm = sandbox_di.farm_service
    held: list[tuple[str, str]] = []
    yield farm, held
    for flow_id, node_id in held:
        await farm.drop_runtime(flow_id, node_id)


@pytest_asyncio.fixture
async def guest_lease_store() -> AsyncIterator[tuple[GuestLeaseStore, list[GuestLease]]]:
    redis = RedisClient(get_settings().database.redis_url)
    await redis.connect()
    store = GuestLeaseStore(
        redis,
        SandboxGuestConfig(max_leases_per_company=2, max_leases_cluster=10_000),
    )
    held: list[GuestLease] = []
    yield store, held
    for lease in held:
        await store.release(lease)
    await redis.close()

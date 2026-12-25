import asyncio

import pytest

from apps.search.services.provider_availability import ProviderAvailabilityStore
from tests.fixtures.scope import bind_attempt


@pytest.mark.asyncio
async def test_provider_availability_store_tracks_provider_state(provider_state_store: ProviderAvailabilityStore) -> None:
    assert await provider_state_store.get("tinyfish") is None

    first_failure = await provider_state_store.mark_unavailable("tinyfish", "rate limited")
    assert first_failure.available is False
    assert first_failure.consecutive_failures == 1
    assert first_failure.last_error == "rate limited"

    second_failure = await provider_state_store.mark_unavailable("tinyfish", "still down")
    assert second_failure.available is False
    assert second_failure.consecutive_failures == 2

    unavailable = await provider_state_store.get("tinyfish")
    assert unavailable is not None
    assert unavailable.available is False
    assert unavailable.last_error == "still down"

    available = await provider_state_store.mark_available("tinyfish")
    assert available.available is True
    assert available.consecutive_failures == 0
    assert available.last_error is None

    await provider_state_store.clear("tinyfish")
    assert await provider_state_store.get("tinyfish") is None


async def test_parallel_attempts_do_not_clear_another_search_failure(
    provider_state_store: ProviderAvailabilityStore, unique_id: str,
) -> None:
    failed = asyncio.Event()
    cleared = asyncio.Event()

    async def failing_request() -> None:
        with bind_attempt(f"test_{unique_id}_first"):
            record = await provider_state_store.mark_unavailable("index", "offline")
            failed.set()
            _ = await cleared.wait()
            assert await provider_state_store.get("index") == record

    async def healthy_request() -> None:
        with bind_attempt(f"test_{unique_id}_second"):
            _ = await failed.wait()
            assert await provider_state_store.get("index") is None
            _ = await provider_state_store.mark_available("index")
            await provider_state_store.clear("index")
            cleared.set()

    async with asyncio.TaskGroup() as group:
        _ = group.create_task(failing_request())
        _ = group.create_task(healthy_request())

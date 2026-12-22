"""Readiness of the imported micro.osm graph for Geo and Shop consumers."""

import asyncio
import time

import pytest
import pytest_asyncio

from apps.geo.models.geo_address import GeoAddress
from apps.geo.models.geo_import_state import GeoImportState, GeoImportStatus
from apps.geo.models.geo_road_edge import GeoRoadEdge
from apps.geo.tasks.task_names import GEO_OSM_SYNC_TICK
from core.tasks import enqueue
from tests.fixtures.shared_setup import SharedFixture, SharedSetup


async def _published(generation: int) -> bool:
    """An imported graph alone cannot serve address lookups."""
    return (
        generation > 0
        and await GeoRoadEdge.objects.filter(generation=generation).count() > 0
        and await GeoAddress.objects.filter(generation=generation).count() > 0
    )


async def _prepare_directory() -> None:
    state = await GeoImportState.get_state()
    if state is None or state.status == GeoImportStatus.IDLE:
        if state is not None and state.current_generation > 0:
            if await _published(state.current_generation):
                return
            # A previous cleanup removed the graph. Invalidate only the source
            # timestamp, leaving generation changes to the importer.
            state.source_modified_at = None
            _ = await state.save()
        _ = await enqueue(GEO_OSM_SYNC_TICK, background_kind="background")

    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        state = await GeoImportState.get_state()
        if state is not None:
            if state.status == GeoImportStatus.FAILED:
                pytest.fail(f"Geo import failed: {state.last_error}", pytrace=False)
            if state.status == GeoImportStatus.IDLE and state.current_generation > 0:
                if await _published(state.current_generation):
                    return
        await asyncio.sleep(0.5)
    pytest.fail("Geo did not publish a routable generation in 120 seconds", pytrace=False)


@pytest_asyncio.fixture(scope="session")
async def geo_directory_ready(geo_worker: None, shared_setup: SharedSetup) -> None:
    """Shop API, storefronts and maps share the same published micro.osm generation."""
    _ = geo_worker
    await shared_setup.once(SharedFixture.geo_directory_ready, _prepare_directory)

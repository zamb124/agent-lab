"""Geo: тик свежести OSM — replication state.txt → enqueue полного синка.

Реальный wire-путь: эмулятор osmosis replication на :18104 (формат
state.txt Geofabrik), реальный Postgres, реальный TaskIQ-брокер —
постановка ``geo_osm_sync_tick`` проверяется записью в stream ``geo``.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import redis.asyncio as aioredis
from oxyde import execute_raw
from taskiq import AsyncTaskiqTask

from apps.geo.config import GeoSettings
from apps.geo.models.geo_source import GeoSource, GeoSourceKind
from apps.geo.models.geo_source_cursor import GeoCursorStatus, GeoSourceCursor
from apps.geo.services.osm_diff_service import OsmDiffService
from apps.geo.tasks.task_names import GEO_OSM_SYNC_TICK
from core.config import get_settings
from core.tasks.broker import resolve_broker_for_task
from tests.geo.sources import reset_source, seed_region

_REGION = "moscow"
_EMULATOR = "http://127.0.0.1:18104/geofabrik-updates/"

pytestmark = pytest.mark.geo_import


@pytest.fixture(autouse=True)
async def _clean():
    """Регион, курсор и реестр geofabrik — чисты."""
    _ = await execute_raw(
        "DELETE FROM geo_source_cursors WHERE source = 'osm_diff'", using="geo"
    )
    await reset_source("geofabrik", region=_REGION)


@pytest.fixture
async def _region() -> None:
    await seed_region(_REGION, replication_url=_EMULATOR)


@pytest.fixture
def service() -> OsmDiffService:
    return OsmDiffService(GeoSettings())


async def test_diff_stale_region_enqueues_full_sync(
    service: OsmDiffService, _region: None, geo_worker: None
) -> None:
    _ = await GeoSourceCursor.upsert_progress(
        source="osm_diff",
        region=_REGION,
        cursor="4999",
        rows_done=0,
        status=GeoCursorStatus.DONE,
    )
    broker = resolve_broker_for_task(GEO_OSM_SYNC_TICK)
    client = aioredis.from_url(get_settings().tasks.broker_url)
    try:
        tail = await client.xrevrange(GEO_OSM_SYNC_TICK.queue, count=1)
        after = tail[0][0] if tail else b"0-0"
        assert isinstance(after, bytes)
        result = await service.run_tick()
        # The old tail is not evidence of this tick. Redis "(" makes the lower bound exclusive.
        entries = await client.xrange(GEO_OSM_SYNC_TICK.queue, min=b"(" + after, max="+")
    finally:
        await client.aclose()
    # Пока воркер импортирует, он ещё может записать регион. Слот занят до завершения задачи.
    assert entries
    messages = []
    for _, fields in entries:
        assert fields
        payload = fields[b"data"]
        assert isinstance(payload, bytes)
        messages.append(broker.formatter.loads(payload))
    (sync,) = (message for message in messages if message.task_name == GEO_OSM_SYNC_TICK.name)
    task = AsyncTaskiqTask(sync.task_id, broker.result_backend)
    completed = await task.wait_result(timeout=45)
    assert not completed.is_err, completed.error
    assert result.enqueued is True
    region = result.regions[_REGION]
    assert region["status"] == "sync_enqueued"
    assert region["sequence"] == 5000
    cursor = await GeoSourceCursor.by_source_region("osm_diff", _REGION)
    assert cursor is not None
    assert cursor.cursor == "5000"


async def test_diff_current_region_noop(
    service: OsmDiffService, _region: None
) -> None:
    _ = await GeoSourceCursor.upsert_progress(
        source="osm_diff",
        region=_REGION,
        cursor="5000",
        rows_done=0,
        status=GeoCursorStatus.DONE,
    )
    result = await service.run_tick()
    assert result.enqueued is False
    assert result.regions[_REGION]["status"] == "current"


async def test_diff_first_run_baselines(
    service: OsmDiffService, _region: None
) -> None:
    result = await service.run_tick()
    assert result.enqueued is False
    assert result.regions[_REGION]["status"] == "baselined"
    cursor = await GeoSourceCursor.by_source_region("osm_diff", _REGION)
    assert cursor is not None
    assert cursor.cursor == "5000"


async def test_diff_source_disabled_skips(service: OsmDiffService) -> None:
    now = datetime.now(UTC)
    _ = await GeoSource.objects.create(
        instance=GeoSource(
            name="geofabrik",
            title="Geofabrik",
            kind=GeoSourceKind.EXTRACT,
            enabled=False,
            created_at=now,
            updated_at=now,
        )
    )
    result = await service.run_tick()
    assert result.skipped == "source_disabled"


async def test_diff_tick_disabled_skips() -> None:
    service = OsmDiffService(GeoSettings(osm_diff_tick_enabled=False))
    result = await service.run_tick()
    assert result.skipped == "osm_diff_tick_disabled"

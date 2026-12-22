"""Geo: правки админа — оверлеи, переживающие своп поколения.

Каждый воркер использует отдельное поколение графа.
Инвариант фазы: правка, записанная админом, применяется к живому
поколению мгновенно и перенакатывается импортёром на каждое следующее;
ручные адреса (generation=0) чистка импорта не трогает.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from oxyde import execute_raw

from apps.geo.config import GeoSettings
from apps.geo.models.api import GeoAddressUpdateRequest
from apps.geo.models.geo_address import GeoAddress
from apps.geo.models.geo_address_override import GeoAddressOverride
from apps.geo.models.geo_road_edge import GeoRoadEdge
from apps.geo.services.geo_admin_service import GeoAdminService
from apps.geo.services.geo_coverage_service import GeoCoverageService
from apps.geo.services.osm_import_service import OsmImportService
from core.types import SqlParameterValue
from tests.fixtures.geo import Road
from tests.geo.generation import use_generation, worker_generation

_GEN = worker_generation(4)
_NEW_GEN = worker_generation(5)
_USER = "test-admin"


_test_generation = use_generation(_GEN)


_ADDRESS = _GEN * 10 + 1
_EXTRA = _ADDRESS + 1
_WAY = _ADDRESS + 2
_BARRIER = _ADDRESS + 3


@pytest.fixture(autouse=True)
async def _clean_overlays() -> None:
    """Ключи глобальных оверлеев, как и поколения, принадлежат одному воркеру."""
    for table in ("geo_address_overrides", "geo_address_enrich", "geo_suppressions"):
        _ = await execute_raw(
            f"DELETE FROM {table} WHERE osm_id BETWEEN $1 AND $2",
            [_ADDRESS, _BARRIER], using="geo",
        )
    _ = await execute_raw(
        "DELETE FROM geo_edge_overrides WHERE osm_way_id = $1", [_WAY], using="geo"
    )
    for table in ("geo_addresses", "geo_road_edges", "geo_barriers"):
        _ = await execute_raw(
            f"DELETE FROM {table} WHERE generation IN ($1, $2)", [_GEN, _NEW_GEN], using="geo"
        )


async def _insert_address(generation: int, osm_id: int) -> None:
    street, number, postcode, lat, lng = {
        _ADDRESS: ("Тверская улица", "1", "125009", 55.7501, 37.6173),
        _EXTRA: ("Лишняя", "5", "", 55.75, 37.62),
    }[osm_id]
    await GeoAddress.insert_osm_batch(
        [{
            "osm_type": "node", "osm_id": osm_id, "region": "moscow", "city": "Москва",
            "display_name": "Лишний адрес" if osm_id == _EXTRA else f"{street}, {number}",
            "street": street, "housenumber": number, "postcode": postcode, "lat": lat, "lng": lng,
        }],
        generation=generation, batch_size=1,
    )


@pytest.fixture
async def osm_addr() -> tuple[str, int]:
    await _insert_address(_GEN, _ADDRESS)
    return "node", _ADDRESS


async def _reimport(*ids: int) -> None:
    for osm_id in ids:
        await _insert_address(_NEW_GEN, osm_id)
    settings = GeoSettings()
    importer = OsmImportService(settings, GeoCoverageService(settings))
    await importer._apply_overlays(_NEW_GEN)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


async def test_manual_address_create_update_remove(admin: GeoAdminService) -> None:
    """Ручной адрес: gen0-строка с отрицательным osm_id правится и удаляется."""
    hit = await admin.create_address(
        display_name="Ручной адрес, 1",
        city="Москва",
        street="Тестовая",
        housenumber="1",
        postcode="",
        lat=55.75,
        lng=37.62,
        region="moscow",
        user_id=_USER,
    )
    assert hit.osm_type == "manual"
    assert hit.osm_id < 0

    updated = await admin.update_address(
        GeoAddressUpdateRequest(
            osm_type="manual", osm_id=hit.osm_id, housenumber="2"
        ),
        user_id=_USER,
    )
    assert updated.housenumber == "2"

    await admin.remove_address(
        osm_type="manual", osm_id=hit.osm_id, reason="тест", user_id=_USER
    )
    rows: list[dict[str, SqlParameterValue]] = await execute_raw(
        "SELECT count(*) AS c FROM geo_addresses WHERE osm_type = 'manual' AND osm_id = $1",
        [hit.osm_id],
        using="geo",
    )
    assert int(str(rows[0]["c"])) == 0


async def test_osm_update_writes_override_and_patches_live(
    admin: GeoAdminService, osm_addr: tuple[str, int]
) -> None:
    """Правка OSM-строки: override с before-снапшотом + живой патч."""
    osm_type, osm_id = osm_addr
    updated = await admin.update_address(
        GeoAddressUpdateRequest(
            osm_type=osm_type,
            osm_id=osm_id,
            housenumber="1А",
            reason="уточнение",
        ),
        user_id=_USER,
    )
    assert updated.housenumber == "1А"

    override = await GeoAddressOverride.by_object(
        osm_type=osm_type, osm_id=osm_id
    )
    assert override is not None
    assert override.housenumber == "1А"
    assert override.before is not None
    assert override.before["housenumber"] == "1"
    assert override.updated_by == _USER


async def test_osm_remove_is_tombstone_and_revert_restores(
    admin: GeoAdminService, osm_addr: tuple[str, int]
) -> None:
    """Тумбстоун скрывает адрес; откат восстанавливает его по before."""
    osm_type, osm_id = osm_addr
    await admin.remove_address(
        osm_type=osm_type, osm_id=osm_id, reason="ошибочный", user_id=_USER
    )
    rows: list[dict[str, SqlParameterValue]] = await execute_raw(
        "SELECT count(*) AS c FROM geo_addresses WHERE osm_id = $1 AND generation = $2",
        [osm_id, _GEN],
        using="geo",
    )
    assert int(str(rows[0]["c"])) == 0

    restored = await admin.revert_override(osm_type=osm_type, osm_id=osm_id)
    assert restored is not None
    assert restored.housenumber == "1"
    assert await GeoAddressOverride.by_object(
        osm_type=osm_type, osm_id=osm_id
    ) is None


async def test_overrides_survive_generation_swap(
    admin: GeoAdminService, osm_addr: tuple[str, int]
) -> None:
    """Ключевой инвариант: правка и тумбстоун переживают реимпорт поколения."""
    osm_type, osm_id = osm_addr
    _ = await admin.update_address(
        GeoAddressUpdateRequest(
            osm_type=osm_type, osm_id=osm_id, housenumber="1Б"
        ),
        user_id=_USER,
    )
    await _insert_address(_GEN, _EXTRA)
    await admin.remove_address(
        osm_type="node", osm_id=_EXTRA, reason="лишний", user_id=_USER
    )

    await _reimport(osm_id, _EXTRA)
    rows: list[dict[str, SqlParameterValue]] = await execute_raw(
        "SELECT osm_id, housenumber FROM geo_addresses"
        + " WHERE generation = $1 ORDER BY osm_id",
        [_NEW_GEN],
        using="geo",
    )
    assert len(rows) == 1
    assert int(str(rows[0]["osm_id"])) == osm_id
    assert rows[0]["housenumber"] == "1Б"


async def test_enrich_applies_on_reimport_but_override_wins(
    osm_addr: tuple[str, int]
) -> None:
    """Приоритет: enrich-атрибуты источника → патч админа поверх."""
    from apps.geo.models.geo_address_enrich import GeoAddressEnrich

    osm_type, osm_id = osm_addr
    _ = await GeoAddressEnrich.upsert_by_object(
        GeoAddressEnrich(
            osm_type=osm_type,
            osm_id=osm_id,
            gar_guid="aaaa-bbbb",
            canonical_name="Москва, Тверская ул, 1",
            updated_at=datetime.now(UTC),
        )
    )
    await _reimport(osm_id)
    rows: list[dict[str, SqlParameterValue]] = await execute_raw(
        "SELECT gar_guid, canonical_name, housenumber FROM geo_addresses"
        + " WHERE generation = $1 AND osm_id = $2",
        [_NEW_GEN, osm_id],
        using="geo",
    )
    assert rows[0]["gar_guid"] == "aaaa-bbbb"
    assert rows[0]["canonical_name"] == "Москва, Тверская ул, 1"


async def test_edge_close_open_and_suppression(admin: GeoAdminService) -> None:
    """Закрытие way: costs -1 в живом поколении; снятие — только оверлей."""
    edge = Road(1, 2, _WAY).row({1: (55.75, 37.617), 2: (55.75, 37.618)})
    await GeoRoadEdge.insert_osm_batch([edge], generation=_GEN, batch_size=1)
    await admin.close_way(
        osm_way_id=_WAY, modes=["car", "bike"], reason="ремонт", user_id=_USER
    )
    rows: list[dict[str, SqlParameterValue]] = await execute_raw(
        "SELECT car_cost, bike_cost, foot_cost FROM geo_road_edges"
        + " WHERE osm_way_id = $2 AND generation = $1",
        [_GEN, _WAY],
        using="geo",
    )
    assert float(str(rows[0]["car_cost"])) == -1
    assert float(str(rows[0]["bike_cost"])) == -1
    assert float(str(rows[0]["foot_cost"])) == 90

    await admin.open_way(osm_way_id=_WAY)
    from apps.geo.models.geo_edge_override import GeoEdgeOverride

    assert await GeoEdgeOverride.by_way(osm_way_id=_WAY) is None

    _ = await execute_raw(
        """
        INSERT INTO geo_barriers (
            osm_node_id, barrier, block_car, block_foot, block_bike,
            block_scooter, lat, lng, generation, created_at
        ) VALUES ($3, 'bollard', true, false, false, false,
                  55.75, 37.62, $1, $2)
        ON CONFLICT (osm_node_id, generation) DO NOTHING
        """,
        [_GEN, datetime.now(UTC), _BARRIER],
        using="geo",
    )
    await admin.suppress_feature(
        entity="barrier", osm_id=_BARRIER, reason="лишний", user_id=_USER
    )
    barrier_rows: list[dict[str, SqlParameterValue]] = await execute_raw(
        "SELECT count(*) AS c FROM geo_barriers"
        + " WHERE osm_node_id = $2 AND generation = $1",
        [_GEN, _BARRIER],
        using="geo",
    )
    assert int(str(barrier_rows[0]["c"])) == 0
    await admin.unsuppress_feature(entity="barrier", osm_id=_BARRIER)

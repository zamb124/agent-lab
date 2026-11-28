"""Запись импорта и слоёв: пакет, оверлей, своп поколения, рамка карты."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from oxyde import execute_raw

from apps.geo.models.geo_address import GeoAddress
from apps.geo.models.geo_address_enrich import GeoAddressEnrich
from apps.geo.models.geo_address_override import GeoAddressOverride
from apps.geo.models.geo_barrier import GeoBarrier
from apps.geo.models.geo_edge_override import GeoEdgeOverride
from apps.geo.models.geo_road_edge import GeoRoadEdge
from apps.geo.models.geo_road_vertex import GeoRoadVertex
from apps.geo.models.geo_suppression import GeoSuppression
from apps.geo.models.geo_turn_restriction import GeoTurnRestriction
from core.types import SqlParameterValue, require_json_object


def _generation(unique_id: str) -> int:
    return 710_000_000 + int(unique_id, 16) % 40_000_000


def _origin(unique_id: str) -> tuple[float, float]:
    number = int(unique_id, 16)
    return -20 + (number % 3000) / 1000, 20 + ((number // 3000) % 3000) / 1000


async def _wipe(generation: int, osm_id: int, way_id: int) -> None:
    _ = await execute_raw(
        "DELETE FROM geo_addresses WHERE generation = $1",
        [generation],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_road_edges WHERE generation = $1",
        [generation],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_road_vertices WHERE generation = $1",
        [generation],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_barriers WHERE generation = $1",
        [generation],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_turn_restrictions WHERE generation = $1",
        [generation],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_address_enrich WHERE osm_id = $1",
        [osm_id],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_address_overrides WHERE osm_id = $1",
        [osm_id],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_edge_overrides WHERE osm_way_id = $1",
        [way_id],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_suppressions WHERE osm_id = $1",
        [osm_id],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_addresses WHERE source = 'overture' AND region = $1",
        [f"ov{generation}"],
        using="geo",
    )


def _address(unique_id: str, osm_id: int, lat: float, lng: float) -> dict[str, SqlParameterValue]:
    return {
        "osm_type": "node",
        "osm_id": osm_id,
        "display_name": f"House {unique_id}",
        "city": "Town",
        "street": "Old",
        "housenumber": "12",
        "postcode": "",
        "lat": lat,
        "lng": lng,
        "region": f"rg{unique_id}",
    }


async def test_osm_batch_skips_conflict_and_counts_region(unique_id: str) -> None:
    """Повтор того же OSM-id не удваивает строку, счётчик региона равен одному."""
    generation = _generation(unique_id)
    osm_id = int(unique_id[:6], 16)
    lat, lng = _origin(unique_id)
    region = f"rg{unique_id}"
    try:
        row = _address(unique_id, osm_id, lat, lng)
        await GeoAddress.insert_osm_batch([row, row], generation=generation, batch_size=10)
        counts = await GeoAddress.count_by_region(generation)
        assert counts == {region: 1}
        with pytest.raises(ValueError, match="batch_size must be positive"):
            await GeoAddress.insert_osm_batch([row], generation=generation, batch_size=0)
    finally:
        await _wipe(generation, osm_id, osm_id)


async def test_overlay_enrich_wins_until_admin_patch_and_suppression(unique_id: str) -> None:
    """Enrich заполняет кадастр, патч меняет улицу, тумбстоун удаляет строку."""
    generation = _generation(unique_id)
    osm_id = int(unique_id[:6], 16) + 3
    lat, lng = _origin(unique_id)
    now = datetime.now(UTC)
    try:
        await GeoAddress.insert_osm_batch(
            [_address(unique_id, osm_id, lat, lng)],
            generation=generation,
            batch_size=10,
        )
        _ = await GeoAddressEnrich.upsert_by_object(
            GeoAddressEnrich(
                osm_type="node",
                osm_id=osm_id,
                gar_guid=f"gar-{unique_id}",
                canonical_name="Canonical",
                cadastral_number="77:01:0001",
                updated_at=now,
            )
        )
        await GeoAddress.apply_enrich(generation)
        enriched = await GeoAddress.live_for_object(
            osm_type="node", osm_id=osm_id, generation=generation
        )
        assert enriched is not None
        assert enriched["cadastral_number"] == "77:01:0001"
        assert enriched["street"] == "Old"
        _ = await GeoAddressOverride.upsert_by_object(
            GeoAddressOverride(
                osm_type="node",
                osm_id=osm_id,
                street="New",
                suppressed=False,
                reason="rename",
                updated_by=f"user-{unique_id}",
                created_at=now,
                updated_at=now,
            )
        )
        await GeoAddress.apply_overrides(generation)
        patched = await GeoAddress.live_for_object(
            osm_type="node", osm_id=osm_id, generation=generation
        )
        assert patched is not None
        assert patched["street"] == "New"
        assert patched["cadastral_number"] == "77:01:0001"
        existing = await GeoAddressOverride.by_object(osm_type="node", osm_id=osm_id)
        assert existing is not None
        existing.suppressed = True
        _ = await existing.save()
        await GeoAddress.delete_overridden_suppressed(generation)
        assert (
            await GeoAddress.live_for_object(
                osm_type="node", osm_id=osm_id, generation=generation
            )
            is None
        )
    finally:
        await _wipe(generation, osm_id, osm_id)


async def test_edge_mask_closes_only_car_and_purge_keeps_current(unique_id: str) -> None:
    """Маска car гасит только car. Своп удаляет старое поколение и оставляет новое."""
    generation = _generation(unique_id)
    older = generation - 1
    way_id = int(unique_id[:5], 16)
    lat, lng = _origin(unique_id)
    now = datetime.now(UTC)
    try:
        edge: dict[str, SqlParameterValue] = {
            "source": 11,
            "target": 12,
            "src_lat": lat,
            "src_lng": lng,
            "dst_lat": lat,
            "dst_lng": lng + 0.001,
            "length_m": 80.0,
            "car_cost": 10.0,
            "car_reverse_cost": 10.0,
            "foot_cost": 40.0,
            "foot_reverse_cost": 40.0,
            "bike_cost": -1.0,
            "bike_reverse_cost": -1.0,
            "scooter_cost": -1.0,
            "scooter_reverse_cost": -1.0,
            "oneway": 0,
            "highway": "residential",
            "name": "mask",
            "osm_way_id": way_id,
            "region": f"rg{unique_id}",
        }
        await GeoRoadEdge.insert_osm_batch([edge], generation=generation, batch_size=10)
        await GeoRoadEdge.insert_osm_batch([edge], generation=older, batch_size=10)
        _ = await GeoEdgeOverride.upsert_by_way(
            GeoEdgeOverride(
                osm_way_id=way_id,
                cost_masks={"car": True},
                reason="works",
                updated_by=f"user-{unique_id}",
                updated_at=now,
            )
        )
        await GeoRoadEdge.apply_override_masks(generation)
        car = await GeoRoadEdge.passable_arrays(generation=generation, mode="car")
        foot = await GeoRoadEdge.passable_arrays(generation=generation, mode="foot")
        assert car["ids"] is None
        assert isinstance(foot["ids"], list)
        assert len(foot["ids"]) == 1
        features = await GeoRoadEdge.features_in_bbox(
            west=lng - 0.01,
            south=lat - 0.01,
            east=lng + 0.01,
            north=lat + 0.01,
            generation=generation,
            limit=10,
        )
        assert len(features) == 1
        assert features[0]["highway"] == "residential"
        assert features[0]["osm_way_id"] == way_id
        outside = await GeoRoadEdge.features_in_bbox(
            west=lng + 1,
            south=lat + 1,
            east=lng + 1.1,
            north=lat + 1.1,
            generation=generation,
            limit=10,
        )
        assert outside == []
        await GeoRoadEdge.delete_generations_before(generation)
        assert await GeoRoadEdge.count_by_region(older) == {}
        assert await GeoRoadEdge.count_by_region(generation) == {f"rg{unique_id}": 1}
        with pytest.raises(ValueError, match="generation must be positive"):
            await GeoRoadEdge.delete_generations_before(0)
    finally:
        await _wipe(generation, way_id, way_id)
        await _wipe(older, way_id, way_id)


async def test_barrier_suppression_and_via_coordinate(unique_id: str) -> None:
    """Тумбстоун убирает барьер. Via-узел получает координату вершины."""
    generation = _generation(unique_id)
    node_id = int(unique_id[:5], 16) + 7
    lat, lng = _origin(unique_id)
    now = datetime.now(UTC)
    try:
        await GeoBarrier.insert_osm_batch(
            [
                {
                    "osm_node_id": node_id,
                    "barrier": "gate",
                    "block_car": True,
                    "block_foot": False,
                    "block_bike": False,
                    "block_scooter": False,
                    "lat": lat,
                    "lng": lng,
                    "region": f"rg{unique_id}",
                }
            ],
            generation=generation,
            batch_size=10,
        )
        _ = await GeoSuppression.upsert_by_object(
            GeoSuppression(
                entity="barrier",
                osm_id=node_id,
                reason="gone",
                updated_by=f"user-{unique_id}",
                updated_at=now,
            )
        )
        await GeoBarrier.delete_suppressed(generation)
        assert await GeoBarrier.blocking_node_ids(generation=generation, mode="car") == set()
        await GeoRoadVertex.insert_osm_batch(
            [(node_id, lat, lng, f"rg{unique_id}")],
            generation=generation,
            batch_size=10,
        )
        await GeoTurnRestriction.insert_osm_batch(
            [
                {
                    "osm_relation_id": node_id,
                    "restriction": "no_left_turn",
                    "from_way": 1,
                    "to_way": 2,
                    "via_node": node_id,
                    "via_way": None,
                    "region": f"rg{unique_id}",
                }
            ],
            generation=generation,
            batch_size=10,
        )
        await GeoTurnRestriction.fill_via_coordinates(generation)
        rows = await GeoTurnRestriction.via_node_for_generation(generation)
        own = [row for row in rows if row["via_node"] == node_id]
        assert len(own) == 1
        assert own[0]["restriction"] == "no_left_turn"
        stored = await execute_raw(
            "SELECT via_lat, via_lng FROM geo_turn_restrictions"
            + " WHERE generation = $1 AND osm_relation_id = $2",
            [generation, node_id],
            using="geo",
        )
        via = require_json_object(stored[0], "turn restriction via")
        assert via["via_lat"] == lat
        assert via["via_lng"] == lng
    finally:
        await _wipe(generation, node_id, node_id)


async def test_overture_gap_skips_nearby_housenumber(unique_id: str) -> None:
    """Номер дома в радиусе уже есть. Далёкая точка и пустой номер — разные исходы."""
    generation = _generation(unique_id)
    region = f"ov{generation}"
    lat, lng = _origin(unique_id)
    now = datetime.now(UTC)
    try:
        await GeoAddress.insert_overture_rows(
            [f"Street, 4 {unique_id}", "Town", "Street", "4", "", lat, lng, region, now]
        )
        assert await GeoAddress.count_source_in_region(source="overture", region=region) == 1
        assert await GeoAddress.housenumber_within(
            region=region,
            generation=generation,
            housenumber="4",
            lng=lng,
            lat=lat,
            radius_m=30,
        )
        assert not await GeoAddress.housenumber_within(
            region=region,
            generation=generation,
            housenumber="4",
            lng=lng + 1,
            lat=lat + 1,
            radius_m=30,
        )
        with pytest.raises(ValueError, match="housenumber is required"):
            _ = await GeoAddress.housenumber_within(
                region=region,
                generation=generation,
                housenumber=" ",
                lng=lng,
                lat=lat,
                radius_m=30,
            )
        with pytest.raises(ValueError, match="overture address batch is not a whole row"):
            await GeoAddress.insert_overture_rows(["only-one"])
    finally:
        await _wipe(generation, 0, 0)

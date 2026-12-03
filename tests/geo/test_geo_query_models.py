"""Запросы GeoAddress и GeoRoadEdge на живом PostGIS.

Каждый тест пишет своё поколение и регион и удаляет их в конце.
Порядок страницы, total и пустой граф — контракт методов модели.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from oxyde import execute_raw

from apps.geo.models.geo_address import GeoAddress
from apps.geo.models.geo_barrier import GeoBarrier
from apps.geo.models.geo_road_edge import GeoRoadEdge


def _generation(unique_id: str) -> int:
    return 700_000_000 + int(unique_id, 16) % 50_000_000


def _origin(unique_id: str) -> tuple[float, float]:
    number = int(unique_id, 16)
    return -40 + (number % 4000) / 1000, 140 + ((number // 4000) % 4000) / 1000


def _zone(lat: float, lng: float) -> str:
    return json.dumps(
        {
            "type": "Polygon",
            "coordinates": [
                [
                    [lng - 0.02, lat - 0.02],
                    [lng + 0.02, lat - 0.02],
                    [lng + 0.02, lat + 0.02],
                    [lng - 0.02, lat + 0.02],
                    [lng - 0.02, lat - 0.02],
                ]
            ],
        }
    )


async def _delete_generation(generation: int, region: str) -> None:
    _ = await execute_raw(
        "DELETE FROM geo_addresses WHERE generation = $1 OR region = $2",
        [generation, region],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_road_edges WHERE generation = $1",
        [generation],
        using="geo",
    )
    _ = await execute_raw(
        "DELETE FROM geo_barriers WHERE generation = $1",
        [generation],
        using="geo",
    )


async def test_address_zone_page_orders_and_excludes_outside(unique_id: str) -> None:
    """В зоне два адреса по имени, третий снаружи в total не входит."""
    generation = _generation(unique_id)
    region = f"qa{unique_id}"
    lat, lng = _origin(unique_id)
    try:
        for name, point_lat in (
            (f"Beta {unique_id}", lat),
            (f"Alpha {unique_id}", lat + 0.001),
            (f"Outside {unique_id}", lat + 1.0),
        ):
            _row_id, _osm_id = await GeoAddress.insert_manual(
                display_name=name,
                city="Москва",
                street="Тестовая",
                housenumber="1",
                postcode="",
                lat=point_lat,
                lng=lng,
                region=region,
                created_at=datetime.now(UTC),
            )
        rows, total = await GeoAddress.page_in_zone_by_display_name_asc(
            generation=0,
            zone_geojson=_zone(lat, lng),
            query=None,
            limit=10,
            offset=0,
        )
        assert [row["display_name"] for row in rows] == [
            f"Alpha {unique_id}",
            f"Beta {unique_id}",
        ]
        assert total == 2
        assert await GeoAddress.count_manual_in_region(region) == 3
    finally:
        await _delete_generation(generation, region)


async def test_address_suggest_prefers_prefix_and_nearest_is_closest(unique_id: str) -> None:
    """Подсказка по префиксу возвращает свой адрес; ближайший — ближайшая точка."""
    region = f"qb{unique_id}"
    lat, lng = _origin(unique_id)
    try:
        _near_id, _near_osm = await GeoAddress.insert_manual(
            display_name=f"Near{unique_id}",
            city="Москва",
            street="Близкая",
            housenumber="1",
            postcode="",
            lat=lat,
            lng=lng,
            region=region,
            created_at=datetime.now(UTC),
        )
        _far_id, _far_osm = await GeoAddress.insert_manual(
            display_name=f"Far{unique_id[::-1]}",
            city="Москва",
            street="Дальняя",
            housenumber="9",
            postcode="",
            lat=lat + 0.05,
            lng=lng,
            region=region,
            created_at=datetime.now(UTC),
        )
        suggested = await GeoAddress.suggest_by_score_desc(
            generation=0,
            query=f"Near{unique_id}",
            zone_geojson=None,
            lat=None,
            lng=None,
            limit=5,
        )
        near_name = f"Near{unique_id}"
        far_name = f"Far{unique_id[::-1]}"
        matched = [
            row["display_name"]
            for row in suggested
            if row["display_name"] in {near_name, far_name}
        ]
        assert matched[0] == near_name
        nearest = await GeoAddress.nearest_by_distance(
            generation=0, lat=lat, lng=lng, limit=20
        )
        own_nearest = [
            row for row in nearest if row["display_name"] in {near_name, far_name}
        ]
        assert [row["display_name"] for row in own_nearest] == [near_name, far_name]
        assert float(str(own_nearest[0]["distance_m"])) < float(
            str(own_nearest[1]["distance_m"])
        )
    finally:
        await _delete_generation(0, region)


async def test_address_update_and_delete_are_visible_on_live_row(unique_id: str) -> None:
    """Патч колонки виден в живой строке, удаление её убирает, чужая колонка — ошибка."""
    region = f"qc{unique_id}"
    lat, lng = _origin(unique_id)
    row_id, osm_id = await GeoAddress.insert_manual(
        display_name=f"Live {unique_id}",
        city="Москва",
        street="Старая",
        housenumber="1",
        postcode="",
        lat=lat,
        lng=lng,
        region=region,
        created_at=datetime.now(UTC),
    )
    try:
        with pytest.raises(ValueError, match="unknown geo address columns"):
            await GeoAddress.update_live_columns(row_id, {"not_a_column": "x"})
        await GeoAddress.update_live_columns(row_id, {"street": "Новая"})
        live = await GeoAddress.live_for_object(
            osm_type="manual", osm_id=osm_id, generation=0
        )
        assert live is not None
        assert live["street"] == "Новая"
        await GeoAddress.delete_by_row_id(row_id)
        assert (
            await GeoAddress.live_for_object(
                osm_type="manual", osm_id=osm_id, generation=0
            )
            is None
        )
        assert await GeoAddress.count_manual_in_region(region) == 0
    finally:
        await _delete_generation(0, region)


async def test_road_edge_snap_respects_mode_and_rejects_unknown(unique_id: str) -> None:
    """Car видит только car-ребро, foot — только foot, неизвестный режим не идёт в SQL."""
    generation = _generation(unique_id)
    lat, lng = _origin(unique_id)
    car_way = int(unique_id[:4], 16)
    foot_way = car_way + 1
    try:
        _ = await execute_raw(
            """
            INSERT INTO geo_road_edges (
                source, target, src_lat, src_lng, dst_lat, dst_lng, length_m,
                car_cost, car_reverse_cost, foot_cost, foot_reverse_cost,
                bike_cost, bike_reverse_cost, scooter_cost, scooter_reverse_cost,
                oneway, highway, name, osm_way_id, generation
            ) VALUES
                ($1, $2, $3, $4, $3, $5, 100.0,
                 10, 10, -1, -1, -1, -1, -1, -1,
                 0, 'residential', 'car', $6, $7),
                ($8, $9, $10, $4, $10, $5, 80.0,
                 -1, -1, 40, 40, -1, -1, -1, -1,
                 0, 'footway', 'foot', $11, $7)
            """,
            [
                1,
                2,
                lat,
                lng,
                lng + 0.001,
                car_way,
                generation,
                3,
                4,
                lat + 0.2,
                foot_way,
            ],
            using="geo",
        )
        car = await GeoRoadEdge.nearest_passable_ends_by_distance(
            lng=lng, lat=lat, generation=generation, mode="car"
        )
        assert car is not None
        assert car["source"] == 1
        assert float(str(car["dist_m"])) < 50
        foot = await GeoRoadEdge.nearest_passable_ends_by_distance(
            lng=lng, lat=lat + 0.2, generation=generation, mode="foot"
        )
        assert foot is not None
        assert foot["source"] == 3
        arrays = await GeoRoadEdge.passable_arrays(generation=generation, mode="car")
        assert isinstance(arrays["ids"], list)
        assert len(arrays["ids"]) == 1
        with pytest.raises(ValueError, match="unknown route mode"):
            _ = await GeoRoadEdge.nearest_passable_edge_by_distance(
                lng=lng, lat=lat, generation=generation, mode="plane"
            )
        await GeoRoadEdge.close_modes_for_way(
            generation=generation, osm_way_id=car_way, modes=["car"]
        )
        closed = await GeoRoadEdge.passable_arrays(generation=generation, mode="car")
        assert closed["ids"] is None
    finally:
        await _delete_generation(generation, f"unused{unique_id}")


async def test_barrier_blocks_only_the_requested_mode(unique_id: str) -> None:
    """Барьер car не попадает в список foot."""
    generation = _generation(unique_id)
    node_id = int(unique_id[:4], 16) + 10
    try:
        _ = await execute_raw(
            """
            INSERT INTO geo_barriers (
                generation, region, osm_node_id, barrier,
                block_car, block_foot, block_bike, block_scooter,
                lat, lng, created_at
            ) VALUES ($1, $2, $3, 'gate', true, false, false, false, $4, $5, $6)
            """,
            [generation, f"qd{unique_id}", node_id, *_origin(unique_id), datetime.now(UTC)],
            using="geo",
        )
        car_nodes = await GeoBarrier.blocking_node_ids(generation=generation, mode="car")
        foot_nodes = await GeoBarrier.blocking_node_ids(generation=generation, mode="foot")
        assert node_id in car_nodes
        assert node_id not in foot_nodes
        with pytest.raises(ValueError, match="unknown route mode"):
            _ = await GeoBarrier.blocking_node_ids(generation=generation, mode="plane")
    finally:
        await _delete_generation(generation, f"qd{unique_id}")

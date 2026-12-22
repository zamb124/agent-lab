"""Geo: адреса и маршруты на реальном PostGIS и CSR-графе.

Каждый воркер использует своё поколение данных. Глобальная строка импортёра не меняется.
"""

from __future__ import annotations

import json

import pytest
from oxyde import execute_raw

from apps.geo.config import GeoSettings
from apps.geo.models.geo_address import GeoAddress
from apps.geo.services.geo_address_service import GeoAddressService
from apps.geo.services.geo_routing_service import GeoRoutingError, GeoRoutingService
from tests.fixtures.geo import seed_grid
from tests.geo.generation import use_generation, worker_generation

_GEN = worker_generation(1)


_ADDRESSES = [
    ("node", 1001, "Тверская улица, 1", "Москва", "Тверская улица", "1", "125009", 55.75010, 37.61730),
    ("node", 1002, "Тверская улица, 3", "Москва", "Тверская улица", "3", "", 55.75030, 37.61780),
    ("node", 1003, "Никольская улица, 10", "Москва", "Никольская улица", "10", "", 55.75060, 37.61840),
    ("node", 1004, "Арбат, 5", "Москва", "Арбат", "5", "", 55.74900, 37.59200),
    # ровно на нижней кромке зоны: ST_Covers считает границу внутри
    ("node", 1005, "Тверская улица, 7", "Москва", "Тверская улица", "7", "", 55.75000, 37.61750),
]

_ZONE = json.dumps(
    {
        "type": "Polygon",
        "coordinates": [
            [
                [37.61700, 55.75000],
                [37.61850, 55.75000],
                [37.61850, 55.75100],
                [37.61700, 55.75100],
                [37.61700, 55.75000],
            ]
        ],
    }
)


_test_generation = use_generation(_GEN)


@pytest.fixture(scope="module", autouse=True)
async def _geo_seed() -> None:
    await seed_grid(_GEN, profile="multimodal")
    _ = await execute_raw("DELETE FROM geo_addresses WHERE generation = $1", [_GEN], using="geo")
    await GeoAddress.insert_osm_batch(
        [
            {
                "osm_type": osm_type, "osm_id": osm_id, "display_name": name,
                "city": city, "street": street, "housenumber": house,
                "postcode": postcode, "lat": lat, "lng": lng, "region": "",
            }
            for osm_type, osm_id, name, city, street, house, postcode, lat, lng in _ADDRESSES
        ],
        generation=_GEN, batch_size=len(_ADDRESSES),
    )


@pytest.fixture
def addresses(geo_settings: GeoSettings) -> GeoAddressService:
    return GeoAddressService(geo_settings)


async def test_addresses_in_zone_exact_list(
    addresses: GeoAddressService
) -> None:
    """ST_Covers: 3 внутри + 1 на границе; Арбат снаружи не попадает."""
    result = await addresses.addresses_in_zone_by_name_asc(
        zone_geojson=_ZONE, query=None, limit=50, offset=0
    )
    names = {a.display_name for a in result.items}
    assert result.total == 4
    assert names == {
        "Тверская улица, 1",
        "Тверская улица, 3",
        "Никольская улица, 10",
        "Тверская улица, 7",
    }


async def test_addresses_in_zone_query_and_page(
    addresses: GeoAddressService
) -> None:
    """Фильтр q и пагинация: total — полный счёт, items — страница."""
    page = await addresses.addresses_in_zone_by_name_asc(
        zone_geojson=_ZONE, query="Тверская", limit=2, offset=1
    )
    assert page.total == 3
    assert len(page.items) == 2
    assert all("Тверская" in a.display_name for a in page.items)


async def test_suggest(addresses: GeoAddressService) -> None:
    hits = await addresses.suggest_by_score_desc(
        query="Тверская", zone_geojson=None, lat=None, lng=None, limit=5
    )
    assert [h.display_name for h in hits] == [
        "Тверская улица, 1",
        "Тверская улица, 3",
        "Тверская улица, 7",
    ]


async def test_nearest(addresses: GeoAddressService) -> None:
    hits = await addresses.nearest_by_distance(lat=55.75010, lng=37.61732, limit=1)
    assert len(hits) == 1
    assert hits[0].display_name == "Тверская улица, 1"
    assert hits[0].distance_m is not None
    assert hits[0].distance_m < 50


async def test_nearest_distance_m_grows(
    addresses: GeoAddressService
) -> None:
    """KNN-раскладка: distance_m монотонно растёт по мере удаления хитов."""
    hits = await addresses.nearest_by_distance(lat=55.75010, lng=37.61732, limit=3)
    distances = [h.distance_m for h in hits]
    assert all(d is not None for d in distances)
    assert distances == sorted(d for d in distances if d is not None)


async def test_suggest_bias_by_distance(
    addresses: GeoAddressService
) -> None:
    """При равном pg_trgm-скоре lat/lng-тай-брейк поднимает ближний адрес."""
    hits = await addresses.suggest_by_score_desc(
        query="Тверская", zone_geojson=None, lat=55.75000, lng=37.61750, limit=5
    )
    assert hits[0].display_name == "Тверская улица, 7"


async def test_route_modes_differ(routing: GeoRoutingService) -> None:
    """Один маршрут A→C: car быстрее bike, scooter едет по гибридному графу."""
    car = await routing.calculate(
        from_lat=55.75000, from_lng=37.61700, to_lat=55.75000, to_lng=37.61900, mode="car"
    )
    foot = await routing.calculate(
        from_lat=55.75000, from_lng=37.61700, to_lat=55.75000, to_lng=37.61900, mode="foot"
    )
    bike = await routing.calculate(
        from_lat=55.75000, from_lng=37.61700, to_lat=55.75000, to_lng=37.61900, mode="bike"
    )
    scooter = await routing.calculate(
        from_lat=55.75000, from_lng=37.61700, to_lat=55.75000, to_lng=37.61900, mode="scooter"
    )
    assert car.duration_s == pytest.approx(20.0)
    assert foot.duration_s == pytest.approx(180.0)
    assert bike.duration_s == pytest.approx(44.0)
    assert scooter.duration_s == pytest.approx(40.0)
    assert car.geometry is not None and car.geometry["type"] == "LineString"


async def test_oneway_reverse_goes_around(routing: GeoRoutingService) -> None:
    """C→B против oneway: объезд C-F-E-B (30s), не реверс запрещённого ребра."""
    route = await routing.calculate(
        from_lat=55.75000, from_lng=37.61900, to_lat=55.75000, to_lng=37.61800, mode="car"
    )
    assert route.duration_s == pytest.approx(30.0)


async def test_foot_uses_footway_shortcut(routing: GeoRoutingService) -> None:
    """footway-параллель residential: foot режим выбирает короткий тротуар."""
    route = await routing.calculate(
        from_lat=55.75100, from_lng=37.61700, to_lat=55.75100, to_lng=37.61800, mode="foot"
    )
    assert route.duration_s == pytest.approx(60.0)


async def test_mode_aware_snap(routing: GeoRoutingService) -> None:
    """Car снапится к motorway; foot игнорирует его, а до пешего графа >3км → too far."""
    car = await routing.calculate(
        from_lat=55.79000, from_lng=37.61700, to_lat=55.79000, to_lng=37.61900, mode="car"
    )
    assert car.duration_s == pytest.approx(12.0)
    with pytest.raises(GeoRoutingError) as exc:
        _ = await routing.calculate(
            from_lat=55.79000, from_lng=37.61700, to_lat=55.79000, to_lng=37.61900, mode="foot"
        )
    assert exc.value.code == "point_too_far_from_road"


async def test_car_route_honors_no_turn_restriction(
    routing: GeoRoutingService
) -> None:
    """Прямой поворот 1→2→3 закрыт для машин. Пеший путь остаётся открытым."""
    _ = await execute_raw(
        """
        INSERT INTO geo_turn_restrictions
            (osm_relation_id, restriction, from_way, to_way, via_node,
             region, generation, created_at)
        VALUES (9001, 'no_straight_on', 1, 2, 2, 'test', $1, now())
        """,
        [_GEN],
        using="geo",
    )
    try:
        car = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75000, to_lng=37.61900, mode="car",
        )
        assert car.duration_s == pytest.approx(40.0)
        foot = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75000, to_lng=37.61900, mode="foot",
        )
        assert foot.duration_s == pytest.approx(180.0)
    finally:
        _ = await execute_raw(
            "DELETE FROM geo_turn_restrictions WHERE generation = $1",
            [_GEN],
            using="geo",
        )


async def test_car_route_honors_only_turn_restriction(
    routing: GeoRoutingService
) -> None:
    """only_*: единственный разрешённый выезд — на way6 (2→5)."""
    _ = await execute_raw(
        """
        INSERT INTO geo_turn_restrictions
            (osm_relation_id, restriction, from_way, to_way, via_node,
             region, generation, created_at)
        VALUES (9002, 'only_left_turn', 1, 6, 2, 'test', $1, now())
        """,
        [_GEN],
        using="geo",
    )
    try:
        car = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75000, to_lng=37.61900, mode="car",
        )
        # 1→2→5→6→3 = 40s; прямой 2→3 и U-turn на 2→1 под запретом.
        assert car.duration_s == pytest.approx(40.0)
    finally:
        _ = await execute_raw(
            "DELETE FROM geo_turn_restrictions WHERE generation = $1",
            [_GEN],
            using="geo",
        )


async def test_car_route_detours_blocked_barrier(
    routing: GeoRoutingService
) -> None:
    """Барьер на узле 2 блокирует car-транзит: прямой 1→2→3 под запретом,
    объезд 1→4→5→6→3 = 40s. Foot барьер не держит — 180s по прямой."""
    _ = await execute_raw(
        """
        INSERT INTO geo_barriers
            (osm_node_id, barrier, block_car, block_foot, block_bike,
             block_scooter, lat, lng, region, generation, created_at)
        VALUES (2, 'bollard', true, false, false, false,
                55.75, 37.618, 'test', $1, now())
        """,
        [_GEN],
        using="geo",
    )
    try:
        car = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75000, to_lng=37.61900, mode="car",
        )
        assert car.duration_s == pytest.approx(40.0)
        foot = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75000, to_lng=37.61900, mode="foot",
        )
        assert foot.duration_s == pytest.approx(180.0)
    finally:
        _ = await execute_raw(
            "DELETE FROM geo_barriers WHERE generation = $1",
            [_GEN],
            using="geo",
        )


async def test_gate_blocks_all_modes(
    routing: GeoRoutingService
) -> None:
    """gate на узле 5 закрыт всем: car 1→6 идёт через 3 (30s),
    foot — тем же объездом по residential (270s)."""
    _ = await execute_raw(
        """
        INSERT INTO geo_barriers
            (osm_node_id, barrier, block_car, block_foot, block_bike,
             block_scooter, lat, lng, region, generation, created_at)
        VALUES (5, 'gate', true, true, true, true,
                55.751, 37.618, 'test', $1, now())
        """,
        [_GEN],
        using="geo",
    )
    try:
        car = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75100, to_lng=37.61900, mode="car",
        )
        assert car.duration_s == pytest.approx(30.0)
        foot = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75100, to_lng=37.61900, mode="foot",
        )
        assert foot.duration_s == pytest.approx(270.0)
    finally:
        _ = await execute_raw(
            "DELETE FROM geo_barriers WHERE generation = $1",
            [_GEN],
            using="geo",
        )


async def test_fractional_snap_mid_edge_start(
    routing: GeoRoutingService
) -> None:
    """Старт в середине ребра 1→2 (fraction 0.5): плаваем 5s, не 10s
    от вершины; геометрия начинается ровно в точке привязки."""
    route = await routing.calculate(
        from_lat=55.75000, from_lng=37.61750,
        to_lat=55.75000, to_lng=37.61900, mode="car",
    )
    assert route.duration_s == pytest.approx(15.0)
    assert route.distance_m == pytest.approx(150.0)
    assert route.geometry is not None
    coords = route.geometry["coordinates"]
    assert isinstance(coords, list)
    first = coords[0]
    assert isinstance(first, list)
    assert first[0] == pytest.approx(37.61750, abs=1e-4)
    assert first[1] == pytest.approx(55.75000, abs=1e-4)


async def test_fractional_snap_same_edge(
    routing: GeoRoutingService
) -> None:
    """Обе точки на одном ребре: проезд доли (0.25→0.75) = 5s, без заезда в вершину."""
    route = await routing.calculate(
        from_lat=55.75000, from_lng=37.61725,
        to_lat=55.75000, to_lng=37.61775, mode="car",
    )
    assert route.duration_s == pytest.approx(5.0)
    assert route.distance_m == pytest.approx(50.0)


async def test_fractional_snap_reverse_on_same_edge(
    routing: GeoRoutingService
) -> None:
    """Назад по тому же ребру (0.75→0.25): foot идёт по reverse_cost=90."""
    route = await routing.calculate(
        from_lat=55.75000, from_lng=37.61775,
        to_lat=55.75000, to_lng=37.61725, mode="foot",
    )
    assert route.duration_s == pytest.approx(45.0)


async def test_arrival_side_left_and_right(
    routing: GeoRoutingService
) -> None:
    """Едем 1→2 на восток: точка севернее ребра — слева, южнее — справа.

    Смещение 0.0002° ближе к ребру 1→2, чем к параллельному 4→5, —
    привязка однозначна."""
    north = await routing.calculate(
        from_lat=55.75000, from_lng=37.61700,
        to_lat=55.75020, to_lng=37.61750, mode="car",
    )
    assert north.arrival_side == "left"
    south = await routing.calculate(
        from_lat=55.75000, from_lng=37.61700,
        to_lat=55.74980, to_lng=37.61750, mode="car",
    )
    assert south.arrival_side == "right"


async def test_traffic_signal_adds_delay(
    routing: GeoRoutingService
) -> None:
    """Светофор на узле 2: транзит car 1→2→3 дорожает на signal_delay_s.car
    (20s + 15s = 35s); foot-штраф 0 — 180s без изменений."""
    _ = await execute_raw(
        """
        INSERT INTO geo_traffic_signals
            (osm_node_id, lat, lng, region, generation, created_at)
        VALUES (2, 55.75, 37.618, 'test', $1, now())
        """,
        [_GEN],
        using="geo",
    )
    try:
        car = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75000, to_lng=37.61900, mode="car",
        )
        assert car.duration_s == pytest.approx(35.0)
        foot = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75000, to_lng=37.61900, mode="foot",
        )
        assert foot.duration_s == pytest.approx(180.0)
    finally:
        _ = await execute_raw(
            "DELETE FROM geo_traffic_signals WHERE generation = $1",
            [_GEN],
            using="geo",
        )


async def test_route_not_found_is_domain_error(
    routing: GeoRoutingService
) -> None:
    """Точка вне графа (>snap_max от любого ребра) — point_too_far, не молчание."""
    with pytest.raises(GeoRoutingError) as exc:
        _ = await routing.calculate(
            from_lat=55.90000, from_lng=37.00000, to_lat=55.90010, to_lng=37.00010, mode="car"
        )
    assert exc.value.code == "point_too_far_from_road"


async def test_matrix(routing: GeoRoutingService) -> None:
    matrix = await routing.matrix(
        sources=[(55.75000, 37.61700), (55.75000, 37.61800)],
        targets=[(55.75000, 37.61700), (55.75000, 37.61900)],
        mode="car",
    )
    assert matrix.durations_s == [[0.0, 20.0], [10.0, 10.0]]
    assert matrix.distances_m[0][0] == 0.0


async def test_optimal_order(routing: GeoRoutingService) -> None:
    order = await routing.optimal_order(
        start=(55.75000, 37.61700),
        points=[(55.75100, 37.61700), (55.75000, 37.61900), (55.75100, 37.61800)],
        mode="car",
        with_legs=True,
    )
    assert sorted(order.order) == [0, 1, 2]
    assert len(order.legs) == 4  # старт -> 3 точки -> возврат к старту
    assert order.total_duration_s > 0


async def test_isochrone(routing: GeoRoutingService) -> None:
    iso = await routing.isochrone(lat=55.75000, lng=37.61700, minutes=3, mode="car")
    assert iso.reachable_vertices >= 4
    assert iso.polygon is not None

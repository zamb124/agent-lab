"""Строгий e2e in-memory роутинг-движка поверх реальной БД.

Покрытие слепых зон, которые поведенческие тесты сервиса не трогают:

- кэш графа по (mode, generation) и ``invalidate()``;
- инвалидация из админ-правок end-to-end (close_way → маршрут меняется
  без ре-импорта, на том же engine-инстансе, что у роутинг-сервиса);
- паритет ``only_*`` рестрикций: запрет применяется только к въездам
  с ``from_way``, остальные въезды свободны;
- u-turn на гаджет-вершине не запрещён (TRSP ``t.id <> f.id``);
- gadget-переходы не попадают в плечи пути (только реальные рёбра);
- недостижимые ячейки матрицы — None, а не мусор;
- изохрона: достижимость ограничена cutoff'ом.

Каждый воркер использует отдельное поколение графа.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from oxyde import execute_raw

from apps.geo.services.geo_admin_service import GeoAdminService
from apps.geo.services.geo_routing_service import GeoRoutingService
from apps.geo.services.routing.engine import EdgePoint, GeoRoutingEngine
from core.errors.boundary import PlatformUnavailableError
from tests.fixtures.geo import seed_grid
from tests.geo.generation import use_generation, worker_generation

_GEN = worker_generation(3)
_USER = "test-admin"

_test_generation = use_generation(_GEN)


@pytest.fixture(scope="module", autouse=True)
async def _engine_seed() -> None:
    await seed_grid(_GEN, profile="matrix")


async def _car_point(routing: GeoRoutingService, lat: float, lng: float) -> EdgePoint:
    snap = await routing._snap_edge(  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        lat, lng, mode="car", generation=_GEN
    )
    return routing._edge_point(snap)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(("fraction", "cost"), [(0.0, 20.0), (0.5, 25.0), (1.0, 10.0)])
async def test_oneway_endpoint_allows_other_incident_roads(
    engine: GeoRoutingEngine, routing: GeoRoutingService, fraction: float, cost: float
) -> None:
    """Привязка к 2→3 принудительна. Из 6 в 3 можно въехать напрямую, в середину только через 2."""
    graph = await engine.graph("car", _GEN)
    start = await _car_point(routing, 55.751, 37.619)
    oneway = await _car_point(routing, 55.750, 37.6185)
    assert (oneway.source, oneway.target, oneway.rcost) == (2, 3, -1)
    end = replace(oneway, fraction=fraction)
    path = engine.path(graph, start, end)
    assert path is not None
    assert path.total_cost == pytest.approx(cost)


async def test_graph_cached_then_invalidate_rebuilds(
    engine: GeoRoutingEngine,
) -> None:
    """Один ключ (mode, generation) — один объект; invalidate → пересборка."""
    first = await engine.graph("car", _GEN)
    second = await engine.graph("car", _GEN)
    assert first is second
    foot = await engine.graph("foot", _GEN)
    assert foot is not first

    engine.invalidate()
    rebuilt = await engine.graph("car", _GEN)
    assert rebuilt is not first

    with pytest.raises(PlatformUnavailableError):
        _ = await engine.graph("car", _GEN + 900)


async def test_close_way_reroutes_without_reimport(
    routing: GeoRoutingService, admin: GeoAdminService
) -> None:
    """Shared-engine e2e: close_way инвалидирует граф — маршрут объезжает.

    Базово 1→6 через дешёвый way 3 (1→4): 5+10+10 = 25s.
    Закрытие way 3 → дешёвого выезда из 1 нет: 1→2→…→6 = 30s.
    """
    direct = await routing.calculate(
        from_lat=55.75000, from_lng=37.61700,
        to_lat=55.75100, to_lng=37.61900, mode="car",
    )
    assert direct.duration_s == pytest.approx(25.0)

    await admin.close_way(
        osm_way_id=1003, modes=["car"], reason="ремонт", user_id=_USER
    )
    try:
        detour = await routing.calculate(
            from_lat=55.75000, from_lng=37.61700,
            to_lat=55.75100, to_lng=37.61900, mode="car",
        )
        assert detour.duration_s == pytest.approx(30.0)
    finally:
        await admin.open_way(osm_way_id=1003)
        # open_way снимает оверлей; живые costs лечит следующее поколение —
        # тест сам возвращает их, чтобы не портить граф соседним тестам.
        _ = await execute_raw(
            "UPDATE geo_road_edges SET car_cost = 5, car_reverse_cost = 5"
            + " WHERE generation = $1 AND osm_way_id = 1003",
            [_GEN],
            using="geo",
        )
        routing._engine.invalidate()  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


async def test_only_turn_scoped_to_from_way(
    routing: GeoRoutingService,
) -> None:
    """``only_*`` вяжет (from_way → to_way): въезды с других way свободны.

    only_right_turn(from=way4, to=way5, via=5): приезд в 5 по way4 обязан
    выехать way5. Маршрут 2→6 (въезд по way5) рестрикции не подчиняется —
    прямые 20s; маршрут 4→6 (въезд по way4) объезжает.
    """
    _ = await execute_raw(
        """
        INSERT INTO geo_turn_restrictions
            (osm_relation_id, from_way, to_way, via_node, restriction,
             region, generation, created_at)
        VALUES (9901, 1004, 1005, 5, 'only_right_turn', 'test', $1, now())
        """,
        [_GEN],
        using="geo",
    )
    try:
        free = await routing.calculate(
            from_lat=55.75000, from_lng=37.61800,
            to_lat=55.75100, to_lng=37.61900, mode="car",
        )
        assert free.duration_s == pytest.approx(20.0)

        forced = await routing.calculate(
            from_lat=55.75100, from_lng=37.61700,
            to_lat=55.75100, to_lng=37.61900, mode="car",
        )
        assert 20.0 < forced.duration_s < 1e9
    finally:
        _ = await execute_raw(
            "DELETE FROM geo_turn_restrictions WHERE generation = $1",
            [_GEN],
            using="geo",
        )


async def test_u_turn_at_signal_vertex_not_forbidden(
    routing: GeoRoutingService,
) -> None:
    """Разворот по тому же ребру на special-вершине — без FORBIDDEN-штрафа.

    Светофор на узле 6 делает его гаджет-вершиной. Точка на ребре 5→6 у
    самой вершины 6: путь к 5 идёт разворотом по тому же ребру — если
    u-turn штрафовался FORBIDDEN, длительность улетит за 1e12.
    """
    _ = await execute_raw(
        """
        INSERT INTO geo_traffic_signals
            (osm_node_id, lat, lng, generation, created_at)
        VALUES (6, 55.75100, 37.61900, $1, now())
        """,
        [_GEN],
        using="geo",
    )
    try:
        route = await routing.calculate(
            from_lat=55.75099, from_lng=37.61890,
            to_lat=55.75100, to_lng=37.61800, mode="car",
        )
        assert route.duration_s < 60.0
    finally:
        _ = await execute_raw(
            "DELETE FROM geo_traffic_signals WHERE generation = $1",
            [_GEN],
            using="geo",
        )


async def test_path_legs_are_real_edges_only(
    routing: GeoRoutingService, engine: GeoRoutingEngine
) -> None:
    """Плечи пути — только настоящие рёбра: gadget-переходы отфильтрованы."""
    _ = await execute_raw(
        """
        INSERT INTO geo_barriers
            (osm_node_id, barrier, block_car, block_foot, block_bike,
             block_scooter, lat, lng, region, generation, created_at)
        VALUES (5, 'bollard', false, false, false, false,
                55.75100, 37.61800, 'test', $1, now())
        """,
        [_GEN],
        using="geo",
    )
    try:
        engine.invalidate()
        graph = await engine.graph("car", _GEN)
        # Маршрут пересекает узел 5 (барьер без блокировок — гаджет есть,
        # переходы нулевые): половина way3 + way4 + половина way6.
        start = await _car_point(routing, 55.75050, 37.61700)
        end = await _car_point(routing, 55.75100, 37.61850)
        path = await asyncio.to_thread(engine.path, graph, start, end)
        assert path is not None
        assert path.total_cost == pytest.approx(17.5)  # .5*5 + 10 + .5*10
        assert len(path.legs) == 3  # полу-плечи + полное ребро через гаджет
        for leg in path.legs:
            assert leg.edge_id > 0
            assert 0.0 <= leg.frac_from < leg.frac_to <= 1.0
        assert path.legs[0].frac_from == pytest.approx(0.5)
        assert path.legs[0].frac_to == 1.0
        assert path.legs[-1].frac_from == 0.0
        assert path.legs[-1].frac_to == pytest.approx(0.5)
        mid = path.legs[1]
        assert mid.frac_from == 0.0 and mid.frac_to == 1.0
    finally:
        _ = await execute_raw(
            "DELETE FROM geo_barriers WHERE generation = $1 AND osm_node_id = 5",
            [_GEN],
            using="geo",
        )
        engine.invalidate()


async def test_matrix_unreachable_cells_are_none(
    routing: GeoRoutingService,
) -> None:
    """Связанный snap, но несвязанные компоненты → None-ячейка, не мусор."""
    matrix = await routing.matrix(
        sources=[(55.75000, 37.61700), (55.75000, 37.62100)],
        targets=[(55.75000, 37.61700)],
        mode="car",
    )
    assert matrix.durations_s[0][0] == pytest.approx(0.0)
    assert matrix.durations_s[1][0] is None
    assert matrix.distances_m[1][0] is None


async def test_isochrone_excludes_disconnected_component(
    routing: GeoRoutingService,
) -> None:
    """Изохрона: только достижимые вершины cutoff'а; 9/10 не входят."""
    iso = await routing.isochrone(
        lat=55.75000, lng=37.61700, minutes=5, mode="car"
    )
    assert iso.reachable_vertices == 6  # узлы 1-6; изолированные 9,10 — нет
    assert iso.polygon is not None
    assert iso.polygon["type"] in ("Polygon", "MultiPolygon")

"""Дорожные графы Geo и Shop. Вершины и геометрия рёбер имеют один источник."""

from dataclasses import dataclass
from typing import Literal

from oxyde import atomic, execute_raw

from apps.geo.models.geo_road_edge import GeoRoadEdge
from apps.geo.models.geo_road_vertex import GeoRoadVertex
from core.types import SqlParameterValue

# Lower generations belong to the live importer. Only private seeds may be replaced.
SEED_FLOOR = 500_000_000

type Coordinates = dict[int, tuple[float, float]]


@dataclass(frozen=True, slots=True)
class Road:
    source: int
    target: int
    way: int
    car: float = 10
    foot: float = 90
    bike: float = 22
    scooter: float = 20
    oneway: bool = False
    length: float = 100
    highway: str = "residential"
    name: str = "тест"

    def row(self, nodes: Coordinates, *, region: str = "") -> dict[str, SqlParameterValue]:
        src_lat, src_lng = nodes[self.source]
        dst_lat, dst_lng = nodes[self.target]
        return {
            "source": self.source, "target": self.target,
            "src_lat": src_lat, "src_lng": src_lng,
            "dst_lat": dst_lat, "dst_lng": dst_lng,
            "length_m": self.length, "highway": self.highway, "name": self.name,
            "osm_way_id": self.way, "region": region, "oneway": int(self.oneway),
            "car_cost": self.car, "car_reverse_cost": -1 if self.oneway else self.car,
            "foot_cost": self.foot, "foot_reverse_cost": self.foot,
            "bike_cost": self.bike, "bike_reverse_cost": -1 if self.oneway else self.bike,
            "scooter_cost": self.scooter, "scooter_reverse_cost": -1 if self.oneway else self.scooter,
        }


async def seed_roads(generation: int, nodes: Coordinates, roads: list[Road]) -> None:
    """Перезапись только собственного поколения. Проверки до первого DELETE."""
    if generation < SEED_FLOOR or not roads:
        raise ValueError("expected a private generation and at least one road")
    if len({(road.way, road.source, road.target) for road in roads}) != len(roads):
        raise ValueError("duplicate road in generation")
    if {node for road in roads for node in (road.source, road.target)} - nodes.keys():
        raise ValueError("road endpoint has no coordinates")
    edges = [road.row(nodes) for road in roads]
    vertices = [(node, lat, lng, "") for node, (lat, lng) in nodes.items()]
    async with atomic(using="geo"):
        for table in (
            "geo_road_edges", "geo_road_vertices", "geo_turn_restrictions",
            "geo_barriers", "geo_traffic_signals",
        ):
            _ = await execute_raw(
                f"DELETE FROM {table} WHERE generation = $1", [generation], using="geo"
            )
        await GeoRoadVertex.insert_osm_batch(vertices, generation=generation, batch_size=len(vertices))
        await GeoRoadEdge.insert_osm_batch(edges, generation=generation, batch_size=len(edges))


async def seed_grid(generation: int, *, profile: Literal["matrix", "multimodal"]) -> None:
    """Сетка 2×3 с односторонней 2→3. Варианты для матриц и профилей движения."""
    nodes = {
        1: (55.750, 37.617), 2: (55.750, 37.618), 3: (55.750, 37.619),
        4: (55.751, 37.617), 5: (55.751, 37.618), 6: (55.751, 37.619),
    }
    matrix = profile == "matrix"
    offset = 1000 if matrix else 0
    roads = [
        Road(1, 2, offset + 1), Road(2, 3, offset + 2, oneway=True),
        Road(1, 4, offset + 3, car=5 if matrix else 10),
        Road(4, 5, offset + 4),
    ]
    if matrix:
        nodes.update({9: (55.750, 37.621), 10: (55.7505, 37.6215)})
        roads.append(Road(9, 10, 1009))
    else:
        nodes.update({7: (55.790, 37.617), 8: (55.790, 37.619)})
        roads.extend([
            Road(4, 5, 5, car=-1, foot=60, bike=45, scooter=40, highway="footway"),
            Road(7, 8, 9, car=12, foot=-1, bike=-1, scooter=-1, highway="motorway"),
        ])
    way = 1005 if matrix else 6
    roads.extend([Road(2, 5, way), Road(5, 6, way + 1), Road(6, 3, way + 2)])
    await seed_roads(generation, nodes, roads)

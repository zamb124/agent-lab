"""Ребро дорожного графа между соседними нодами OSM-way.

Таблица ``geo_road_edges`` (``__global_model__``). Имена ``source``/``target``/
``cost``/``reverse_cost`` — контракт графа: ``routing/builder`` читает их
напрямую при сборке CSR-представления. Стоимость хранится в секундах по профилям ``car``/``foot``/
``bike``/``scooter``; ``-1`` — проезд в направлении запрещён. Колонка
``geom`` — GENERATED ALWAYS ``ST_MakeLine`` из координат концов в миграции.
"""

from __future__ import annotations

from typing import ClassVar

from oxyde import Field as DbField
from oxyde import execute_raw

from apps.geo.models.sql_row import counts_by_region, insert_values_sql, sql_count
from core.models.platform_model import PlatformModel
from core.types import JsonObject, JsonValue, SqlParameterValue, require_json_object

_ROUTE_MODES = ("car", "foot", "bike", "scooter")


def _require_route_mode(mode: str) -> str:
    if mode not in _ROUTE_MODES:
        raise ValueError(f"unknown route mode {mode}")
    return mode


def _json_row(row: JsonValue) -> JsonObject:
    return require_json_object(row, "geo road edge")


_PASSABLE = """
    CASE $MODE
        WHEN 'car' THEN (car_cost > 0 OR car_reverse_cost > 0)
        WHEN 'foot' THEN (foot_cost > 0 OR foot_reverse_cost > 0)
        WHEN 'bike' THEN (bike_cost > 0 OR bike_reverse_cost > 0)
        WHEN 'scooter' THEN (scooter_cost > 0 OR scooter_reverse_cost > 0)
        ELSE FALSE
    END
"""

_PASSABLE_EDGE = """
    CASE $MODE
        WHEN 'car' THEN (e.car_cost > 0 OR e.car_reverse_cost > 0)
        WHEN 'foot' THEN (e.foot_cost > 0 OR e.foot_reverse_cost > 0)
        WHEN 'bike' THEN (e.bike_cost > 0 OR e.bike_reverse_cost > 0)
        WHEN 'scooter' THEN (e.scooter_cost > 0 OR e.scooter_reverse_cost > 0)
        ELSE FALSE
    END
"""


class GeoRoadEdge(PlatformModel):
    """Сегмент дороги поколения импорта."""

    __database_alias__: ClassVar[str | None] = "geo"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "geo_road_edges"

    geo_road_edge_id: int = DbField(db_pk=True)
    source: int = DbField(db_type="BIGINT")
    target: int = DbField(db_type="BIGINT")
    src_lat: float = DbField()
    src_lng: float = DbField()
    dst_lat: float = DbField()
    dst_lng: float = DbField()
    length_m: float = DbField()
    car_cost: float = DbField()
    car_reverse_cost: float = DbField()
    foot_cost: float = DbField()
    foot_reverse_cost: float = DbField()
    bike_cost: float = DbField(default=-1.0)
    bike_reverse_cost: float = DbField(default=-1.0)
    scooter_cost: float = DbField(default=-1.0)
    scooter_reverse_cost: float = DbField(default=-1.0)
    oneway: int = DbField(default=0)
    highway: str = DbField(default="", db_type="TEXT")
    name: str = DbField(default="", db_type="TEXT")
    osm_way_id: int = DbField(db_type="BIGINT")
    region: str = DbField(default="", max_length=64)
    generation: int = DbField(default=0)

    @classmethod
    async def delete_in_generation(cls, *, generation: int, osm_id: int) -> None:
        _ = await execute_raw(
            "DELETE FROM geo_road_edges WHERE generation = $1 AND osm_way_id = $2",
            [generation, osm_id],
            using="geo",
        )

    @classmethod
    async def close_modes_for_way(
        cls,
        *,
        generation: int,
        osm_way_id: int,
        modes: list[str],
    ) -> None:
        allowed = ("car", "foot", "bike", "scooter")
        if not modes or any(mode not in allowed for mode in modes):
            raise ValueError(f"unknown route mode in {modes}")
        selected = set(modes)
        _ = await execute_raw(
            """
            UPDATE geo_road_edges SET
                car_cost = CASE WHEN $3 THEN -1 ELSE car_cost END,
                car_reverse_cost = CASE WHEN $3 THEN -1 ELSE car_reverse_cost END,
                foot_cost = CASE WHEN $4 THEN -1 ELSE foot_cost END,
                foot_reverse_cost = CASE WHEN $4 THEN -1 ELSE foot_reverse_cost END,
                bike_cost = CASE WHEN $5 THEN -1 ELSE bike_cost END,
                bike_reverse_cost = CASE WHEN $5 THEN -1 ELSE bike_reverse_cost END,
                scooter_cost = CASE WHEN $6 THEN -1 ELSE scooter_cost END,
                scooter_reverse_cost = CASE WHEN $6 THEN -1 ELSE scooter_reverse_cost END
            WHERE generation = $1 AND osm_way_id = $2
            """,
            [
                generation,
                osm_way_id,
                "car" in selected,
                "foot" in selected,
                "bike" in selected,
                "scooter" in selected,
            ],
            using="geo",
        )

    @classmethod
    async def nearest_passable_ends_by_distance(
        cls, *, lng: float, lat: float, generation: int, mode: str
    ) -> JsonObject | None:
        """Ближайшее проходимое ребро: концы и дистанция. Нет ребра — None."""
        _ = _require_route_mode(mode)
        rows = await execute_raw(
            """
            SELECT source, target, src_lat, src_lng, dst_lat, dst_lng,
                   ST_Distance(
                       geom::geography,
                       ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography
                   ) AS dist_m
            FROM geo_road_edges
            WHERE generation = $3 AND """
            + _PASSABLE.replace("$MODE", "$4")
            + """
            ORDER BY geom <-> ST_SetSRID(ST_MakePoint($1, $2), 4326)
            LIMIT 1
            """,
            [lng, lat, generation, mode],
            using="geo",
        )
        if not rows:
            return None
        return _json_row(rows[0])

    @classmethod
    async def nearest_passable_edge_by_distance(
        cls, *, lng: float, lat: float, generation: int, mode: str
    ) -> JsonObject | None:
        """Ближайшее проходимое ребро, доля вдоль линии и стоимости режима."""
        _ = _require_route_mode(mode)
        rows = await execute_raw(
            """
            SELECT geo_road_edge_id AS edge_id, source, target, fraction, dist_m,
                   CASE $4
                       WHEN 'car' THEN car_cost
                       WHEN 'foot' THEN foot_cost
                       WHEN 'bike' THEN bike_cost
                       WHEN 'scooter' THEN scooter_cost
                   END AS cost,
                   CASE $4
                       WHEN 'car' THEN car_reverse_cost
                       WHEN 'foot' THEN foot_reverse_cost
                       WHEN 'bike' THEN bike_reverse_cost
                       WHEN 'scooter' THEN scooter_reverse_cost
                   END AS rcost,
                   ST_X(snap_pt) AS sx, ST_Y(snap_pt) AS sy,
                   ST_X(to_pt) - ST_X(snap_pt) AS tx,
                   ST_Y(to_pt) - ST_Y(snap_pt) AS ty
            FROM (
                SELECT e.geo_road_edge_id, e.source, e.target, e.geom,
                       e.car_cost, e.car_reverse_cost,
                       e.foot_cost, e.foot_reverse_cost,
                       e.bike_cost, e.bike_reverse_cost,
                       e.scooter_cost, e.scooter_reverse_cost,
                       ST_LineLocatePoint(e.geom, q.g) AS fraction,
                       ST_Distance(e.geom::geography, q.g::geography) AS dist_m,
                       ST_LineInterpolatePoint(e.geom,
                           GREATEST(ST_LineLocatePoint(e.geom, q.g) - 0.001, 0.0)
                       ) AS snap_pt,
                       ST_LineInterpolatePoint(e.geom,
                           LEAST(ST_LineLocatePoint(e.geom, q.g) + 0.001, 1.0)
                       ) AS to_pt
                FROM geo_road_edges e,
                     (SELECT ST_SetSRID(ST_MakePoint($1, $2), 4326) AS g) q
                WHERE e.generation = $3 AND """
            + _PASSABLE_EDGE.replace("$MODE", "$4")
            + """
                ORDER BY e.geom <-> q.g
                LIMIT 1
            ) s
            """,
            [lng, lat, generation, mode],
            using="geo",
        )
        if not rows:
            return None
        return _json_row(rows[0])

    @classmethod
    async def assemble_legs_by_ord_asc(
        cls,
        *,
        edge_ids: str,
        frac_from: str,
        frac_to: str,
        backward: str,
        generation: int,
    ) -> JsonObject:
        rows = await execute_raw(
            """
            WITH legs AS (
                SELECT l.ord, e.geom, e.length_m, l.frac_from, l.frac_to, l.backward
                FROM UNNEST(
                       string_to_array($1, ',')::bigint[],
                       string_to_array($2, ',')::float8[],
                       string_to_array($3, ',')::float8[],
                       string_to_array($4, ',')::bool[])
                     WITH ORDINALITY AS l(edge_id, frac_from, frac_to, backward, ord)
                JOIN geo_road_edges e ON e.geo_road_edge_id = l.edge_id AND e.generation = $5
            )
            SELECT COUNT(*) AS legs,
                   COALESCE(SUM(l.length_m * (l.frac_to - l.frac_from)), 0) AS distance_m,
                   ST_AsGeoJSON(
                       ST_LineMerge(ST_Collect(
                           CASE WHEN l.backward
                                THEN ST_Reverse(ST_LineSubstring(l.geom, l.frac_from, l.frac_to))
                                ELSE ST_LineSubstring(l.geom, l.frac_from, l.frac_to)
                           END ORDER BY l.ord
                       ))
                   )::text AS geometry
            FROM legs l
            """,
            [edge_ids, frac_from, frac_to, backward, generation],
            using="geo",
        )
        if len(rows) != 1:
            raise RuntimeError("route leg assembly returned no row")
        return _json_row(rows[0])

    @classmethod
    async def passable_arrays(
        cls, *, generation: int, mode: str
    ) -> dict[str, JsonValue]:
        """Массивы проходимых рёбер поколения для сборки графа режима."""
        _ = _require_route_mode(mode)
        rows = await execute_raw(
            """
            SELECT array_to_json(array_agg(geo_road_edge_id)) AS ids,
                   array_to_json(array_agg(source)) AS srcs,
                   array_to_json(array_agg(target)) AS dsts,
                   array_to_json(array_agg(osm_way_id)) AS ways,
                   array_to_json(array_agg(length_m)) AS lens,
                   array_to_json(array_agg(
                       CASE $2
                           WHEN 'car' THEN car_cost
                           WHEN 'foot' THEN foot_cost
                           WHEN 'bike' THEN bike_cost
                           WHEN 'scooter' THEN scooter_cost
                       END
                   )) AS costs,
                   array_to_json(array_agg(
                       CASE $2
                           WHEN 'car' THEN car_reverse_cost
                           WHEN 'foot' THEN foot_reverse_cost
                           WHEN 'bike' THEN bike_reverse_cost
                           WHEN 'scooter' THEN scooter_reverse_cost
                       END
                   )) AS rcosts
            FROM geo_road_edges
            WHERE generation = $1 AND """
            + _PASSABLE.replace("$MODE", "$2")
            + "",
            [generation, mode],
            using="geo",
        )
        if len(rows) != 1:
            raise RuntimeError("passable edge arrays returned no row")
        return _json_row(rows[0])

    @classmethod
    async def insert_osm_batch(
        cls,
        rows: list[dict[str, SqlParameterValue]],
        *,
        generation: int,
        batch_size: int,
    ) -> None:
        """Пакет рёбер. Повтор (generation, osm_way_id, source, target) пропускается."""
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if not rows:
            return
        cols = 21
        step = min(batch_size, 60_000 // cols)
        keys = (
            "source", "target", "src_lat", "src_lng", "dst_lat", "dst_lng",
            "length_m", "car_cost", "car_reverse_cost", "foot_cost",
            "foot_reverse_cost", "bike_cost", "bike_reverse_cost",
            "scooter_cost", "scooter_reverse_cost", "oneway", "highway",
            "name", "osm_way_id", "region",
        )
        for offset in range(0, len(rows), step):
            chunk = rows[offset : offset + step]
            params: list[SqlParameterValue] = []
            for row in chunk:
                params.extend([row[key] for key in keys])
                params.append(generation)
            _ = await execute_raw(
                "INSERT INTO geo_road_edges"
                + " (source, target, src_lat, src_lng, dst_lat, dst_lng,"
                + " length_m, car_cost, car_reverse_cost, foot_cost,"
                + " foot_reverse_cost, bike_cost, bike_reverse_cost,"
                + " scooter_cost, scooter_reverse_cost, oneway, highway, name,"
                + " osm_way_id, region, generation) VALUES "
                + insert_values_sql(len(chunk), cols)
                + " ON CONFLICT (generation, osm_way_id, source, target) DO NOTHING",
                params,
                using="geo",
            )

    @classmethod
    async def apply_override_masks(cls, generation: int) -> None:
        """Закрытые режимы из geo_edge_overrides получают стоимость -1."""
        _ = await execute_raw(
            """
            UPDATE geo_road_edges e SET
                car_cost = CASE WHEN COALESCE((o.cost_masks->>'car')::boolean, false)
                    THEN -1 ELSE e.car_cost END,
                car_reverse_cost = CASE WHEN COALESCE((o.cost_masks->>'car')::boolean, false)
                    THEN -1 ELSE e.car_reverse_cost END,
                foot_cost = CASE WHEN COALESCE((o.cost_masks->>'foot')::boolean, false)
                    THEN -1 ELSE e.foot_cost END,
                foot_reverse_cost = CASE WHEN COALESCE((o.cost_masks->>'foot')::boolean, false)
                    THEN -1 ELSE e.foot_reverse_cost END,
                bike_cost = CASE WHEN COALESCE((o.cost_masks->>'bike')::boolean, false)
                    THEN -1 ELSE e.bike_cost END,
                bike_reverse_cost = CASE WHEN COALESCE((o.cost_masks->>'bike')::boolean, false)
                    THEN -1 ELSE e.bike_reverse_cost END,
                scooter_cost = CASE WHEN COALESCE((o.cost_masks->>'scooter')::boolean, false)
                    THEN -1 ELSE e.scooter_cost END,
                scooter_reverse_cost = CASE
                    WHEN COALESCE((o.cost_masks->>'scooter')::boolean, false)
                    THEN -1 ELSE e.scooter_reverse_cost END
            FROM geo_edge_overrides o
            WHERE e.generation = $1 AND e.osm_way_id = o.osm_way_id
            """,
            [generation],
            using="geo",
        )

    @classmethod
    async def delete_suppressed(cls, generation: int) -> None:
        _ = await execute_raw(
            """
            DELETE FROM geo_road_edges x
            USING geo_suppressions s
            WHERE x.generation = $1 AND s.entity = 'edge' AND x.osm_way_id = s.osm_id
            """,
            [generation],
            using="geo",
        )

    @classmethod
    async def delete_generations_before(cls, generation: int) -> None:
        if generation < 1:
            raise ValueError("generation must be positive")
        _ = await execute_raw(
            "DELETE FROM geo_road_edges WHERE generation < $1 AND generation > 0",
            [generation],
            using="geo",
        )

    @classmethod
    async def count_by_region(cls, generation: int) -> dict[str, int]:
        rows = await execute_raw(
            "SELECT region, count(*)::bigint AS c FROM geo_road_edges"
            + " WHERE generation = $1 GROUP BY region",
            [generation],
            using="geo",
        )
        return counts_by_region(
            [require_json_object(row, "geo road edge") for row in rows], "geo road edge"
        )

    @classmethod
    async def count_live(cls, generation: int) -> int:
        rows = await execute_raw(
            "SELECT count(*)::bigint AS c FROM geo_road_edges WHERE generation IN (0, $1)",
            [generation],
            using="geo",
        )
        if not rows:
            raise RuntimeError("geo road edge count returned no row")
        return sql_count(require_json_object(rows[0], "geo road edge count"), "geo road edge")

    @classmethod
    async def features_in_bbox(
        cls,
        *,
        west: float,
        south: float,
        east: float,
        north: float,
        generation: int,
        limit: int,
    ) -> list[JsonObject]:
        if limit < 1:
            raise ValueError("limit must be positive")
        rows = await execute_raw(
            """
            SELECT geo_road_edge_id::text AS fid, ST_AsGeoJSON(geom) AS geojson,
                   osm_way_id, highway, name, oneway, length_m
            FROM geo_road_edges
            WHERE generation IN (0, $5)
              AND geom && ST_MakeEnvelope($1, $2, $3, $4, 4326)
            LIMIT $6
            """,
            [west, south, east, north, generation, limit],
            using="geo",
        )
        return [require_json_object(row, "road feature") for row in rows]

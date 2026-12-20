"""Запрет поворота из OSM-отношения ``type=restriction``.

Таблица ``geo_turn_restrictions`` (``__global_model__``). Строки хранят
сырые ссылки участников (from/to — way, via — node или way); резолв в
``geo_road_edge_id`` рёбер резолвит сам запрос роутинга джойном к ``geo_road_edges`` того же
поколения — так одна рестрикция покрывает все рёбра-сегменты way.
``via_lat``/``via_lng`` проставляет импортёр после заливки вершин, а
``geom geometry(Point,4326)`` — GENERATED ALWAYS из них в миграции, в
модели не объявлен. Рестрикции с ``via``-way (магистрали) резолва в
узел не имеют — хранятся для слоя и будущего резолва.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from oxyde import Field as DbField
from oxyde import execute_raw

from apps.geo.models.sql_row import counts_by_region, insert_values_sql, sql_count
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, SqlParameterValue, require_json_object
from core.utils.time import utcnow


class GeoTurnRestriction(PlatformModel):
    """Строка запрета поворота поколения импорта."""

    __database_alias__: ClassVar[str | None] = "geo"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "geo_turn_restrictions"

    geo_turn_restriction_id: int = DbField(db_pk=True)
    generation: int = DbField(default=0)
    region: str = DbField(default="", max_length=64)
    osm_relation_id: int = DbField(db_type="BIGINT")
    restriction: str = DbField(max_length=64)
    from_way: int = DbField(db_type="BIGINT")
    to_way: int = DbField(db_type="BIGINT")
    via_node: int | None = DbField(default=None)
    via_way: int | None = DbField(default=None)
    via_lat: float | None = DbField(default=None)
    via_lng: float | None = DbField(default=None)
    created_at: datetime = instant_field()

    @classmethod
    async def delete_in_generation(cls, *, generation: int, osm_id: int) -> None:
        _ = await execute_raw(
            "DELETE FROM geo_turn_restrictions WHERE generation = $1 AND osm_relation_id = $2",
            [generation, osm_id],
            using="geo",
        )

    @classmethod
    async def via_node_for_generation(cls, generation: int) -> list[JsonObject]:
        rows = await execute_raw(
            """
            SELECT from_way, to_way, via_node, restriction
            FROM geo_turn_restrictions
            WHERE generation = $1 AND via_node IS NOT NULL
            """,
            [generation],
            using="geo",
        )
        return [require_json_object(row, "geo turn restriction") for row in rows]

    @classmethod
    async def insert_osm_batch(
        cls,
        rows: list[dict[str, SqlParameterValue]],
        *,
        generation: int,
        batch_size: int,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if not rows:
            return
        cols = 9
        casts = ("", "", "", "", "::bigint", "::bigint", "", "", "")
        step = min(batch_size, 60_000 // cols)
        keys = (
            "osm_relation_id", "restriction", "from_way", "to_way",
            "via_node", "via_way", "region",
        )
        for offset in range(0, len(rows), step):
            chunk = rows[offset : offset + step]
            params: list[SqlParameterValue] = []
            created_at = utcnow()
            for row in chunk:
                params.extend([row[key] for key in keys])
                params.extend([generation, created_at])
            _ = await execute_raw(
                "INSERT INTO geo_turn_restrictions"
                + " (osm_relation_id, restriction, from_way, to_way, via_node,"
                + " via_way, region, generation, created_at) VALUES "
                + insert_values_sql(len(chunk), cols, casts)
                + " ON CONFLICT (osm_relation_id, generation) DO NOTHING",
                params,
                using="geo",
            )

    @classmethod
    async def fill_via_coordinates(cls, generation: int) -> None:
        """Координаты via-узла из вершин того же поколения."""
        _ = await execute_raw(
            """
            UPDATE geo_turn_restrictions r
            SET via_lat = v.lat, via_lng = v.lng
            FROM geo_road_vertices v
            WHERE r.generation = $1 AND v.generation = $1
              AND v.node_id = r.via_node
            """,
            [generation],
            using="geo",
        )

    @classmethod
    async def delete_suppressed(cls, generation: int) -> None:
        _ = await execute_raw(
            """
            DELETE FROM geo_turn_restrictions x
            USING geo_suppressions s
            WHERE x.generation = $1
              AND s.entity = 'restriction' AND x.osm_relation_id = s.osm_id
            """,
            [generation],
            using="geo",
        )

    @classmethod
    async def delete_generations_before(cls, generation: int) -> None:
        if generation < 1:
            raise ValueError("generation must be positive")
        _ = await execute_raw(
            "DELETE FROM geo_turn_restrictions WHERE generation < $1 AND generation > 0",
            [generation],
            using="geo",
        )

    @classmethod
    async def count_by_region(cls, generation: int) -> dict[str, int]:
        rows = await execute_raw(
            "SELECT region, count(*)::bigint AS c FROM geo_turn_restrictions"
            + " WHERE generation = $1 GROUP BY region",
            [generation],
            using="geo",
        )
        return counts_by_region(
            [require_json_object(row, "geo turn restriction") for row in rows],
            "geo turn restriction",
        )

    @classmethod
    async def count_live(cls, generation: int) -> int:
        rows = await execute_raw(
            "SELECT count(*)::bigint AS c FROM geo_turn_restrictions"
            + " WHERE generation IN (0, $1)",
            [generation],
            using="geo",
        )
        if not rows:
            raise RuntimeError("geo turn restriction count returned no row")
        return sql_count(
            require_json_object(rows[0], "geo turn restriction count"),
            "geo turn restriction",
        )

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
            SELECT geo_turn_restriction_id::text AS fid, ST_AsGeoJSON(geom) AS geojson,
                   restriction, osm_relation_id, from_way, to_way, via_node
            FROM geo_turn_restrictions
            WHERE generation IN (0, $5)
              AND geom && ST_MakeEnvelope($1, $2, $3, $4, 4326)
            LIMIT $6
            """,
            [west, south, east, north, generation, limit],
            using="geo",
        )
        return [require_json_object(row, "restriction feature") for row in rows]

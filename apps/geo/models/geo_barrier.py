"""Барьер на пути из OSM-ноды ``barrier=*``.

Таблица ``geo_barriers`` (``__global_model__``). Импортёр хранит сырой
тип барьера и выводит флаги ``block_<mode>`` из типа и access-тегов —
роутинг читает именно флаги, семантика OSM остаётся на границе импорта.
``geom geometry(Point,4326)`` — GENERATED ALWAYS из ``lat``/``lng`` в
миграции, в модели не объявлен.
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


class GeoBarrier(PlatformModel):
    """Строка барьера поколения импорта."""

    __database_alias__: ClassVar[str | None] = "geo"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "geo_barriers"

    geo_barrier_id: int = DbField(db_pk=True)
    generation: int = DbField(default=0)
    region: str = DbField(default="", max_length=64)
    osm_node_id: int = DbField(db_type="BIGINT")
    barrier: str = DbField(max_length=64)
    block_car: bool = DbField(default=False)
    block_foot: bool = DbField(default=False)
    block_bike: bool = DbField(default=False)
    block_scooter: bool = DbField(default=False)
    lat: float = DbField()
    lng: float = DbField()
    created_at: datetime = instant_field()

    @classmethod
    async def delete_in_generation(cls, *, generation: int, osm_id: int) -> None:
        _ = await execute_raw(
            "DELETE FROM geo_barriers WHERE generation = $1 AND osm_node_id = $2",
            [generation, osm_id],
            using="geo",
        )

    @classmethod
    async def blocking_node_ids(cls, *, generation: int, mode: str) -> set[int]:
        if mode not in ("car", "foot", "bike", "scooter"):
            raise ValueError(f"unknown route mode {mode}")
        rows = await execute_raw(
            """
            SELECT array_to_json(array_agg(osm_node_id)) AS ids
            FROM geo_barriers
            WHERE generation = $1 AND CASE $2
                WHEN 'car' THEN block_car
                WHEN 'foot' THEN block_foot
                WHEN 'bike' THEN block_bike
                WHEN 'scooter' THEN block_scooter
                ELSE FALSE
            END
            """,
            [generation, mode],
            using="geo",
        )
        if len(rows) != 1:
            raise RuntimeError("barrier node aggregate returned no row")
        raw = require_json_object(rows[0], "geo barriers")["ids"]
        if raw is None:
            return set()
        if not isinstance(raw, list):
            raise RuntimeError("barrier node aggregate must be a list")
        node_ids: set[int] = set()
        for item in raw:
            if isinstance(item, bool) or not isinstance(item, int):
                raise RuntimeError("barrier node id must be an int")
            node_ids.add(item)
        return node_ids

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
        cols = 11
        step = min(batch_size, 60_000 // cols)
        keys = (
            "osm_node_id", "barrier", "block_car", "block_foot", "block_bike",
            "block_scooter", "lat", "lng", "region",
        )
        for offset in range(0, len(rows), step):
            chunk = rows[offset : offset + step]
            params: list[SqlParameterValue] = []
            created_at = utcnow()
            for row in chunk:
                params.extend([row[key] for key in keys])
                params.extend([generation, created_at])
            _ = await execute_raw(
                "INSERT INTO geo_barriers"
                + " (osm_node_id, barrier, block_car, block_foot, block_bike,"
                + " block_scooter, lat, lng, region, generation, created_at) VALUES "
                + insert_values_sql(len(chunk), cols)
                + " ON CONFLICT (osm_node_id, generation) DO NOTHING",
                params,
                using="geo",
            )

    @classmethod
    async def delete_suppressed(cls, generation: int) -> None:
        _ = await execute_raw(
            """
            DELETE FROM geo_barriers x
            USING geo_suppressions s
            WHERE x.generation = $1 AND s.entity = 'barrier' AND x.osm_node_id = s.osm_id
            """,
            [generation],
            using="geo",
        )

    @classmethod
    async def delete_generations_before(cls, generation: int) -> None:
        if generation < 1:
            raise ValueError("generation must be positive")
        _ = await execute_raw(
            "DELETE FROM geo_barriers WHERE generation < $1 AND generation > 0",
            [generation],
            using="geo",
        )

    @classmethod
    async def count_by_region(cls, generation: int) -> dict[str, int]:
        rows = await execute_raw(
            "SELECT region, count(*)::bigint AS c FROM geo_barriers"
            + " WHERE generation = $1 GROUP BY region",
            [generation],
            using="geo",
        )
        return counts_by_region(
            [require_json_object(row, "geo barrier") for row in rows], "geo barrier"
        )

    @classmethod
    async def count_live(cls, generation: int) -> int:
        rows = await execute_raw(
            "SELECT count(*)::bigint AS c FROM geo_barriers WHERE generation IN (0, $1)",
            [generation],
            using="geo",
        )
        if not rows:
            raise RuntimeError("geo barrier count returned no row")
        return sql_count(require_json_object(rows[0], "geo barrier count"), "geo barrier")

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
            SELECT geo_barrier_id::text AS fid, ST_AsGeoJSON(geom) AS geojson,
                   barrier, osm_node_id, block_car, block_foot, block_bike, block_scooter
            FROM geo_barriers
            WHERE generation IN (0, $5)
              AND geom && ST_MakeEnvelope($1, $2, $3, $4, 4326)
            LIMIT $6
            """,
            [west, south, east, north, generation, limit],
            using="geo",
        )
        return [require_json_object(row, "barrier feature") for row in rows]

"""Вершина дорожного графа: OSM-нод, участвующий в way с ``highway``.

Таблица ``geo_road_vertices`` (``__global_model__``). PK суррогатный —
``node_id`` = id ноды OSM; уникальность ``(node_id, generation)`` позволяет
сосуществовать поколениям до свопа. ``source``/``target`` рёбер ссылаются
на ``node_id``. Колонка ``geom`` — GENERATED ALWAYS из ``(lng, lat)``.
"""

from __future__ import annotations

from typing import ClassVar

from oxyde import Field as DbField
from oxyde import execute_raw

from apps.geo.models.sql_row import counts_by_region, insert_values_sql
from core.models.platform_model import PlatformModel
from core.types import JsonObject, SqlParameterValue, require_json_object


class GeoRoadVertex(PlatformModel):
    """Вершина дорожного графа поколения импорта."""

    __database_alias__: ClassVar[str | None] = "geo"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "geo_road_vertices"

    geo_road_vertex_id: int = DbField(db_pk=True)
    node_id: int = DbField(db_type="BIGINT")
    lat: float = DbField()
    lng: float = DbField()
    region: str = DbField(default="", max_length=64)
    generation: int = DbField(default=0)

    @classmethod
    async def hull_for_nodes(cls, *, node_ids: str, generation: int) -> JsonObject:
        rows = await execute_raw(
            """
            SELECT COUNT(*) AS vertices,
                   CASE WHEN COUNT(*) >= 3
                        THEN ST_AsGeoJSON(ST_ConcaveHull(ST_Collect(v.geom), 0.85))::text
                        ELSE ST_AsGeoJSON(
                            (ST_Buffer(ST_Collect(v.geom)::geography, 50))::geometry
                        )::text
                   END AS polygon
            FROM geo_road_vertices v
            WHERE v.generation = $2
              AND v.node_id = ANY(string_to_array($1, ',')::bigint[])
            """,
            [node_ids, generation],
            using="geo",
        )
        if len(rows) != 1:
            raise RuntimeError("isochrone hull returned no row")
        return require_json_object(rows[0], "geo road vertices")

    @classmethod
    async def insert_osm_batch(
        cls,
        vertices: list[tuple[int, float, float, str]],
        *,
        generation: int,
        batch_size: int,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if not vertices:
            return
        cols = 5
        step = min(batch_size, 60_000 // cols)
        for offset in range(0, len(vertices), step):
            chunk = vertices[offset : offset + step]
            params: list[SqlParameterValue] = []
            for node_id, lat, lng, region in chunk:
                params.extend([node_id, lat, lng, region, generation])
            _ = await execute_raw(
                "INSERT INTO geo_road_vertices (node_id, lat, lng, region, generation)"
                + " VALUES "
                + insert_values_sql(len(chunk), cols)
                + " ON CONFLICT (node_id, generation) DO NOTHING",
                params,
                using="geo",
            )

    @classmethod
    async def delete_generations_before(cls, generation: int) -> None:
        if generation < 1:
            raise ValueError("generation must be positive")
        _ = await execute_raw(
            "DELETE FROM geo_road_vertices WHERE generation < $1 AND generation > 0",
            [generation],
            using="geo",
        )

    @classmethod
    async def count_by_region(cls, generation: int) -> dict[str, int]:
        rows = await execute_raw(
            "SELECT region, count(*)::bigint AS c FROM geo_road_vertices"
            + " WHERE generation = $1 GROUP BY region",
            [generation],
            using="geo",
        )
        return counts_by_region(
            [require_json_object(row, "geo road vertex") for row in rows],
            "geo road vertex",
        )

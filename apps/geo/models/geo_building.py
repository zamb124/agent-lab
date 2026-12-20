"""Здание — evergreen-контур с кадастровым номером (НСПД и др.).

Здания не зависят от OSM-поколений: контур приходит из НСПД/Росреестра и
обновляется in-place, поэтому поколения у таблицы нет. ``geom``
(GENERATED из ``geojson``) — каноническая пространственная колонка;
``geojson`` хранится текстом, как ``zone`` у зон доставки. Ключ —
``cadastral_number`` (уникален).
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import execute_raw

from apps.geo.models.sql_row import sql_count
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow


class GeoBuilding(PlatformModel):
    """Контур здания; ключ — cadastral_number."""

    __database_alias__: ClassVar[str | None] = "geo"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "geo_buildings"

    geo_building_id: int | None = DbField(default=None, db_pk=True)
    cadastral_number: str = DbField(max_length=32, unique=True)
    address: str = DbField(default="", db_type="TEXT")
    lat: float = DbField()
    lng: float = DbField()
    geojson: str = DbField(default="", db_type="TEXT")
    region: str = DbField(default="", db_index=True, max_length=64)
    source: str = DbField(default="", db_type="TEXT")
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()

    @classmethod
    async def by_cadastral_number(cls, *, cadastral_number: str) -> Self | None:
        """Здание по кадастровому номеру."""
        return (
            await cls.objects.filter(cadastral_number=cadastral_number).first()
        )

    @classmethod
    async def count_for_region(cls, region: str) -> int:
        """Число зданий региона (для geo_stats)."""
        return await cls.objects.filter(region=region).count()

    @classmethod
    async def upsert_by_cadastral_number(cls, item: Self) -> Self:
        """Merge по cadastral_number."""
        existing = await cls.by_cadastral_number(
            cadastral_number=item.cadastral_number
        )
        if existing is None:
            now = utcnow()
            item.created_at = now
            item.updated_at = now
            return await cls.objects.create(instance=item)
        existing.address = item.address
        existing.lat = item.lat
        existing.lng = item.lng
        existing.geojson = item.geojson
        existing.region = item.region
        existing.source = item.source
        existing.updated_at = utcnow()
        _ = await existing.save()
        return existing

    @classmethod
    async def count_source_in_region(cls, *, source: str, region: str) -> int:
        if source == "":
            raise ValueError("source is required")
        rows = await execute_raw(
            "SELECT count(*)::bigint AS c FROM geo_buildings"
            + " WHERE source = $1 AND region = $2",
            [source, region],
            using="geo",
        )
        if not rows:
            raise RuntimeError("geo building count returned no row")
        return sql_count(require_json_object(rows[0], "geo building count"), "geo building")

    @classmethod
    async def count_rows(cls) -> int:
        rows = await execute_raw(
            "SELECT count(*)::bigint AS c FROM geo_buildings",
            [],
            using="geo",
        )
        if not rows:
            raise RuntimeError("geo building count returned no row")
        return sql_count(require_json_object(rows[0], "geo building count"), "geo building")

    @classmethod
    async def features_in_bbox(
        cls,
        *,
        west: float,
        south: float,
        east: float,
        north: float,
        limit: int,
    ) -> list[JsonObject]:
        if limit < 1:
            raise ValueError("limit must be positive")
        rows = await execute_raw(
            """
            SELECT geo_building_id::text AS fid, ST_AsGeoJSON(geom) AS geojson,
                   cadastral_number, address, source
            FROM geo_buildings
            WHERE geom && ST_MakeEnvelope($1, $2, $3, $4, 4326)
            LIMIT $5
            """,
            [west, south, east, north, limit],
            using="geo",
        )
        return [require_json_object(row, "building feature") for row in rows]

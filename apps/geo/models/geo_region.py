"""Регион покрытия геоданных: город, область или произвольный bbox.

Таблица ``geo_regions`` (``__global_model__``). Регион — единица
управления покрытием: «добавить город» — новая строка со своим bbox и
экстрактами; импорт помечает строки данных её ``name``. Полигон ``geom``
— GENERATED ALWAYS ``ST_MakeEnvelope`` в миграции, в модели не объявлен.
"""

from __future__ import annotations

import json
from datetime import datetime
from enum import StrEnum
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import execute_raw

from apps.geo.models.sql_row import sql_count
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow


class GeoRegionKind(StrEnum):
    """Тип региона покрытия."""

    CITY = "city"
    REGION = "region"
    CUSTOM = "custom"


class GeoRegion(PlatformModel):
    """Строка реестра покрытия: bbox, экстракты, флаг активности."""

    __database_alias__: ClassVar[str | None] = "geo"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "geo_regions"

    geo_region_id: int | None = DbField(default=None, db_pk=True)
    name: str = DbField(max_length=64, unique=True)
    title: str = DbField(default="", max_length=255)
    kind: GeoRegionKind = DbField(default=GeoRegionKind.CUSTOM, max_length=32)
    bbox_south: float = DbField()
    bbox_west: float = DbField()
    bbox_north: float = DbField()
    bbox_east: float = DbField()
    extract_urls: list[str] = DbField(default_factory=list, db_type="JSONB")
    replication_url: str = DbField(default="", db_type="TEXT")
    enabled: bool = DbField(default=True)
    last_imported_at: datetime | None = instant_field(default=None)
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()

    def bbox_tuple(self) -> tuple[float, float, float, float]:
        """``(lat_min, lng_min, lat_max, lng_max)`` — формат ``coverage_bbox``."""
        return (self.bbox_south, self.bbox_west, self.bbox_north, self.bbox_east)

    @classmethod
    async def create(
        cls,
        *,
        name: str,
        title: str,
        kind: GeoRegionKind,
        bbox_south: float,
        bbox_west: float,
        bbox_north: float,
        bbox_east: float,
        extract_urls: list[str],
        replication_url: str,
        enabled: bool,
    ) -> Self:
        now = utcnow()
        region = cls(
            name=name,
            title=title,
            kind=kind,
            bbox_south=bbox_south,
            bbox_west=bbox_west,
            bbox_north=bbox_north,
            bbox_east=bbox_east,
            extract_urls=extract_urls,
            replication_url=replication_url,
            enabled=enabled,
            created_at=now,
            updated_at=now,
        )
        return await cls.objects.create(instance=region)

    @classmethod
    async def by_name(cls, name: str) -> Self | None:
        """Регион по slug-имени; ``None`` при отсутствии."""
        return await cls.objects.filter(name=name).first()

    @classmethod
    async def list_all_by_name_asc(cls) -> list[Self]:
        """Все регионы по имени."""
        return await cls.objects.order_by("name").all()

    @classmethod
    async def list_enabled_by_name_asc(cls) -> list[Self]:
        """Активные регионы — участники синхронизации."""
        return await cls.objects.filter(enabled=True).order_by("name").all()

    @classmethod
    async def delete_by_pk(cls, region_id: int) -> bool:
        """Удаление по int-PK; ``True`` — строка существовала."""
        deleted = await cls.objects.filter(geo_region_id=region_id).delete()
        return deleted > 0

    @classmethod
    async def insert_once(cls, instance: Self) -> bool:
        """Вставка при отсутствии по ``name``; ``True`` — строка создана."""
        rows = await execute_raw(
            """
            INSERT INTO geo_regions
                (name, title, kind, bbox_south, bbox_west, bbox_north,
                 bbox_east, extract_urls, replication_url, enabled,
                 created_at, updated_at)
            VALUES ($1, $2, $3::geo_region_kind_enum, $4, $5, $6, $7,
                    $8::jsonb, $9, $10, $11, $11)
            ON CONFLICT (name) DO NOTHING
            RETURNING geo_region_id
            """,
            [
                instance.name,
                instance.title,
                instance.kind.value,
                instance.bbox_south,
                instance.bbox_west,
                instance.bbox_north,
                instance.bbox_east,
                json.dumps(instance.extract_urls),
                instance.replication_url,
                instance.enabled,
                utcnow(),
            ],
            using="geo",
        )
        return len(rows) > 0

    @classmethod
    async def mark_imported(cls, names: list[str]) -> None:
        """``last_imported_at`` регионам прошедшего импорта."""
        if not names:
            return
        now = utcnow()
        _ = await cls.objects.filter(name__in=names).update(
            last_imported_at=now, updated_at=now
        )

    @classmethod
    async def count_rows(cls) -> int:
        rows = await execute_raw(
            "SELECT count(*)::bigint AS c FROM geo_regions",
            [],
            using="geo",
        )
        if not rows:
            raise RuntimeError("geo region count returned no row")
        return sql_count(require_json_object(rows[0], "geo region count"), "geo region")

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
            SELECT name AS fid, ST_AsGeoJSON(geom) AS geojson,
                   name, title, kind, enabled
            FROM geo_regions
            WHERE geom && ST_MakeEnvelope($1, $2, $3, $4, 4326)
            LIMIT $5
            """,
            [west, south, east, north, limit],
            using="geo",
        )
        return [require_json_object(row, "region feature") for row in rows]

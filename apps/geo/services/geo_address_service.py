"""Адресные запросы к PostGIS-справочнику.

Общий фильтр всех запросов — поколение ``geo_import_state.current_generation``:
данные видны только после атомарного свопа импортёра. Пространственные
пространственные предикаты читает ``GeoAddress``; ``geom`` живёт в DDL миграции.
"""

from __future__ import annotations

from apps.geo.config import GeoSettings
from apps.geo.models.api import GeoAddressHit, GeoAddressListResponse
from apps.geo.models.geo_address import GeoAddress
from apps.geo.models.geo_import_state import GeoImportState
from core.types import JsonObject


def _hits(rows: list[JsonObject]) -> list[GeoAddressHit]:
    """Строки справочника → доменные модели; колонки SELECT = полям модели."""
    return [GeoAddressHit.model_validate(row) for row in rows]


class GeoAddressService:
    """Точечные адресные запросы: в зоне, подсказки, ближайшие."""

    def __init__(self, settings: GeoSettings) -> None:
        self._settings: GeoSettings = settings

    async def addresses_in_zone_by_name_asc(
        self,
        *,
        zone_geojson: str,
        query: str | None,
        limit: int,
        offset: int,
    ) -> GeoAddressListResponse:
        """Адреса внутри полигона.

        ``ST_Covers`` — адрес ровно на границе зоны считается внутри
        (бизнес-семантика «мы туда возим»). Возвращает страницу и точный
        total — директору нужен реальный счётчик.

        Nullable-параметры не биндятся — баг oxyde-core prepared
        statement (NULL↔non-NULL сдвигает биндинги); фильтр по запросу
        собирается отдельной SQL-веткой.
        """
        generation = await GeoImportState.active_generation()
        rows, total = await GeoAddress.page_in_zone_by_display_name_asc(
            generation=generation,
            zone_geojson=zone_geojson,
            query=query,
            limit=limit,
            offset=offset,
        )
        return GeoAddressListResponse(items=_hits(rows), total=total)

    async def suggest_by_score_desc(
        self,
        *,
        query: str,
        zone_geojson: str | None,
        lat: float | None,
        lng: float | None,
        limit: int,
    ) -> list[GeoAddressHit]:
        """Автокомплит: префикс → триграм-сходство → близость к точке.

        Nullable-параметры не биндятся — баг oxyde-core prepared
        statement (NULL↔non-NULL сдвигает биндинги → «invalid GeoJSON
        representation» на проде); опциональные фильтры — отдельные
        SQL-ветки.
        """
        generation = await GeoImportState.active_generation()
        rows = await GeoAddress.suggest_by_score_desc(
            generation=generation,
            query=query,
            zone_geojson=zone_geojson,
            lat=lat,
            lng=lng,
            limit=limit,
        )
        return _hits(rows)

    async def nearest_by_distance(
        self, *, lat: float, lng: float, limit: int
    ) -> list[GeoAddressHit]:
        """Ближайшие адреса к точке (GiST KNN по ``geom <->``)."""
        generation = await GeoImportState.active_generation()
        rows = await GeoAddress.nearest_by_distance(
            generation=generation,
            lat=lat,
            lng=lng,
            limit=limit,
        )
        return _hits(rows)

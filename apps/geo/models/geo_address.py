"""Адресный объект OSM: узел или центроид way с ``addr:housenumber``.

Таблица ``geo_addresses`` — платформенный справочник (``__global_model__``).
Колонка ``geom geometry(Point,4326)`` — GENERATED ALWAYS из ``(lng, lat)``
в миграции, в модели не объявлена: читают её только SQL-запросы
``GeoAddressService``.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, NamedTuple, Self, TypedDict

from oxyde import Field as DbField
from oxyde import execute_raw

from apps.geo.models.sql_row import (
    counts_by_region,
    insert_values_sql,
    sql_count,
    sql_int,
    sql_str,
)
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, JsonValue, SqlParameterValue, require_json_object
from core.utils.time import utcnow


class GeoAddressMatchSqlRow(TypedDict):
    """Проекция ``geo_addresses`` для матча внешних источников."""

    osm_type: str
    osm_id: int
    display_name: str
    city: str
    street: str
    housenumber: str


def _geo_address_match_sql_row(raw: JsonObject) -> GeoAddressMatchSqlRow:
    return {
        "osm_type": sql_str(raw, "osm_type"),
        "osm_id": sql_int(raw, "osm_id"),
        "display_name": sql_str(raw, "display_name"),
        "city": sql_str(raw, "city"),
        "street": sql_str(raw, "street"),
        "housenumber": sql_str(raw, "housenumber"),
    }


class GeoAddressMatchRow(NamedTuple):
    """Проекция адреса для матча внешних источников — только поля матча.

    ORM-строка весит ~KB на полный набор колонок; на сотнях тысяч
    кандидатов региона проекция держит by_num в десятках MiB.
    """

    osm_type: str
    osm_id: int
    display_name: str
    city: str
    street: str
    housenumber: str


def _json_row(row: JsonValue) -> JsonObject:
    return require_json_object(row, "geo address")


def _count(row: JsonValue, label: str) -> int:
    total = require_json_object(row, label)["total"]
    if isinstance(total, bool) or not isinstance(total, int):
        raise RuntimeError(f"{label} total must be an int")
    return total


class GeoAddress(PlatformModel):
    """Строка адресного справочника поколения импорта."""

    __database_alias__: ClassVar[str | None] = "geo"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "geo_addresses"

    geo_address_id: int = DbField(db_pk=True)
    osm_type: str = DbField(max_length=16)
    osm_id: int = DbField(db_type="BIGINT")
    display_name: str = DbField(db_type="TEXT")
    city: str = DbField(default="", db_type="TEXT")
    street: str = DbField(default="", db_type="TEXT")
    housenumber: str = DbField(default="", db_type="TEXT")
    postcode: str = DbField(default="", db_type="TEXT")
    lat: float = DbField()
    lng: float = DbField()
    region: str = DbField(default="", max_length=64)
    generation: int = DbField(default=0)
    source: str = DbField(default="osm", max_length=32)
    gar_guid: str = DbField(default="", max_length=36)
    canonical_name: str = DbField(default="", db_type="TEXT")
    cadastral_number: str = DbField(default="", max_length=32)
    created_at: datetime = instant_field()

    @classmethod
    async def update_live_columns(cls, row_id: int, values: dict[str, SqlParameterValue]) -> None:
        """UPDATE живой строки. Ключи вне колонок адреса — ValueError."""
        columns = (
            "display_name",
            "city",
            "street",
            "housenumber",
            "postcode",
            "lat",
            "lng",
            "region",
        )
        unknown = set(values) - set(columns)
        if unknown:
            raise ValueError(f"unknown geo address columns: {sorted(unknown)}")
        if not values:
            raise ValueError("geo address update is empty")
        params: list[SqlParameterValue] = [row_id]
        assignments: list[str] = []
        for column in columns:
            if column not in values:
                continue
            params.append(values[column])
            assignments.append(f"{column} = ${len(params)}")
        _ = await execute_raw(
            "UPDATE geo_addresses SET " + ", ".join(assignments) + " WHERE geo_address_id = $1",
            params,
            using="geo",
        )

    @classmethod
    async def id_in_generations(cls, *, osm_type: str, osm_id: int, generation: int) -> int | None:
        rows: list[JsonObject] = await execute_raw(
            """
            SELECT geo_address_id FROM geo_addresses
            WHERE osm_type = $1 AND osm_id = $2 AND generation IN (0, $3)
            """,
            [osm_type, osm_id, generation],
            using="geo",
        )
        if not rows:
            return None
        return sql_int(rows[0], "geo_address_id")

    @classmethod
    async def insert_osm_row(
        cls,
        *,
        osm_type: str,
        osm_id: int,
        display_name: str,
        city: str,
        street: str,
        housenumber: str,
        postcode: str,
        lat: float,
        lng: float,
        region: str,
        generation: int,
        created_at: datetime,
    ) -> int:
        rows: list[JsonObject] = await execute_raw(
            """
            INSERT INTO geo_addresses
                (osm_type, osm_id, display_name, city, street, housenumber,
                 postcode, lat, lng, region, generation, source, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, 'osm', $12)
            RETURNING geo_address_id
            """,
            [
                osm_type,
                osm_id,
                display_name,
                city,
                street,
                housenumber,
                postcode,
                lat,
                lng,
                region,
                generation,
                created_at,
            ],
            using="geo",
        )
        if len(rows) != 1:
            raise RuntimeError("geo address insert did not return geo_address_id")
        return sql_int(rows[0], "geo_address_id")

    @classmethod
    async def page_in_zone_by_display_name_asc(
        cls,
        *,
        generation: int,
        zone_geojson: str,
        query: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[JsonObject], int]:
        """Адреса внутри полигона, ORDER BY display_name ASC."""
        clauses = [
            "generation IN (0, $1)",
            "ST_Covers(ST_GeomFromGeoJSON($2), geom)",
        ]
        params: list[SqlParameterValue] = [generation, zone_geojson]
        if query is not None:
            params.append(query)
            clauses.append(
                f"(display_name % ${len(params)} OR display_name ILIKE ${len(params)} || '%')"
            )
        where = " AND ".join(clauses)
        page_idx = len(params) + 1
        rows = await execute_raw(
            """
            SELECT geo_address_id, osm_type, osm_id, display_name, city, street, housenumber,
                   postcode, lat, lng
            FROM geo_addresses
            WHERE """
            + where
            + f" ORDER BY display_name LIMIT ${page_idx} OFFSET ${page_idx + 1}",
            [*params, limit, offset],
            using="geo",
        )
        count_rows = await execute_raw(
            "SELECT COUNT(*) AS total FROM geo_addresses WHERE " + where,
            params,
            using="geo",
        )
        if len(count_rows) != 1:
            raise RuntimeError("geo address zone page count returned no row")
        return [_json_row(row) for row in rows], _count(
            require_json_object(count_rows[0], "geo address zone page"),
            "geo address zone page",
        )

    @classmethod
    async def suggest_by_score_desc(
        cls,
        *,
        generation: int,
        query: str,
        zone_geojson: str | None,
        lat: float | None,
        lng: float | None,
        limit: int,
    ) -> list[JsonObject]:
        """Подсказки, ORDER BY префикс, similarity, расстояние, display_name."""
        clauses = ["generation IN (0, $1)"]
        params: list[SqlParameterValue] = [generation]
        if zone_geojson is not None:
            params.append(zone_geojson)
            clauses.append(f"ST_Covers(ST_GeomFromGeoJSON(${len(params)}), geom)")
        params.append(query)
        query_idx = len(params)
        clauses.append(
            f"(display_name ILIKE ${query_idx} || '%' OR display_name % ${query_idx})"
        )
        order = (
            f"(display_name ILIKE ${query_idx} || '%') DESC, "
            + f"similarity(display_name, ${query_idx}) DESC"
        )
        if lat is not None and lng is not None:
            params.extend([lat, lng])
            lat_idx = len(params) - 1
            order += (
                f", geom <-> ST_SetSRID(ST_MakePoint(${lat_idx + 1}, ${lat_idx}), 4326)"
            )
        order += ", display_name"
        params.append(limit)
        rows = await execute_raw(
            """
            SELECT geo_address_id, osm_type, osm_id, display_name, city, street, housenumber,
                   postcode, lat, lng
            FROM geo_addresses
            WHERE """
            + " AND ".join(clauses)
            + f" ORDER BY {order} LIMIT ${len(params)}",
            params,
            using="geo",
        )
        return [_json_row(row) for row in rows]

    @classmethod
    async def nearest_by_distance(
        cls, *, generation: int, lat: float, lng: float, limit: int
    ) -> list[JsonObject]:
        """Ближайшие адреса, ORDER BY расстояние по geom."""
        rows = await execute_raw(
            """
            SELECT geo_address_id, osm_type, osm_id, display_name, city, street, housenumber,
                   postcode, lat, lng,
                   ST_Distance(
                       geom::geography,
                       ST_SetSRID(ST_MakePoint($2, $3), 4326)::geography
                   ) AS distance_m
            FROM geo_addresses
            WHERE generation IN (0, $1)
            ORDER BY geom <-> ST_SetSRID(ST_MakePoint($2, $3), 4326)
            LIMIT $4
            """,
            [generation, lng, lat, limit],
            using="geo",
        )
        return [_json_row(row) for row in rows]

    @classmethod
    async def insert_manual(
        cls,
        *,
        display_name: str,
        city: str,
        street: str,
        housenumber: str,
        postcode: str,
        lat: float,
        lng: float,
        region: str,
        created_at: datetime,
    ) -> tuple[int, int]:
        rows = await execute_raw(
            """
            INSERT INTO geo_addresses
                (osm_type, osm_id, display_name, city, street, housenumber,
                 postcode, lat, lng, region, generation, source, created_at)
            VALUES ('manual', -nextval('geo_manual_id_seq'), $1, $2, $3, $4,
                    $5, $6, $7, $8, 0, 'manual', $9)
            RETURNING geo_address_id, osm_id
            """,
            [display_name, city, street, housenumber, postcode, lat, lng, region, created_at],
            using="geo",
        )
        if len(rows) != 1:
            raise RuntimeError("manual geo address insert did not return a row")
        parsed = _json_row(rows[0])
        return sql_int(parsed, "geo_address_id"), sql_int(parsed, "osm_id")

    @classmethod
    async def delete_by_row_id(cls, row_id: int) -> None:
        _ = await execute_raw(
            "DELETE FROM geo_addresses WHERE geo_address_id = $1",
            [row_id],
            using="geo",
        )

    @classmethod
    async def live_for_object(
        cls, *, osm_type: str, osm_id: int, generation: int
    ) -> JsonObject | None:
        rows = await execute_raw(
            """
            SELECT geo_address_id, osm_type, osm_id, display_name, city, street,
                   housenumber, postcode, lat, lng, region, generation,
                   gar_guid, canonical_name, cadastral_number
            FROM geo_addresses
            WHERE osm_type = $1 AND osm_id = $2 AND generation IN (0, $3)
            """,
            [osm_type, osm_id, generation],
            using="geo",
        )
        if not rows:
            return None
        return _json_row(rows[0])

    @classmethod
    async def count_manual_in_region(cls, region: str) -> int:
        rows = await execute_raw(
            "SELECT count(*)::bigint AS total FROM geo_addresses"
            + " WHERE generation = 0 AND source = 'manual' AND region = $1",
            [region],
            using="geo",
        )
        if len(rows) != 1:
            raise RuntimeError("manual geo addresses count returned no row")
        return _count(require_json_object(rows[0], "manual geo addresses"), "manual geo addresses")

    @classmethod
    async def list_for_enrich_match(
        cls, *, region: str, generation: int
    ) -> list[GeoAddressMatchRow]:
        """Кандидаты матча внешних источников: все адреса региона живых поколений."""
        rows = await execute_raw(
            """
            SELECT osm_type, osm_id, display_name, city, street, housenumber
            FROM geo_addresses
            WHERE region = $1 AND generation IN (0, $2)
            """,
            [region, generation],
            using="geo",
        )
        return [
            GeoAddressMatchRow(
                osm_type=parsed["osm_type"],
                osm_id=parsed["osm_id"],
                display_name=parsed["display_name"],
                city=parsed["city"],
                street=parsed["street"],
                housenumber=parsed["housenumber"],
            )
            for parsed in (
                _geo_address_match_sql_row(require_json_object(row, "geo_addresses"))
                for row in rows
            )
        ]

    @classmethod
    async def upsert_by_gar_object_id(
        cls,
        *,
        gar_object_id: int,
        display_name: str,
        street: str,
        housenumber: str,
        lat: float,
        lng: float,
        region: str,
        gar_guid: str,
        cadastral_number: str,
        created_at: datetime,
    ) -> Self:
        """Gen-0 адрес ``source='gar'`` по OBJECTID ГАР: вставка или merge точки, имён и кадастра."""
        rows: list[JsonObject] = await execute_raw(
            """
            INSERT INTO geo_addresses
                (osm_type, osm_id, display_name, city, street, housenumber,
                 postcode, lat, lng, region, generation, source, gar_guid,
                 canonical_name, cadastral_number, created_at)
            VALUES ('gar', $1, $2, '', $3, $4,
                    '', $5, $6, $7, 0, 'gar', $8, $2, $9, $10)
            ON CONFLICT (osm_type, osm_id, generation) DO UPDATE
            SET display_name = EXCLUDED.display_name,
                street = EXCLUDED.street,
                housenumber = EXCLUDED.housenumber,
                lat = EXCLUDED.lat,
                lng = EXCLUDED.lng,
                gar_guid = EXCLUDED.gar_guid,
                canonical_name = EXCLUDED.canonical_name,
                cadastral_number = EXCLUDED.cadastral_number
            RETURNING geo_address_id, osm_type, osm_id, display_name, city, street, housenumber, postcode,
                      lat, lng, region, generation, source, gar_guid, canonical_name,
                      cadastral_number, created_at
            """,
            [
                gar_object_id,
                display_name,
                street,
                housenumber,
                lat,
                lng,
                region,
                gar_guid,
                cadastral_number,
                created_at,
            ],
            using="geo",
        )
        if len(rows) != 1:
            raise RuntimeError(f"geo_addresses upsert gar {gar_object_id}: expected one row, got {len(rows)}")
        return cls.model_validate(rows[0])

    @classmethod
    async def clear_stale_gar_attrs(cls, *, generation: int) -> int:
        """Очистка ``gar_guid``/``canonical_name`` у объектов, которых нет
        среди активных домов ГАР (выведены из ФИАС или никогда не были)."""
        rows = await execute_raw(
            """
            UPDATE geo_addresses
            SET gar_guid = '', canonical_name = ''
            WHERE gar_guid <> '' AND generation IN (0, $1)
              AND gar_guid NOT IN (
                  SELECT guid FROM geo_gar_houses
                  WHERE active AND guid <> ''
              )
            RETURNING geo_address_id
            """,
            [generation],
            using="geo",
        )
        return len(rows)

    @classmethod
    async def bulk_set_gar_attrs(
        cls,
        rows: list[tuple[str, int, str, str]],
        *,
        generation: int,
        chunk_size: int = 5000,
    ) -> int:
        """Простановка ``gar_guid``/``canonical_name`` на живых строках.

        Запись сразу и в enrich-таблицу, и в живые колонки — как у оверлеев
        админа: эффект виден до следующего импорта, своп поколения значения
        перенакатает из ``geo_address_enrich``. Полей админа касаться нельзя.
        Повторные ключи объекта внутри чанка дедупятся — последний матч
        побеждает детерминированно.
        """
        if not rows:
            return 0
        written = 0
        cols = 4
        for offset in range(0, len(rows), chunk_size):
            deduped = {
                (row[0], row[1]): row for row in rows[offset : offset + chunk_size]
            }
            values = ",".join(
                "(" + ",".join(f"${j * cols + k}" for k in range(1, cols + 1)) + ")"
                for j in range(len(deduped))
            )
            params: list[SqlParameterValue] = []
            for row in deduped.values():
                params.extend([row[0], row[1], row[2], row[3]])
            params.append(generation)
            _ = await execute_raw(
                f"""
                UPDATE geo_addresses AS a
                SET gar_guid = t.gar_guid, canonical_name = t.canonical_name
                FROM (VALUES {values})
                    AS t(osm_type, osm_id, gar_guid, canonical_name)
                WHERE a.osm_type = t.osm_type AND a.osm_id = t.osm_id
                  AND a.generation IN (0, ${len(params)})
                """,
                params,
                using="geo",
            )
            written += len(deduped)
        return written

    @classmethod
    async def list_cadastral_links_asc(
        cls, *, region: str, generation: int
    ) -> list[tuple[str, int, str]]:
        """Пары (osm_type, osm_id, cadastral_number): адресные точки внутри
        контуров ``geo_buildings`` региона без заполненного кадастра."""
        rows: list[JsonObject] = await execute_raw(
            """
            SELECT a.osm_type, a.osm_id, b.cadastral_number
            FROM geo_addresses AS a
            JOIN geo_buildings AS b
              ON ST_Contains(b.geom, ST_SetSRID(ST_Point(a.lng, a.lat), 4326))
            WHERE a.region = $1 AND a.generation IN (0, $2)
              AND b.region = $1 AND a.cadastral_number = ''
            ORDER BY a.osm_id
            """,
            [region, generation],
            using="geo",
        )
        return [
            (
                str(row["osm_type"]),
                int(str(row["osm_id"])),
                str(row["cadastral_number"]),
            )
            for row in rows
        ]

    @classmethod
    async def bulk_set_cadastral(
        cls,
        rows: list[tuple[str, int, str]],
        *,
        generation: int,
        chunk_size: int = 5000,
    ) -> int:
        """Простановка ``cadastral_number`` на живых строках (osm_type, osm_id, kn).

        Повторные ключи объекта внутри чанка дедупятся — последний
        побеждает детерминированно.
        """
        if not rows:
            return 0
        written = 0
        cols = 3
        for offset in range(0, len(rows), chunk_size):
            deduped = {
                (row[0], row[1]): row for row in rows[offset : offset + chunk_size]
            }
            values = ",".join(
                "(" + ",".join(f"${j * cols + k}" for k in range(1, cols + 1)) + ")"
                for j in range(len(deduped))
            )
            params: list[SqlParameterValue] = []
            for row in deduped.values():
                params.extend([row[0], row[1], row[2]])
            params.append(generation)
            _ = await execute_raw(
                f"""
                UPDATE geo_addresses AS a
                SET cadastral_number = t.cadastral_number
                FROM (VALUES {values})
                    AS t(osm_type, osm_id, cadastral_number)
                WHERE a.osm_type = t.osm_type AND a.osm_id = t.osm_id
                  AND a.generation IN (0, ${len(params)})
                """,
                params,
                using="geo",
            )
            written += len(deduped)
        return written

    @classmethod
    async def insert_osm_batch(
        cls,
        rows: list[dict[str, SqlParameterValue]],
        *,
        generation: int,
        batch_size: int,
    ) -> None:
        """Пакет OSM-адресов. Повтор (osm_type, osm_id, generation) пропускается."""
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if not rows:
            return
        cols = 12
        step = min(batch_size, 60_000 // cols)
        for offset in range(0, len(rows), step):
            chunk = rows[offset : offset + step]
            params: list[SqlParameterValue] = []
            created_at = utcnow()
            for row in chunk:
                params.extend(
                    [
                        row["osm_type"],
                        row["osm_id"],
                        row["display_name"],
                        row["city"],
                        row["street"],
                        row["housenumber"],
                        row["postcode"],
                        row["lat"],
                        row["lng"],
                        row["region"],
                        generation,
                        created_at,
                    ]
                )
            _ = await execute_raw(
                "INSERT INTO geo_addresses"
                + " (osm_type, osm_id, display_name, city, street, housenumber,"
                + " postcode, lat, lng, region, generation, created_at) VALUES "
                + insert_values_sql(len(chunk), cols)
                + " ON CONFLICT (osm_type, osm_id, generation) DO NOTHING",
                params,
                using="geo",
            )

    @classmethod
    async def apply_enrich(cls, generation: int) -> None:
        """Перенос ГАР и кадастра из enrich на строки поколения."""
        _ = await execute_raw(
            """
            UPDATE geo_addresses a
            SET gar_guid = e.gar_guid,
                canonical_name = e.canonical_name,
                cadastral_number = e.cadastral_number
            FROM geo_address_enrich e
            WHERE a.generation = $1
              AND a.osm_type = e.osm_type AND a.osm_id = e.osm_id
            """,
            [generation],
            using="geo",
        )

    @classmethod
    async def apply_overrides(cls, generation: int) -> None:
        """Патч админа поверх поколения. Подавленные строки не трогает."""
        _ = await execute_raw(
            """
            UPDATE geo_addresses a
            SET display_name = COALESCE(o.display_name, a.display_name),
                city = COALESCE(o.city, a.city),
                street = COALESCE(o.street, a.street),
                housenumber = COALESCE(o.housenumber, a.housenumber),
                postcode = COALESCE(o.postcode, a.postcode),
                lat = COALESCE(o.lat, a.lat),
                lng = COALESCE(o.lng, a.lng)
            FROM geo_address_overrides o
            WHERE a.generation = $1
              AND a.osm_type = o.osm_type AND a.osm_id = o.osm_id
              AND NOT o.suppressed
            """,
            [generation],
            using="geo",
        )

    @classmethod
    async def delete_overridden_suppressed(cls, generation: int) -> None:
        """Тумбстоун адреса удаляет строку поколения."""
        _ = await execute_raw(
            """
            DELETE FROM geo_addresses a
            USING geo_address_overrides o
            WHERE a.generation = $1
              AND a.osm_type = o.osm_type AND a.osm_id = o.osm_id
              AND o.suppressed
            """,
            [generation],
            using="geo",
        )

    @classmethod
    async def delete_generations_before(cls, generation: int) -> None:
        """Своп оставляет текущее поколение и вечные строки generation=0."""
        if generation < 1:
            raise ValueError("generation must be positive")
        _ = await execute_raw(
            "DELETE FROM geo_addresses WHERE generation < $1 AND generation > 0",
            [generation],
            using="geo",
        )

    @classmethod
    async def count_by_region(cls, generation: int) -> dict[str, int]:
        rows = await execute_raw(
            "SELECT region, count(*)::bigint AS c FROM geo_addresses"
            + " WHERE generation = $1 GROUP BY region",
            [generation],
            using="geo",
        )
        return counts_by_region(
            [require_json_object(row, "geo address") for row in rows], "geo address"
        )

    @classmethod
    async def count_live(cls, generation: int) -> int:
        rows = await execute_raw(
            "SELECT count(*)::bigint AS c FROM geo_addresses WHERE generation IN (0, $1)",
            [generation],
            using="geo",
        )
        if not rows:
            raise RuntimeError("geo address count returned no row")
        return sql_count(require_json_object(rows[0], "geo address count"), "geo address")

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
            SELECT geo_address_id::text AS fid, ST_AsGeoJSON(geom) AS geojson,
                   display_name, city, street, housenumber, source,
                   canonical_name, cadastral_number
            FROM geo_addresses
            WHERE generation IN (0, $5)
              AND geom && ST_MakeEnvelope($1, $2, $3, $4, 4326)
            LIMIT $6
            """,
            [west, south, east, north, generation, limit],
            using="geo",
        )
        return [require_json_object(row, "address feature") for row in rows]

    @classmethod
    async def housenumber_within(
        cls,
        *,
        region: str,
        generation: int,
        housenumber: str,
        lng: float,
        lat: float,
        radius_m: float,
    ) -> bool:
        """Тот же номер дома уже есть в радиусе gap-fill, включая generation=0."""
        if radius_m <= 0:
            raise ValueError("radius_m must be positive")
        normalized = housenumber.lower().replace(" ", "")
        if normalized == "":
            raise ValueError("housenumber is required")
        rows = await execute_raw(
            """
            SELECT 1 AS hit FROM geo_addresses
            WHERE region = $1 AND generation IN (0, $2)
              AND lower(replace(housenumber, ' ', '')) = $3
              AND ST_DWithin(
                  geom::geography,
                  ST_SetSRID(ST_MakePoint($4, $5), 4326)::geography,
                  $6)
            LIMIT 1
            """,
            [region, generation, normalized, lng, lat, radius_m],
            using="geo",
        )
        return len(rows) > 0

    @classmethod
    async def insert_overture_rows(cls, values: list[SqlParameterValue]) -> None:
        """Пакет адресов Overture в generation=0, osm_id из geo_manual_id_seq."""
        cols = 9
        if not values:
            return
        if len(values) % cols != 0:
            raise ValueError("overture address batch is not a whole row")
        row_count = len(values) // cols
        placeholders = ", ".join(
            "('overture', -nextval('geo_manual_id_seq'), "
            + ", ".join(f"${index * cols + column}" for column in range(1, cols))
            + f", 0, 'overture', ${index * cols + cols})"
            for index in range(row_count)
        )
        _ = await execute_raw(
            "INSERT INTO geo_addresses"
            + " (osm_type, osm_id, display_name, city, street, housenumber,"
            + " postcode, lat, lng, region, generation, source, created_at) VALUES "
            + placeholders,
            values,
            using="geo",
        )

    @classmethod
    async def count_source_in_region(cls, *, source: str, region: str) -> int:
        if source == "":
            raise ValueError("source is required")
        rows = await execute_raw(
            "SELECT count(*)::bigint AS c FROM geo_addresses"
            + " WHERE source = $1 AND region = $2",
            [source, region],
            using="geo",
        )
        if not rows:
            raise RuntimeError("geo address source count returned no row")
        return sql_count(
            require_json_object(rows[0], "geo address source count"), "geo address"
        )



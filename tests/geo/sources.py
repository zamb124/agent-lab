"""Данные внешних источников в слоте geo_import."""

from datetime import UTC, datetime

from oxyde import execute_raw

from apps.geo.models.geo_address import GeoAddress
from apps.geo.models.geo_region import GeoRegion, GeoRegionKind
from core.types import SqlParameterValue


async def reset_source(source: str, *, region: str | None = None) -> None:
    for table in ("geo_source_cursors", "geo_stats"):
        _ = await execute_raw(f"DELETE FROM {table} WHERE source = $1", [source], using="geo")
    _ = await execute_raw("DELETE FROM geo_sources WHERE name = $1", [source], using="geo")
    if region:
        _ = await execute_raw("DELETE FROM geo_regions WHERE name = $1", [region], using="geo")


async def seed_region(
    name: str, *, replication_url: str = "",
    bbox: tuple[float, float, float, float] | None = None,
) -> None:
    south, west, north, east = bbox or (55.3, 37.3, 56.0, 37.9)
    now = datetime.now(UTC)
    _ = await GeoRegion.objects.create(
        instance=GeoRegion(
            name=name, title=name, kind=GeoRegionKind.CUSTOM if bbox else GeoRegionKind.CITY,
            bbox_south=south, bbox_west=west, bbox_north=north, bbox_east=east,
            replication_url=replication_url, enabled=True, created_at=now, updated_at=now,
        )
    )


async def clear_enrichment(first_id: int, last_id: int) -> None:
    _ = await execute_raw(
        "DELETE FROM geo_address_enrich WHERE osm_type = 'node' AND osm_id BETWEEN $1 AND $2",
        [first_id, last_id], using="geo",
    )


async def seed_moscow_addresses(generation: int, first_id: int) -> None:
    houses = (
        ("Тверская улица", "1"), ("Тверская улица", "3"),
        ("Никольская улица", "10"), ("Арбат", "5"), ("Большая Садовая улица", "7"),
    )
    rows: list[dict[str, SqlParameterValue]] = [
        {
            "osm_type": "node", "osm_id": osm_id, "city": "Москва", "region": "moscow",
            "display_name": f"{street}, {number}", "street": street, "housenumber": number,
            "postcode": "", "lat": 55.76, "lng": 37.61,
        }
        for osm_id, (street, number) in enumerate(houses, start=first_id)
    ]
    await GeoAddress.insert_osm_batch(rows, generation=generation, batch_size=len(rows))

#!/usr/bin/env python3
"""Сборка валидного мини-pmtiles для ``tests/geo/fixtures/tiles``.

``python -m scripts.geo.build_fixture_basemap`` — извлекает тайлы центра
Москвы (bbox зоны доставки и viewport UI-документации) из полного
``data/tiles/basemap.pmtiles`` в компактный коммиченный архив: tile bytes
копируются verbatim (gzip не перепаковывается), z0-12 достаточно для z11
viewport документации с запасом зума.

Фикстура — реальные данные, а не синтетика: range-механика эндпоинтов и
рендер карт в UI-тестах проверяются на одном содержимом.
"""

import math
import os

from pmtiles.reader import MmapSource, Reader
from pmtiles.tile import Compression, TileType
from pmtiles.writer import Writer

SRC = 'data/tiles/basemap.pmtiles'
DST = 'tests/geo/fixtures/tiles/basemap.pmtiles'

# lng_min, lat_min, lng_max, lat_max — центр Москвы: зона доставки
# тестовых витрин и viewport карт UI-документации с запасом на панораму.
BBOX = (37.45, 55.65, 37.80, 55.86)
# Ядро для высоких зумов: Кремль — Тверская (зона доставки и точки пикера
# адреса). Деталь z12+ (пешеходные дорожки, здания) нужна только здесь —
# так фикстура остаётся компактной при полной детализации в точках съёмки.
CORE_BBOX = (37.55, 55.72, 37.70, 55.79)
CORE_ZMIN = 12
ZMAX = 14
CENTER = (37.6176, 55.7558, 11)


def lnglat_to_tile(lng: float, lat: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    x = int((lng + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return x, y


def zxy_to_tileid(z: int, x: int, y: int) -> int:
    """Hilbert tile id по спецификации pmtiles v3."""
    if z == 0:
        return 0
    base = (4 ** z - 1) // 3
    n = 2 ** z
    d = 0
    xx, yy = x, y
    s = n // 2
    while s > 0:
        rx = 1 if (xx & s) > 0 else 0
        ry = 1 if (yy & s) > 0 else 0
        d += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1:
                xx = n - 1 - xx
                yy = n - 1 - yy
            xx, yy = yy, xx
        s //= 2
    return base + d


def main() -> None:
    with open(SRC, 'rb') as f:
        reader = Reader(MmapSource(f))
        tiles: dict[int, bytes] = {}
        for z in range(0, ZMAX + 1):
            bbox = CORE_BBOX if z >= CORE_ZMIN else BBOX
            x0, y1 = lnglat_to_tile(bbox[0], bbox[1], z)
            x1, y0 = lnglat_to_tile(bbox[2], bbox[3], z)
            count = 0
            for x in range(min(x0, x1), max(x0, x1) + 1):
                for y in range(min(y0, y1), max(y0, y1) + 1):
                    data = reader.get(z, x, y)
                    if data:
                        tiles[zxy_to_tileid(z, x, y)] = data
                        count += 1
            print(f"z{z}: {count} tiles", flush=True)

    print(f"total: {len(tiles)} tiles", flush=True)
    with open(DST, 'wb') as out:
        writer = Writer(out)
        for tileid in sorted(tiles):
            writer.write_tile(tileid, tiles[tileid])
        header = {
            'tile_type': TileType.MVT,
            'tile_compression': Compression.GZIP,
            'internal_compression': Compression.GZIP,
            'min_zoom': 0,
            'max_zoom': ZMAX,
            'min_lon_e7': int(BBOX[0] * 1e7),
            'min_lat_e7': int(BBOX[1] * 1e7),
            'max_lon_e7': int(BBOX[2] * 1e7),
            'max_lat_e7': int(BBOX[3] * 1e7),
            'center_zoom': CENTER[2],
            'center_lon_e7': int(CENTER[0] * 1e7),
            'center_lat_e7': int(CENTER[1] * 1e7),
        }
        writer.finalize(header, {'vector_layers': []})
    print(f"written {DST}: {os.path.getsize(DST) / 1024 / 1024:.1f} MB", flush=True)


if __name__ == '__main__':
    main()

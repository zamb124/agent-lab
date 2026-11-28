"""Слои карты: реестр, счётчики и GeoJSON-фичи по рамке.

Пространственный SQL живёт в модели-владельце таблицы. Сервис выбирает
метод по имени слоя из реестра и собирает ``GeoFeature``.
"""

from __future__ import annotations

from apps.geo.layers import GEO_LAYER_INDEX, GEO_LAYERS, GeoLayer
from apps.geo.models.api import (
    GeoFeature,
    GeoFeatureCollectionResponse,
    GeoLayerInfo,
    GeoLayerListResponse,
)
from apps.geo.models.geo_address import GeoAddress
from apps.geo.models.geo_barrier import GeoBarrier
from apps.geo.models.geo_building import GeoBuilding
from apps.geo.models.geo_import_state import GeoImportState
from apps.geo.models.geo_region import GeoRegion
from apps.geo.models.geo_road_edge import GeoRoadEdge
from apps.geo.models.geo_traffic_signal import GeoTrafficSignal
from apps.geo.models.geo_turn_restriction import GeoTurnRestriction
from apps.geo.services.geo_coverage_service import GeoCoverageError
from core.models.base import FlexibleBaseModel
from core.types import JsonObject, parse_json_object


class _FeatureRow(FlexibleBaseModel):
    """Строка SELECT слоя: id + GeoJSON; колонки-свойства — в ``model_extra``."""

    fid: str
    geojson: str


class GeoLayerService:
    """Наблюдаемость и выборка канонических слоёв карты."""

    async def layers_response(self) -> GeoLayerListResponse:
        """Слои реестра со счётчиками фич активного поколения."""
        generation = await GeoImportState.active_generation()
        layers: list[GeoLayerInfo] = []
        for layer in GEO_LAYERS:
            layers.append(
                GeoLayerInfo(
                    name=layer.name,
                    geometry=layer.geometry,
                    min_zoom=layer.min_zoom,
                    max_features=layer.max_features,
                    color=layer.color,
                    features=await self._count_features(layer, generation),
                )
            )
        return GeoLayerListResponse(layers=layers, generation=generation)

    async def features_response(
        self,
        *,
        south: float,
        west: float,
        north: float,
        east: float,
        zoom: int,
        layer_names: list[str],
    ) -> GeoFeatureCollectionResponse:
        """Фичи запрошенных слоёв в рамке; слои под ``min_zoom`` пусты."""
        if south >= north or west >= east:
            raise GeoCoverageError(
                "geo_bbox_invalid", f"invalid bbox {south},{west},{north},{east}"
            )
        layers = self._resolve_layers(layer_names)
        generation = await GeoImportState.active_generation()
        features: list[GeoFeature] = []
        truncated = False
        for layer in layers:
            if zoom < layer.min_zoom:
                continue
            layer_features = await self._features_in_bbox(
                layer,
                generation=generation,
                south=south,
                west=west,
                north=north,
                east=east,
            )
            truncated = truncated or len(layer_features) >= layer.max_features
            features.extend(layer_features)
        return GeoFeatureCollectionResponse(features=features, truncated=truncated)

    @staticmethod
    def _resolve_layers(layer_names: list[str]) -> list[GeoLayer]:
        if not layer_names:
            return list(GEO_LAYERS)
        resolved: list[GeoLayer] = []
        for name in layer_names:
            layer = GEO_LAYER_INDEX.get(name)
            if layer is None:
                raise GeoCoverageError(
                    "geo_layer_unknown", f"unknown geo layer {name!r}"
                )
            resolved.append(layer)
        return resolved

    @staticmethod
    async def _count_features(layer: GeoLayer, generation: int) -> int:
        if layer.name == "regions":
            return await GeoRegion.count_rows()
        if layer.name == "buildings":
            return await GeoBuilding.count_rows()
        if layer.name == "roads":
            return await GeoRoadEdge.count_live(generation)
        if layer.name == "addresses":
            return await GeoAddress.count_live(generation)
        if layer.name == "restrictions":
            return await GeoTurnRestriction.count_live(generation)
        if layer.name == "barriers":
            return await GeoBarrier.count_live(generation)
        if layer.name == "signals":
            return await GeoTrafficSignal.count_live(generation)
        raise GeoCoverageError("geo_layer_unknown", f"unknown geo layer {layer.name!r}")

    @staticmethod
    async def _features_in_bbox(
        layer: GeoLayer,
        *,
        generation: int,
        south: float,
        west: float,
        north: float,
        east: float,
    ) -> list[GeoFeature]:
        rows = await _layer_rows(
            layer,
            west=west,
            south=south,
            east=east,
            north=north,
            generation=generation,
        )
        features: list[GeoFeature] = []
        for row in rows:
            feature_row = _FeatureRow.model_validate(row)
            features.append(
                GeoFeature(
                    layer=layer.name,
                    geo_feature_id=feature_row.fid,
                    geometry=parse_json_object(
                        feature_row.geojson, "layer feature geometry"
                    ),
                    properties=feature_row.json_extra(),
                )
            )
        return features


async def _layer_rows(
    layer: GeoLayer,
    *,
    west: float,
    south: float,
    east: float,
    north: float,
    generation: int,
) -> list[JsonObject]:
    if layer.name == "regions":
        return await GeoRegion.features_in_bbox(
            west=west, south=south, east=east, north=north, limit=layer.max_features
        )
    if layer.name == "buildings":
        return await GeoBuilding.features_in_bbox(
            west=west, south=south, east=east, north=north, limit=layer.max_features
        )
    if layer.name == "roads":
        return await GeoRoadEdge.features_in_bbox(
            west=west,
            south=south,
            east=east,
            north=north,
            generation=generation,
            limit=layer.max_features,
        )
    if layer.name == "addresses":
        return await GeoAddress.features_in_bbox(
            west=west,
            south=south,
            east=east,
            north=north,
            generation=generation,
            limit=layer.max_features,
        )
    if layer.name == "restrictions":
        return await GeoTurnRestriction.features_in_bbox(
            west=west,
            south=south,
            east=east,
            north=north,
            generation=generation,
            limit=layer.max_features,
        )
    if layer.name == "barriers":
        return await GeoBarrier.features_in_bbox(
            west=west,
            south=south,
            east=east,
            north=north,
            generation=generation,
            limit=layer.max_features,
        )
    if layer.name == "signals":
        return await GeoTrafficSignal.features_in_bbox(
            west=west,
            south=south,
            east=east,
            north=north,
            generation=generation,
            limit=layer.max_features,
        )
    raise GeoCoverageError("geo_layer_unknown", f"unknown geo layer {layer.name!r}")

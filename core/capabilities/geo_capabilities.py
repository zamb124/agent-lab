"""Read-only company Geo operations for explicitly supplied public addresses."""

from typing import Literal

from pydantic import BaseModel, Field

from core.capabilities.domain import CapabilityDomain
from core.clients.geo_client import GeoClient
from core.models.base import StrictBaseModel
from core.types import JsonObject, model_json_object


class AddressQuery(StrictBaseModel):
    query: str = Field(min_length=3, max_length=180)
    limit: int = Field(default=5, ge=1, le=10, strict=True)


class Coordinates(StrictBaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class RouteQuery(StrictBaseModel):
    origin: Coordinates
    destination: Coordinates
    mode: Literal["car", "foot", "bike", "scooter"] = "car"


class Address(Coordinates):
    display_name: str


class Suggestions(BaseModel):
    items: list[Address]


class RouteEstimate(BaseModel):
    distance_m: float
    duration_s: float


async def _suggest(client: GeoClient, args: AddressQuery) -> JsonObject:
    result = await client.suggest(q=args.query, limit=args.limit)
    return model_json_object(Suggestions(items=[
        Address(display_name=i.display_name, lat=i.lat, lng=i.lng) for i in result.items[:args.limit]
    ]))


async def _route(client: GeoClient, args: RouteQuery) -> JsonObject:
    result = await client.route_calculate(
        from_lat=args.origin.lat, from_lng=args.origin.lng, to_lat=args.destination.lat,
        to_lng=args.destination.lng, mode=args.mode,
    )
    return model_json_object(RouteEstimate(distance_m=result.distance_m, duration_s=result.duration_s))


GEO = CapabilityDomain[GeoClient]("geo", tags=["geo"], api_key_read_scope="geo:read")
GEO.declare(
    "suggest", "Address suggestions · Поиск адреса",
    "Find address candidates in the platform Geo index. Resolve ambiguous addresses with the user before routing.",
    AddressQuery, _suggest, response=Suggestions, connected=True, public_schema=True, effects=("read",),
)
GEO.declare(
    "route", "Estimate a route · Маршрут",
    "Estimate route distance in metres and journey time in seconds for two coordinates. No live traffic, delivery-zone check or guarantee of arrival.",
    RouteQuery, _route, response=RouteEstimate, connected=True, public_schema=True, effects=("read",),
)

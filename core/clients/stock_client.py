"""Authenticated, read-only catalogue and movement lookups in Stock."""

from urllib.parse import quote, urlencode

from core.clients.service_client import ServiceClient
from core.types import JsonObject, require_json_object

_API = "/stock/api/v1"


class StockClient:
    def __init__(self, client: ServiceClient) -> None:
        self._http: ServiceClient = client

    async def _get(self, path: str) -> JsonObject:
        raw = await self._http.get("stock", f"{_API}/{path}")
        return require_json_object(raw, "stock")

    async def transfer(self, transfer_id: str) -> JsonObject:
        return await self._get(f"transfers/{quote(transfer_id, safe='')}")

    async def warehouse(self, warehouse_id: str) -> JsonObject:
        return await self._get(f"warehouses/{quote(warehouse_id, safe='')}")

    async def location(self, location_id: str) -> JsonObject:
        return await self._get(f"locations/{quote(location_id, safe='')}")

    async def product(self, product_id: str) -> JsonObject:
        return await self._get(f"products/{quote(product_id, safe='')}")

    async def units(self) -> JsonObject:
        return await self._get("uoms")

    async def operations(self, warehouse_id: str) -> JsonObject:
        return await self._get("operation-types?" + urlencode({"warehouse_id": warehouse_id}))

    async def recent_moves(self) -> JsonObject:
        return await self._get("moves?limit=50")

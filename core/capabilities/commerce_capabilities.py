"""Shared catalog identity connects the Shop offer to Stock availability."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

from core.capabilities.domain import AccessTarget, CapabilityDomain
from core.clients.service_client import ServiceClient
from core.models.base import StrictBaseModel
from core.pagination import ListResponse, OffsetPage
from core.types import JsonObject, model_json_object

type CatalogId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")]


class StoreSelection(StrictBaseModel):
    shop_id: CatalogId


class OfferSearch(StoreSelection):
    query: str = Field(min_length=1, max_length=150, description="Product name or exact product_id")
    limit: int = Field(default=10, ge=1, le=50, strict=True)


class StoreDetails(BaseModel):
    shop_id: str
    name: str
    delivery_enabled: bool
    pickup_enabled: bool
    timezone: str


class Offer(BaseModel):
    product_id: str
    name: str
    portion: str
    price_minor: int
    is_available: bool


class _Listing(Offer):
    shop_id: str
    is_archived: bool


class Offers(BaseModel):
    shop_id: str
    items: list[Offer]
    more: bool


class WarehousePage(StrictBaseModel):
    limit: int = Field(default=20, ge=1, le=50, strict=True)
    offset: int = Field(default=0, ge=0, strict=True)


class Warehouse(BaseModel):
    warehouse_id: str
    code: str
    name: str


class WarehouseDirectory(OffsetPage[Warehouse]):
    """Company warehouse names and codes, without addresses or configuration."""


class ProductSelection(StrictBaseModel):
    warehouse_id: CatalogId
    product_id: CatalogId


class ProductQuant(BaseModel):
    product_id: str
    location_id: str
    quantity: Decimal
    reserved_quantity: Decimal
    available_quantity: Decimal


class StockLevels(BaseModel):
    warehouse_id: str
    quants: list[ProductQuant]


async def _store(client: ServiceClient, args: StoreSelection) -> JsonObject:
    data = await client.get("shop", f"/shop/api/v1/shops/{args.shop_id}")
    shop = StoreDetails.model_validate(data)
    if shop.shop_id != args.shop_id:
        raise PermissionError("Unexpected store")
    return model_json_object(shop)


async def _offers(client: ServiceClient, args: OfferSearch) -> JsonObject:
    data = await client.get("shop", f"/shop/api/v1/shops/{args.shop_id}/products")
    query = args.query.strip().casefold()
    if not query:
        raise ValueError("A product name is required")
    matches: list[Offer] = []
    for row in ListResponse[_Listing].model_validate(data).items:
        if row.shop_id != args.shop_id:
            raise PermissionError("Unexpected store")
        if not row.is_archived and (query in row.name.casefold() or args.query == row.product_id):
            matches.append(Offer.model_validate(row.model_dump()))
            if len(matches) > args.limit:
                break
    return model_json_object(Offers(
        shop_id=args.shop_id, items=matches[:args.limit], more=len(matches) > args.limit
    ))


async def _warehouses(client: ServiceClient, args: WarehousePage) -> JsonObject:
    result = await client.get(
        "stock", "/stock/api/v1/warehouses",
        params={"limit": str(args.limit), "offset": str(args.offset)},
    )
    return model_json_object(WarehouseDirectory.model_validate(result))


async def _availability(client: ServiceClient, args: ProductSelection) -> JsonObject:
    # Only Stock computes free quantities. Omit transfers, costs, lot and owner details.
    data = await client.get("stock", f"/stock/api/v1/warehouses/{args.warehouse_id}/pulse")
    pulse = StockLevels.model_validate(data)
    if pulse.warehouse_id != args.warehouse_id:
        raise PermissionError("Unexpected warehouse")
    pulse.quants = [row for row in pulse.quants if row.product_id == args.product_id]
    return model_json_object(pulse)


SHOP = CapabilityDomain[ServiceClient](
    "shop", tags=["shop"], target=AccessTarget("shop_id"), api_key_read_scope="shop:read",
)
SHOP.declare(
    "store", "Store options · Витрина",
    "Read delivery and pickup settings for a company store. Does not check a specific address.",
    StoreSelection, _store, response=StoreDetails, connected=True, public_schema=True, effects=("read",),
)
SHOP.declare(
    "offers", "Find store products · Товары и цены",
    "Find non-archived store products by name or product_id. Prices are in minor units. is_available is the store setting. Check actual inventory separately using the same product_id.",
    OfferSearch, _offers, response=Offers, connected=True, public_schema=True, effects=("read",),
)
STOCK = CapabilityDomain[ServiceClient](
    "stock", tags=["stock"], target=AccessTarget("warehouse_id"), api_key_read_scope="stock:read",
)
STOCK.declare(
    "warehouses", "Warehouse directory · Склады",
    "List company warehouse names and codes. Reading quantities requires warehouse access.",
    WarehousePage, _warehouses, response=WarehouseDirectory,
    connected=True, public_schema=True, effects=("read",),
)
STOCK.declare(
    "availability", "Product availability · Остатки",
    "Read nonzero inventory rows for one product and warehouse in stock units, including reserved and available quantities. Empty rows do not prove a listing exists. No costs, reservations or delivery promises.",
    ProductSelection, _availability, response=StockLevels, connected=True, public_schema=True, effects=("read",),
)

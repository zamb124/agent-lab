"""AggregateService — публичный агрегатор: поиск товаров по всем витринам.

Индекс — проекция ``shop_market_items``: эффективный (resolved) контент
листингов, обновляемая при публикации и изменениях каталога.
Стратегия чтения: ILIKE-подстрока или триграммное совпадение ``%``
(устойчиво к опечаткам), ранжирование по ``word_similarity``.
"""

from __future__ import annotations

from typing import Literal

from apps.shop.events import publish_shop_catalog_changed
from apps.shop.models import Shop, ShopMarketItem, ShopProduct, ShopStatus
from apps.shop.models.badge_icons import BADGE_ICONS
from apps.shop.services.shop_service import shop_scopes
from apps.shop.services.storefront_service import StorefrontService
from apps.shop.tasks.task_names import SHOP_REBUILD_STOREFRONT
from core.catalog.events import (
    CATALOG_PRODUCT_FACET_CHANGED,
    CATALOG_PRODUCT_OVERLAY_CHANGED,
)
from core.catalog.service import CatalogService
from core.clients.geo_client import GeoClient
from core.clients.service_client import ServiceClient, ServiceClientError
from core.events import PlatformEvent
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.pagination import OffsetPage
from core.tasks import enqueue
from core.types import JsonObject
from core.utils.time import utcnow


def _like_pattern(needle: str) -> str:
    """ILIKE-паттерн подстроки: экранирует ``%``/``_``/``\\`` в запросе."""
    escaped = (
        needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    return f"%{escaped}%"


class AggregateService:
    """Агрегатор: каталог published-витрин и поиск по товарам."""

    def __init__(
        self,
        storefront: StorefrontService,
        service_client: ServiceClient,
        catalog_service: CatalogService,
    ) -> None:
        self._storefront: StorefrontService = storefront
        self._catalog: CatalogService = catalog_service
        self._geo: GeoClient = GeoClient(service_client, company_id=SYSTEM_COMPANY_ID)

    async def address_suggest(
        self, query: str, *, lat: float | None = None, lng: float | None = None
    ) -> JsonObject:
        """Автокомплит адреса на /market: geo-справочник без зоны.

        Агрегатор кросс-компанийный — GeoClient идёт от system-компании.
        Деградация: geo недоступен → пустой список, страница откатывается
        на `/aggregate/geocode` (Enter без выбора подсказки).
        """
        try:
            hits = await self._geo.suggest(q=query, lat=lat, lng=lng, limit=8)
        except ServiceClientError:
            return {"items": [], "geo_unavailable": True}
        return {
            "items": [
                {
                    "display_name": h.display_name,
                    "lat": h.lat,
                    "lng": h.lng,
                    "city": h.city,
                    "street": h.street,
                    "housenumber": h.housenumber,
                }
                for h in hits.items
            ]
        }

    async def list_shops(self, *, city: str | None = None) -> list[Shop]:
        shops = await Shop.list_published()
        if city is not None:
            needle = city.strip().lower()
            shops = [s for s in shops if s.city.strip().lower() == needle]
        return shops

    async def search_products(
        self,
        query: str,
        *,
        kind: str | None = None,
        city: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> OffsetPage[JsonObject]:
        """Поиск товара по всем published-витринам: name/description + pg_trgm.

        Подстрока ILIKE ловит точные вхождения, оператор ``<%`` ищет запрос с опечаткой внутри текста,
        результат ранжируется по ``word_similarity`` (имя весомее описания).
        """
        needle = query.strip()
        if not needle:
            return OffsetPage(items=[], total=0, limit=limit, offset=offset)
        shops = await self.list_shops(city=city)
        if kind is not None:
            shops = [s for s in shops if s.kind.value == kind]
        shop_ids = [s.shop_id for s in shops]
        if not shop_ids:
            return OffsetPage(items=[], total=0, limit=limit, offset=offset)
        by_shop = {s.shop_id: s for s in shops}
        like = _like_pattern(needle)
        rows, total = await ShopMarketItem.search_page_by_score_desc(
            shop_ids,
            needle=needle,
            like=like,
            limit=limit,
            offset=offset,
        )
        badge_defs = {
            sid: {
                b["key"]: {"label": b["label"], "icon_path": BADGE_ICONS.get(b["icon"], "")}
                for b in s.badges
            }
            for sid, s in by_shop.items()
        }
        items: list[JsonObject] = [
            {
                "product_id": row.product_id,
                "name": row.name,
                "description": row.description,
                "portion": row.portion,
                "badges": [
                    badge_defs[row.shop_id][key]
                    for key in row.badges
                    if key in badge_defs[row.shop_id]
                ],
                "price_minor": row.price_minor,
                "photo_file_id": row.photo_file_id,
                "shop_slug": by_shop[row.shop_id].slug,
                "shop_name": by_shop[row.shop_id].name,
                "shop_kind": by_shop[row.shop_id].kind.value,
                "shop_city": by_shop[row.shop_id].city,
                "currency": by_shop[row.shop_id].currency,
            }
            for row in rows
        ]
        return OffsetPage(items=items, total=total, limit=limit, offset=offset)

    async def refresh_storefront(
        self, shop: Shop, *, scope: Literal["snapshot", "index", "catalog"]
    ) -> None:
        """Скрываем старую витрину сразу. Только локальная правка каталога порождает событие."""
        await self._storefront.invalidate_snapshot(shop.slug)
        if scope != "snapshot" and shop.status == ShopStatus.PUBLISHED:
            await self._sync_shop_items(shop)
        if scope == "catalog":
            await publish_shop_catalog_changed(shop.shop_id, shop.slug, str(shop.company_id))
        _ = await enqueue(SHOP_REBUILD_STOREFRONT, slug=shop.slug)

    async def _sync_shop_items(self, shop: Shop) -> None:
        """Заменить поисковую проекцию витрины из resolved-листингов."""
        listings = await ShopProduct.list_available_by_shop_by_sort_asc(
            shop.shop_id
        )
        resolved = await self._catalog.resolve_many(
            company_id=shop.company_id,
            product_ids=[p.product_id for p in listings],
            scopes=shop_scopes(shop.shop_id),
        )
        now = utcnow()
        items = [
            ShopMarketItem(
                shop_market_item_id=f"{shop.shop_id}:{p.product_id}",
                shop_id=shop.shop_id,
                product_id=p.product_id,
                name=card.name,
                description=card.description,
                portion=p.portion,
                badges=list(p.badges),
                price_minor=p.price_minor,
                photo_file_id=(
                    card.image_file_ids[0] if card.image_file_ids else None
                ),
                updated_at=now,
            )
            for p in listings
            if (card := resolved.get(p.product_id)) is not None
            and not card.product.is_archived
        ]
        await ShopMarketItem.replace_for_shop(shop.shop_id, items)

    async def handle_catalog_event(self, event: PlatformEvent) -> None:
        """``catalog/product/*`` → инвалидация витрин с этим товаром.

        Durable-вызов из consumer-группы ``shop``: снапшот и
        ``shop_market_items`` пересобираются, ``SHOP_REBUILD_STOREFRONT``
        прогревает кэш. События с ``facet != "shop"`` (stock-фасет,
        складские overlay'и) не меняют витринные проекции и пропускаются;
        у shop-событий ``instance_id`` — прямой адресат витрины.
        """
        data = event.payload if isinstance(event.payload, dict) else {}
        product_id = data.get("product_id")
        if product_id is None:
            product = data.get("product")
            if isinstance(product, dict):
                product_id = product.get("product_id")
        if not isinstance(product_id, str):
            return
        scoped_type = event.type in (
            CATALOG_PRODUCT_OVERLAY_CHANGED,
            CATALOG_PRODUCT_FACET_CHANGED,
        )
        if scoped_type and data.get("facet") != "shop":
            return
        instance_id = data.get("instance_id") if scoped_type else None
        shop_ids = (
            [instance_id]
            if isinstance(instance_id, str)
            else await ShopProduct.list_shop_ids_by_product_id(product_id)
        )
        for shop_id in shop_ids:
            shop = await Shop.get_by_id(shop_id)
            if shop is None or shop.status != ShopStatus.PUBLISHED:
                continue
            await self.refresh_storefront(shop, scope="index")

    async def rebuild(self, shop_id: str | None) -> int:
        """Пересборка поискового слоя: проекция + прогрев снапшотов. Идемпотентно."""
        if shop_id is not None:
            shop = await Shop.get_by_id(shop_id)
            shops = [shop] if shop is not None and shop.status == ShopStatus.PUBLISHED else []
        else:
            shops = await Shop.list_published()
        rebuilt = 0
        for shop in shops:
            await self._sync_shop_items(shop)
            await self._storefront.invalidate_snapshot(shop.slug)
            if await self._storefront.get_snapshot(shop.slug) is not None:
                rebuilt += 1
        return rebuilt

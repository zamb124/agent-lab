"""StorefrontService — публичный read-path витрин: Host → снапшот из Redis.

Анонимный трафик не ходит в PostgreSQL: снапшот ``shop:sf:{slug}``
пересобирается TaskIQ-задачей после каждой мутации каталога. Промах кэша —
одно чтение из БД и запись снапшота; отсутствующая витрина кэшируется
негативным маркером на короткий TTL против stampede по свободным slug'ам.
"""

from __future__ import annotations

import hashlib
import json
import uuid

from apps.shop.config import ShopSettings
from apps.shop.models import (
    Shop,
    ShopBanner,
    ShopCategory,
    ShopDomain,
    ShopDomainStatus,
    ShopLoyaltyRewardKind,
    ShopProduct,
    ShopPromo,
    ShopShelf,
    ShopStatus,
    ShopTable,
    feedback_chip_labels,
)
from apps.shop.models.api import normalize_shop_features, normalize_shop_theme
from apps.shop.models.badge_icons import BADGE_ICONS
from apps.shop.services.feed_service import FeedService
from apps.shop.services.loyalty_service import LoyaltyService
from apps.shop.services.modifier_pricing import load_modifier_tree_by_sort_asc, min_price_minor
from apps.shop.services.seller import require_seller
from apps.shop.services.shop_service import ShopService, shop_scopes
from core.catalog.service import CatalogService
from core.clients.geocoding.base import Geocoder
from core.clients.redis_client import RedisClient
from core.errors.boundary import PlatformUnavailableError
from core.models.identity_models import Company
from core.types import JsonObject, parse_json_object

_SNAPSHOT_KEY_PREFIX = "shop:sf:"
_TENANT_KEY_PREFIX = "shop:tenant:"
_SHOP_GEO_KEY_PREFIX = "shop:geo:"
_SHOP_GEO_TTL_S = 86400
_NEGATIVE_MARKER = "none"
_BUILD_PREFIX = "building:"
_ETAG_PREFIX = 'W/"shop-'


class StorefrontService:
    """Публичная витрина: резолв арендатора по Host и отдача снапшота."""

    def __init__(
        self,
        settings: ShopSettings,
        redis: RedisClient,
        shop_service: ShopService,
        feed_service: FeedService,
        loyalty_service: LoyaltyService,
        geocoder: Geocoder,
        catalog_service: CatalogService,
    ) -> None:
        self._settings: ShopSettings = settings
        self._redis: RedisClient = redis
        self._shops: ShopService = shop_service
        self._feed: FeedService = feed_service
        self._loyalty: LoyaltyService = loyalty_service
        self._geocoder: Geocoder = geocoder
        self._catalog: CatalogService = catalog_service

    async def resolve_shop_by_host(self, host: str) -> Shop | None:
        """Магазин по Host заголовка: slug-витрина или активный кастомный домен."""
        hostname = host.split(":")[0].strip().lower()
        if not hostname:
            return None
        slug = await self._resolve_slug(hostname)
        if slug is None:
            return None
        shop = await Shop.get_by_slug(slug)
        if shop is None or shop.status != ShopStatus.PUBLISHED:
            return None
        return shop

    def storefront_url(self, shop: Shop) -> str:
        """Каноничный публичный адрес витрины — slug-поддомен платформы."""
        return f"https://{shop.slug}.{self._settings.storefront_domain_suffix}"

    async def shop_geo(self, shop: Shop) -> JsonObject:
        """Точка магазина для карты: сохранённая ``lat``/``lng`` или geocode.

        Сохранённая точка (пин в настройках) отдаётся сразу — без кэша и
        геокодера. Иначе geocode адреса с Redis-кэшем на сутки. Деградация:
        адрес не геокодится или апстрим недоступен →
        {address, lat: None, lng: None} — карта рисует зону без маркера
        магазина; ошибка апстрима уже залогирована геокодером.
        """
        if shop.lat is not None and shop.lng is not None:
            return {"address": shop.address, "lat": shop.lat, "lng": shop.lng}
        key = f"{_SHOP_GEO_KEY_PREFIX}{shop.shop_id}"
        cached = await self._redis.get(key)
        if cached is not None:
            return parse_json_object(cached, "shop geo cache")
        try:
            geo = (
                await self._geocoder.geocode(shop.address)
                if shop.address.strip()
                else None
            )
        except PlatformUnavailableError:
            # транзиентный сбой не кэшируем на сутки — следующий запрос перепроверит
            return {"address": shop.address, "lat": None, "lng": None}
        result: JsonObject = {
            "address": shop.address,
            "lat": geo.lat if geo is not None else None,
            "lng": geo.lng if geo is not None else None,
        }
        _ = await self._redis.set(
            key,
            json.dumps(result, ensure_ascii=False, separators=(",", ":")),
            ttl=_SHOP_GEO_TTL_S,
        )
        return result

    async def geo_payload(self, slug: str) -> JsonObject | None:
        """`GET /public/storefront/{slug}/geo`: точка магазина + зона доставки."""
        snapshot = await self.get_snapshot(slug)
        if snapshot is None:
            return None
        shop = await Shop.get_by_slug(slug)
        if shop is None:
            return None
        geo = await self.shop_geo(shop)
        return {
            "address": geo.get("address") or "",
            "lat": geo.get("lat"),
            "lng": geo.get("lng"),
            "delivery_zone": snapshot.get("delivery_zone") or {},
        }

    async def check_order_rate_limit(self, client_key: str) -> bool:
        """Лимит заказов с одного IP: скользящее минутное окно в Redis."""
        limit = self._settings.order_rate_limit_per_minute
        if limit <= 0:
            return True
        key = f"shop:rl:order:{client_key}"
        count = await self._redis.eval(
            """
            local n = redis.call('INCR', KEYS[1])
            if n == 1 then redis.call('EXPIRE', KEYS[1], 60) end
            return n
            """,
            1,
            key,
        )
        return isinstance(count, int) and count <= limit

    async def get_snapshot(self, slug: str) -> JsonObject | None:
        """Keep legal approvals out of the merchandising cache. Check again on each read."""
        snapshot = await self._catalog_snapshot(slug)
        if snapshot is None:
            return None
        shop = await Shop.get_by_slug(slug)
        if not shop or shop.status != ShopStatus.PUBLISHED:
            return None
        seller = await require_seller(shop)
        if seller:
            snapshot["seller"] = seller
        return snapshot

    async def _catalog_snapshot(self, slug: str) -> JsonObject | None:
        """Снапшот витрины: Redis → БД → сборка; None если витрины нет."""
        key = f"{_SNAPSHOT_KEY_PREFIX}{slug}"
        cached = await self._redis.get(key)
        if cached is None:
            # A mutation deletes the reservation as well as a completed snapshot.
            # Builders from the previous generation must never republish stale data.
            reservation = f"{_BUILD_PREFIX}{uuid.uuid4().hex}"
            if await self._redis.set_nx(key, reservation, self._settings.storefront_negative_ttl_seconds):
                cached = reservation
            else:
                cached = await self._redis.get(key)
        if cached is not None and not cached.startswith(_BUILD_PREFIX):
            return None if cached == _NEGATIVE_MARKER else parse_json_object(cached, "storefront snapshot")

        shop = await Shop.get_by_slug(slug)
        snapshot = None
        if shop is not None and shop.status == ShopStatus.PUBLISHED:
            snapshot = await self.build_snapshot(shop)
        if cached is not None:
            value = _NEGATIVE_MARKER
            ttl = self._settings.storefront_negative_ttl_seconds
            if snapshot is not None:
                value = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
                ttl = self._settings.storefront_snapshot_ttl_seconds
            _ = await self._redis.eval(
                """
                if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
                return redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
                """,
                1,
                key,
                cached,
                value,
                ttl,
            )
        return snapshot

    async def build_snapshot(self, shop: Shop) -> JsonObject:
        """Полный снапшот витрины из PostgreSQL — вход кэша и ответа API.

        Включает недоступные позиции (``is_available: false``): лента
        рисует их «скоро вернётся» с подпиской, каталог — приглушённой
        карточкой без кнопки заказа.
        """
        categories = await ShopCategory.list_by_shop_by_sort_asc(shop.shop_id)
        listings = await ShopProduct.list_by_shop_by_sort_asc(shop.shop_id)
        resolved = await self._catalog.resolve_many(
            company_id=shop.company_id,
            product_ids=[p.product_id for p in listings],
            scopes=shop_scopes(shop.shop_id),
        )
        # Архив в мастере «выключает везде» — позиция уходит с витрины.
        products = [
            p
            for p in listings
            if (res := resolved.get(p.product_id)) is not None
            and not res.product.is_archived
        ]
        modifier_tree = await load_modifier_tree_by_sort_asc(
            shop.shop_id, [p.product_id for p in products]
        )
        promos = await ShopPromo.list_active_by_shop_by_priority_desc(shop.shop_id)
        tables = await ShopTable.list_by_shop_by_created_asc(shop.shop_id)
        shelves = await ShopShelf.list_active_by_shop_by_sort_asc(shop.shop_id)
        shelf_items = [
            {
                "id": shelf.shop_shelf_id,
                "kind": shelf.kind.value,
                "layout": shelf.layout.value,
                "placement": shelf.placement.value,
                "title": shelf.title,
                "subtitle": shelf.subtitle,
                "category_id": shelf.category_id or "",
                "product_ids": await self._feed.resolve_shelf_products(
                    shop.shop_id, shelf
                ),
            }
            for shelf in shelves
        ]
        banners = await ShopBanner.list_active_by_shop_by_sort_asc(shop.shop_id)
        features = normalize_shop_features(shop.features)
        return {
            "slug": shop.slug,
            "company_id": shop.company_id,
            "name": shop.name,
            "description": shop.description,
            "kind": shop.kind.value,
            "logo_file_id": shop.logo_file_id,
            "cover_file_id": shop.cover_file_id,
            "phone": shop.phone,
            "city": shop.city,
            "address": shop.address,
            "shop_lat": shop.lat,
            "shop_lng": shop.lng,
            "working_hours": shop.working_hours,
            "timezone": shop.timezone,
            "delivery_enabled": shop.delivery_enabled,
            "pickup_enabled": shop.pickup_enabled,
            "onsite_enabled": shop.onsite_enabled,
            "tables": [
                {"id": t.shop_table_id, "label": t.label} for t in tables
            ],
            "delivery_zone": shop.delivery_zone,
            "delivery_fee_minor": shop.delivery_fee_minor,
            "min_order_minor": shop.min_order_minor,
            "currency": shop.currency,
            "theme": normalize_shop_theme(shop.theme),
            "features": features,
            "rating": (
                await self._feed.rating_summary(shop.shop_id)
                if features.get("reviews")
                else {"avg": None, "count": 0}
            ),
            "feedback_chips": (
                {
                    "pos": feedback_chip_labels(positive=True),
                    "neg": feedback_chip_labels(positive=False),
                }
                if features.get("reviews")
                else {}
            ),
            # Параметры программы для подписей UI («каждый N-й заказ — скидка»).
            "loyalty": (
                {
                    "orders_goal": program.orders_goal,
                    "reward_kind": ShopLoyaltyRewardKind(program.reward_kind).value,
                    "reward_value": program.reward_value,
                }
                if features.get("loyalty")
                and (program := await self._loyalty.program_or_default(shop.shop_id))
                else None
            ),
            "shelves": shelf_items,
            "banners": [
                {
                    "id": banner.shop_banner_id,
                    "title": banner.title,
                    "subtitle": banner.subtitle,
                    "image_file_id": banner.image_file_id,
                    "link": banner.link,
                    "window": dict(banner.display_window),
                }
                for banner in banners
            ],
            "badge_defs": {
                b["key"]: {"label": b["label"], "icon_path": BADGE_ICONS.get(b["icon"], "")}
                for b in shop.badges
            },
            "promos": [
                {
                    "id": promo.shop_promo_id,
                    "name": promo.name,
                    "condition": promo.condition,
                    "action": promo.action,
                }
                for promo in promos
            ],
            "modifier_nested_groups": {
                ag.group.shop_modifier_group_id: {
                    "id": ag.group.shop_modifier_group_id,
                    "name": ag.group.name,
                    "kind": ag.group.kind.value,
                    "selection_mode": ag.group.selection_mode.value,
                    "min_selected": ag.min_selected,
                    "max_selected": ag.max_selected,
                    "price_mode": ag.group.price_mode.value,
                    "options": [
                        {
                            "id": o.shop_modifier_option_id,
                            "name": o.name,
                            "price_minor": o.price_minor,
                            "photo_file_id": o.photo_file_id,
                            "nutrition_delta": dict(o.nutrition_delta),
                            "is_default": o.is_default,
                            "max_per_option": o.max_per_option,
                            "nested_group_id": o.nested_group_id,
                        }
                        for o in ag.options
                        if o.is_available
                    ],
                }
                for ag in modifier_tree.get("__nested__", [])
            },
            "categories": [
                {
                    "id": c.shop_category_id,
                    "parent_id": c.parent_id,
                    "name": c.name,
                    "sort": c.sort,
                }
                for c in categories
                if c.is_active
            ],
            "products": [
                {
                    "id": p.product_id,
                    "category_id": p.category_id,
                    "name": resolved[p.product_id].name,
                    "description": resolved[p.product_id].description,
                    "portion": p.portion,
                    "badges": list(p.badges),
                    "price_minor": p.price_minor,
                    "price_from_minor": min_price_minor(
                        p, modifier_tree.get(p.product_id, [])
                    ),
                    "photo_file_id": (
                        resolved[p.product_id].image_file_ids[0]
                        if resolved[p.product_id].image_file_ids
                        else None
                    ),
                    "nutrition": dict(p.nutrition),
                    "ingredients": list(p.ingredients),
                    "allergens": list(p.allergens),
                    "is_available": p.is_available,
                    "modifier_groups": [
                        {
                            "id": ag.group.shop_modifier_group_id,
                            "name": ag.group.name,
                            "kind": ag.group.kind.value,
                            "selection_mode": ag.group.selection_mode.value,
                            "min_selected": ag.min_selected,
                            "max_selected": ag.max_selected,
                            "price_mode": ag.group.price_mode.value,
                            "options": [
                                {
                                    "id": o.shop_modifier_option_id,
                                    "name": o.name,
                                    "price_minor": o.price_minor,
                                    "photo_file_id": o.photo_file_id,
                                    "nutrition_delta": dict(o.nutrition_delta),
                                    "is_default": o.is_default,
                                    "max_per_option": o.max_per_option,
                                    "nested_group_id": o.nested_group_id,
                                }
                                for o in ag.options
                                if o.is_available
                            ],
                        }
                        for ag in modifier_tree.get(p.product_id, [])
                    ],
                }
                for p in products
            ],
        }

    async def invalidate_snapshot(self, slug: str) -> None:
        """Удаляем по известному slug даже после soft delete магазина."""
        _ = await self._redis.delete(f"{_SNAPSHOT_KEY_PREFIX}{slug}")

    def snapshot_etag(self, snapshot: JsonObject) -> str:
        """ETag снапшота — условные запросы анонимных читателей."""
        digest = hashlib.sha256(
            json.dumps(snapshot, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()[:16]
        return f'{_ETAG_PREFIX}{digest}"'

    async def _resolve_slug(self, hostname: str) -> str | None:
        """Host → slug: tenant-ключ Redis, мис — БД (slug-суффикс или домен)."""
        key = f"{_TENANT_KEY_PREFIX}{hostname}"
        cached = await self._redis.get(key)
        if cached is not None:
            return None if cached == _NEGATIVE_MARKER else cached
        slug = await self._resolve_slug_db(hostname)
        _ = await self._redis.set(
            key,
            slug if slug is not None else _NEGATIVE_MARKER,
            ttl=self._settings.storefront_negative_ttl_seconds
            if slug is None
            else self._settings.storefront_snapshot_ttl_seconds,
        )
        return slug

    async def _resolve_slug_db(self, hostname: str) -> str | None:
        suffix = self._settings.storefront_domain_suffix
        if suffix and hostname.endswith(f".{suffix}"):
            candidate = hostname[: -(len(suffix) + 1)]
            if candidate and "." not in candidate:
                company = await Company.by_subdomain(candidate)
                if company is not None:
                    shop = await Shop.get_published_by_company_by_updated_desc(company.company_id)
                    return None if shop is None else shop.slug
                shop = await Shop.get_by_slug(candidate)
                if shop is not None:
                    return candidate
        domain = await ShopDomain.get_by_domain(hostname)
        if domain is not None and domain.status == ShopDomainStatus.ACTIVE:
            shop = await Shop.get_by_id(domain.shop_id)
            if shop is not None:
                return shop.slug
        return None

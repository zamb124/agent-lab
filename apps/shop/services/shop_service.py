"""ShopService — сценарии витрины: CRUD магазина, slug, публикация, домены."""

from __future__ import annotations

from apps.shop.config import ShopSettings
from apps.shop.models import (
    ModifierGroupKind,
    ModifierPriceMode,
    ModifierSelectionMode,
    Shop,
    ShopCategory,
    ShopDomain,
    ShopModifierGroup,
    ShopModifierOption,
    ShopProduct,
    ShopProductModifierGroup,
    ShopPromo,
    ShopStatus,
    ShopTable,
)
from apps.shop.models.api import (
    ShopBadge,
    ShopCategoryCreateRequest,
    ShopCategoryReorderItem,
    ShopCategoryUpdateRequest,
    ShopCreateRequest,
    ShopModifierGroupCreateRequest,
    ShopModifierGroupUpdateRequest,
    ShopModifierOptionCreateRequest,
    ShopModifierOptionUpdateRequest,
    ShopNutrition,
    ShopProductCreateRequest,
    ShopProductResponse,
    ShopProductsImportRequest,
    ShopProductUpdateRequest,
    ShopPromoCreateRequest,
    ShopPromoUpdateRequest,
    ShopTableCreateRequest,
    ShopTableUpdateRequest,
    ShopUpdateRequest,
)
from apps.shop.models.badge_icons import BADGE_ICONS, DEFAULT_SHOP_BADGES
from apps.shop.models.common import DOMAIN_PATTERN, SLUG_PATTERN
from apps.shop.models.enums import SHOP_ALLERGENS, PromoStacking
from apps.shop.services.seller import require_seller
from core.catalog.contracts import CatalogOverlay, CatalogScope, ResolvedProduct
from core.catalog.models import CatalogProductOverride, CatalogUom
from core.catalog.service import CatalogService
from core.errors.boundary import (
    PlatformBoundaryError,
    PlatformConflictError,
    PlatformNotFoundError,
)
from core.types import JsonValue
from core.utils.ids import generate_id
from core.utils.time import utcnow


class _Keep:
    """Sentinel «поле не входило в PATCH» при мерже overlay."""


_KEEP = _Keep()


_INGREDIENT_MAX = 40
_INGREDIENT_LEN = 120


def _string_patch(raw: JsonValue, *, code: str) -> list[str]:
    if not isinstance(raw, list):
        raise PlatformBoundaryError("list is invalid", error_code=code)
    items: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise PlatformBoundaryError("list is invalid", error_code=code)
        items.append(item)
    return items


def clean_shop_ingredients(items: list[str]) -> list[str]:
    """Непустые строки состава. Пустые отбрасываются. Сверх лимита — ошибка."""
    cleaned: list[str] = []
    for item in items:
        text = item.strip()
        if text == "":
            continue
        if len(text) > _INGREDIENT_LEN or len(cleaned) >= _INGREDIENT_MAX:
            raise PlatformBoundaryError(
                "Ingredient list is invalid", error_code="ingredient_invalid"
            )
        cleaned.append(text)
    return cleaned


def clean_shop_allergens(items: list[str]) -> list[str]:
    """Коды ``SHOP_ALLERGENS`` без повторов. Чужой код — ошибка."""
    cleaned: list[str] = []
    for item in items:
        if item not in SHOP_ALLERGENS:
            raise PlatformBoundaryError(
                "Allergen code is invalid", error_code="allergen_invalid"
            )
        if item not in cleaned:
            cleaned.append(item)
    return cleaned


def shop_scopes(shop_id: str) -> list[CatalogScope]:
    """Цепочка наследования витрины: эта витрина → все витрины → база."""
    return [CatalogScope(facet="shop", instance_id=shop_id), CatalogScope(facet="shop")]


def _listing_response(
    row: ShopProduct, resolved: ResolvedProduct
) -> ShopProductResponse:
    """Проводка листинга в wire-форму: фасет + эффективный контент."""
    return ShopProductResponse(
        shop_id=row.shop_id,
        product_id=row.product_id,
        category_id=row.category_id,
        name=resolved.name,
        description=resolved.description,
        portion=row.portion,
        badges=list(row.badges),
        price_minor=row.price_minor,
        photo_file_id=resolved.image_file_ids[0] if resolved.image_file_ids else None,
        image_file_ids=list(resolved.image_file_ids),
        sources=dict(resolved.sources),
        nutrition=ShopNutrition.model_validate(row.nutrition or {}),
        ingredients=list(row.ingredients),
        allergens=list(row.allergens),
        is_available=row.is_available,
        is_archived=resolved.product.is_archived,
        sort=row.sort,
    )


class ShopService:
    """Владелец магазина и его каталога: сценарии tenant'а ``Company``."""

    def __init__(self, settings: ShopSettings, catalog_service: CatalogService) -> None:
        self._settings: ShopSettings = settings
        self._catalog: CatalogService = catalog_service

    async def list_shops(self, company_id: str) -> list[Shop]:
        return await Shop.list_alive_by_company_by_updated_desc(company_id)

    async def create_shop(self, company_id: str, user_id: str, payload: ShopCreateRequest) -> Shop:
        slug = self._validate_slug(payload.slug)
        if await Shop.slug_exists(slug):
            raise PlatformConflictError(
                f"Slug {slug} is already taken", error_code="shop_slug_taken"
            )
        now = utcnow()
        shop = Shop(
            shop_id=generate_id("shop"),
            company_id=company_id,
            slug=slug,
            kind=payload.kind,
            name=payload.name,
            badges=[dict(b) for b in DEFAULT_SHOP_BADGES],
            lat=payload.lat,
            lng=payload.lng,
            created_by_user_id=user_id,
            created_at=now,
            updated_at=now,
        )
        return await Shop.create(shop)

    async def get_shop(self, company_id: str, shop_id: str) -> Shop:
        shop = await Shop.get_by_id(shop_id)
        if shop is None or shop.company_id != company_id:
            raise PlatformNotFoundError("Shop not found", error_code="shop_not_found")
        return shop

    async def update_shop(self, company_id: str, shop_id: str, payload: ShopUpdateRequest) -> Shop:
        shop = await self.get_shop(company_id, shop_id)
        patch: dict[str, JsonValue] = payload.model_dump(exclude_unset=True)
        _ = patch.pop("shop_id", None)
        if "badges" in patch:
            _ = patch.pop("badges")
            shop.badges = self._normalize_badges(payload.badges or [])
            await self._check_badge_references(shop)
        for field, value in patch.items():
            setattr(shop, field, value)
        if shop.status == ShopStatus.PUBLISHED and (shop.lat is None or shop.lng is None):
            raise PlatformConflictError(
                "Published shop requires a geo point",
                error_code="shop_point_required",
            )
        shop.updated_at = utcnow()
        _ = await shop.save()
        return shop

    @staticmethod
    def _normalize_badges(badges: list[ShopBadge]) -> list[dict[str, str]]:
        """Приводит набор меток к канону: уникальные ключи, иконка из каталога.

        Пустой ``key`` получает автогенерацию ``badge_N``.
        """
        normalized: list[dict[str, str]] = []
        seen: set[str] = set()
        for badge in badges:
            label = badge.label.strip()
            icon = badge.icon
            if icon not in BADGE_ICONS or not label:
                raise PlatformNotFoundError("Badge icon not found", error_code="badge_icon_not_found")
            key = badge.key
            if not key:
                n = len(seen) + 1
                while f"badge_{n}" in seen:
                    n += 1
                key = f"badge_{n}"
            if key in seen:
                raise PlatformConflictError("Badge key is duplicated", error_code="badge_key_duplicated")
            seen.add(key)
            normalized.append({"key": key, "label": label, "icon": icon})
        return normalized

    async def _check_badge_references(self, shop: Shop) -> None:
        keys = {b["key"] for b in shop.badges}
        products = await ShopProduct.list_by_shop_by_sort_asc(shop.shop_id)
        orphans = [p.product_id for p in products if any(b not in keys for b in p.badges)]
        if orphans:
            raise PlatformConflictError(
                f"Badges still referenced by products: {', '.join(orphans[:3])}",
                error_code="badge_in_use",
            )

    async def publish_shop(self, company_id: str, shop_id: str) -> Shop:
        """Публикация: витрина появляется в снапшотах и агрегаторе."""
        shop = await self.get_shop(company_id, shop_id)
        _ = await require_seller(shop)
        if shop.status == ShopStatus.PUBLISHED:
            return shop
        if not shop.name:
            raise PlatformConflictError(
                "Shop name is required before publishing",
                error_code="shop_incomplete",
            )
        if shop.lat is None or shop.lng is None:
            raise PlatformConflictError(
                "Shop geo point is required before publishing",
                error_code="shop_point_required",
            )
        shop.status = ShopStatus.PUBLISHED
        shop.published_at = utcnow()
        shop.updated_at = utcnow()
        _ = await shop.save()
        return shop

    async def suspend_shop(self, company_id: str, shop_id: str) -> Shop:
        shop = await self.get_shop(company_id, shop_id)
        shop.status = ShopStatus.SUSPENDED
        shop.updated_at = utcnow()
        _ = await shop.save()
        return shop

    async def delete_shop(self, company_id: str, shop_id: str) -> Shop:
        shop = await self.get_shop(company_id, shop_id)
        shop.deleted_at = utcnow()
        shop.status = ShopStatus.DRAFT
        shop.updated_at = utcnow()
        _ = await shop.save()
        return shop

    # --- Столы зала (заказ «в заведении») ---

    async def list_tables(self, company_id: str, shop_id: str) -> list[ShopTable]:
        _ = await self.get_shop(company_id, shop_id)
        return await ShopTable.list_by_shop_by_created_asc(shop_id)

    async def create_table(
        self, company_id: str, shop_id: str, payload: ShopTableCreateRequest
    ) -> ShopTable:
        _ = await self.get_shop(company_id, shop_id)
        now = utcnow()
        table = ShopTable(
            shop_table_id=generate_id("shoptable"),
            shop_id=shop_id,
            label=payload.label,
            created_at=now,
            updated_at=now,
        )
        return await ShopTable.create(table)

    async def update_table(
        self,
        company_id: str,
        shop_id: str,
        table_id: str,
        payload: ShopTableUpdateRequest,
    ) -> ShopTable:
        _ = await self.get_shop(company_id, shop_id)
        table = await ShopTable.get_by_id(table_id)
        if table is None or table.shop_id != shop_id:
            raise PlatformNotFoundError("Table not found", error_code="table_not_found")
        table.label = payload.label
        table.updated_at = utcnow()
        _ = await table.save()
        return table

    async def delete_table(self, company_id: str, shop_id: str, table_id: str) -> None:
        """Удаление стола: QR-карточка перестаёт вести в витрину со столом,
        заказы со снапшотом ``table_label`` не трогаются."""
        _ = await self.get_shop(company_id, shop_id)
        table = await ShopTable.get_by_id(table_id)
        if table is None or table.shop_id != shop_id:
            raise PlatformNotFoundError("Table not found", error_code="table_not_found")
        _ = await table.delete()

    # --- Каталог ---

    async def list_categories(self, company_id: str, shop_id: str) -> list[ShopCategory]:
        _ = await self.get_shop(company_id, shop_id)
        return await ShopCategory.list_by_shop_by_sort_asc(shop_id)

    async def create_category(
        self, company_id: str, shop_id: str, payload: ShopCategoryCreateRequest
    ) -> ShopCategory:
        _ = await self.get_shop(company_id, shop_id)
        if payload.parent_id is not None:
            parent = await ShopCategory.get_by_id(payload.parent_id)
            if parent is None or parent.shop_id != shop_id:
                raise PlatformNotFoundError(
                    "Category not found", error_code="category_not_found"
                )
        now = utcnow()
        category = ShopCategory(
            shop_category_id=generate_id("shopcat"),
            shop_id=shop_id,
            parent_id=payload.parent_id,
            name=payload.name,
            sort=await ShopCategory.next_sort_by_sort_desc(shop_id, payload.parent_id),
            created_at=now,
            updated_at=now,
        )
        return await ShopCategory.create(category)

    async def update_category(
        self, company_id: str, shop_id: str, category_id: str, payload: ShopCategoryUpdateRequest
    ) -> ShopCategory:
        _ = await self.get_shop(company_id, shop_id)
        category = await ShopCategory.get_by_id(category_id)
        if category is None or category.shop_id != shop_id:
            raise PlatformNotFoundError("Category not found", error_code="category_not_found")
        patch: dict[str, JsonValue] = payload.model_dump(exclude_unset=True)
        _ = patch.pop("shop_id", None)
        _ = patch.pop("shop_category_id", None)
        for field, value in patch.items():
            setattr(category, field, value)
        category.updated_at = utcnow()
        _ = await category.save()
        return category

    async def reorder_categories(
        self, company_id: str, shop_id: str, items: list[ShopCategoryReorderItem]
    ) -> None:
        """Заменяет дерево категорий целиком: parent_id каждого узла и
        sort — позиция среди siblings в порядке обхода ``items``.

        ``items`` обязан содержать все категории магазина ровно по разу,
        каждый ``parent_id`` — либо ``None``, либо id из ``items`` без циклов.
        """
        _ = await self.get_shop(company_id, shop_id)
        categories = await ShopCategory.list_by_shop_by_sort_asc(shop_id)
        by_id = {c.shop_category_id: c for c in categories}
        item_ids = [i.category_id for i in items]
        if len(set(item_ids)) != len(item_ids) or set(item_ids) != set(by_id):
            raise PlatformConflictError(
                "Reorder must include every category exactly once",
                error_code="categories_reorder_incomplete",
            )
        parent_of = {i.category_id: i.parent_id for i in items}
        if any(pid is not None and pid not in by_id for pid in parent_of.values()):
            raise PlatformNotFoundError("Category not found", error_code="category_not_found")
        for start in item_ids:
            seen: set[str] = set()
            node: str | None = start
            while node is not None:
                if node in seen:
                    raise PlatformConflictError(
                        "Category tree contains a cycle", error_code="category_cycle"
                    )
                seen.add(node)
                node = parent_of[node]
        groups: dict[str | None, list[str]] = {}
        for item in items:
            groups.setdefault(item.parent_id, []).append(item.category_id)
        now = utcnow()
        for parent_id, sibling_ids in groups.items():
            for sort, category_id in enumerate(sibling_ids):
                category = by_id[category_id]
                if category.parent_id != parent_id or category.sort != sort:
                    category.parent_id = parent_id
                    category.sort = sort
                    category.updated_at = now
                    _ = await category.save()

    async def delete_category(self, company_id: str, shop_id: str, category_id: str) -> None:
        """Удаляет категорию, поднимая детей и товары на уровень её родителя."""
        _ = await self.get_shop(company_id, shop_id)
        category = await ShopCategory.get_by_id(category_id)
        if category is None or category.shop_id != shop_id:
            raise PlatformNotFoundError("Category not found", error_code="category_not_found")
        now = utcnow()
        children = await ShopCategory.list_children_by_parent_by_sort_asc(
            shop_id, category_id
        )
        if children:
            next_sort = await ShopCategory.next_sort_by_sort_desc(
                shop_id, category.parent_id
            )
            for child in children:
                child.parent_id = category.parent_id
                child.sort = next_sort
                next_sort += 1
                child.updated_at = now
                _ = await child.save()
        products = await ShopProduct.list_by_category_by_sort_asc(shop_id, category_id)
        if products:
            next_sort = await ShopProduct.next_sort_by_sort_desc(
                shop_id, category.parent_id
            )
            for product in products:
                product.category_id = category.parent_id
                product.sort = next_sort
                next_sort += 1
                product.updated_at = now
                _ = await product.save()
        _ = await category.delete()

    async def list_products(
        self, company_id: str, shop_id: str
    ) -> list[ShopProductResponse]:
        _ = await self.get_shop(company_id, shop_id)
        return await self._list_listings(company_id, shop_id)

    async def _list_listings(
        self, company_id: str, shop_id: str
    ) -> list[ShopProductResponse]:
        rows = await ShopProduct.list_by_shop_by_sort_asc(shop_id)
        resolved = await self._resolve_rows(company_id, shop_id, rows)
        return [_listing_response(row, resolved[row.product_id]) for row in rows]

    async def _resolve_rows(
        self, company_id: str, shop_id: str, rows: list[ShopProduct]
    ) -> dict[str, ResolvedProduct]:
        resolved = await self._catalog.resolve_many(
            company_id=company_id,
            product_ids=[row.product_id for row in rows],
            scopes=shop_scopes(shop_id),
        )
        missing = [row.product_id for row in rows if row.product_id not in resolved]
        if missing:
            raise PlatformConflictError(
                f"Listings reference missing catalog products: {missing}",
                error_code="product_orphan",
            )
        return resolved

    async def get_listing(
        self, company_id: str, shop_id: str, product_id: str
    ) -> ShopProductResponse:
        _ = await self.get_shop(company_id, shop_id)
        row = await ShopProduct.by_shop_and_product(shop_id, product_id)
        if row is None:
            raise PlatformNotFoundError("Product not found", error_code="product_not_found")
        resolved = await self._resolve_rows(company_id, shop_id, [row])
        return _listing_response(row, resolved[row.product_id])

    async def create_product(
        self, company_id: str, shop_id: str, payload: ShopProductCreateRequest
    ) -> ShopProductResponse:
        """«Подключить или создать»: ``product_id`` — аттач карточки
        каталога, иначе новая мастер-карта. Отличные от базы
        name/description/photo при аттаче пишутся overlay'ом витрины."""
        shop = await self.get_shop(company_id, shop_id)
        if payload.category_id is not None:
            category = await ShopCategory.get_by_id(payload.category_id)
            if category is None or category.shop_id != shop_id:
                raise PlatformNotFoundError("Category not found", error_code="category_not_found")
        photo_ids = [payload.photo_file_id] if payload.photo_file_id else []
        if payload.product_id is not None:
            product = await self._catalog.get_product(
                company_id=company_id, product_id=payload.product_id
            )
            if product.is_archived:
                raise PlatformConflictError(
                    "Product is archived", error_code="product_archived"
                )
            if await ShopProduct.by_shop_and_product(shop_id, product.product_id) is not None:
                raise PlatformConflictError(
                    "Product already in this shop", error_code="product_attached"
                )
            product_id = product.product_id
            overlay = CatalogOverlay(
                name=payload.name if payload.name != product.name else None,
                description=(
                    payload.description
                    if payload.description != product.description
                    else None
                ),
                image_file_ids=(
                    photo_ids
                    if photo_ids and photo_ids != product.image_file_ids
                    else None
                ),
            )
        else:
            await self._catalog.ensure_company_uoms(company_id=company_id)
            uom = await CatalogUom.by_name(company_id, "Units")
            if uom is None:
                raise PlatformConflictError(
                    "Reference uoms are missing", error_code="uom_missing"
                )
            product = await self._catalog.create_product(
                company_id=company_id,
                name=payload.name,
                description=payload.description,
                image_file_ids=photo_ids,
                uom_id=uom.uom_id,
            )
            product_id = product.product_id
            overlay = CatalogOverlay()
        if not overlay.is_empty:
            _ = await self._catalog.set_overlay(
                company_id=company_id,
                product_id=product_id,
                scope=CatalogScope(facet="shop", instance_id=shop_id),
                overlay=overlay,
                resolve_scopes=shop_scopes(shop_id),
            )
        now = utcnow()
        row = ShopProduct(
            shop_product_id=generate_id("shopprod"),
            shop_id=shop_id,
            product_id=product_id,
            category_id=payload.category_id,
            portion=payload.portion,
            badges=self._validate_product_badges(shop, payload.badges),
            price_minor=payload.price_minor,
            nutrition=payload.nutrition.model_dump(exclude_none=True),
            ingredients=clean_shop_ingredients(payload.ingredients),
            allergens=clean_shop_allergens(payload.allergens),
            sort=await ShopProduct.next_sort_by_sort_desc(shop_id, payload.category_id),
            created_at=now,
            updated_at=now,
        )
        _ = await ShopProduct.create(row)
        resolved = await self._resolve_rows(company_id, shop_id, [row])
        return _listing_response(row, resolved[row.product_id])

    async def import_products(
        self, company_id: str, shop_id: str, payload: ShopProductsImportRequest
    ) -> list[str]:
        """Пакетное создание товаров одной командой — импорт меню из текста.

        Точное совпадение имени в каталоге (case-insensitive) — аттач
        существующей карточки, иначе новая мастер-карта. Возвращает
        ``product_id`` созданных листингов (дубли пропускаются).
        """
        _ = await self.get_shop(company_id, shop_id)
        if payload.category_id is not None:
            category = await ShopCategory.get_by_id(payload.category_id)
            if category is None or category.shop_id != shop_id:
                raise PlatformNotFoundError("Category not found", error_code="category_not_found")
        await self._catalog.ensure_company_uoms(company_id=company_id)
        uom = await CatalogUom.by_name(company_id, "Units")
        if uom is None:
            raise PlatformConflictError(
                "Reference uoms are missing", error_code="uom_missing"
            )
        now = utcnow()
        base_sort = await ShopProduct.next_sort_by_sort_desc(shop_id, payload.category_id)
        created: list[str] = []
        for index, item in enumerate(payload.items):
            candidates = await self._catalog.suggest_duplicates(
                company_id=company_id, name=item.name
            )
            product_id = next(
                (c.product_id for c in candidates if c.name.lower() == item.name.lower()),
                None,
            )
            base_description = ""
            if product_id is None:
                product = await self._catalog.create_product(
                    company_id=company_id,
                    name=item.name,
                    description=item.description,
                    uom_id=uom.uom_id,
                )
                product_id = product.product_id
                base_description = product.description
            else:
                existing = await self._catalog.get_product(
                    company_id=company_id, product_id=product_id
                )
                base_description = existing.description
            if await ShopProduct.by_shop_and_product(shop_id, product_id) is not None:
                continue
            _ = await ShopProduct.create(
                ShopProduct(
                    shop_product_id=generate_id("shopprod"),
                    shop_id=shop_id,
                    product_id=product_id,
                    category_id=payload.category_id,
                    portion=item.portion,
                    price_minor=item.price_minor,
                    sort=base_sort + index,
                    created_at=now,
                    updated_at=now,
                )
            )
            if item.description and item.description != base_description:
                await self.write_shop_overlay(
                    company_id,
                    shop_id,
                    product_id,
                    description=item.description,
                )
            created.append(product_id)
        return created

    async def update_product(
        self, company_id: str, shop_id: str, product_id: str, payload: ShopProductUpdateRequest
    ) -> ShopProductResponse:
        shop = await self.get_shop(company_id, shop_id)
        product = await ShopProduct.by_shop_and_product(shop_id, product_id)
        if product is None:
            raise PlatformNotFoundError("Product not found", error_code="product_not_found")
        patch: dict[str, JsonValue] = payload.model_dump(exclude_unset=True)
        _ = patch.pop("shop_id", None)
        _ = patch.pop("shop_product_id", None)
        _ = patch.pop("product_id", None)
        content_name = patch.pop("name", None)
        content_description = patch.pop("description", None)
        content_photo = patch.pop("photo_file_id", None)
        nutrition = patch.get("nutrition")
        if isinstance(nutrition, dict):
            patch["nutrition"] = {k: v for k, v in nutrition.items() if v is not None}
        if "badges" in patch:
            patch["badges"] = self._validate_product_badges(shop, payload.badges or [])
        if "ingredients" in patch:
            patch["ingredients"] = clean_shop_ingredients(
                _string_patch(patch["ingredients"], code="ingredient_invalid")
            )
        if "allergens" in patch:
            patch["allergens"] = clean_shop_allergens(
                _string_patch(patch["allergens"], code="allergen_invalid")
            )
        if "category_id" in patch and patch["category_id"] != product.category_id:
            category_patch = patch["category_id"]
            if category_patch is not None:
                if not isinstance(category_patch, str):
                    raise PlatformBoundaryError(
                        "category_id must be a string", error_code="product_invalid"
                    )
                category = await ShopCategory.get_by_id(category_patch)
                if category is None or category.shop_id != shop_id:
                    raise PlatformNotFoundError("Category not found", error_code="category_not_found")
            patch["sort"] = await ShopProduct.next_sort_by_sort_desc(shop_id, category_patch)
        for field, value in patch.items():
            setattr(product, field, value)
        product.updated_at = utcnow()
        _ = await product.save()
        if (
            "name" in payload.model_fields_set
            or "description" in payload.model_fields_set
            or "photo_file_id" in payload.model_fields_set
        ):
            await self.write_shop_overlay(
                company_id,
                shop_id,
                product.product_id,
                name=content_name if "name" in payload.model_fields_set else _KEEP,
                description=content_description
                if "description" in payload.model_fields_set
                else _KEEP,
                photo_file_id=content_photo
                if "photo_file_id" in payload.model_fields_set
                else _KEEP,
            )
        resolved = await self._resolve_rows(company_id, shop_id, [product])
        return _listing_response(product, resolved[product.product_id])

    async def write_shop_overlay(
        self,
        company_id: str,
        shop_id: str,
        product_id: str,
        *,
        name: JsonValue | _Keep = _KEEP,
        description: JsonValue | _Keep = _KEEP,
        photo_file_id: JsonValue | _Keep = _KEEP,
    ) -> None:
        """Мерж контентных полей в overlay витрины: ``_KEEP`` — не трогаем,
        значение — замена, ``None``/пустой photo — сброс в наследование."""
        row = await CatalogProductOverride.by_scope(
            company_id, product_id, "shop", shop_id
        )
        overlay = CatalogOverlay(
            name=row.name if row is not None else None,
            description=row.description if row is not None else None,
            image_file_ids=row.image_file_ids if row is not None else None,
        )
        if not isinstance(name, _Keep):
            overlay.name = name if isinstance(name, str) and name else None
        if not isinstance(description, _Keep):
            overlay.description = (
                description if isinstance(description, str) and description else None
            )
        if not isinstance(photo_file_id, _Keep):
            overlay.image_file_ids = (
                [photo_file_id]
                if isinstance(photo_file_id, str) and photo_file_id
                else None
            )
        _ = await self._catalog.set_overlay(
            company_id=company_id,
            product_id=product_id,
            scope=CatalogScope(facet="shop", instance_id=shop_id),
            overlay=overlay,
            resolve_scopes=shop_scopes(shop_id),
        )

    @staticmethod
    def _validate_product_badges(shop: Shop, badges: list[str]) -> list[str]:
        """Ключи меток позиции должны существовать в наборе магазина."""
        keys = {b["key"] for b in shop.badges}
        if any(b not in keys for b in badges):
            raise PlatformNotFoundError("Badge not found", error_code="badge_not_found")
        return list(badges)

    async def reorder_products(self, company_id: str, shop_id: str, product_ids: list[str]) -> None:
        """Перестановка позиций внутри списка: ids получают отсортированные
        sort-значения в новом порядке — позиции вне списка не трогаем."""
        _ = await self.get_shop(company_id, shop_id)
        products = await ShopProduct.list_by_shop_by_sort_asc(shop_id)
        by_id = {p.product_id: p for p in products}
        if any(pid not in by_id for pid in product_ids):
            raise PlatformNotFoundError("Product not found", error_code="product_not_found")
        ordered = [by_id[pid] for pid in product_ids]
        sorts = sorted(p.sort for p in ordered)
        for product, sort in zip(ordered, sorts, strict=True):
            if product.sort != sort:
                product.sort = sort
                product.updated_at = utcnow()
                _ = await product.save()

    async def delete_product(self, company_id: str, shop_id: str, product_id: str) -> None:
        """Снять листинг с витрины; мастер-карта каталога остаётся."""
        _ = await self.get_shop(company_id, shop_id)
        product = await ShopProduct.by_shop_and_product(shop_id, product_id)
        if product is None:
            raise PlatformNotFoundError("Product not found", error_code="product_not_found")
        _ = await product.delete()

    # --- Модификаторы ---

    async def _get_modifier_group(self, shop_id: str, group_id: str) -> ShopModifierGroup:
        group = await ShopModifierGroup.get_by_id(group_id)
        if group is None or group.shop_id != shop_id:
            raise PlatformNotFoundError(
                "Modifier group not found", error_code="modifier_group_not_found"
            )
        return group

    async def _get_modifier_option(self, shop_id: str, option_id: str) -> ShopModifierOption:
        option = await ShopModifierOption.get_by_id(option_id)
        if option is None:
            raise PlatformNotFoundError(
                "Modifier option not found", error_code="modifier_not_found"
            )
        _ = await self._get_modifier_group(shop_id, option.group_id)
        return option

    async def list_modifier_groups_by_sort_asc(
        self, company_id: str, shop_id: str
    ) -> list[tuple[ShopModifierGroup, list[ShopModifierOption], list[str]]]:
        _ = await self.get_shop(company_id, shop_id)
        groups = await ShopModifierGroup.list_by_shop_by_sort_asc(shop_id)
        if not groups:
            return []
        group_ids = [g.shop_modifier_group_id for g in groups]
        options = await ShopModifierOption.list_for_groups_by_sort_asc(group_ids)
        by_group: dict[str, list[ShopModifierOption]] = {}
        for o in options:
            by_group.setdefault(o.group_id, []).append(o)
        links = await ShopProductModifierGroup.list_by_groups(group_ids)
        products_by_group: dict[str, list[str]] = {}
        for link in links:
            products_by_group.setdefault(link.group_id, []).append(link.product_id)
        return [
            (
                g,
                by_group.get(g.shop_modifier_group_id, []),
                products_by_group.get(g.shop_modifier_group_id, []),
            )
            for g in groups
        ]

    async def create_modifier_group(
        self, company_id: str, shop_id: str, payload: ShopModifierGroupCreateRequest
    ) -> ShopModifierGroup:
        _ = await self.get_shop(company_id, shop_id)
        now = utcnow()
        group = ShopModifierGroup(
            shop_modifier_group_id=generate_id("shopmodgrp"),
            shop_id=shop_id,
            name=payload.name,
            description=payload.description,
            kind=ModifierGroupKind(payload.kind),
            selection_mode=ModifierSelectionMode(payload.selection_mode),
            min_selected=payload.min_selected,
            max_selected=payload.max_selected,
            price_mode=ModifierPriceMode(payload.price_mode),
            created_at=now,
            updated_at=now,
        )
        return await ShopModifierGroup.create(group)

    async def update_modifier_group(
        self,
        company_id: str,
        shop_id: str,
        group_id: str,
        payload: ShopModifierGroupUpdateRequest,
    ) -> ShopModifierGroup:
        _ = await self.get_shop(company_id, shop_id)
        group = await self._get_modifier_group(shop_id, group_id)
        patch: dict[str, JsonValue] = payload.model_dump(exclude_unset=True)
        _ = patch.pop("shop_id", None)
        _ = patch.pop("shop_modifier_group_id", None)
        if "selection_mode" in patch and patch["selection_mode"] is not None:
            patch["selection_mode"] = ModifierSelectionMode(patch["selection_mode"])
        for field, value in patch.items():
            setattr(group, field, value)
        group.updated_at = utcnow()
        _ = await group.save()
        return group

    async def delete_modifier_group(self, company_id: str, shop_id: str, group_id: str) -> None:
        _ = await self.get_shop(company_id, shop_id)
        group = await self._get_modifier_group(shop_id, group_id)
        links = await ShopProductModifierGroup.list_by_groups([group_id])
        for link in links:
            _ = await link.delete()
        options = await ShopModifierOption.list_by_group_by_sort_asc(group_id)
        for option in options:
            _ = await option.delete()
        _ = await group.delete()

    async def create_modifier_option(
        self,
        company_id: str,
        shop_id: str,
        group_id: str,
        payload: ShopModifierOptionCreateRequest,
    ) -> ShopModifierOption:
        _ = await self.get_shop(company_id, shop_id)
        _ = await self._get_modifier_group(shop_id, group_id)
        if payload.nested_group_id:
            _ = await self._get_modifier_group(shop_id, payload.nested_group_id)
            if payload.nested_group_id == group_id:
                raise PlatformConflictError(
                    "Group cannot nest itself", error_code="modifiers_invalid"
                )
        existing = await ShopModifierOption.list_by_group_by_sort_asc(group_id)
        now = utcnow()
        option = ShopModifierOption(
            shop_modifier_option_id=generate_id("shopmodopt"),
            group_id=group_id,
            name=payload.name,
            price_minor=payload.price_minor,
            photo_file_id=payload.photo_file_id,
            nutrition_delta=payload.nutrition_delta.model_dump(exclude_none=True),
            is_default=payload.is_default,
            max_per_option=payload.max_per_option,
            nested_group_id=payload.nested_group_id,
            external_id=payload.external_id,
            sort=(max((o.sort for o in existing), default=-1) + 1),
            created_at=now,
            updated_at=now,
        )
        return await ShopModifierOption.create(option)

    async def update_modifier_option(
        self,
        company_id: str,
        shop_id: str,
        option_id: str,
        payload: ShopModifierOptionUpdateRequest,
    ) -> ShopModifierOption:
        _ = await self.get_shop(company_id, shop_id)
        option = await self._get_modifier_option(shop_id, option_id)
        patch: dict[str, JsonValue] = payload.model_dump(exclude_unset=True)
        _ = patch.pop("shop_id", None)
        _ = patch.pop("shop_modifier_option_id", None)
        nutrition_delta = patch.get("nutrition_delta")
        if isinstance(nutrition_delta, dict):
            patch["nutrition_delta"] = {
                k: v for k, v in nutrition_delta.items() if v is not None
            }
        for field, value in patch.items():
            setattr(option, field, value)
        option.updated_at = utcnow()
        _ = await option.save()
        return option

    async def delete_modifier_option(self, company_id: str, shop_id: str, option_id: str) -> None:
        _ = await self.get_shop(company_id, shop_id)
        option = await self._get_modifier_option(shop_id, option_id)
        _ = await option.delete()

    async def attach_modifier_group(
        self,
        company_id: str,
        shop_id: str,
        product_id: str,
        group_id: str,
        min_selected: int | None,
        max_selected: int | None,
    ) -> None:
        _ = await self.get_shop(company_id, shop_id)
        product = await ShopProduct.by_shop_and_product(shop_id, product_id)
        if product is None:
            raise PlatformNotFoundError("Product not found", error_code="product_not_found")
        _ = await self._get_modifier_group(shop_id, group_id)
        existing = await ShopProductModifierGroup.get_link(
            shop_id, product_id, group_id
        )
        if existing is not None:
            existing.min_selected = min_selected
            existing.max_selected = max_selected
            _ = await existing.save()
            return
        links = await ShopProductModifierGroup.list_by_product_by_sort_asc(
            shop_id, product_id
        )
        _ = await ShopProductModifierGroup.create(
            ShopProductModifierGroup(
                shop_id=shop_id,
                product_id=product_id,
                group_id=group_id,
                sort=(max((link.sort for link in links), default=-1) + 1),
                min_selected=min_selected,
                max_selected=max_selected,
            )
        )

    async def detach_modifier_group(
        self,
        company_id: str,
        shop_id: str,
        product_id: str,
        group_id: str,
    ) -> None:
        _ = await self.get_shop(company_id, shop_id)
        link = await ShopProductModifierGroup.get_link(shop_id, product_id, group_id)
        if link is None:
            raise PlatformNotFoundError(
                "Modifier group is not attached",
                error_code="modifier_link_not_found",
            )
        _ = await self._get_modifier_group(shop_id, group_id)
        _ = await link.delete()

    # --- Акции ---

    async def _get_promo(self, shop_id: str, promo_id: str) -> ShopPromo:
        promo = await ShopPromo.get_by_id(promo_id)
        if promo is None or promo.shop_id != shop_id:
            raise PlatformNotFoundError("Promo not found", error_code="promo_not_found")
        return promo

    async def list_promos_by_sort_asc(self, company_id: str, shop_id: str) -> list[ShopPromo]:
        _ = await self.get_shop(company_id, shop_id)
        return await ShopPromo.list_by_shop_by_sort_asc(shop_id)

    async def create_promo(
        self, company_id: str, shop_id: str, payload: ShopPromoCreateRequest
    ) -> ShopPromo:
        _ = await self.get_shop(company_id, shop_id)
        now = utcnow()
        sort = payload.sort
        if sort is None:
            sort = await ShopPromo.next_sort(shop_id)
        promo = ShopPromo(
            shop_promo_id=generate_id("shoppromo"),
            shop_id=shop_id,
            name=payload.name,
            is_active=payload.is_active,
            sort=sort,
            priority=payload.priority,
            stacking=PromoStacking(payload.stacking),
            active_window=payload.window,
            condition=payload.condition,
            action=payload.action,
            created_at=now,
            updated_at=now,
        )
        return await ShopPromo.create(promo)

    async def update_promo(
        self,
        company_id: str,
        shop_id: str,
        promo_id: str,
        payload: ShopPromoUpdateRequest,
    ) -> ShopPromo:
        _ = await self.get_shop(company_id, shop_id)
        promo = await self._get_promo(shop_id, promo_id)
        patch: dict[str, JsonValue] = payload.model_dump(exclude_unset=True)
        _ = patch.pop("shop_id", None)
        _ = patch.pop("shop_promo_id", None)
        if "stacking" in patch and patch["stacking"] is not None:
            patch["stacking"] = PromoStacking(patch["stacking"])
        if "window" in patch:
            patch["active_window"] = patch.pop("window")
        for field, value in patch.items():
            setattr(promo, field, value)
        promo.updated_at = utcnow()
        _ = await promo.save()
        return promo

    async def delete_promo(self, company_id: str, shop_id: str, promo_id: str) -> None:
        _ = await self.get_shop(company_id, shop_id)
        promo = await self._get_promo(shop_id, promo_id)
        _ = await promo.delete()

    # --- Домены ---

    async def add_domain(self, company_id: str, shop_id: str, domain: str) -> ShopDomain:
        shop = await self.get_shop(company_id, shop_id)
        normalized = domain.strip().lower()
        if not DOMAIN_PATTERN.match(normalized):
            raise PlatformConflictError("Invalid domain name", error_code="domain_invalid")
        if normalized.endswith(self._settings.storefront_domain_suffix):
            raise PlatformConflictError(
                "Platform subdomains are connected automatically by slug",
                error_code="domain_platform_owned",
            )
        existing = await ShopDomain.get_by_domain(normalized)
        if existing is not None:
            raise PlatformConflictError("Domain is already connected", error_code="domain_taken")
        existing_for_shop = await ShopDomain.get_by_shop(shop.shop_id)
        if existing_for_shop is not None:
            raise PlatformConflictError(
                "Shop already has a domain — disconnect the current one first",
                error_code="domain_limit",
            )
        now = utcnow()
        record = ShopDomain(
            shop_domain_id=generate_id("shopdom"),
            shop_id=shop.shop_id,
            company_id=company_id,
            domain=normalized,
            created_at=now,
            updated_at=now,
        )
        return await ShopDomain.create(record)

    async def remove_domain(self, company_id: str, shop_id: str, domain_id: str) -> None:
        _ = await self.get_shop(company_id, shop_id)
        record = await ShopDomain.get_by_id(domain_id)
        if record is None or record.shop_id != shop_id:
            raise PlatformNotFoundError("Domain not found", error_code="domain_not_found")
        _ = await record.delete()

    # --- Внутреннее ---

    def _validate_slug(self, slug: str) -> str:
        normalized = slug.strip().lower()
        if not SLUG_PATTERN.match(normalized):
            raise PlatformConflictError(
                "Slug: lowercase letters, digits and dashes, 3-40 characters",
                error_code="slug_invalid",
            )
        if normalized in self._settings.reserved_slugs:
            raise PlatformConflictError(
                "This slug is reserved by the platform", error_code="slug_reserved"
            )
        return normalized

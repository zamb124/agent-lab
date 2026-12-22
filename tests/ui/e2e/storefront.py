from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import httpx2
import pytest_asyncio
from playwright.async_api import Page, ViewportSize, expect

from core.types import JsonObject, JsonValue, require_json_object
from tests.fixtures.shop import PUBLIC_PREFIX
from tests.ui.e2e_worker import ui_e2e_scope_headers

FEED_ARTIFACTS = Path(__file__).resolve().parents[3] / "artifacts" / "shop-feed"

_PHONE = ViewportSize(width=390, height=844)

_SHOP_API = "/shop/api/v1"

_SHOP_PUBLIC = f"{_SHOP_API}/public"

_SHOP_ORIGIN = "http://127.0.0.1:9027"

_SNAPSHOT_WAIT_SECONDS = 45.0


async def _post(
    client: httpx2.AsyncClient,
    headers: dict[str, str],
    path: str,
    json: JsonObject,
) -> JsonObject:
    resp = await client.post(f"{_SHOP_API}{path}", json=json, headers=headers)
    assert resp.status_code == 200, f"{path}: {resp.status_code} {resp.text}"
    body: object = resp.json()
    return require_json_object(body, f"POST {path}")


@dataclass(frozen=True)
class Storefront:
    slug: str
    shop_id: str
    plain_product_id: str
    plain_product_name: str


async def _wait_snapshot_products(client: httpx2.AsyncClient, slug: str, expected: int) -> None:
    """Снапшот витрины догоняет каталог: инвалидация sync, ребилд — shop_worker."""
    deadline = asyncio.get_running_loop().time() + _SNAPSHOT_WAIT_SECONDS
    status = 0
    while True:
        resp = await client.get(f"{_SHOP_PUBLIC}/storefront/{slug}")
        status = resp.status_code
        if status == 200:
            body: object = resp.json()
            products = require_json_object(body, "snapshot")["products"]
            if isinstance(products, list) and len(products) == expected:
                return
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"снапшот {slug} не собран: HTTP {status}")
        await asyncio.sleep(0.5)


async def create_storefront(
    client: httpx2.AsyncClient,
    headers: dict[str, str],
    slug: str,
    *,
    categories: tuple[str, ...],
    products_per_category: int,
    shop_patch: JsonObject | None = None,
    publish: bool = True,
) -> Storefront:
    shop = await _post(
        client,
        headers,
        "/shops",
        {
            "slug": slug,
            "name": f"E2E Витрина {slug}",
            "kind": "cafe",
            "lat": 55.7512,
            "lng": 37.6184,
        },
    )
    shop_id = str(shop["shop_id"])
    if shop_patch is not None:
        resp = await client.patch(f"{_SHOP_API}/shops/{shop_id}", json=shop_patch, headers=headers)
        assert resp.status_code == 200, f"shop patch: {resp.status_code} {resp.text}"
    plain_product_id = ""
    plain_product_name = ""
    products_total = 0
    for index, name in enumerate(categories):
        category = await _post(client, headers, f"/shops/{shop_id}/categories", {"name": name})
        for item in range(products_per_category):
            product = await _post(
                client,
                headers,
                f"/shops/{shop_id}/products",
                {
                    "category_id": category["shop_category_id"],
                    "name": f"{name} блюдо {item + 1}",
                    "price_minor": 25000 + item * 1000,
                    "description": f"Позиция {item + 1} раздела {name}",
                },
            )
            products_total += 1
            if index == 0 and item == 0:
                plain_product_id = str(product["product_id"])
                plain_product_name = str(product["name"])
    if len(categories) > 1:
        group = await _post(
            client,
            headers,
            f"/shops/{shop_id}/modifier-groups",
            {
                "name": "Размер",
                "selection_mode": "single",
                "min_selected": 1,
                "price_mode": "absolute",
            },
        )
        _ = await _post(
            client,
            headers,
            f"/shops/{shop_id}/modifier-groups/{group['shop_modifier_group_id']}/options",
            {"name": "Большой", "price_minor": 40000, "is_default": True},
        )
        modal = await _post(
            client,
            headers,
            f"/shops/{shop_id}/products",
            {
                "category_id": None,
                "name": f"Комбо {slug}",
                "price_minor": 50000,
            },
        )
        _ = await _post(
            client,
            headers,
            f"/shops/{shop_id}/products/{modal['product_id']}/modifier-groups/{group['shop_modifier_group_id']}",
            {},
        )
        products_total += 1
    if publish:
        _ = await _post(client, headers, f"/shops/{shop_id}/publish", {})
        await _wait_snapshot_products(client, slug, products_total)
    return Storefront(
        slug=slug,
        shop_id=shop_id,
        plain_product_id=plain_product_id,
        plain_product_name=plain_product_name,
    )


def storefront_url(slug: str) -> str:
    return f"{_SHOP_ORIGIN}{_SHOP_PUBLIC}/s/{slug}"


def customer_auth(page: Page):
    return page.locator("platform-customer-auth")


async def enter_phone(page: Page, phone: str) -> None:
    """Шаг телефона внутри shadow root (playwright CSS pierces shadow)."""
    await expect(customer_auth(page).locator("input[type=tel]")).to_be_visible()
    await customer_auth(page).locator("input[type=tel]").fill(phone)
    await customer_auth(page).locator("button.primary").click()


def customer_phone(unique_id: str) -> str:
    """Уникальный номер на тест — лимит start считается по телефону."""
    return f"+7999{int(unique_id[:8], 16) % 10**7:07d}"


async def place_order(page: Page, sf: Storefront, phone: str) -> str:
    """Заказ через UI: позиция → корзина → адрес → auth → экран трекинга."""
    await _cart_to_sheet(page, sf)
    await page.locator("#ca").fill("Тверская, 1")
    await page.locator("#payBtn").click()
    await _emulator_auth(page, phone)
    code_el = page.locator(".done .code")
    await expect(code_el).to_be_visible(timeout=15_000)
    code = (await code_el.text_content()) or ""
    # Экран «Заказ принят» — открытый шит поверх витрины: закрываем как пользователь.
    await page.keyboard.press("Escape")
    await expect(page.locator("#sheet.show")).to_have_count(0)
    return code.lstrip("#").strip()


async def storefront_shot(
    page: Page, name: str, slug: str, *, directory: Path = FEED_ARTIFACTS
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    # Анимации fade-in (.sh/.item/.cchunk) при full_page-захвате перезапускаются
    # и ловятся на середине — для детерминированного снимка выключаем их.
    # Fixed-элементы (нав, корзина, шиты) в full_page дорисовываются на месте
    # вьюпорта — переводим в absolute, чтобы легли по краю документа.
    _ = await page.add_style_tag(
        content="*{animation:none!important;transition:none!important}"
        + "body{position:relative!important}"
        + ".acctnav,.cart,.sheet,.toast,.bdrop{position:absolute!important}"
    )
    _ = await page.screenshot(path=str(directory / f"{slug}-{name}.png"), full_page=True)


async def _cart_to_sheet(page: Page, storefront: Storefront) -> None:
    _ = await page.goto(storefront_url(storefront.slug), wait_until="load")
    await expect(page.locator(".item").first).to_be_visible()
    await page.locator(f".item[data-pid='{storefront.plain_product_id}'] .add").click()
    await expect(page.locator("#cart.show")).to_be_visible()
    await page.locator("#cart").click()
    await expect(page.locator("#sheet.show")).to_be_visible()


async def _emulator_auth(page: Page, phone: str) -> None:
    await expect(customer_auth(page).locator(".sheet")).to_be_visible()
    await enter_phone(page, phone)
    methods = customer_auth(page).locator("button.method")
    await expect(methods.first).to_be_visible()
    await methods.filter(has_text="Эмулятор").click()


_ZONE = {
    "type": "Polygon",
    "coordinates": [
        [
            [37.5, 55.7],
            [37.7, 55.7],
            [37.7, 55.8],
            [37.5, 55.8],
            [37.5, 55.7],
        ]
    ],
}


@pytest_asyncio.fixture
async def zoned_storefront(
    geo_directory_ready: None,
    shop_client_http: httpx2.AsyncClient,
    shop_worker: None,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> Storefront:
    """Витрина с включённой доставкой, GeoJSON-полигоном зоны и адресами в ней."""
    _ = geo_directory_ready
    return await create_storefront(
        shop_client_http,
        {**auth_headers_system, **ui_e2e_scope_headers()},
        f"zoned{unique_id[:8]}",
        categories=("Меню",),
        products_per_category=1,
        shop_patch={
            "delivery_enabled": True,
            "pickup_enabled": True,
            "delivery_zone": _ZONE,
        },
    )


@pytest_asyncio.fixture
async def feedback_storefront(
    shop_client_http: httpx2.AsyncClient,
    shop_worker: None,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> Storefront:
    """Минимальная витрина с доставкой — для заказа через UI."""
    return await create_storefront(
        shop_client_http,
        {**auth_headers_system, **ui_e2e_scope_headers()},
        f"e2fb{unique_id[:8]}",
        categories=("Меню",),
        products_per_category=1,
        shop_patch={"delivery_enabled": True, "pickup_enabled": True},
    )


async def _mark_done(
    client: httpx2.AsyncClient,
    headers: dict[str, str],
    shop_id: str,
    public_code: str,
) -> None:
    """Админская цепочка статусов new → … → done по реальному REST."""
    resp = await client.get(f"{_SHOP_API}/shops/{shop_id}/orders", headers=headers)
    assert resp.status_code == 200, resp.text
    items = require_json_object(cast("JsonValue", resp.json()), "orders")["items"]
    assert isinstance(items, list)
    order_id = next(
        str(o["shop_order_id"])
        for o in items
        if isinstance(o, dict) and o.get("public_code") == public_code
    )
    url = f"{_SHOP_API}/shops/{shop_id}/orders/{order_id}/status"
    for status in ("accepted", "preparing", "done"):
        resp = await client.post(url, params={"status": status}, headers=headers)
        assert resp.status_code == 200, f"{status}: {resp.status_code} {resp.text}"


async def _wait_snapshot_loyalty(client: httpx2.AsyncClient, slug: str, goal: int) -> None:
    """Снапшот догоняет фичу и программу: ребилд — через shop_worker."""
    body = None
    deadline = asyncio.get_running_loop().time() + 30
    while True:
        resp = await client.get(f"{_SHOP_PUBLIC}/storefront/{slug}")
        if resp.status_code == 200:
            body = resp.json()
            feat = body.get("features") or {}
            loy = body.get("loyalty") or {}
            if feat.get("loyalty") is True and loy.get("orders_goal") == goal:
                return
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"снапшот {slug} без loyalty: {resp.status_code} {body!r}")
        await asyncio.sleep(0.5)


def _order_body(product_ids: list[str], **overrides: object) -> dict[str, object]:
    return {
        "items": [{"product_id": pid, "qty": 1} for pid in product_ids],
        "customer_name": "Иван",
        "delivery_type": "pickup",
        **overrides,
    }


async def _create_order(
    public_client: httpx2.AsyncClient,
    slug: str,
    product_ids: list[str],
    **overrides: object,
) -> dict[str, object]:
    resp = await public_client.post(
        f"{PUBLIC_PREFIX}/storefront/{slug}/orders", json=_order_body(product_ids, **overrides)
    )
    assert resp.status_code == 200, resp.text
    return dict(resp.json())

"""E2E customer-auth: start → emulator → verify → cookie → заказ → me/logout.

Реальные Postgres/Redis тестового стенда; эмулятор провайдера
(`emulator_enabled`) закрывает direct-поток без внешних сервисов.
"""

from __future__ import annotations

from httpx2 import AsyncClient

from core.types import parse_json_object
from tests.fixtures.json_fields import object_rows
from tests.fixtures.shop import API_PREFIX, CUSTOMER_AUTH_PREFIX, PUBLIC_PREFIX, auth_customer
from tests.shop.builders import field_id, order_body, shop_with_product

_SHOPS = f"{API_PREFIX}/shops"


class TestCustomerAuth:
    async def test_emulator_flow_and_order(
        self, shop_client: AsyncClient, shop_public_client: AsyncClient, unique_id: str
    ) -> None:
        slug = f"cua-{unique_id[:8]}"
        shop, product = await shop_with_product(shop_client, slug, 30000, product_name="Борщ")

        # start: методы включают эмулятор; challenge живёт в Redis.
        # Номер уникальный: rate limit считает start по телефону на час.
        resp = await shop_public_client.get(f"{PUBLIC_PREFIX}/storefront/{slug}")
        assert resp.status_code == 200, resp.text
        snap = parse_json_object(resp.text, "storefront")
        company_id = field_id(snap, "company_id")
        resp = await shop_public_client.post(
            f"{CUSTOMER_AUTH_PREFIX}/start",
            json={"company_id": company_id, "phone": f"+7998{int(unique_id[:7], 16) % 10**7:07d}"},
        )
        assert resp.status_code == 200, resp.text
        start = parse_json_object(resp.text, "start")
        assert any(
            m["kind"] == "emulator" for m in object_rows(start, "methods")
        )

        customer = await auth_customer(shop_public_client, slug)
        assert str(customer["phone_e164"]).startswith("+7999")

        # me читает сессию из customer_token cookie.
        resp = await shop_public_client.get(f"{CUSTOMER_AUTH_PREFIX}/me")
        assert resp.status_code == 200, resp.text
        me = parse_json_object(resp.text, "me")
        assert me["customer_id"] == customer["customer_id"]

        # Заказ проходит с верифицированным номером сессии, не из формы.
        resp = await shop_public_client.post(
            f"{PUBLIC_PREFIX}/storefront/{slug}/orders",
            json=order_body(field_id(product, "product_id"), qty=1, customer_name="Пётр"),
        )
        assert resp.status_code == 200, resp.text
        resp = await shop_client.get(f"{_SHOPS}/{field_id(shop, 'shop_id')}/orders")
        assert resp.status_code == 200, resp.text
        orders = parse_json_object(resp.text, "orders")
        order_items = object_rows(orders, "items")
        assert order_items[0]["customer_id"] == customer["customer_id"]
        assert order_items[0]["customer_phone"] == customer["phone_e164"]

        resp = await shop_public_client.post(f"{CUSTOMER_AUTH_PREFIX}/logout")
        assert resp.status_code == 200, resp.text
        resp = await shop_public_client.get(f"{CUSTOMER_AUTH_PREFIX}/me")
        assert resp.status_code == 401

    async def test_order_requires_customer_session(
        self, shop_client: AsyncClient, shop_public_client: AsyncClient, unique_id: str
    ) -> None:
        slug = f"cur-{unique_id[:8]}"
        _, product = await shop_with_product(shop_client, slug, 30000, product_name="Борщ")
        # Обход авто-авторизации фикстуры: без cookie заказ отклонён.
        resp = await shop_public_client.request(
            "POST",
            f"{PUBLIC_PREFIX}/storefront/{slug}/orders",
            json=order_body(field_id(product, "product_id"), qty=1, customer_name="Пётр"),
        )
        assert resp.status_code == 401, resp.text

    async def test_scope_mismatch_rejected(
        self,
        shop_client: AsyncClient,
        shop_client_company2: AsyncClient,
        shop_public_client: AsyncClient,
        unique_id: str,
    ) -> None:
        slug_a = f"csca-{unique_id[:8]}"
        slug_b = f"cscb-{unique_id[:8]}"
        # Витрина B живёт в чужой компании: scope сессии привязан к company_id.
        _, product = await shop_with_product(shop_client_company2, slug_b, 30000, product_name="Борщ")
        _ = await shop_with_product(shop_client, slug_a, 30000, product_name="Борщ")
        # Сессия выдана для компании A — заказ в витрине компании B отклоняется.
        _ = await auth_customer(shop_public_client, slug_a)
        resp = await shop_public_client.request(
            "POST",
            f"{PUBLIC_PREFIX}/storefront/{slug_b}/orders",
            json=order_body(field_id(product, "product_id"), qty=1, customer_name="Пётр"),
        )
        assert resp.status_code in (403, 409), resp.text
        assert resp.json()["error_code"] == "forbidden_scope"

    async def test_invalid_phone_rejected(
        self, shop_public_client: AsyncClient
    ) -> None:
        resp = await shop_public_client.post(
            f"{CUSTOMER_AUTH_PREFIX}/start",
            json={"company_id": "system", "phone": "123"},
        )
        assert resp.status_code == 400, resp.text


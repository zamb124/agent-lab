from __future__ import annotations

from typing import Any

from httpx2 import AsyncClient

from core.types import JsonObject, JsonValue, parse_json_object
from tests.fixtures.shop import API_PREFIX

_SHOPS = f"{API_PREFIX}/shops"


def order_body(product_id: str, *, qty: int = 2, **overrides: Any) -> dict[str, Any]:
    return {
        "items": [{"product_id": product_id, "qty": qty}],
        "customer_name": "Иван",
        "delivery_type": "pickup",
        **overrides,
    }


async def create_product(
    client: AsyncClient, shop_id: str, name: str, price_minor: int = 25000, **fields: JsonValue
) -> JsonObject:
    resp = await client.post(
        f"{_SHOPS}/{shop_id}/products",
        json={"name": name, "price_minor": price_minor, **fields},
    )
    assert resp.status_code == 200, resp.text
    return parse_json_object(resp.text, "product")


def field_id(obj: JsonObject, key: str) -> str:
    value = obj[key]
    assert isinstance(value, str)
    return value


async def create_shop(
    client: AsyncClient, slug: str, *, kind: str = "restaurant", **fields: JsonValue
) -> JsonObject:
    resp = await client.post(
        _SHOPS,
        json={
            "slug": slug, "name": f"Store {slug}" if kind == "cafe" else f"Shop {slug}",
            "kind": kind, "lat": 55.7512, "lng": 37.6184, **fields,
        },
    )
    assert resp.status_code == 200, resp.text
    return parse_json_object(resp.text, "shop")


async def published_shop(
    client: AsyncClient,
    slug: str,
    *,
    kind: str = "cafe",
    patch: dict[str, Any] | None = None,
) -> JsonObject:
    """Реальная публикация. Изменения настроек применяем до публикации."""
    shop = await create_shop(client, slug, kind=kind)
    url = f"{_SHOPS}/{field_id(shop, 'shop_id')}"
    if patch:
        updated = await client.patch(url, json=patch)
        assert updated.status_code == 200, updated.text
    published = await client.post(f"{url}/publish")
    assert published.status_code == 200, published.text
    return shop


async def shop_with_product(
    client: AsyncClient, slug: str, price: int = 50000, *, product_name: str = "Маргарита",
    patch: dict[str, Any] | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    shop = await published_shop(client, slug, kind="restaurant", patch=patch)
    product = await create_product(client, field_id(shop, "shop_id"), product_name, price_minor=price)
    return shop, product


_PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000d49444154789c626001000000ffff030000060005"
    "57bfabd40000000049454e44ae426082"
)


async def create_image_file(shop_di, name: str) -> str:
    """Реальный FileRecord с PNG-байтами через FilesService (company=system)."""
    from core.context import clear_context, set_context
    from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
    from core.files.registry import default_retention_for_source
    from core.models.context_models import Context
    from core.models.identity_models import User
    from tests.fixtures.ai_provider_defaults import make_test_company

    spec = FileCreateSpec.model_validate(
        {
            "source_kind": FileSourceKind.PLATFORM_AUXILIARY.value,
            "source_ref": FileSourceRef.model_validate({}).model_dump(),
            "retention": default_retention_for_source(FileSourceKind.PLATFORM_AUXILIARY),
        }
    )
    set_context(
        Context(
            user=User(user_id="test_user", name="Test User"),
            active_company=make_test_company(company_id="system", name="System"),
            session_id="test_session",
            channel="test",
        )
    )
    try:
        record = await shop_di.files_service.create(
            spec, _PNG_BYTES, original_name=name, content_type="image/png"
        )
    finally:
        clear_context()
    return record.file_id

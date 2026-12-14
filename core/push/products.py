"""Один каталог для сборки оболочек и серверной маршрутизации push."""

import re
from functools import cache
from pathlib import Path

from pydantic import BaseModel, Field, TypeAdapter

from core.push.message import PushMessage
from core.push.models import PushSubscription


class ProductPush(BaseModel, extra="forbid"):
    routes: list[str]
    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")


class MobileProduct(BaseModel):
    ios: str
    android: str
    push: ProductPush


class ProductCatalog:
    def __init__(self, products: dict[str, MobileProduct]) -> None:
        self.products: dict[str, MobileProduct] = products
        self._lookup: dict[tuple[str, str], str] = {}
        for name, product in products.items():
            if name == "web" or not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
                raise ValueError(f"Reserved product name: {name}")
            for route in product.push.routes:
                if not re.fullmatch(r"\*|[a-z][a-z0-9_]*/(?:\*|[a-z][a-z0-9_]*)", route):
                    raise ValueError(f"Invalid notification route for {name}")
            for scheme, app_id in (("apns", product.ios), ("fcm", product.android)):
                if (scheme, app_id) in self._lookup:
                    raise ValueError(f"Duplicate {scheme} app_id: {app_id}")
                self._lookup[scheme, app_id] = name

    def product(self, scheme: str, app_id: str) -> str | None:
        return self._lookup.get((scheme, app_id))

    def select(
        self, message: PushMessage, subscriptions: list[PushSubscription], legacy_product: str | None,
    ) -> list[PushSubscription]:
        """Явные адресаты приоритетнее маршрутов. Общая оболочка страхует профильную."""
        selected: list[PushSubscription] = []
        specific: dict[str, list[PushSubscription]] = {}
        general: dict[str, list[PushSubscription]] = {}
        for sub in subscriptions:
            scheme = sub.endpoint.partition(":")[0]
            if scheme == "https":
                name = "web"
            else:
                app_id = sub.keys.get("app_id")
                name = self.product(scheme, app_id) if app_id else legacy_product
            if name is None:
                continue
            if message.products is not None:
                if "*" in message.products or name in message.products:
                    selected.append(sub)
            elif name == "web":
                selected.append(sub)
            else:
                routes = self.products[name].push.routes
                if f"{message.service}/{message.kind}" in routes or f"{message.service}/*" in routes:
                    specific.setdefault(scheme, []).append(sub)
                elif "*" in routes:
                    general.setdefault(scheme, []).append(sub)
        for scheme in ("apns", "fcm"):
            selected.extend(specific.get(scheme) or general.get(scheme, []))
        return selected


@cache
def product_catalog() -> ProductCatalog:
    path = Path(__file__).resolve().parents[2] / "mobile/config/products.json"
    products = TypeAdapter(dict[str, MobileProduct]).validate_json(path.read_bytes())
    return ProductCatalog(products)

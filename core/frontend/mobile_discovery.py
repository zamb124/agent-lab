"""Подсказки установки для публичного HTML и рабочих страниц сервисов."""

import asyncio
import re
from functools import cache
from html import escape
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import Request
from pydantic import BaseModel, TypeAdapter

from core.clients.redis_client import RedisClient, RedisOperationError
from core.logging import get_logger
from core.types import JsonObject

logger = get_logger(__name__)
type Store = Literal["apple", "play", "rustore"]
_BLOCKED = re.compile(r"/(?:api|auth|embed|login|join|invite|share|payment|checkout|oauth|preview)(?:/|$)")


class DiscoveryProfile(BaseModel):
    name: str
    entry: str
    ios: str
    android: str
    appStoreId: str
    domains: list[str]
    landing: list[str]
    services: list[str]
    stores: list[Store]

    def store_key(self, store: Store) -> str:
        identity = f"{self.ios}:{self.appStoreId}" if store == "apple" else self.android
        return f"mobile:public:v1:{store}:{identity}"

    def owns_host(self, host: str) -> bool:
        return any(host == domain or host.endswith("." + domain) for domain in self.domains)


@cache
def profiles() -> dict[str, DiscoveryProfile]:
    file = Path(__file__).resolve().parents[2] / "mobile/config/products.json"
    return TypeAdapter(dict[str, DiscoveryProfile]).validate_json(file.read_bytes())


def page_profile(host: str, path: str) -> DiscoveryProfile | None:
    if _BLOCKED.search(path) or "//" in path:
        return None
    path = path.removesuffix("/") or "/"
    landing = re.sub(r"^/en(?=/|$)", "", path) or "/"
    for profile in profiles().values():
        if profile.owns_host(host) and (
            landing in profile.landing
            or any(path == root or path.startswith(root + "/") for root in profile.services)
        ):
            return profile
    return None


def guest_destination(request: Request) -> str:
    """Сохраняем продукт при входе с телефона. Параметры запроса не переносим."""
    ua = request.headers.get("user-agent", "")
    if request.method != "GET" or "Linnex/" in ua or not re.search("Android|iPhone|iPad|Macintosh.*Mobile/", ua):
        return "/"
    host = request.url.hostname or ""
    path = request.url.path
    profile = page_profile(host, path)
    if profile is None or "/" + path.split("/")[1] not in profile.services:
        return "/"
    if path.rstrip("/") == profile.entry.rstrip("/") and profile.landing:
        return profile.landing[0]
    return "/login?redirect_uri=" + quote(f"https://{host}{path}", safe="")


async def public_stores(redis: RedisClient, profile: DiscoveryProfile) -> list[Store]:
    try:
        async with asyncio.timeout(0.15):
            results = await asyncio.gather(*(redis.get(profile.store_key(store)) for store in profile.stores))
    except (RedisOperationError, TimeoutError):
        logger.warning("mobile.stores_unavailable", product=profile.name)
        return []
    return [store for store, value in zip(profile.stores, results, strict=True) if value == "1"]


def install_html(html: str, profile: DiscoveryProfile, stores: list[Store]) -> str:
    """Работаем с копией после чтения снапшота. Разметка одинакова для всех устройств."""
    if not stores:
        return html
    tags = f'<meta name="linnex-stores" data-name="{escape(profile.name)}" content="{profile.android} {",".join(stores)}">'
    if "apple" in stores:
        tags += f'<meta name="apple-itunes-app" content="app-id={profile.appStoreId}">'
    if "play" in stores or "rustore" in stores:
        html = html.replace('href="/manifest.json"', f'href="/manifest.json?package={profile.android}"', 1)
    return html.replace("</head>", tags + "</head>", 1)


async def page_html(request: Request, redis: RedisClient, html: str) -> str:
    profile = page_profile(request.url.hostname or "", request.url.path)
    if profile is None:
        return html
    return install_html(html, profile, await public_stores(redis, profile))


def set_related_app(payload: JsonObject, request: Request) -> None:
    package = request.query_params.get("package")
    for profile in profiles().values():
        if profile.android == package and profile.owns_host(request.url.hostname or ""):
            payload["related_applications"] = [{"platform": "play", "id": profile.android}]
            payload["prefer_related_applications"] = False
            return

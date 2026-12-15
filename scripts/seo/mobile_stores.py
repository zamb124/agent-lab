"""Сверяет публичные карточки и привязки. Без --publish ничего не записывает."""

import argparse
import asyncio
import dataclasses
import json
import re
from html import unescape
from pathlib import Path
from typing import Literal

import httpx2
from pydantic import BaseModel, ValidationError

from apps.frontend.config import get_frontend_settings
from core.clients.redis_client import RedisClient
from core.frontend.mobile_discovery import DiscoveryProfile, Store, profiles

type Result = Literal["live", "absent", "unknown"]
TTL = 6 * 3600


class AppleApp(BaseModel):
    trackId: int
    bundleId: str


class Lookup(BaseModel):
    resultCount: int
    results: list[AppleApp]


def listing(profile: DiscoveryProfile, store: Store, status: int, body: str) -> Result:
    if status == 404 and store != "apple":
        return "absent"
    if status != 200:
        return "unknown"
    if store == "apple":
        try:
            result = Lookup.model_validate_json(body)
        except ValidationError:
            return "unknown"
        if result.resultCount == 0 and not result.results:
            return "absent"
        if result.resultCount == len(result.results) == 1:
            app = result.results[0]
            if str(app.trackId) == profile.appStoreId and app.bundleId == profile.ios:
                return "live"
        return "unknown"

    canonical = re.search(r'<link rel="canonical" href="([^"]+)"', body)
    if not canonical or not re.search(r'"@type"\s*:\s*"SoftwareApplication"', body):
        return "unknown"
    url = unescape(canonical[1])
    if store == "play":
        expected = "https://play.google.com/store/apps/details?id=" + profile.android
        if url == expected or url.startswith(expected + "&"):
            return "live"
    elif url == "https://www.rustore.ru/catalog/app/" + profile.android:
        return "live"
    return "unknown"


def urls(profile: DiscoveryProfile, store: Store) -> list[str]:
    countries = ("ru", "us")
    if store == "apple":
        return [f"https://itunes.apple.com/lookup?id={profile.appStoreId}&country={c}" for c in countries]
    if store == "play":
        return [f"https://play.google.com/store/apps/details?id={profile.android}&hl=en&gl={c}" for c in countries]
    return ["https://www.rustore.ru/catalog/app/" + profile.android]


async def probe(client: httpx2.AsyncClient, profile: DiscoveryProfile, store: Store) -> Result:
    results: list[Result] = []
    for url in urls(profile, store):
        try:
            response = await client.get(url)
            results.append(listing(profile, store, response.status_code, response.text))
        except httpx2.HTTPError:
            results.append("unknown")
    # Не угадываем регион магазина по локали страницы.
    if "absent" in results:
        return "absent"
    return "unknown" if "unknown" in results else "live"


async def update(redis: RedisClient, profile: DiscoveryProfile, store: Store, status: Result) -> bool:
    if status == "unknown":
        return False  # Не продлеваем TTL последнего успешного ответа.
    key = profile.store_key(store)
    previous = await redis.get(key)
    value = "1" if status == "live" else "0"
    if not await redis.set(key, value, ttl=TTL):
        return False
    return not (previous == "1" and value == "0")


async def associations_ok(client: httpx2.AsyncClient, domain: str) -> bool:
    directory = Path(__file__).resolve().parents[2] / "core/frontend/embed-dist/pwa"
    for name in ("apple-app-site-association", "assetlinks.json"):
        try:
            response = await client.get(f"https://{domain}/.well-known/{name}")
            if response.status_code != 200 or response.json() != json.loads((directory / name).read_bytes()):
                return False
        except (httpx2.HTTPError, ValueError):
            return False
    return True


async def landing_ok(client: httpx2.AsyncClient, profile: DiscoveryProfile, stores: list[Store]) -> bool:
    """Проверяем предыдущий опубликованный статус до обновления, когда CDN уже обновился."""
    if not profile.landing:
        return True
    origin = "https://" + profile.domains[0]
    landing = profile.landing[0]
    for path in (landing, "/en" + landing.rstrip("/")):
        try:
            response = await client.get(origin + path, headers={"Accept": "text/html"})
        except httpx2.HTTPError:
            return False
        head = response.text.partition("</head>")[0]
        if response.status_code != 200 or "</head>" not in response.text:
            return False
        if head.count('name="apple-itunes-app"') != int("apple" in stores):
            return False
        if "apple" in stores and f'content="app-id={profile.appStoreId}"' not in head:
            return False
        if head.count('name="linnex-stores"') != int(bool(stores)):
            return False
        if stores and f'content="{profile.android} {",".join(stores)}"' not in head:
            return False
    return True


async def check(redis: RedisClient | None) -> bool:
    ok = True
    async with httpx2.AsyncClient(timeout=10, follow_redirects=False) as client:
        failed_domains: set[str] = set()
        for domain in sorted({host for profile in profiles().values() for host in profile.domains}):
            verified = await associations_ok(client, domain)
            print(json.dumps({"domain": domain, "verified": verified}))
            if not verified:
                failed_domains.add(domain)
            ok &= verified
        for key, profile in profiles().items():
            results = await asyncio.gather(*(probe(client, profile, store) for store in profile.stores))
            statuses = dict(zip(profile.stores, results, strict=True))
            expected: list[Store]
            if redis is None:
                expected = [store for store, status in statuses.items() if status == "live"]
            else:
                expected = [store for store in profile.stores if await redis.get(profile.store_key(store)) == "1"]
            page_ok = await landing_ok(client, profile, expected)
            print(json.dumps({"product": key, "landing": page_ok}))
            ok &= page_ok
            for store, status in statuses.items():
                print(json.dumps({"product": key, "store": store, "status": status}))
                if redis is not None:
                    if status == "live" and failed_domains.intersection(profile.domains):
                        status = "unknown"
                    ok &= await update(redis, profile, store, status)
                else:
                    ok &= status != "unknown"
    return ok


@dataclasses.dataclass
class _Args:
    publish: bool = False


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--publish", action="store_true")
    publish = parser.parse_args(namespace=_Args()).publish
    redis = RedisClient(get_frontend_settings().database.redis_url) if publish else None
    ok = False
    try:
        ok = await check(redis)
    finally:
        print(json.dumps({"message": "mobile.stores_ok" if ok else "mobile.stores_failed"}))
        if redis is not None:
            await redis.close()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

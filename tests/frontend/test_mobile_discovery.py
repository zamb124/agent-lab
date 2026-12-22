"""Автономные проверки каталога, HTML и публикаций. Внешняя сеть не нужна."""

import unittest
from typing import override

from fastapi import Request

from core.clients.redis_client import RedisClient
from core.frontend.mobile_discovery import (
    Store,
    guest_destination,
    install_html,
    page_profile,
    profiles,
    public_stores,
    set_related_app,
)
from core.types import JsonObject
from scripts.seo.mobile_stores import TTL, listing, update

AGENTS = profiles()["agents"]
HOME = profiles()["linnex"]
HTML = '<html><head><link rel="manifest" href="/manifest.json"></head><body></body></html>'


def request(path: str, ua: bytes = b"iPhone", query: bytes = b"") -> Request:
    return Request({
        "type": "http",
        "scheme": "https",
        "method": "GET",
        "path": path,
        "headers": [(b"host", b"linnex.io"), (b"user-agent", ua)],
        "query_string": query,
    })


class MemoryStores(RedisClient):
    def __init__(self) -> None:
        super().__init__("redis://localhost")
        self.values: dict[str, str] = {}
        self.unavailable: bool = False

    @override
    async def get(self, key: str) -> str | None:
        if self.unavailable:
            raise TimeoutError
        return self.values.get(key)

    @override
    async def set(self, key: str, value: str, *, ttl: int) -> bool:
        if ttl != TTL:
            raise ValueError("Wrong store TTL")
        self.values[key] = value
        return True


class MobileDiscoveryTest(unittest.IsolatedAsyncioTestCase):
    def test_pages(self) -> None:
        for path in ("/", "/en", "/en/products/networkle", "/worktracker/board"):
            self.assertIs(page_profile("linnex.io", path), HOME)
        for path in ("/products/agents", "/en/products/agents/", "/flows", "/flows/chat"):
            self.assertIs(page_profile("org.linnex.io", path), AGENTS)
        for path in ("/products/linnex-agent", "/login", "/join/code", "/flows/api/x", "/flows-other", "/flows/embed/a"):
            self.assertIsNone(page_profile("linnex.io", path))
        self.assertIsNone(page_profile("notlinnex.io", "/"))
        self.assertIsNone(page_profile("linnex.io.test", "/flows"))

    def test_guest(self) -> None:
        self.assertEqual(guest_destination(request("/flows/")), "/products/agents")
        self.assertEqual(guest_destination(request("/flows/", b"Android Linnex/1")), "/")
        self.assertEqual(guest_destination(request("/flows/", b"Desktop")), "/")
        self.assertEqual(guest_destination(request("/flows/api/v1")), "/")
        self.assertEqual(
            guest_destination(request("/flows/chat", b"Android", b"token=secret")),
            "/login?redirect_uri=https%3A%2F%2Flinnex.io%2Fflows%2Fchat",
        )

    def test_document_and_manifest(self) -> None:
        self.assertEqual(install_html(HTML, HOME, []), HTML)
        self.assertNotIn("apple-itunes-app", install_html(HTML, AGENTS, ["play"]))
        for profile in (AGENTS, HOME):
            html = install_html(HTML, profile, ["apple", "play"])
            self.assertEqual(html.count("apple-itunes-app"), 1)
            self.assertIn(f'app-id={profile.appStoreId}"', html.partition("</head>")[0])
            self.assertIn(f"/manifest.json?package={profile.android}", html)
            payload: JsonObject = {"id": "/", "start_url": "/"}
            set_related_app(payload, request("/manifest.json", query=f"package={profile.android}".encode()))
            self.assertEqual(payload["related_applications"], [{"platform": "play", "id": profile.android}])
            self.assertEqual(payload["id"], "/")
            self.assertEqual(payload["start_url"], "/")
            self.assertFalse(payload["prefer_related_applications"])

    def test_apple(self) -> None:
        body = '{"resultCount":1,"results":[{"trackId":6849604780,"bundleId":"io.linnex.agents.app"}]}'
        self.assertEqual(listing(AGENTS, "apple", 200, body), "live")
        self.assertEqual(listing(HOME, "apple", 200, body), "unknown")
        self.assertEqual(listing(HOME, "apple", 200, '{"resultCount":0,"results":[]}'), "absent")
        self.assertEqual(listing(HOME, "apple", 200, "error"), "unknown")

    def test_android(self) -> None:
        play = "https://play.google.com/store/apps/details?id=io.linnex.app&amp;hl=en"
        rustore = "https://www.rustore.ru/catalog/app/io.linnex.app"
        urls: dict[Store, str] = {"play": play, "rustore": rustore}
        for store, url in urls.items():
            body = f'<link rel="canonical" href="{url}">' + '{"@type":"SoftwareApplication"}'
            self.assertEqual(listing(HOME, store, 200, body), "live")
            self.assertEqual(listing(AGENTS, store, 200, body), "unknown")
            self.assertEqual(listing(HOME, store, 200, "consent"), "unknown")
            self.assertEqual(listing(HOME, store, 429, body), "unknown")
            self.assertEqual(listing(HOME, store, 404, ""), "absent")

    async def test_lifecycle(self) -> None:
        redis = MemoryStores()
        self.assertTrue(await update(redis, AGENTS, "play", "live"))
        self.assertEqual(await public_stores(redis, AGENTS), ["play"])
        self.assertEqual(await public_stores(redis, HOME), [])
        self.assertFalse(await update(redis, AGENTS, "play", "unknown"))
        self.assertEqual(await public_stores(redis, AGENTS), ["play"])
        self.assertFalse(await update(redis, AGENTS, "play", "absent"))
        self.assertEqual(await public_stores(redis, AGENTS), [])
        redis.unavailable = True
        self.assertEqual(await public_stores(redis, AGENTS), [])

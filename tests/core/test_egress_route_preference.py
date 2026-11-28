"""Тесты нормализации origin и Redis prefer-proxy для egress."""

from __future__ import annotations

import os

import pytest

import core.http.egress_route_preference as erp
from core.clients.redis_client import RedisClient
from core.config.models import ProxyConfig
from core.http.egress_route_preference import (
    EgressRoutePreference,
    egress_prefer_proxy_delete,
    egress_prefer_proxy_get,
    egress_prefer_proxy_set,
    install_egress_route_preference,
    normalized_http_origin,
    redis_key_for_origin,
    reset_egress_route_preference,
)


class _SetFails(RedisClient):
    async def set(self, key: str, value: str, *, ttl: int) -> bool:
        _ = key, value, ttl
        return False


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://Example.COM/path", "https://example.com:443"),
        ("http://Api.Service:8080/v1", "http://api.service:8080"),
        ("HTTP://h:444/x", "http://h:444"),
    ],
)
def test_normalized_http_origin_ok(url: str, expected: str) -> None:
    assert normalized_http_origin(url) == expected


@pytest.mark.parametrize("bad", ["", "not-a-url", "/relative", "https://"])
def test_normalized_http_origin_invalid(bad: str) -> None:
    with pytest.raises(ValueError, match="absolute URL"):
        normalized_http_origin(bad)


def test_redis_key_for_origin() -> None:
    assert redis_key_for_origin("https://x:443").startswith(erp.REDIS_KEY_PREFIX)


@pytest.mark.asyncio
async def test_egress_prefer_proxy_get_false_without_proxy_config() -> None:
    preference = EgressRoutePreference(RedisClient("redis://127.0.0.1:63792/0"), ProxyConfig())
    assert await preference.prefer_proxy_get("https://z:443") is False


@pytest.mark.asyncio
async def test_egress_prefer_proxy_set_skips_without_proxy_config() -> None:
    client = RedisClient(os.environ.get("DATABASE__REDIS_URL", "redis://localhost:63792/0"))
    origin = "https://egress-skip.invalid:443"
    key = redis_key_for_origin(origin)
    preference = EgressRoutePreference(client, ProxyConfig())
    await client.delete(key)
    await preference.prefer_proxy_set(origin)
    assert await client.get(key) is None


@pytest.mark.asyncio
async def test_egress_prefer_proxy_set_warns_when_redis_set_false(
    caplog: pytest.LogCaptureFixture,
) -> None:
    preference = EgressRoutePreference(
        _SetFails("redis://127.0.0.1:63792/0"),
        ProxyConfig(enabled=True, proxies=["http://127.0.0.1:9"], prefer_proxy_ttl_seconds=120),
    )
    await preference.prefer_proxy_set("https://warn.example:443")
    assert "http.egress_prefer_proxy_set" in caplog.text


@pytest.mark.asyncio
async def test_egress_prefer_proxy_roundtrip_real_redis() -> None:
    redis_url = os.environ.get("DATABASE__REDIS_URL", "redis://localhost:63792/0")
    origin = "https://egress-test.invalid:443"
    key = redis_key_for_origin(origin)
    client = RedisClient(redis_url)
    preference = EgressRoutePreference(
        client,
        ProxyConfig(enabled=True, proxies=["http://127.0.0.1:9"], prefer_proxy_ttl_seconds=120),
    )
    install_egress_route_preference(preference)
    try:
        await client.delete(key)
        assert await egress_prefer_proxy_get(origin) is False
        await egress_prefer_proxy_set(origin)
        assert await egress_prefer_proxy_get(origin) is True
        ttl = await client.ttl(key)
        assert 60 < ttl <= 120
        await egress_prefer_proxy_delete(origin)
        assert await egress_prefer_proxy_get(origin) is False
    finally:
        reset_egress_route_preference()
        await client.delete(key)
        await client.close()

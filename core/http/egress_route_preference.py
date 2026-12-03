"""
Redis: предпочтение egress proxy по origin (нормализованный scheme://host:port).

Ключ platform:http_egress:prefer_proxy:{origin}; SET только с TTL; DEL при инвалидации.
"""

from __future__ import annotations

from urllib.parse import urlparse

from core.clients.process_store import ProcessStore
from core.clients.redis_client import RedisClient
from core.config.models import ProxyConfig
from core.logging import get_logger

logger = get_logger(__name__)

REDIS_KEY_PREFIX = "platform:http_egress:prefer_proxy:"
_PREFER_MARKER = "1"


def redis_key_for_origin(normalized_origin: str) -> str:
    return f"{REDIS_KEY_PREFIX}{normalized_origin}"


def normalized_http_origin(absolute_url: str) -> str:
    """
    Нормализует origin для ключа Redis: lower host, explicit port (80/443 по умолчанию).
    Только absolute URL с netloc.
    """
    parsed = urlparse(absolute_url)
    if not parsed.scheme or not parsed.hostname:
        raise ValueError(f"egress preference requires absolute URL with host: {absolute_url!r}")
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower()
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80
    return f"{scheme}://{host}:{port}"


class EgressRoutePreference:
    """Предпочтение egress proxy по origin в Redis процесса."""

    def __init__(self, redis_client: RedisClient, proxy: ProxyConfig) -> None:
        self._redis: RedisClient = redis_client
        self.proxy: ProxyConfig = proxy

    def _configured(self) -> bool:
        return bool(self.proxy.enabled and self.proxy.proxies)

    async def prefer_proxy_get(self, normalized_origin: str) -> bool:
        if not self._configured():
            return False
        raw = await self._redis.get(redis_key_for_origin(normalized_origin))
        return raw == _PREFER_MARKER

    async def prefer_proxy_set(self, normalized_origin: str) -> None:
        if not self._configured():
            return
        key = redis_key_for_origin(normalized_origin)
        ok = await self._redis.set(key, _PREFER_MARKER, ttl=self.proxy.prefer_proxy_ttl_seconds)
        if not ok:
            logger.warning("http.egress_prefer_proxy_set", origin=normalized_origin)

    async def prefer_proxy_delete(self, normalized_origin: str) -> None:
        deleted = await self._redis.delete(redis_key_for_origin(normalized_origin))
        if deleted:
            logger.debug("http.egress_prefer_proxy_delete", origin=normalized_origin)


_installed: ProcessStore[EgressRoutePreference] = ProcessStore("EgressRoutePreference")


def install_egress_route_preference(preference: EgressRoutePreference) -> None:
    _installed.install(preference)


def reset_egress_route_preference() -> None:
    _installed.reset()


def require_egress_route_preference() -> EgressRoutePreference:
    return _installed.require()


def egress_route_preference_is_installed() -> bool:
    return _installed.installed()


async def egress_prefer_proxy_get(normalized_origin: str) -> bool:
    return await require_egress_route_preference().prefer_proxy_get(normalized_origin)


async def egress_prefer_proxy_set(normalized_origin: str) -> None:
    await require_egress_route_preference().prefer_proxy_set(normalized_origin)


async def egress_prefer_proxy_delete(normalized_origin: str) -> None:
    await require_egress_route_preference().prefer_proxy_delete(normalized_origin)

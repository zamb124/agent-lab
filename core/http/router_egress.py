"""Select a permitted Rust transport using the common per-origin proxy pool."""

from collections.abc import Sequence
from hashlib import sha256
from urllib.parse import urlsplit

from pydantic import Field

from core.http.egress_route_preference import EgressRoutePreference, normalized_http_origin
from core.http.proxy_pool import ProxyPool, configured_routes
from core.models.base import StrictBaseModel
from core.types import JsonObject


def _digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


class NoRouterProxy(ValueError):
    """No permitted address remains for the requested proxy-only connection."""


class NetworkPath(StrictBaseModel):
    """Immutable association. Neither upstream endpoints nor proxy URLs belong in the ledger."""

    network: str = Field(pattern="^[a-f0-9]{64}$")
    origin: str = Field(pattern="^[a-f0-9]{64}$")
    proxy: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    failed_proxy: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    alternate_proxy: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    failed_direct: bool = False
    can_replace: bool = False

    @property
    def pool_key(self) -> str:
        return f"{self.network}:{self.origin}"


def trusted_router_url(url: str) -> bool:
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch in "?#\\" for ch in url):
        return False
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.hostname and parsed.username is None and not parsed.query and not parsed.fragment
        and port != 0 and (parsed.scheme == "https" or (
            parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "::1")
        ))
    )


def router_proxy_urls(approved: Sequence[str]) -> list[str]:
    """The Rust transport requires TLS or loopback and no credentials in the URI."""
    by_origin: dict[str, str] = {}
    for url in configured_routes(approved):
        if trusted_router_url(url):
            _ = by_origin.setdefault(normalized_http_origin(url), url)
    return list(by_origin.values())


class RouterEgress:
    def __init__(self, network: str, pool: ProxyPool, preference: EgressRoutePreference) -> None:
        if not network.strip():
            raise ValueError("Missing Router network")
        self.network: str = _digest(network)
        self.pool: ProxyPool = pool
        self.preference: EgressRoutePreference = preference

    def inference_path(self) -> NetworkPath:
        return NetworkPath(network=self.network, origin=_digest("router:inference"))

    async def select(
        self, endpoint: str, approved: Sequence[str] | None, *, previous: NetworkPath | None = None,
    ) -> tuple[NetworkPath, JsonObject]:
        if not trusted_router_url(endpoint):
            raise ValueError("Invalid Router origin")
        path = NetworkPath(network=self.network, origin=_digest(normalized_http_origin(endpoint)))
        if previous is not None:
            if (approved is None or previous.pool_key != path.pool_key or not previous.can_replace
                    or previous.failed_proxy is not None or previous.failed_direct):
                raise ValueError("Invalid Router proxy replacement")
            path.failed_proxy = previous.proxy
            path.failed_direct = previous.proxy is None
        if approved is None:
            return path, {"kind": "direct"}
        candidates = {_digest(normalized_http_origin(url)): url for url in router_proxy_urls(approved)}
        if path.failed_proxy:
            _ = candidates.pop(path.failed_proxy, None)
        if not candidates:
            raise NoRouterProxy("No permitted Router proxy")
        path.can_replace = previous is None and len(candidates) > 1
        selected = await self.preference.fastest(path.pool_key, list(candidates))
        if selected is None:
            selected = self.pool.routes(path.pool_key, list(candidates), 1)[0]
        path.proxy = selected
        return path, {"kind": "proxy", "url": candidates[selected]}

    def validate(self, path: NetworkPath, micros: int | None, *, failed: bool) -> None:
        if path.network != self.network:
            raise ValueError("Router network mismatch")
        if path.proxy is None and (failed or micros is not None):
            raise ValueError("Unexpected proxy measurement")

    async def observe(self, path: NetworkPath, micros: int | None, *, failed: bool) -> None:
        self.validate(path, micros, failed=failed)
        if path.proxy and (failed or micros is not None):
            seconds = None if micros is None else micros / 1_000_000
            self.pool.record(path.pool_key, path.proxy, seconds)
            await self.preference.record_connection(path.pool_key, path.proxy, seconds)

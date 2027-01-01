"""Select a permitted Rust transport using the common per-origin proxy pool."""

from collections.abc import Sequence
from hashlib import sha256
from urllib.parse import urlsplit

from linnex_native import normalized_http_origin, router_order, trusted_router_url
from pydantic import Field

from core.config.router_egress import ProviderEgress, RouterEgressPolicy
from core.http.egress_route_preference import EgressRoutePreference
from core.http.proxy_pool import ProxyPool, approved_proxies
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
    alternate_direct: bool = False
    failed_direct: bool = False
    can_replace: bool = False

    @property
    def pool_key(self) -> str:
        return f"{self.network}:{self.origin}"


class RouterEgress:
    def __init__(
        self, network: str, pool: ProxyPool, preference: EgressRoutePreference, *, policy: RouterEgressPolicy,
    ) -> None:
        self.policy: RouterEgressPolicy = policy
        if not network.strip():
            raise ValueError("Missing Router network")
        self.network: str = _digest(network)
        self.pool: ProxyPool = pool
        self.preference: EgressRoutePreference = preference

    def candidates(
        self, endpoint: str, approved: Sequence[str], *, catalog_provider: str | None = None,
    ) -> dict[str, JsonObject]:
        routes = approved_proxies(
            approved, secure_destination=urlsplit(endpoint).scheme == "https",
            allow_http_connect=self.policy.permits_http_connect(catalog_provider, endpoint=endpoint),
        )
        result: dict[str, JsonObject] = {}
        for route_id, route in routes.items():
            grant: JsonObject = {"kind": "proxy", "url": route.server}
            if route.connect_only:
                grant["connect_only"] = True
            if route.username is not None:
                grant["auth"] = {"username": route.username, "password": route.password}
            result[route_id] = grant
        return result

    def inference_path(self) -> NetworkPath:
        return NetworkPath(network=self.network, origin=_digest("router:inference"))

    async def plan(
        self, endpoint: str, mode: ProviderEgress, pool: Sequence[str], *, previous: NetworkPath | None = None,
        catalog_provider: str | None = None,
    ) -> tuple[NetworkPath, JsonObject]:
        """Bind at most one replacement to the initially authorized transport order."""
        order = router_order(mode)
        if order is None:
            raise NoRouterProxy("Destination is blocked")
        primary, alternate = order
        if mode != "proxy":
            catalog_provider = None
        if previous is not None:
            if (alternate is None or (previous.proxy is None) != (primary == "direct")
                    or previous.alternate_direct != (alternate == "direct")):
                raise ValueError("Router network order changed")
            return await self.select(endpoint, pool if alternate == "proxy" else None, previous=previous,
                                     catalog_provider=catalog_provider)
        path, grant = await self.select(endpoint, pool if primary == "proxy" else None, catalog_provider=catalog_provider)
        if primary == "direct" and alternate == "proxy":
            path.can_replace = bool(self.candidates(endpoint, pool))
        elif alternate == "direct":
            path.alternate_direct = path.can_replace = True
        return path, grant

    async def select(
        self, endpoint: str, approved: Sequence[str] | None, *, previous: NetworkPath | None = None,
        catalog_provider: str | None = None,
    ) -> tuple[NetworkPath, JsonObject]:
        if not trusted_router_url(endpoint):
            raise ValueError("Invalid Router origin")
        path = NetworkPath(network=self.network, origin=_digest(normalized_http_origin(endpoint)))
        if previous is not None:
            if ((approved is None) != previous.alternate_direct or previous.pool_key != path.pool_key or not previous.can_replace
                    or previous.failed_proxy is not None or previous.failed_direct):
                raise ValueError("Invalid Router proxy replacement")
            path.failed_proxy = previous.proxy
            path.failed_direct = previous.proxy is None
        if approved is None:
            return path, {"kind": "direct"}
        candidates = self.candidates(endpoint, approved, catalog_provider=catalog_provider)
        if path.failed_proxy:
            _ = candidates.pop(path.failed_proxy, None)
        if not candidates:
            raise NoRouterProxy("No permitted Router proxy")
        path.can_replace = previous is None and len(candidates) > 1
        selected = await self._preferred(path, candidates)
        path.proxy = selected
        return path, candidates[selected]

    async def _preferred(self, path: NetworkPath, candidates: dict[str, JsonObject]) -> str:
        routes = list(candidates)
        return await self.preference.fastest(path.pool_key, routes) or self.pool.routes(path.pool_key, routes, 1)[0]

    async def catalog_connect_backup(
        self, endpoint: str, approved: Sequence[str], path: NetworkPath,
    ) -> JsonObject | None:
        """One other tunnel if the direct-first catalog's chosen proxy never connects."""
        if path.proxy is not None or not path.alternate_proxy:
            return None
        candidates = self.candidates(endpoint, approved)
        if candidates.pop(path.alternate_proxy, None) is None or not candidates:
            return None
        return candidates[await self._preferred(path, candidates)]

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

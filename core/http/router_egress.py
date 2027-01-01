"""Select a permitted Rust transport using the common per-origin proxy pool."""

from collections.abc import Sequence
from dataclasses import dataclass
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


class ReplacementGrant(StrictBaseModel):
    """Fences for the one permitted connection change on a published route."""

    release: str
    publication_id: str
    revision: int
    previous: bool
    epoch: int
    proof_digest: str = Field(pattern="^[a-f0-9]{64}$")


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
    replacement_grant: ReplacementGrant | None = None
    settlement_digest: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")

    @property
    def pool_key(self) -> str:
        return f"{self.network}:{self.origin}"


@dataclass(frozen=True, slots=True, repr=False)
class ConnectionPlan:
    """Only path is durable. Egress credentials never enter the operation record."""

    path: NetworkPath
    egress: JsonObject
    alternate: JsonObject | None = None
    connect_backup: JsonObject | None = None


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
        catalog_provider: str | None = None, prebind: bool = False, publishing: bool = False,
    ) -> ConnectionPlan:
        """Rank once per origin. Only the first candidate participates in the probe lease."""
        order = router_order(mode)
        if order is None:
            raise NoRouterProxy("Destination is blocked")
        if not trusted_router_url(endpoint):
            raise ValueError("Invalid Router origin")
        path = NetworkPath(network=self.network, origin=_digest(normalized_http_origin(endpoint)))
        primary, alternate = order
        if previous is not None:
            if (not previous.can_replace or previous.replacement_grant is not None or previous.pool_key != path.pool_key
                    or previous.failed_proxy is not None or previous.failed_direct
                    or alternate is None or (previous.proxy is None) != (primary == "direct")
                    or previous.alternate_direct != (alternate == "direct")):
                raise ValueError("Invalid Router proxy replacement")
            path.failed_proxy = previous.proxy
            path.failed_direct = previous.proxy is None
            primary, alternate = alternate, None

        direct: JsonObject = {"kind": "direct"}
        if primary == "direct" and alternate is None:
            return ConnectionPlan(path, direct)
        candidates = self.candidates(endpoint, pool, catalog_provider=catalog_provider if mode == "proxy" else None)
        if path.failed_proxy:
            _ = candidates.pop(path.failed_proxy, None)
        if primary == "direct":
            path.can_replace = bool(candidates)
            if not prebind or not candidates:
                return ConnectionPlan(path, direct)
        elif not candidates:
            raise NoRouterProxy("No permitted Router proxy")

        routes = list(candidates)
        # A standby tunnel is only a candidate. Do not mark an unattempted connection as a probe.
        reserve_probe = primary == "proxy" and not publishing
        ranked = await self.preference.fastest(path.pool_key, routes, reserve_probe=reserve_probe)
        if not ranked:
            ranked = self.pool.routes(path.pool_key, routes, 2, reserve_probe=reserve_probe)
        if primary == "direct":
            path.alternate_proxy = ranked[0]
            # Only a read-only catalog GET may try another tunnel after a failed direct attempt.
            backup = candidates[ranked[1]] if catalog_provider and len(ranked) > 1 else None
            return ConnectionPlan(path, direct, candidates[ranked[0]], backup)
        path.proxy = ranked[0]
        alternate_grant = None
        if alternate == "direct":
            path.alternate_direct = path.can_replace = True
            if prebind:
                alternate_grant = direct
        elif alternate == "proxy" and len(ranked) > 1:
            path.can_replace = True
            if prebind:
                path.alternate_proxy = ranked[1]
                alternate_grant = candidates[ranked[1]]
        return ConnectionPlan(path, candidates[ranked[0]], alternate_grant)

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

"""Process-local connection measurements for permitted HTTP routes."""

from collections import OrderedDict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from threading import Lock
from time import monotonic
from typing import Protocol, final, runtime_checkable
from urllib.parse import unquote, urlsplit

import httpx2
import linnex_native
from httpx2._types import RequestExtensions
from pydantic import Field

from core.models.base import StrictBaseModel

type Trace = Callable[[str, RequestExtensions], Awaitable[None]]


@runtime_checkable
class _Request(Protocol):
    @property
    def method(self) -> bytes: ...


def configured_routes(urls: Sequence[str]) -> list[str]:
    """Reject malformed entries without logging credentials or falling back to direct."""
    routes: list[str] = []
    for raw in urls:
        try:
            address = httpx2.URL(raw.strip())
        except (httpx2.InvalidURL, ValueError):
            continue
        if (
            address.scheme in {"http", "https", "socks5", "socks5h"}
            and address.host
            and address.path == "/"
            and not address.query
            and not address.fragment
            and address.port != 0
        ):
            routes.append(str(address).rstrip("/"))
    return routes


@dataclass(frozen=True, slots=True)
class ProxyEndpoint:
    """Validated route. Credentials are only materialized by the selected transport."""

    server: str
    username: str | None = field(default=None, repr=False)
    password: str | None = field(default=None, repr=False)
    connect_only: bool = False


def approved_proxies(
    urls: Sequence[str], *, allow_http_connect: bool = False, secure_destination: bool = True,
) -> dict[str, ProxyEndpoint]:
    """One identity per origin. Duplicate credentials do not create a replacement route."""
    routes: dict[str, ProxyEndpoint] = {}
    for raw in configured_routes(urls):
        parsed = urlsplit(raw)
        server = parsed._replace(netloc=parsed.netloc.rsplit("@", 1)[-1]).geturl()
        approval = linnex_native.approved_proxy(server, allow_http_connect, secure_destination, parsed.username is not None)
        if approval is None:
            continue
        origin, connect_only = approval
        username = password = None
        if parsed.username is not None:
            if not parsed.username or not parsed.password:
                continue
            try:
                username = unquote(parsed.username, errors="strict")
                password = unquote(parsed.password, errors="strict")
            except UnicodeDecodeError:
                continue
            if ":" in username or not username.isprintable() or not password.isprintable():
                continue
        route_id = sha256(origin.encode()).hexdigest()
        _ = routes.setdefault(route_id, ProxyEndpoint(server, username, password, connect_only))
    return routes


SAMPLE_TTL = 300


class ProxySample(StrictBaseModel):
    observed: float = Field(allow_inf_nan=False)
    latency: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    failures: int = Field(default=0, ge=0, le=6)
    probe_until: float = Field(default=0, allow_inf_nan=False)


def _measurement(sample: ProxySample | None) -> tuple[float, float | None, int, float] | None:
    if sample is None:
        return None
    return sample.observed, sample.latency, sample.failures, sample.probe_until


def measured(prior: ProxySample | None, seconds: float | None, now: float) -> ProxySample:
    observed, latency, failures, until = linnex_native.measure_route(_measurement(prior), seconds, now)
    return ProxySample(observed=observed, latency=latency, failures=failures, probe_until=until)


def rank_routes(
    samples: dict[str, ProxySample | None], now: float, limit: int, ttl: float,
) -> tuple[list[str], ProxySample | None]:
    routes = list(samples)
    indices, until = linnex_native.rank_routes([_measurement(s) for s in samples.values()], now, limit, ttl)
    ranked = [routes[i] for i in indices]
    if until is None:
        return ranked, None
    prior = samples[ranked[0]] or ProxySample(observed=now)
    return ranked, prior.model_copy(update={"probe_until": until})


@final
class ProxyPool:
    """Rank per origin. Workers can run on different networks, so their timings stay local."""

    def __init__(self, clock: Callable[[], float] = monotonic, *, ttl: float = SAMPLE_TTL, capacity: int = 4096) -> None:
        self._clock = clock
        self._ttl = ttl
        self._capacity = capacity
        self._samples: OrderedDict[tuple[str, str], ProxySample] = OrderedDict()
        self._lock = Lock()

    def _fresh(self, origin: str, url: str, now: float) -> ProxySample | None:
        record = self._samples.get((origin, url))
        if record is not None and now - record.observed < self._ttl:
            return record
        return None

    def _remember(self, origin: str, url: str, sample: ProxySample) -> None:
        key = (origin, url)
        self._samples[key] = sample
        self._samples.move_to_end(key)
        if len(self._samples) > self._capacity:
            _ = self._samples.popitem(last=False)

    def routes(self, origin: str, urls: Sequence[str], limit: int) -> list[str]:
        """Sample cold routes once. Cooling routes are last-resort options, never duplicate a URL."""
        if limit <= 0:
            return []
        unique = dict.fromkeys(url.strip().rstrip("/") for url in urls if url.strip())
        with self._lock:
            now = self._clock()

            samples = {url: self._fresh(origin, url, now) for url in unique}
            ranked, pending = rank_routes(samples, now, limit, self._ttl)
            if pending is not None:
                self._remember(origin, ranked[0], pending)
            return ranked

    def record(self, origin: str, url: str, seconds: float | None) -> None:
        """None denotes a failed connection. Never record a reused connection as zero."""
        with self._lock:
            now = self._clock()
            self._remember(origin, url, measured(self._fresh(origin, url, now), seconds, now))


@final
class ConnectionTrace:
    """Measure TCP through CONNECT and TLS up to the first application headers."""

    def __init__(self, extensions: RequestExtensions | None, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock
        self._started: float | None = None
        self.seconds: float | None = None
        self.sent = False
        self._caller: Trace | None = extensions.get("trace") if extensions else None

    async def __call__(self, event: str, info: RequestExtensions) -> None:
        if not self.sent:
            if event.endswith(".connect_tcp.started"):
                self._started = self._clock()
            elif event.endswith(".send_request_headers.started"):
                if not (isinstance(request := info.get("request"), _Request) and request.method == b"CONNECT"):
                    self.sent = True
                    if self._started is not None:
                        self.seconds = self._clock() - self._started
        if self._caller is not None:
            await self._caller(event, info)


proxy_pool = ProxyPool()

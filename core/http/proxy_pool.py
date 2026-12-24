"""Process-local connection measurements for permitted HTTP routes."""

from collections import OrderedDict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from math import isfinite
from threading import Lock
from time import monotonic
from typing import Protocol, final, runtime_checkable
from urllib.parse import unquote, urlsplit

import httpx2
from httpx2._types import RequestExtensions
from pydantic import Field

from core.models.base import StrictBaseModel
from core.utils.http_origin import normalized_http_origin, trusted_router_url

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
        connect_only = not trusted_router_url(server)
        if connect_only and not (secure_destination and allow_http_connect and parsed.scheme == "http" and parsed.hostname):
            continue
        username = password = None
        if parsed.username is not None:
            if not secure_destination or not parsed.username or not parsed.password:
                continue
            try:
                username = unquote(parsed.username, errors="strict")
                password = unquote(parsed.password, errors="strict")
            except UnicodeDecodeError:
                continue
            if ":" in username or not username.isprintable() or not password.isprintable():
                continue
        route_id = sha256(normalized_http_origin(server).encode()).hexdigest()
        _ = routes.setdefault(route_id, ProxyEndpoint(server, username, password, connect_only))
    return routes


SAMPLE_TTL = 300


class ProxySample(StrictBaseModel):
    observed: float = Field(allow_inf_nan=False)
    latency: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    failures: int = Field(default=0, ge=0, le=6)
    probe_until: float = Field(default=0, allow_inf_nan=False)

    @property
    def retry_at(self) -> float:
        return self.observed + min(120, 5 << (self.failures - 1)) if self.failures else 0.0


def measured(prior: ProxySample | None, seconds: float | None, now: float) -> ProxySample:
    """Use identical smoothing and backoff on local and shared measurements."""
    if seconds is None:
        return ProxySample(observed=now, failures=min(6, 1 + (prior.failures if prior else 0)))
    if not isfinite(seconds) or seconds < 0:
        raise ValueError("Invalid connection duration")
    if prior is not None and prior.latency is not None:
        seconds = 0.75 * prior.latency + 0.25 * seconds
    return ProxySample(observed=now, latency=seconds)


def rank_routes(
    samples: dict[str, ProxySample | None], now: float, limit: int, ttl: float,
) -> tuple[list[str], ProxySample | None]:
    probing = any(sample and sample.probe_until > now for sample in samples.values())

    def order(url: str) -> tuple[int, float]:
        sample = samples[url]
        if sample is None:
            return 0, 0.0
        if sample.retry_at > now:
            return 3, sample.retry_at
        if sample.probe_until > now:
            return 2, sample.probe_until
        if sample.failures or sample.latency is None:
            return 0, 0.0
        # A batch of new proxies must not divert a batch of requests from a healthy path.
        # Without a measured path we still try different available proxies.
        return (-1 if probing else 1), sample.latency

    ranked = sorted(samples, key=order)[:limit]
    if ranked and len(samples) > 1 and order(ranked[0])[0] == 0:
        # Only the first route is being tried. A denied admission, lost receipt or
        # pooled connection can leave us without a sample, so expire this hint.
        first = ranked[0]
        prior = samples[first] or ProxySample(observed=now)
        return ranked, prior.model_copy(update={"probe_until": now + min(5.0, ttl)})
    return ranked, None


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

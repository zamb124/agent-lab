"""Short-lived connection statistics shared by replicas in one egress network."""

from collections.abc import Callable
from time import time

from pydantic import ValidationError

from core.clients.redis_client import RedisClient
from core.http.proxy_pool import SAMPLE_TTL, ProxySample, measured, rank_routes

# Losing contention only discards a preference. Never wait indefinitely for telemetry.
_ATTEMPTS = 3


class ProxyRanking:
    def __init__(self, redis: RedisClient, clock: Callable[[], float] = time) -> None:
        self.redis: RedisClient = redis
        self.clock: Callable[[], float] = clock

    @staticmethod
    def key(scope: str, route: str) -> str:
        return f"platform:http_egress:connect:v1:{scope}:{route}"

    @staticmethod
    def _sample(raw: str | None, now: float) -> ProxySample | None:
        if raw is None:
            return None
        try:
            sample = ProxySample.model_validate_json(raw, strict=True)
        except ValidationError:
            return None
        # Redis also expires the key. Never extend an old measurement with a new probe.
        if not -5 <= now - sample.observed < SAMPLE_TTL or sample.probe_until > now + 10:
            return None
        return sample

    async def select(self, scope: str, routes: list[str], *, reserve_probe: bool = True) -> list[str]:
        keys = [self.key(scope, route) for route in routes]
        if not routes:
            raise ValueError("No eligible proxy")
        remaining = _ATTEMPTS
        while True:
            remaining -= 1
            values = dict(zip(routes, await self.redis.get_batch(keys), strict=True))
            now = self.clock()
            samples = {route: self._sample(raw, now) for route, raw in values.items()}
            ranked, pending = rank_routes(samples, now, 2, SAMPLE_TTL)
            selected = ranked[0]
            if not reserve_probe or not remaining or pending is None or await self.redis.compare_and_set(
                self.key(scope, selected), values[selected], pending.model_dump_json(), ttl=SAMPLE_TTL,
            ):
                return ranked

    async def record(self, scope: str, route: str, seconds: float | None) -> bool:
        key = self.key(scope, route)
        for _ in range(_ATTEMPTS):
            raw = await self.redis.get(key)
            now = self.clock()
            sample = measured(self._sample(raw, now), seconds, now)
            if await self.redis.compare_and_set(key, raw, sample.model_dump_json(), ttl=SAMPLE_TTL):
                return True
        return False

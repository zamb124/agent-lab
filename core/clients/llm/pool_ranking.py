"""Short-lived evidence for signed Free calls. No prompts, company IDs or key material."""

from __future__ import annotations

import asyncio
import hashlib
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from redis.exceptions import RedisError

from core.ai.llm_config import LLMCallConfig
from core.clients.llm.candidates import candidate_key
from core.clients.llm.platform_pool import PoolCandidate
from core.clients.redis_client import RedisClient
from core.logging import get_logger
from core.utils.time import utcnow

logger = get_logger(__name__)
_WINDOW = 60
_MIN_SAMPLES = 20
_CAP = 64
_TIMEOUT = 0.05
# -1 = confirmed upstream failure, 0 = completed without measured TTFT, otherwise microseconds.
_SAMPLES = TypeAdapter(list[tuple[int, UUID, int]])
_RECORD = """
local raw = redis.call('GET', KEYS[1])
local rows = raw and cjson.decode(raw) or {}
local now = tonumber(redis.call('TIME')[1])
local next_rows = {{now, ARGV[1], tonumber(ARGV[2])}}
for _, row in ipairs(rows) do
    if row[2] == ARGV[1] then return 0 end
    if now - row[1] < tonumber(ARGV[3]) and #next_rows < tonumber(ARGV[4]) then
        table.insert(next_rows, row)
    end
end
redis.call('SET', KEYS[1], cjson.encode(next_rows), 'EX', ARGV[3])
return 1
"""


@dataclass(frozen=True, slots=True)
class PoolEvidence:
    samples: int = 0
    failures: int = 0
    p90_us: int | None = None

    @property
    def health(self) -> Literal["insufficient", "measured", "degraded"]:
        if self.samples < _MIN_SAMPLES:
            return "insufficient"
        return "degraded" if self.failures * 10 >= self.samples else "measured"

    @property
    def degradation(self) -> float:
        return self.failures / self.samples if self.health == "degraded" else 0.0

    @classmethod
    def read(cls, raw: str | None, now: int) -> PoolEvidence:
        if not raw:
            return cls()
        try:
            rows = _SAMPLES.validate_json(raw, strict=True)
        except ValidationError:
            # A damaged measurement must not discard observations for other connections.
            logger.warning("free_pool.invalid_observation")
            return cls()
        values = {op: value for stamp, op, value in rows if 0 <= now - stamp < _WINDOW and value >= -1}
        timings = sorted(value for value in values.values() if value > 0)
        p90 = timings[math.ceil(len(timings) * 0.9) - 1] if len(timings) >= _MIN_SAMPLES else None
        return cls(len(values), sum(value == -1 for value in values.values()), p90)


def evidence_key(candidate: LLMCallConfig) -> str:
    profile = candidate.profile if isinstance(candidate, PoolCandidate) else 0
    identity = hashlib.sha256(candidate_key(candidate).encode()).hexdigest()
    return f"llm:platform:free_evidence:{profile}:{identity}"


class PoolRanking:
    def __init__(self, redis: RedisClient) -> None:
        self._redis: RedisClient = redis

    async def observe(
        self, candidate: PoolCandidate, operation_id: str, *, failed: bool, ttft_ms: float | None = None,
    ) -> None:
        try:
            value = -1 if failed else max(1, round(ttft_ms * 1000)) if ttft_ms and ttft_ms > 0 else 0
            async with asyncio.timeout(_TIMEOUT):
                _ = await self._redis.eval(
                    _RECORD, 1, evidence_key(candidate), str(UUID(operation_id)), value, _WINDOW, _CAP,
                )
        except (RuntimeError, RedisError, OSError, ValueError, OverflowError) as exc:
            logger.warning("free_pool.observation_failed", error_type=type(exc).__name__)

    async def rank(self, candidates: list[LLMCallConfig]) -> None:
        """Only reorder automatic choices within their authored slot, before the attempt cap."""
        groups: dict[int, list[tuple[int, PoolCandidate]]] = defaultdict(list)
        for index, candidate in enumerate(candidates):
            if isinstance(candidate, PoolCandidate) and candidate.automatic:
                groups[candidate.pool_slot].append((index, candidate))
        keys = {index: evidence_key(item) for group in groups.values() if len(group) > 1 for index, item in group}
        by_key = await self.read(list(dict.fromkeys(keys.values())))
        if not by_key:
            return
        for group in groups.values():
            if len(group) < 2:
                continue
            ordered = rank_positions([
                (item.record.aggregator, item.record.score, by_key[keys[index]]) for index, item in group
            ])
            for (index, _), position in zip(group, ordered, strict=True):
                candidates[index] = group[position][1]

    async def read(self, keys: list[str]) -> dict[str, PoolEvidence]:
        if not keys:
            return {}
        try:
            async with asyncio.timeout(_TIMEOUT):
                raw = await self._redis.get_batch(keys)
            now = int(utcnow().timestamp())
            return {key: PoolEvidence.read(value, now) for key, value in zip(keys, raw, strict=True)}
        except (RuntimeError, RedisError, OSError, ValueError) as exc:
            logger.warning("free_pool.ranking_unavailable", error_type=type(exc).__name__)
            return {}


def rank_positions(rows: list[tuple[bool, float, PoolEvidence]]) -> list[int]:
    """No latency comparison against an unmeasured peer. Preserve catalog order on ties."""
    tiers = [(aggregator, evidence.degradation, -score) for aggregator, score, evidence in rows]
    unknown = {tiers[i] for i, (_, _, evidence) in enumerate(rows) if evidence.p90_us is None}
    return sorted(range(len(rows)), key=lambda i: (
        tiers[i], 0 if tiers[i] in unknown else rows[i][2].p90_us or 0,
    ))

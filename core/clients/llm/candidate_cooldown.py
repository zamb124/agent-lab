"""Redis cooldown for LLM candidates after a failure before the first token."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

import httpx2

from core.ai.llm_config import LLMCallConfig
from core.ai.provider_error import (
    RATE_LIMIT_HTTP_STATUS,
    AIProviderErrorRecord,
    classify_ai_provider_error,
)
from core.clients.llm.candidates import candidate_key
from core.clients.llm.pool_ranking import PoolRanking
from core.clients.redis_client import RedisClient, RedisOperationError
from core.http.client import http_header_text
from core.utils.time import parse_instant, utcnow

_COOLDOWN_KEY_PREFIX = "llm:candidate_cooldown:"


@dataclass(frozen=True)
class CandidateCooldownState:
    ttl_seconds: int
    record: AIProviderErrorRecord


def cooldown_redis_key(candidate: LLMCallConfig) -> str:
    return f"{_COOLDOWN_KEY_PREFIX}{candidate_key(candidate)}"


def retry_after_ttl_seconds(response: httpx2.Response) -> int | None:
    raw = http_header_text(response.headers, "retry-after")
    if raw is None:
        return None
    stripped = raw.strip()
    if not stripped:
        return None
    if stripped.isascii() and stripped.isdecimal():
        return max(1, int(stripped)) if len(stripped) <= 10 else None
    try:
        parsed = parse_instant(parsedate_to_datetime(stripped))
    except (ValueError, TypeError, OverflowError):
        return None
    remaining = (parsed - utcnow()).total_seconds()
    return max(1, int(math.ceil(remaining)))


def cooldown_ttl_from_error(error: BaseException | None, default_seconds: float) -> int | None:
    if isinstance(error, httpx2.HTTPStatusError) and error.response.status_code == RATE_LIMIT_HTTP_STATUS:
        retry_after = retry_after_ttl_seconds(error.response)
        if retry_after is not None:
            return retry_after
    if default_seconds <= 0:
        return None
    return max(1, int(math.ceil(default_seconds)))


def parse_candidate_cooldown_payload(raw: str) -> AIProviderErrorRecord:
    return AIProviderErrorRecord.model_validate_json(raw)


def cooldown_ttl_is_active(ttl_seconds: int) -> bool:
    return ttl_seconds > 0 or ttl_seconds == -1


class CandidateCooldownStore:
    """Cooldown LLM-кандидатов в Redis процесса."""

    def __init__(self, redis_client: RedisClient) -> None:
        self._redis: RedisClient = redis_client
        self.ranking: PoolRanking = PoolRanking(redis_client)

    async def ttl_map(self, candidates: Sequence[LLMCallConfig]) -> dict[str, int]:
        if not candidates:
            return {}
        keys = [cooldown_redis_key(candidate) for candidate in candidates]
        ttls = await self._redis.ttl_batch(keys)
        return {
            candidate_key(candidate): ttl
            for candidate, ttl in zip(candidates, ttls, strict=True)
        }

    async def state_map(
        self, candidates: Sequence[LLMCallConfig]
    ) -> dict[str, CandidateCooldownState]:
        if not candidates:
            return {}
        keys = [cooldown_redis_key(candidate) for candidate in candidates]
        ttls = await self._redis.ttl_batch(keys)
        values = await self._redis.get_batch(keys)
        states: dict[str, CandidateCooldownState] = {}
        for candidate, ttl_seconds, raw in zip(candidates, ttls, values, strict=True):
            if not cooldown_ttl_is_active(ttl_seconds):
                continue
            if raw is None:
                continue
            states[candidate_key(candidate)] = CandidateCooldownState(
                ttl_seconds=ttl_seconds,
                record=parse_candidate_cooldown_payload(raw),
            )
        return states

    async def set_cooldown(
        self,
        candidate: LLMCallConfig,
        ttl_seconds: int,
        *,
        error: BaseException | None = None,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("candidate cooldown ttl must be a positive number of seconds")
        provider = candidate.provider
        if provider is None or not provider.strip():
            raise ValueError("candidate cooldown: provider is required")
        key = cooldown_redis_key(candidate)
        record = classify_ai_provider_error(provider, error)
        # Concurrent replies may arrive out of order. Never shorten an active limit.
        wrote = await self._redis.eval(
            """
            local left = redis.call('PTTL', KEYS[1])
            if left == -1 or left >= tonumber(ARGV[2]) * 1000 then return 1 end
            redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
            return 1
            """,
            1, key, record.model_dump_json(), ttl_seconds,
        )
        if wrote != 1:
            raise RedisOperationError("failed to publish LLM candidate cooldown")


__all__ = [
    "AIProviderErrorRecord",
    "CandidateCooldownState",
    "CandidateCooldownStore",
    "cooldown_redis_key",
    "cooldown_ttl_from_error",
    "cooldown_ttl_is_active",
    "parse_candidate_cooldown_payload",
    "retry_after_ttl_seconds",
]

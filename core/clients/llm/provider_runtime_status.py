"""Runtime availability of platform free-pool providers and models."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Literal

from a2a.helpers.proto_helpers import new_text_message
from a2a.types import Role

from core.ai.llm_config import LLMCallConfig
from core.ai.provider_error import (
    AI_PROVIDER_IO_ERRORS,
    AIProviderErrorClass,
    classify_ai_provider_error,
    router_error_code,
)
from core.ai.providers import PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
from core.ai.router_flow import ProxyScope, ProxyTurn
from core.clients.llm.candidate_cooldown import (
    CandidateCooldownState,
    CandidateCooldownStore,
)
from core.clients.llm.candidates import candidate_key
from core.clients.llm.client import LLMClient
from core.clients.llm.platform_pool import llm_call_configs_for_provider_model
from core.clients.llm.pool_ranking import evidence_key, rank_positions
from core.clients.redis_client import RedisClient, RedisOperationError
from core.config.llm_openai_compat import (
    provider_is_configured_for_free_pool,
    provider_smoke_model,
)
from core.config.models import LLMConfig, ServerConfig
from core.logging import get_logger
from core.models import StrictBaseModel
from core.utils.time import Instant, utcnow

logger = get_logger(__name__)

PROVIDER_HEALTH_REDIS_KEY = "llm:platform:provider_health:v1"
# Снимок ручной пробы: без новой пробы сутки чип не показывает вчерашний ok.
PROVIDER_HEALTH_TTL_SECONDS = 86_400
PROBE_TIMEOUT_SECONDS = 12.0
PROBE_SMOKE_MAX_TOKENS = 32

class LLMModelAvailability(StrEnum):
    AVAILABLE = "available"
    COOLDOWN = "cooldown"
    DISABLED = "disabled"
    NOT_CONFIGURED = "not_configured"


class LLMModelRuntimeStatus(StrictBaseModel):
    provider: str
    model_id: str
    availability: LLMModelAvailability
    chat_health: Literal["insufficient", "measured", "degraded"] | None = None
    chat_samples: int | None = None
    chat_failures: int | None = None
    chat_p90_ms: float | None = None
    cooldown_seconds: int | None = None
    error_class: AIProviderErrorClass | None = None
    error_text: str | None = None
    http_status: int | None = None


class LLMProviderProbeSnapshot(StrictBaseModel):
    provider: str
    probed_at: Instant
    ok: bool
    error_class: AIProviderErrorClass | None = None
    error_text: str | None = None
    http_status: int | None = None
    smoke_model: str | None = None


class LLMProviderHealthDocument(StrictBaseModel):
    providers: list[LLMProviderProbeSnapshot]


class LLMProviderRuntimeStatus(StrictBaseModel):
    provider: str
    configured: bool
    availability: LLMModelAvailability
    model_count: int
    blocked_model_count: int
    cooldown_seconds: int | None = None
    error_class: AIProviderErrorClass | None = None
    error_text: str | None = None
    http_status: int | None = None
    last_probe: LLMProviderProbeSnapshot | None = None


def _worst_cooldown(states: Sequence[CandidateCooldownState]) -> CandidateCooldownState:
    def rank(state: CandidateCooldownState) -> tuple[int, datetime]:
        ttl_rank = 1_000_000_000 if state.ttl_seconds == -1 else state.ttl_seconds
        return (ttl_rank, state.record.set_at)

    return max(states, key=rank)


def _status_from_cooldown(
    *,
    provider: str,
    model_id: str,
    enabled: bool,
    cooldown: CandidateCooldownState | None,
) -> LLMModelRuntimeStatus:
    if not enabled:
        availability = LLMModelAvailability.DISABLED
    elif cooldown is None:
        availability = LLMModelAvailability.AVAILABLE
    else:
        availability = LLMModelAvailability.COOLDOWN
    if cooldown is None:
        return LLMModelRuntimeStatus(
            provider=provider,
            model_id=model_id,
            availability=availability,
        )
    cooldown_seconds = None if cooldown.ttl_seconds == -1 else cooldown.ttl_seconds
    return LLMModelRuntimeStatus(
        provider=provider,
        model_id=model_id,
        availability=availability,
        cooldown_seconds=cooldown_seconds,
        error_class=cooldown.record.error_class,
        error_text=cooldown.record.error_text,
        http_status=cooldown.record.http_status,
    )


def _model_cooldown(
    resolved: Sequence[LLMCallConfig],
    cooldown_states: dict[str, CandidateCooldownState],
) -> CandidateCooldownState | None:
    if not resolved:
        return None
    active: list[CandidateCooldownState] = []
    for candidate in resolved:
        state = cooldown_states.get(candidate_key(candidate))
        if state is None:
            return None
        active.append(state)
    return _worst_cooldown(active)


def _worst_model_cooldown(blocked: Sequence[LLMModelRuntimeStatus]) -> LLMModelRuntimeStatus:
    def rank(status: LLMModelRuntimeStatus) -> int:
        if status.cooldown_seconds is None:
            return 1_000_000_000
        return status.cooldown_seconds

    return max(blocked, key=rank)


class LLMRuntimeStatusService:
    """Доступность free-pool провайдеров и моделей: cooldown кандидатов и снимки проб в Redis процесса."""

    def __init__(
        self,
        redis_client: RedisClient,
        cooldowns: CandidateCooldownStore,
        llm: LLMConfig,
        server: ServerConfig,
    ) -> None:
        self._redis: RedisClient = redis_client
        self._cooldowns: CandidateCooldownStore = cooldowns
        self.llm: LLMConfig = llm
        self.server: ServerConfig = server

    async def load_health_snapshots(self) -> dict[str, LLMProviderProbeSnapshot]:
        raw = await self._redis.get(PROVIDER_HEALTH_REDIS_KEY)
        if raw is None:
            return {}
        document = LLMProviderHealthDocument.model_validate_json(raw)
        return {item.provider: item for item in document.providers}

    async def _save_health_snapshots(self, snapshots: Sequence[LLMProviderProbeSnapshot]) -> None:
        document = LLMProviderHealthDocument(providers=list(snapshots))
        stored = await self._redis.set(
            PROVIDER_HEALTH_REDIS_KEY,
            document.model_dump_json(),
            ttl=PROVIDER_HEALTH_TTL_SECONDS,
        )
        if not stored:
            raise RedisOperationError(
                f"provider health was not stored at {PROVIDER_HEALTH_REDIS_KEY}"
            )

    async def collect_free_pool_runtime_status(
        self,
        models: Sequence[tuple[str, str, bool]],
    ) -> tuple[dict[tuple[str, str], LLMModelRuntimeStatus], list[LLMProviderRuntimeStatus]]:
        settings = self
        candidates: list[LLMCallConfig] = []
        model_candidates: dict[tuple[str, str], list[LLMCallConfig]] = {}
        for provider, model_id, _enabled in models:
            key = (provider, model_id)
            if key in model_candidates:
                continue
            resolved = llm_call_configs_for_provider_model(
                provider=provider,
                model_id=model_id,
                settings=settings,
            )
            model_candidates[key] = resolved
            candidates.extend(resolved)

        cooldown_states = await self._cooldowns.state_map(candidates)
        snapshots = await self.load_health_snapshots()
        evidence = await self._cooldowns.ranking.read([evidence_key(c) for c in candidates])

        model_status: dict[tuple[str, str], LLMModelRuntimeStatus] = {}
        for provider, model_id, enabled in models:
            key = (provider, model_id)
            model_status[key] = _status_from_cooldown(
                provider=provider,
                model_id=model_id,
                enabled=enabled,
                cooldown=_model_cooldown(model_candidates[key], cooldown_states),
            )

            if enabled and evidence:
                active = [evidence[evidence_key(c)] for c in model_candidates[key] if candidate_key(c) not in cooldown_states]
                if active:
                    # Plain text chat, current eligible connection, no key or endpoint in the response.
                    best = active[rank_positions([(False, 0, sample) for sample in active])[0]]
                    status = model_status[key]
                    status.chat_health = best.health
                    status.chat_samples = best.samples
                    status.chat_failures = best.failures
                    status.chat_p90_ms = best.p90_us / 1000 if best.p90_us is not None else None

        providers: list[LLMProviderRuntimeStatus] = []
        for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER:
            configured = provider_is_configured_for_free_pool(settings.llm, provider)
            provider_models = [
                model_status[(item_provider, item_model)]
                for item_provider, item_model, _enabled in models
                if item_provider == provider
            ]
            enabled_models = [
                model_status[(item_provider, item_model)]
                for item_provider, item_model, enabled in models
                if item_provider == provider and enabled
            ]
            blocked = [
                status
                for status in enabled_models
                if status.availability == LLMModelAvailability.COOLDOWN
            ]
            snapshot = snapshots.get(provider)
            if not configured:
                availability = LLMModelAvailability.NOT_CONFIGURED
                cooldown_seconds = None
                error_class = None
                error_text = None
                http_status = None
            elif blocked and len(blocked) == len(enabled_models):
                worst = _worst_model_cooldown(blocked)
                availability = LLMModelAvailability.COOLDOWN
                cooldown_seconds = worst.cooldown_seconds
                error_class = worst.error_class
                error_text = worst.error_text
                http_status = worst.http_status
            else:
                availability = LLMModelAvailability.AVAILABLE
                cooldown_seconds = None
                error_class = None
                error_text = None
                http_status = None
            providers.append(
                LLMProviderRuntimeStatus(
                    provider=provider,
                    configured=configured,
                    availability=availability,
                    model_count=len(provider_models),
                    blocked_model_count=len(blocked),
                    cooldown_seconds=cooldown_seconds,
                    error_class=error_class,
                    error_text=error_text,
                    http_status=http_status,
                    last_probe=snapshot,
                )
            )
        return model_status, providers

    async def _probe_provider(self, provider: str, smoke_model: str, turn: ProxyTurn) -> LLMProviderProbeSnapshot:
        probed_at = utcnow()
        candidates = llm_call_configs_for_provider_model(
            provider=provider,
            model_id=smoke_model,
            settings=self,
        )
        if not candidates:
            raise ValueError(f"probe: no api_key for provider={provider!r}")
        candidate = candidates[0]
        if candidate.base_url is None:
            raise ValueError(f"probe: base_url is required for {provider}")
        pool = self.llm.platform_free_pool
        client = LLMClient(
            model=smoke_model,
            connection_id=candidate.connection_id,
            base_url=candidate.base_url,
            llm_provider=provider,
            candidates=[candidate],
            timeout=PROBE_TIMEOUT_SECONDS,
            first_token_timeout=PROBE_TIMEOUT_SECONDS,
            candidate_cooldown_seconds=pool.candidate_cooldown_seconds,
            max_tokens=PROBE_SMOKE_MAX_TOKENS,
            cooldowns=self._cooldowns,
        )
        try:
            _ = await asyncio.wait_for(
                client.chat(
                    [new_text_message("ping", role=Role.ROLE_USER)],
                    flow_turn=turn,
                    max_tokens=PROBE_SMOKE_MAX_TOKENS,
                ),
                timeout=PROBE_TIMEOUT_SECONDS,
            )
        except AI_PROVIDER_IO_ERRORS as exc:
            if router_error_code(exc) == "access_denied":
                return LLMProviderProbeSnapshot(
                    provider=provider, probed_at=probed_at, ok=False, error_class=AIProviderErrorClass.PROBE_DENIED,
                    http_status=403, smoke_model=smoke_model,
                )
            record = classify_ai_provider_error(provider, exc)
            logger.warning(
                "llm.provider_probe_failed",
                provider=provider,
                smoke_model=smoke_model,
                error_class=record.error_class,
                http_status=record.http_status,
            )
            return LLMProviderProbeSnapshot(
                provider=provider,
                probed_at=probed_at,
                ok=False,
                error_class=record.error_class,
                error_text=record.error_text,
                http_status=record.http_status,
                smoke_model=smoke_model,
            )
        logger.info("llm.provider_probe_ok", provider=provider, smoke_model=smoke_model)
        return LLMProviderProbeSnapshot(
            provider=provider,
            probed_at=probed_at,
            ok=True,
            smoke_model=smoke_model,
        )

    async def probe_providers(
        self, *, company_id: str, user_id: str, namespace: str, request_id: str,
    ) -> list[LLMProviderProbeSnapshot]:
        snapshots = list(await asyncio.gather(*(
            self._probe_provider(provider, model, ProxyTurn.for_request(
                company_id=company_id, user_id=user_id, request_id=request_id,
                scope=ProxyScope(kind="provider_probe", namespace=namespace, resource_id=provider),
            ))
            for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
            if (model := provider_smoke_model(self.llm, provider)) is not None
        )))
        await self._save_health_snapshots(snapshots)
        return snapshots


__all__ = [
    "LLMModelAvailability",
    "LLMModelRuntimeStatus",
    "LLMProviderHealthDocument",
    "LLMProviderProbeSnapshot",
    "LLMProviderRuntimeStatus",
    "LLMRuntimeStatusService",
    "PROBE_SMOKE_MAX_TOKENS",
    "PROBE_TIMEOUT_SECONDS",
    "PROVIDER_HEALTH_REDIS_KEY",
]

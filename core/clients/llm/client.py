"""HTTP LLM-клиент, совместимый с OpenAI."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import suppress
from copy import copy
from typing import (
    TypeVar,
    overload,
)

import httpx2
from a2a.helpers.proto_helpers import get_message_text
from a2a.types import (
    Message,
    Part,
    Role,
    TaskArtifactUpdateEvent,
    TaskStatusUpdateEvent,
)
from pydantic import BaseModel

from core.a2a.codec import mapping_from_struct, part_has_text, struct_from_mapping
from core.ai.free_pool import PLATFORM_FREE_MODEL_SOURCE
from core.ai.llm_config import LLMCallConfig, ReasoningEffort
from core.ai.provider_error import AI_PROVIDER_IO_ERRORS, router_error_code
from core.ai.router_flow import FlowAttempt, FlowTurn, RouterTurn
from core.clients.llm.billing import (
    LLMCallMeter,
    LLMClientBilling,
    record_llm_client_response,
)
from core.clients.llm.candidate_cooldown import (
    CandidateCooldownStore,
    cooldown_ttl_from_error,
)
from core.clients.llm.candidates import (
    candidate_key as _candidate_key,
)
from core.clients.llm.candidates import (
    candidate_supports_request as _candidate_supports_request,
)
from core.clients.llm.candidates import (
    request_requires_image_output as _request_requires_image_output,
)
from core.clients.llm.citations import stream_source_links
from core.clients.llm.context_layer import (
    ContextReady,
    ContextSources,
    LLMContextInput,
    PreparedLLMContextMessages,
    llm_context_trace_metadata,
    merge_provider_cache_hints,
    prepare_messages_for_context_layer,
)
from core.clients.llm.errors import LLMSelectionUnavailableError
from core.clients.llm.messages import (
    MessageInput,
    StreamEvent,
    build_a2a_message,
)
from core.clients.llm.messages import (
    messages_have_non_text_parts as _messages_have_non_text_parts,
)
from core.clients.llm.messages import (
    messages_to_openai as _messages_to_openai,
)
from core.clients.llm.messages import (
    normalize_messages as _normalize_messages,
)
from core.clients.llm.platform_pool import PoolCandidate, select_flow_models
from core.clients.llm.structured_output import resolve_structured_output_source_text
from core.clients.llm.transport import StreamRoute, stream_once
from core.llm_context import CompiledLLMContext, LLMContextBlock, LLMContextSourceRegistry
from core.llm_context.compiler import LLMContextBudgetError
from core.llm_context.history import Summarize
from core.logging import get_logger
from core.tracing.tracer import get_tracer
from core.types import (
    JsonArray,
    JsonObject,
    JsonValue,
    parse_json_value,
    require_json_array,
    require_json_object,
)

logger = get_logger(__name__)
T = TypeVar("T", bound=BaseModel)
V = TypeVar("V")


def _confirmed_router_refusal(exc: BaseException) -> bool:
    return (
        isinstance(exc, httpx2.HTTPStatusError)
        and exc.response.headers.get("x-linnex-model-refused") == "true"
        and (exc.response.status_code, router_error_code(exc)) in {
            (429, "provider_rate_limited"), (404, "provider_model_not_found"),
        }
    )


class LLMClient:
    """
    LLM клиент через HTTP.
    Работает с A2A типами.
    """

    def __init__(
        self,
        model: str,
        connection_id: str | None,
        base_url: str | None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        timeout: float = 120.0,
        candidates: list[LLMCallConfig] | None = None,
        candidate_resolver: Callable[[], Awaitable[list[LLMCallConfig]]] | None = None,
        first_token_timeout: float | None = None,
        candidate_cooldown_seconds: float = 0.0,
        platform_default_free_pool: bool = False,
        llm_source: str | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
        seed: int | None = None,
        reasoning_effort: ReasoningEffort | None = None,
        extra_request_body: JsonObject | None = None,
        context_length: int | None = None,
        max_candidates_total: int | None = None,
        *,
        llm_provider: str | None,
        cooldowns: CandidateCooldownStore,
        billing: LLMClientBilling | None = None,
    ):
        self._cooldowns: CandidateCooldownStore = cooldowns
        self.model: str = model
        self.connection_id: str | None = connection_id
        if not llm_provider:
            raise ValueError("LLM provider is required")
        if not base_url and candidate_resolver is None:
            raise ValueError("LLM base_url is required for a resolved candidate")
        self._base_url: str | None = base_url
        self.temperature: float = temperature
        self.max_tokens: int | None = max_tokens
        self.top_p: float | None = top_p
        self.top_k: int | None = top_k
        self.frequency_penalty: float | None = frequency_penalty
        self.presence_penalty: float | None = presence_penalty
        self.seed: int | None = seed
        self.reasoning_effort: ReasoningEffort | None = reasoning_effort
        self.extra_request_body: JsonObject | None = (
            dict(extra_request_body) if extra_request_body else None
        )
        self.context_length: int | None = context_length
        self.timeout: float = timeout
        self.llm_provider: str = llm_provider
        self.llm_source: str = llm_source or "explicit"
        if candidates is None:
            base_candidate = LLMCallConfig(
                provider=self.llm_provider,
                model=self.model,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                top_p=top_p,
                top_k=top_k,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                seed=seed,
                reasoning_effort=reasoning_effort,
                extra_request_body=dict(extra_request_body) if extra_request_body else None,
                context_length=context_length,
                source=self.llm_source,
            ).with_connection(self.connection_id, base_url=base_url)
            candidates = [base_candidate]
        self.static_candidates: tuple[LLMCallConfig, ...] = tuple(candidates)
        self.candidate_resolver: Callable[[], Awaitable[list[LLMCallConfig]]] | None = (
            candidate_resolver
        )
        self.first_token_timeout: float = first_token_timeout or 20.0
        self.candidate_cooldown_seconds: float = candidate_cooldown_seconds
        self.platform_default_free_pool: bool = platform_default_free_pool
        self.max_candidates_total: int | None = max_candidates_total
        self.billing: LLMClientBilling = billing if billing is not None else LLMClientBilling()

    @property
    def base_url(self) -> str:
        if not self._base_url:
            raise ValueError("Resolve the model pool before accessing a provider endpoint")
        return self._base_url

    def _candidate_with_client_defaults(self, candidate: LLMCallConfig) -> LLMCallConfig:
        """Share generation defaults only. Each candidate owns its extensions and context window."""
        return candidate.model_copy(
            update={
                "temperature": (
                    candidate.temperature
                    if candidate.temperature is not None
                    else self.temperature
                ),
                "max_tokens": (
                    candidate.max_tokens
                    if candidate.max_tokens is not None
                    else self.max_tokens
                ),
                "top_p": candidate.top_p if candidate.top_p is not None else self.top_p,
                "top_k": candidate.top_k if candidate.top_k is not None else self.top_k,
                "frequency_penalty": (
                    candidate.frequency_penalty
                    if candidate.frequency_penalty is not None
                    else self.frequency_penalty
                ),
                "presence_penalty": (
                    candidate.presence_penalty
                    if candidate.presence_penalty is not None
                    else self.presence_penalty
                ),
                "seed": candidate.seed if candidate.seed is not None else self.seed,
                "reasoning_effort": (
                    candidate.reasoning_effort
                    if candidate.reasoning_effort is not None
                    else self.reasoning_effort
                ),
            }
        )

    async def _resolve_candidates(
        self,
        *,
        openai_messages: list[JsonObject],
        tools: list[JsonObject] | None,
        response_format: JsonObject | None,
        extra_body: JsonObject | None,
        model_override: str | None = None,
        requested_output: int | None = None,
    ) -> list[LLMCallConfig]:
        if model_override is not None:
            if self.candidate_resolver is not None or self.platform_default_free_pool:
                raise ValueError("Cannot override a model in a dynamic route")
            model = model_override.strip()
            if not model:
                raise ValueError("LLM model override must be a non-empty string")
            candidates = [
                LLMCallConfig(
                    provider=self.llm_provider,
                    model=model,
                    temperature=self.temperature,
                    max_tokens=self.max_tokens,
                    top_p=self.top_p,
                    top_k=self.top_k,
                    frequency_penalty=self.frequency_penalty,
                    presence_penalty=self.presence_penalty,
                    seed=self.seed,
                    reasoning_effort=self.reasoning_effort,
                    extra_request_body=dict(self.extra_request_body)
                    if self.extra_request_body
                    else None,
                    context_length=self.context_length,
                    source=self.llm_source,
                ).with_connection(self.connection_id, base_url=self.base_url)
            ]
        elif self.candidate_resolver is not None:
            candidates = [
                self._candidate_with_client_defaults(candidate)
                for candidate in await self.candidate_resolver()
            ]
        else:
            candidates = list(self.static_candidates)

        has_files = _messages_have_non_text_parts(openai_messages)
        has_tools = bool(tools)
        requires_image_output = _request_requires_image_output(extra_body)
        cooldown_left = await self._cooldowns.ttl_map(candidates)
        filtered_candidates: list[LLMCallConfig] = []
        seen_candidate_keys: set[str] = set()
        for candidate in candidates:
            candidate_cache_key = _candidate_key(candidate)
            if candidate_cache_key in seen_candidate_keys:
                continue
            seen_candidate_keys.add(candidate_cache_key)
            cooldown_ttl = cooldown_left.get(candidate_cache_key, -2)
            if cooldown_ttl > 0 or cooldown_ttl == -1:
                logger.info(
                    "llm.candidate_skipped_cooldown",
                    provider=candidate.provider,
                    model=candidate.model,
                    cooldown_left_seconds=cooldown_ttl if cooldown_ttl > 0 else None,
                )
                continue
            if isinstance(candidate, PoolCandidate):
                if not candidate.fits_output(requested_output):
                    continue
                if candidate.automatic:
                    structured = bool(response_format and response_format.get("type") != "text")
                    profile = int(has_tools) | (int(has_files) << 1) | (int(structured) << 2) | (int(requires_image_output) << 3)
                    candidate = candidate.model_copy(update={"profile": profile})
            if not _candidate_supports_request(
                candidate,
                has_files=has_files,
                has_tools=has_tools,
                response_format=response_format,
                requires_image_output=requires_image_output,
            ):
                logger.info(
                    "llm.candidate_skipped_capability",
                    provider=candidate.provider,
                    model=candidate.model,
                    has_files=has_files,
                    has_tools=has_tools,
                    has_response_format=bool(response_format),
                    requires_image_output=requires_image_output,
                )
                continue
            filtered_candidates.append(candidate)
        if len(filtered_candidates) > 1:
            await self._cooldowns.ranking.rank(filtered_candidates)
            filtered_candidates = select_flow_models(filtered_candidates)
        if self.max_candidates_total is not None:
            free_kept = 0
            capped_candidates: list[LLMCallConfig] = []
            for candidate in filtered_candidates:
                if candidate.source == PLATFORM_FREE_MODEL_SOURCE:
                    if free_kept >= self.max_candidates_total:
                        continue
                    free_kept += 1
                capped_candidates.append(candidate)
            filtered_candidates = capped_candidates
        if filtered_candidates:
            return filtered_candidates
        if self.platform_default_free_pool and candidates:
            raise LLMSelectionUnavailableError(
                "LLM default free-pool: no available models compatible with request parameters "
                + "(tools/response_format/files/image output) and not in cooldown"
            )
        if self.platform_default_free_pool:
            raise LLMSelectionUnavailableError("LLM default free-pool: no available free models")
        raise LLMSelectionUnavailableError(
            "LLM: no eligible model. Check the requested features, model cooldowns and billing permissions."
        )

    async def _cooldown_candidate(
        self,
        candidate: LLMCallConfig,
        error: BaseException | None = None,
    ) -> None:
        ttl = cooldown_ttl_from_error(error, self.candidate_cooldown_seconds)
        if ttl is None:
            return
        await self._cooldowns.set_cooldown(candidate, ttl, error=error)

    @staticmethod
    def _merge_optional_dicts(
        base: dict[str, V] | None,
        overlay: dict[str, V] | None,
    ) -> dict[str, V] | None:
        if not base and not overlay:
            return None
        merged: dict[str, V] = {}
        if base:
            merged.update(base)
        if overlay:
            merged.update(overlay)
        return merged

    async def text_route(self, candidate: LLMCallConfig | None = None) -> "LLMClient":
        """Freeze text routes for a sequence of packets. Each packet must fit every eligible fallback."""
        options = [candidate] if candidate else await self._resolve_candidates(
            openai_messages=[], tools=None, response_format=None, extra_body=None,
        )
        primary = options[0]
        if not primary.model or not primary.provider:
            raise LLMSelectionUnavailableError("No compatible text model")
        route = copy(self)
        route.model = primary.model
        route.llm_provider = primary.provider
        route.connection_id = primary.connection_id
        route._base_url = primary.base_url
        route.candidate_resolver = None
        route.static_candidates = tuple(options)
        route.context_length = min((item.context_length or 8192 for item in options))
        limits = [
            limit for item in options
            if (limit := item.record.max_tokens if isinstance(item, PoolCandidate) else item.max_tokens)
        ]
        route.max_tokens = min(limits, default=self.max_tokens)
        return route

    async def stream(
        self,
        messages: MessageInput,
        tools: list[JsonObject] | None = None,
        response_format: JsonObject | None = None,
        model: str | None = None,
        task_id: str | None = None,
        context_id: str | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        max_tokens: int | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
        seed: int | None = None,
        reasoning_effort: ReasoningEffort | None = None,
        extra_body: JsonObject | None = None,
        llm_context: LLMContextInput | None = None,
        llm_context_blocks: list[LLMContextBlock] | None = None,
        llm_context_source_registry: LLMContextSourceRegistry | None = None,
        stream_cancel_poll: Callable[[], Awaitable[bool]] | None = None,
        summary_handler: Callable[[LLMCallConfig | None], Summarize] | None = None,
        on_context_ready: ContextReady | None = None,
        *,
        flow_turn: RouterTurn | None,
    ) -> AsyncGenerator[StreamEvent, None]:
        """Stream-first LLM-вызов с универсальным fallback по кандидатам.

        Смена кандидата разрешена только при подтверждённом отказе до выдачи.
        После любого chunk/status ответ принадлежит конкретной модели,
        и сбои пробрасываются как обычно.

        ``model`` — per-call override: использует provider, credentials
        и base URL этого клиента без изменения ``self.model``.
        """
        if flow_turn is None:
            raise ValueError("A signed Router turn is required for network delivery")
        normalized_messages = _normalize_messages(messages)
        base_openai_messages = _messages_to_openai(normalized_messages)
        candidates = await self._resolve_candidates(
            openai_messages=base_openai_messages,
            tools=tools,
            response_format=response_format,
            extra_body=extra_body,
            model_override=model,
            requested_output=max_tokens,
        )
        sources = ContextSources()

        async def prepare(candidate: LLMCallConfig) -> PreparedLLMContextMessages:
            requested = max_tokens if max_tokens is not None else candidate.max_tokens
            local_cap = (
                candidate.record.max_tokens
                if isinstance(candidate, PoolCandidate) and candidate.record.local_connection else None
            )
            return await prepare_messages_for_context_layer(
                normalized_messages, tools=tools, response_format=response_format,
                llm_context=llm_context, llm_context_blocks=llm_context_blocks,
                llm_context_source_registry=llm_context_source_registry, sources=sources,
                model_context_length=candidate.context_length, output_token_reserve=requested,
                non_reasoning_output_cap=(requested or local_cap) if local_cap else None,
                summarize=summary_handler(candidate) if summary_handler else None,
                on_context_ready=on_context_ready,
            )

        tracer = get_tracer()
        meter = LLMCallMeter()
        started = time.perf_counter()
        async with tracer.llm_call_span(
            self.model,
            len(normalized_messages),
            len(tools) if tools else 0,
            llm_provider=self.llm_provider,
        ) as llm_span:
            async def prepare_attempt(candidate: LLMCallConfig) -> PreparedLLMContextMessages:
                prepared = await prepare(candidate)
                if not isinstance(flow_turn, FlowTurn) or flow_turn.purpose != "summary":
                    tracer.record_llm_request(llm_span, prepared.openai_messages, prepared.tools, response_format)
                return prepared

            events = self._stream_candidates(
                candidates=candidates,
                prepare=prepare_attempt,
                response_format=response_format,
                task_id=task_id,
                context_id=context_id,
                temperature=temperature,
                top_p=top_p,
                top_k=top_k,
                max_tokens=max_tokens,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                seed=seed,
                reasoning_effort=reasoning_effort,
                extra_body=extra_body,
                stream_cancel_poll=stream_cancel_poll,
                meter=meter, flow_turn=flow_turn,
            )
            async for event in events:
                yield event
            await record_llm_client_response(
                tracer=tracer,
                span=llm_span,
                meter=meter,
                duration_ms=(time.perf_counter() - started) * 1000,
                billing=self.billing,
                fallback_provider=self.llm_provider,
            )

    async def _stream_candidates(
        self,
        *,
        candidates: list[LLMCallConfig],
        prepare: Callable[[LLMCallConfig], Awaitable[PreparedLLMContextMessages]],
        response_format: JsonObject | None,
        task_id: str | None,
        context_id: str | None,
        temperature: float | None,
        top_p: float | None,
        top_k: int | None,
        max_tokens: int | None,
        frequency_penalty: float | None,
        presence_penalty: float | None,
        seed: int | None,
        reasoning_effort: ReasoningEffort | None,
        extra_body: JsonObject | None,
        stream_cancel_poll: Callable[[], Awaitable[bool]] | None,
        meter: LLMCallMeter,
        flow_turn: RouterTurn,
    ) -> AsyncGenerator[StreamEvent, None]:
        last_error: BaseException | None = None
        attempts = 0
        for candidate_index, candidate in enumerate(candidates):
            connection = candidate.connection_id
            if not candidate.model or not candidate.provider or not candidate.base_url or not connection:
                raise ValueError("Resolved LLM candidate requires a provider, model, connection and endpoint")
            try:
                prepared_context = await prepare(candidate)
            except LLMContextBudgetError as exc:
                last_error = exc
                logger.info("llm.candidate_context_exceeded", provider=candidate.provider, model=candidate.model)
                continue
            flow_attempt = FlowAttempt(flow_turn, self.billing.cost_origin, connection, attempts)
            attempts += 1
            route = StreamRoute(
                model=candidate.model, provider=candidate.provider, source=candidate.source, endpoint=candidate.base_url,
                timeout=self.timeout, first_token_timeout=self.first_token_timeout,
            )
            merged_extra_body = self._merge_optional_dicts(
                candidate.extra_request_body,
                extra_body,
            )
            merged_extra_body = merge_provider_cache_hints(
                provider=candidate.provider,
                model=candidate.model,
                extra_body=merged_extra_body,
                provider_hints=(
                    prepared_context.compiled_context.provider_hints
                    if prepared_context.compiled_context is not None
                    else None
                ),
            )
            yielded_any = False
            agen = stream_once(
                route,
                prepared_context.messages,
                tools=prepared_context.tools,
                response_format=response_format,
                task_id=task_id,
                context_id=context_id,
                temperature=temperature if temperature is not None else (
                    candidate.temperature if candidate.temperature is not None else self.temperature
                ),
                top_p=top_p if top_p is not None else candidate.top_p,
                top_k=top_k if top_k is not None else candidate.top_k,
                max_tokens=max_tokens if max_tokens is not None else (
                    candidate.max_tokens if candidate.max_tokens is not None else self.max_tokens
                ),
                frequency_penalty=(
                    frequency_penalty
                    if frequency_penalty is not None
                    else candidate.frequency_penalty
                ),
                presence_penalty=(
                    presence_penalty
                    if presence_penalty is not None
                    else candidate.presence_penalty
                ),
                seed=seed if seed is not None else candidate.seed,
                reasoning_effort=(
                    reasoning_effort
                    if reasoning_effort is not None
                    else candidate.reasoning_effort
                ),
                extra_body=merged_extra_body,
                flow_attempt=flow_attempt, stream_cancel_poll=stream_cancel_poll,
            )
            if prepared_context.source_links is not None and not response_format:
                agen = stream_source_links(agen, prepared_context.source_links)
            try:
                while True:
                    if not yielded_any:
                        event = await asyncio.wait_for(anext(agen), timeout=self.first_token_timeout)
                        yielded_any = True
                        if candidate_index > 0:
                            logger.info(
                                "llm.candidate_fallback_succeeded",
                                provider=candidate.provider,
                                model=candidate.model,
                                source=candidate.source,
                                attempt=candidate_index + 1,
                            )
                        attached = _attach_llm_context_metadata(
                            event,
                            prepared_context.compiled_context,
                            compile_ms=prepared_context.compile_ms,
                        )
                        meter.observe_stream_event(attached)
                        yield attached
                    else:
                        attached = _attach_llm_context_metadata(
                            await agen.__anext__(),
                            prepared_context.compiled_context,
                            compile_ms=prepared_context.compile_ms,
                        )
                        meter.observe_stream_event(attached)
                        yield attached
            except StopAsyncIteration:
                meter.router_operation_id = flow_attempt.operation_id
                if isinstance(candidate, PoolCandidate) and candidate.automatic and flow_attempt.operation_id:
                    await self._cooldowns.ranking.observe(
                        candidate, flow_attempt.operation_id, failed=False, ttft_ms=flow_attempt.first_output_ms,
                    )
                return
            except AI_PROVIDER_IO_ERRORS as exc:
                last_error = exc
                if (isinstance(candidate, PoolCandidate) and candidate.automatic
                        and isinstance(exc, httpx2.HTTPStatusError) and router_error_code(exc) in {
                            "provider_rate_limited", "provider_overloaded", "upstream_timeout",
                        }):
                    await self._cooldowns.ranking.observe(candidate, exc.response.headers["x-request-id"], failed=True)
                refused = _confirmed_router_refusal(exc)
                if not yielded_any and (refused or (
                    candidate.source == PLATFORM_FREE_MODEL_SOURCE
                    and router_error_code(exc) in {"provider_balance", "provider_rate_limited"}
                )):
                    # Cooling a connection does not authorize another attempt.
                    await self._cooldown_candidate(candidate, exc)
                if yielded_any or not refused:
                    raise
                with suppress(Exception):
                    await agen.aclose()
                logger.warning(
                    "llm.candidate_refused",
                    provider=candidate.provider,
                    model=candidate.model,
                    source=candidate.source,
                    attempt=candidate_index + 1,
                    remaining=len(candidates) - candidate_index - 1,
                    error_type=type(exc).__name__,
                )
                continue

        if last_error is not None:
            raise last_error
        raise RuntimeError("LLM stream: no available model candidates")

    @overload
    async def chat(
        self,
        messages: MessageInput,
        *,
        response_model: type[T],
        tools: list[JsonObject] | None = None,
        model: str | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        max_tokens: int | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
        seed: int | None = None,
        reasoning_effort: ReasoningEffort | None = None,
        extra_body: JsonObject | None = None,
        llm_context: LLMContextInput | None = None,
        llm_context_blocks: list[LLMContextBlock] | None = None,
        llm_context_source_registry: LLMContextSourceRegistry | None = None,
        flow_turn: RouterTurn | None,
    ) -> T: ...

    @overload
    async def chat(
        self,
        messages: MessageInput,
        *,
        response_model: None = None,
        tools: list[JsonObject] | None = None,
        model: str | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        max_tokens: int | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
        seed: int | None = None,
        reasoning_effort: ReasoningEffort | None = None,
        extra_body: JsonObject | None = None,
        llm_context: LLMContextInput | None = None,
        llm_context_blocks: list[LLMContextBlock] | None = None,
        llm_context_source_registry: LLMContextSourceRegistry | None = None,
        flow_turn: RouterTurn | None,
    ) -> Message: ...

    async def chat(
        self,
        messages: MessageInput,
        *,
        response_model: type[T] | None = None,
        tools: list[JsonObject] | None = None,
        model: str | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        max_tokens: int | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
        seed: int | None = None,
        reasoning_effort: ReasoningEffort | None = None,
        extra_body: JsonObject | None = None,
        llm_context: LLMContextInput | None = None,
        llm_context_blocks: list[LLMContextBlock] | None = None,
        llm_context_source_registry: LLMContextSourceRegistry | None = None,
        flow_turn: RouterTurn | None,
    ) -> Message | T:
        """
        Единый метод вызова LLM.

        Принимает messages в любом формате и возвращает:
        - T (экземпляр Pydantic модели) если указан response_model
        - Message с tool_calls если указаны tools (и нет response_model)
        - Message с текстом в остальных случаях

        Аргументы:
            messages: Сообщения в любом формате:
                - str: "Привет!"
                - List[str]: ["Привет!", "Привет! Как дела?", "Отлично!"]
                - Message или List[Message]: A2A сообщения
                - Dict или List[Dict]: {"role": "user", "content": "..."}
            response_model: Pydantic модель для structured output
            tools: Список tools для function calling
            model: Имя модели (переопределяет self.model)
            temperature: Температура генерации (0.0-2.0)
            top_p: Top-P семплирование (0.0-1.0)
            top_k: Top-K семплирование
            max_tokens: Максимальное количество токенов
            frequency_penalty: Штраф за частоту токенов (-2.0-2.0)
            presence_penalty: Штраф за присутствие токенов (-2.0-2.0)
            llm_context: Inline patch профиля контекстного слоя
            llm_context_blocks: Уже извлеченные блоки памяти/RAG/tool summaries
            llm_context_source_registry: Registry backend-источников контекстных блоков

        Возвращает:
            Message или экземпляр response_model

        Примеры:
            # Простой чат
            msg = await llm.chat("Привет!")

            # С параметрами
            msg = await llm.chat("Расскажи историю", temperature=0.9, max_tokens=500)

            # Структурированный вывод
            class User(BaseModel):
                name: str
                age: int

            user = await llm.chat("Extract: John is 25", response_model=User)
            print(user.name, user.age)

            # Вызов функций
            msg = await llm.chat(messages, tools=[...])
            if msg.metadata and msg.metadata.get("tool_calls"):
                ...
        """
        normalized_messages = _normalize_messages(messages)

        response_format: JsonObject | None = None
        if response_model:
            json_schema = require_json_object(
                response_model.model_json_schema(),
                "llm.response_model.schema",
            )
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": response_model.__name__,
                    "strict": True,
                    "schema": json_schema,
                },
            }

        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_calls: JsonArray = []
        last_status_text = ""

        async for event in self.stream(
            normalized_messages,
            tools=tools if not response_model else None,
            response_format=response_format,
            model=model,
            temperature=temperature,
            top_p=top_p,
            top_k=top_k,
            max_tokens=max_tokens,
            frequency_penalty=frequency_penalty,
            presence_penalty=presence_penalty,
            seed=seed,
            reasoning_effort=reasoning_effort,
            extra_body=extra_body,
            llm_context=llm_context,
            llm_context_blocks=llm_context_blocks,
            llm_context_source_registry=llm_context_source_registry,
            flow_turn=flow_turn,
        ):
            if isinstance(event, TaskArtifactUpdateEvent):
                if event.artifact and event.artifact.parts:
                    artifact_name = event.artifact.name
                    for part in event.artifact.parts:
                        if not part_has_text(part):
                            continue
                        if artifact_name == "reasoning":
                            reasoning_parts.append(part.text)
                        elif artifact_name != "reasoning":
                            content_parts.append(part.text)
            if isinstance(event, TaskStatusUpdateEvent) and event.status.HasField("message"):
                status_text = get_message_text(event.status.message)
                if status_text:
                    last_status_text = status_text
                if event.status.message.metadata:
                    metadata = mapping_from_struct(event.status.message.metadata)
                    metadata_tool_calls = metadata.get("tool_calls")
                    if metadata_tool_calls:
                        tool_calls = require_json_array(
                            metadata_tool_calls,
                            "llm.status.message.metadata.tool_calls",
                        )

        content = "".join(content_parts)
        if response_model:
            reasoning_text = "".join(reasoning_parts)
            text_for_json = resolve_structured_output_source_text(
                content=content,
                last_status_text=last_status_text,
                reasoning_text=reasoning_text,
            )
            if not text_for_json.strip():
                raise ValueError(
                    "LLM structured output: empty response (no text outside the reasoning artifact and no "
                    + "text in the final task status)"
                )
            structured_payload: JsonValue = parse_json_value(
                text_for_json,
                "llm.structured_output",
            )
            if not isinstance(structured_payload, dict):
                raise ValueError(
                    "llm.structured_output: JSON object (dict) expected, "
                    + f"but got {type(structured_payload).__name__}. "
                    + "LLM returned an invalid structure instead of an object matching response_format."
                )
            return response_model.model_validate(structured_payload)

        return build_a2a_message(
            role=Role.ROLE_AGENT,
            parts=[Part(text=content)],
            metadata={"tool_calls": tool_calls} if tool_calls else None,
        )


def _attach_llm_context_metadata(
    event: StreamEvent,
    compiled_context: CompiledLLMContext | None,
    *,
    compile_ms: float | None = None,
) -> StreamEvent:
    if not isinstance(event, TaskStatusUpdateEvent) or not event.status.HasField("message"):
        return event
    metadata = llm_context_trace_metadata(compiled_context, compile_ms=compile_ms)
    if not metadata:
        return event
    event_metadata = mapping_from_struct(event.status.message.metadata)
    _ = event_metadata.setdefault("llm_context", metadata)
    _ = event.status.message.metadata.CopyFrom(struct_from_mapping(event_metadata))
    return event


__all__ = ["LLMClient"]

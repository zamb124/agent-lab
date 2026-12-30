"""Адаптер между messages LLMClient и компилятором контекста LLM платформы."""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from a2a.types import Message, Part, Role

from core.ai.llm_config import LLMCallConfig
from core.ai.model_limits import positive_tokens
from core.clients.llm.messages import (
    build_a2a_message,
    messages_have_non_text_parts,
    messages_to_openai,
)
from core.llm_context import (
    CompiledLLMContext,
    IdentityLLMContextProfileSource,
    LLMContextBlock,
    LLMContextBudgetError,
    LLMContextCompiler,
    LLMContextCompileRequest,
    LLMContextPatch,
    LLMContextProfile,
    LLMContextSourceRegistry,
    LLMContextSourceRequest,
    LLMContextUsage,
    TiktokenTokenCounter,
)
from core.llm_context.history import Summarize, compile_history
from core.llm_context.resolver import (
    resolve_company_llm_context_patch,
    resolve_llm_context_policy,
)
from core.logging import get_logger
from core.logging.attributes import (
    EVENT_LLM_CONTEXT_COMPILED,
    LOG_LLM_CONTEXT_COMPILE_MS,
    LOG_LLM_CONTEXT_DROPPED_BLOCKS,
    LOG_LLM_CONTEXT_SELECTED_BLOCKS,
)
from core.types import JsonObject, JsonValue, require_json_object

LLMContextInput = LLMContextPatch | LLMContextProfile | JsonObject


@dataclass(frozen=True, slots=True)
class ProjectedPacket:
    """A narrower schema is part of the prepared request, never a mutation of the caller's schema."""

    messages: list[Message]
    response_format: JsonObject


PacketFactory = Callable[[LLMCallConfig | None, LLMContextProfile, int, int], list[Message] | ProjectedPacket]
# None closes an unfinished compaction when the candidate cannot fit its input.
ContextReady = Callable[[LLMContextUsage | None], Awaitable[None]]
_OPENAI_PROVIDER = "openai"
_OPENAI_PROMPT_CACHE_KEY_FIELD = "prompt_cache_key"
_ANTHROPIC_CACHE_CONTROL_FIELD = "cache_control"

_logger = get_logger(__name__)


@dataclass(slots=True)
class ContextSources:
    """One immutable retrieval snapshot shared by the candidates of this call."""
    blocks: list[LLMContextBlock] | None = None


@dataclass(frozen=True)
class PreparedLLMContextMessages:
    """Messages, подготовленные для одного LLM transport-вызова."""

    messages: list[Message]
    openai_messages: list[JsonObject]
    tools: list[JsonObject] | None = None
    compiled_context: CompiledLLMContext | None = None
    compile_ms: float | None = None
    source_links: dict[str, str] | None = None
    output_limit: int | None = None
    packet_tokens: int | None = None
    packet_format: JsonObject | None = None


async def prepare_messages_for_context_layer(
    messages: list[Message],
    *,
    tools: list[JsonObject] | None = None,
    llm_context: LLMContextInput | None = None,
    llm_context_blocks: list[LLMContextBlock] | None = None,
    llm_context_source_registry: LLMContextSourceRegistry | None = None,
    model_context_length: int | None = None,
    output_token_reserve: int | None = None,
    non_reasoning_output_cap: int | None = None,
    candidate: LLMCallConfig | None = None,
    packet_factory: PacketFactory | None = None,
    rejected_packet_tokens: int | None = None,
    previous_attempts: int = 0,
    require_model_window: bool = False,
    metadata: JsonObject | None = None,
    compiler: LLMContextCompiler | None = None,
    sources: ContextSources | None = None,
    summarize: Summarize | None = None,
    on_context_ready: ContextReady | None = None,
    response_format: JsonObject | None = None,
) -> PreparedLLMContextMessages:
    """
    Компилирует текстовые messages через generic context layer при явном запросе.

    Мультимодальные prompt пока сохраняют исходные message objects: компилятор
    text-first и не должен отбрасывать image/file parts при обрезке контекста.
    """
    openai_messages = messages_to_openai(messages)
    has_sources = bool(
        llm_context_source_registry is not None
        and llm_context_source_registry.has_sources
    )
    company_patch = resolve_company_llm_context_patch()
    input_cap = candidate.input_token_limit if candidate else None
    document = require_model_window or packet_factory is not None
    if document and candidate and positive_tokens(model_context_length) is None:
        raise LLMContextBudgetError("Unknown model window", code="document_window")
    if (llm_context is None and company_patch is None and not llm_context_blocks
            and not has_sources and model_context_length is None and input_cap is None and not document):
        return PreparedLLMContextMessages(messages=messages, openai_messages=openai_messages, tools=tools)
    policy = _resolve_context_policy(llm_context, company_patch=company_patch)
    if document:
        budget = policy.budget.document_attempt(
            window=model_context_length, input_cap=input_cap,
            output_cap=candidate.output_token_limit if candidate else None, requested=output_token_reserve,
        )
        output_token_reserve = budget.output_reserve_tokens
        policy = policy.model_copy(update={"budget": budget})
    elif non_reasoning_output_cap is not None:
        budget = policy.budget.for_attempt(
            window=model_context_length, output=non_reasoning_output_cap, separate_reasoning=False, input_cap=input_cap,
        )
        policy = policy.model_copy(update={"budget": budget})
    elif input_cap is not None:
        budget = policy.budget.for_attempt(
            window=model_context_length, output=max(output_token_reserve or 0, policy.budget.output_reserve_tokens),
            input_cap=input_cap,
        )
        policy = policy.model_copy(update={"budget": budget})
    engine = compiler or LLMContextCompiler()
    budget = policy.budget
    schema_tokens = estimate_tools_schema_tokens(tools, response_format)
    limit = budget.input_limit(model_context_length, output_token_reserve)
    packet_format = None
    if packet_factory:
        if tools or not response_format or llm_context_blocks or has_sources:
            raise ValueError("Isolated documents require structured output without tools or external sources")
        consumed = max(previous_attempts, int(rejected_packet_tokens is not None))
        if consumed >= policy.document_call_limit:
            raise LLMContextBudgetError("Document call limit exceeded", code="document_calls")
        if consumed:
            policy = policy.after_attempts(consumed)
        if rejected_packet_tokens is not None:
            limit = min(limit, rejected_packet_tokens * 3 // 4)
        if limit <= 0 or (response_format.get("type") != "json_schema" and limit <= schema_tokens):
            raise LLMContextBudgetError("No room for document instructions", code="document_catalog")
        # A document may narrow its schema as well as its instructions. Check the actual projection.
        packet = packet_factory(candidate, policy, limit, schema_tokens)
        if isinstance(packet, ProjectedPacket):
            packet_format = packet.response_format
            schema_tokens = estimate_tools_schema_tokens(None, packet_format)
            messages = packet.messages
        else:
            messages = packet
        if limit <= schema_tokens:
            raise LLMContextBudgetError("No room for document instructions", code="document_catalog")
        openai_messages = messages_to_openai(messages)
        policy = policy.model_copy(update={"mode": "off", "compaction": "off"})
    original_schema_tokens = schema_tokens
    if tools and policy.mode != "off" and policy.compaction != "off" and not response_format:
        # Keep tools callable. Only shorten help text, never names, validation or required properties.
        for length in (512, 192, 80):
            if schema_tokens <= limit * 2 // 5:
                break
            compact = [_compact_tool_description(tool, length) for tool in tools]
            cost = estimate_tools_schema_tokens(compact)
            if cost < schema_tokens:
                tools, schema_tokens = compact, cost
    if messages_have_non_text_parts(openai_messages):
        # A provider-specific media token cost can only increase this lower bound.
        text_cost = sum(engine.counter.count_message({
            **message, "content": _content_to_text(message.get("content")),
        }) for message in openai_messages)
        if text_cost + schema_tokens > limit:
            raise LLMContextBudgetError("Text and schemas already exceed multimodal input budget")
        return PreparedLLMContextMessages(
            messages=messages, openai_messages=openai_messages, tools=tools,
            output_limit=output_token_reserve if document else None,
            packet_format=packet_format, source_links={} if policy.source_links_only else None,
        )

    source_blocks: list[LLMContextBlock] = []
    if sources is not None and sources.blocks is not None:
        source_blocks = sources.blocks
    elif policy.mode != "off":
        profile_blocks = await IdentityLLMContextProfileSource().collect(
            LLMContextSourceRequest(
                messages=openai_messages,
                policy=policy,
                query=_latest_user_text(openai_messages),
                metadata=metadata or {},
            )
        )
        source_blocks.extend(profile_blocks)
        if llm_context_source_registry is not None:
            source_blocks.extend(
                await llm_context_source_registry.collect(
                    LLMContextSourceRequest(
                        messages=openai_messages,
                        policy=policy,
                        query=_latest_user_text(openai_messages),
                        metadata=metadata or {},
                    )
                )
            )
        if sources is not None:
            sources.blocks = source_blocks
    compile_start = time.perf_counter()
    blocks = [*(llm_context_blocks or []), *source_blocks]
    request = LLMContextCompileRequest(
        messages=openai_messages,
        candidate_blocks=blocks,
        policy=policy,
        tools_schema_tokens=schema_tokens,
        model_context_length=model_context_length,
        output_token_reserve=output_token_reserve,
        metadata=metadata or {},
    )
    try:
        compiled = await compile_history(request, engine, summarize)
    except LLMContextBudgetError:
        # The next route may have a different window and start its own progress at zero.
        if on_context_ready:
            await on_context_ready(None)
        raise
    packet_tokens = compiled.usage.total_input_tokens + schema_tokens if packet_factory else None
    if packet_tokens is not None and packet_tokens > limit:
        raise LLMContextBudgetError("Document packet exceeds its planned limit", code="document_progress")
    compiled.usage.schema_tokens_saved = original_schema_tokens - schema_tokens
    compile_ms = round((time.perf_counter() - compile_start) * 1000.0, 2)
    if on_context_ready:
        await on_context_ready(compiled.usage)
    _logger.info(
        EVENT_LLM_CONTEXT_COMPILED,
        **{
            LOG_LLM_CONTEXT_COMPILE_MS: compile_ms,
            LOG_LLM_CONTEXT_SELECTED_BLOCKS: len(compiled.selected_blocks),
            "memory_publications": [
                {"namespace": block.provenance["namespace"], "revision": block.provenance["revision"]}
                for block in compiled.selected_blocks
                if block.kind == "memory" and "revision" in block.provenance and "namespace" in block.provenance
            ],
            LOG_LLM_CONTEXT_DROPPED_BLOCKS: len(compiled.dropped_blocks),
        },
    )
    return PreparedLLMContextMessages(
        messages=openai_messages_to_a2a_messages(compiled.messages),
        openai_messages=compiled.messages,
        tools=tools,
        source_links={
            key: url for block in compiled.selected_blocks for key, url in block.source_links.items()
        } if policy.source_links_only else None,
        output_limit=output_token_reserve if document else None,
        compiled_context=compiled, packet_tokens=packet_tokens, packet_format=packet_format,
        compile_ms=compile_ms,
    )


def merge_provider_cache_hints(
    *,
    provider: str | None,
    extra_body: JsonObject | None,
    provider_hints: JsonObject | None,
    model: str | None = None,
) -> JsonObject | None:
    """Сливает безопасные provider-native cache controls в OpenAI-compatible body."""
    stable_prefix_hash = str((provider_hints or {}).get("stable_prefix_hash") or "").strip()
    if not stable_prefix_hash:
        return dict(extra_body) if extra_body else None

    merged_body: JsonObject = dict(extra_body) if extra_body else {}
    provider_slug = str(provider or "").strip().lower()
    if provider_slug == _OPENAI_PROVIDER:
        _ = merged_body.setdefault(_OPENAI_PROMPT_CACHE_KEY_FIELD, stable_prefix_hash)
    elif provider_slug == "openrouter" and _is_openrouter_anthropic_model(model):
        _ = merged_body.setdefault(_ANTHROPIC_CACHE_CONTROL_FIELD, {"type": "ephemeral"})
    elif provider_slug == "anthropic":
        _ = merged_body.setdefault(_ANTHROPIC_CACHE_CONTROL_FIELD, {"type": "ephemeral"})
    return merged_body or None


def _is_openrouter_anthropic_model(model: str | None) -> bool:
    model_id = str(model or "").strip().lower()
    return model_id.startswith("anthropic/") or "claude" in model_id


def llm_context_trace_metadata(
    compiled_context: CompiledLLMContext | None,
    *,
    compile_ms: float | None = None,
) -> JsonObject | None:
    """Компактные metadata context layer без содержимого для traces и LLM status events."""
    if compiled_context is None:
        return None
    metadata: JsonObject = {
        "usage": require_json_object(
            compiled_context.usage.model_dump(mode="json", exclude_none=True),
            "llm_context.usage",
        ),
        "selected_blocks": [
            _block_trace_metadata(block) for block in compiled_context.selected_blocks
        ],
        "dropped_blocks": [
            _block_trace_metadata(block) for block in compiled_context.dropped_blocks
        ],
        "provider_hints": {
            key: value
            for key, value in compiled_context.provider_hints.items()
            if key in {"stable_prefix_block_keys", "stable_prefix_hash"}
        },
    }
    if compile_ms is not None:
        metadata["compile_ms"] = round(compile_ms, 2)
    compacted_messages = compiled_context.usage.tool_result_compacted_messages
    metadata["tool_blocks_compacted"] = compacted_messages
    return metadata


def openai_messages_to_a2a_messages(messages: list[JsonObject]) -> list[Message]:
    """Конвертирует скомпилированные OpenAI-compatible messages обратно в A2A messages для transport."""
    converted: list[Message] = []
    for message in messages:
        role_raw = str(message.get("role", "user"))
        metadata: JsonObject = {}
        if role_raw == "system":
            role = Role.ROLE_USER
            metadata["system"] = True
        elif role_raw == "assistant":
            role = Role.ROLE_AGENT
        elif role_raw == "tool":
            role = Role.ROLE_AGENT
            tool_call_id = message.get("tool_call_id")
            if isinstance(tool_call_id, str) and tool_call_id:
                metadata["tool_call_id"] = tool_call_id
        else:
            role = Role.ROLE_USER

        tool_calls = message.get("tool_calls")
        if tool_calls:
            metadata["tool_calls"] = tool_calls

        converted.append(
            build_a2a_message(
                role=role,
                parts=[Part(text=_content_to_text(message.get("content")))],
                metadata=metadata or None,
            )
        )
    return converted


def _block_trace_metadata(block: LLMContextBlock) -> JsonObject:
    return {
        "kind": block.kind,
        "budget_scope": block.budget_scope,
        "stable_key": block.stable_key,
        "priority": block.priority,
        "score": block.score,
        "token_count": block.token_count,
        "required": block.required,
        "provenance": _json_safe(block.provenance),
    }


def _resolve_context_policy(
    llm_context: LLMContextInput | None,
    *,
    company_patch: LLMContextPatch | None = None,
) -> LLMContextProfile:
    if isinstance(llm_context, LLMContextProfile):
        return llm_context
    return resolve_llm_context_policy(
        company=company_patch,
        call=llm_context,
    )


def _compact_tool_description(tool: JsonObject, length: int) -> JsonObject:
    function = tool.get("function")
    if not isinstance(function, dict):
        return tool
    text = function.get("description")
    if not isinstance(text, str) or len(text) <= length:
        return tool
    return {**tool, "function": {**function, "description": text[:length].rstrip() + "…"}}


def estimate_tools_schema_tokens(
    tools: list[JsonObject] | None, response_format: JsonObject | None = None,
) -> int:
    counter = TiktokenTokenCounter()
    return sum(
        counter.count_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
        for value in (tools, response_format) if value
    )


def _content_to_text(content: JsonValue | None) -> str:
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    if isinstance(content, list):
        text_parts: list[str] = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                text = part.get("text")
                if isinstance(text, str):
                    text_parts.append(text)
        return "\n".join(text_parts)
    return json.dumps(content, ensure_ascii=False, sort_keys=True, default=str)


def _latest_user_text(messages: list[JsonObject]) -> str | None:
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        text = _content_to_text(content).strip()
        return text or None
    return None


def _json_safe(value: JsonValue) -> JsonValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    return str(value)


__all__ = [
    "ContextReady",
    "LLMContextInput",
    "PreparedLLMContextMessages",
    "llm_context_trace_metadata",
    "merge_provider_cache_hints",
    "openai_messages_to_a2a_messages",
    "prepare_messages_for_context_layer",
]

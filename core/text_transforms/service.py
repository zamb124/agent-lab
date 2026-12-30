"""Сервис суммаризации и форматирования текста через платформенные LLM capabilities."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from a2a.helpers.proto_helpers import get_message_text
from a2a.types import Message, Part, Role

from core.a2a.codec import mapping_from_struct
from core.ai.llm_config import ReasoningEffort
from core.ai.providers import AICapability
from core.ai.router_flow import ProxyTurn
from core.ai.runtime import LLMRuntime, require_llm_model
from core.clients.llm.client import LLMClient
from core.clients.llm.errors import LLMOutputLimitError
from core.clients.llm.messages import build_a2a_message
from core.clients.llm.mock import MockLLM
from core.config import get_settings
from core.llm_context import LLMContextBudgetError, LLMContextProfile, TiktokenTokenCounter
from core.llm_context.documents import (
    DocumentOverflow,
    DocumentPacket,
    DocumentPlan,
    execute_document,
    plan_document,
)
from core.llm_context.resolver import resolve_company_llm_context_patch, resolve_llm_context_policy
from core.text_transforms.chunking import plan_markdown, validate_markdown
from core.text_transforms.strip_outer_markdown_fence import strip_outer_markdown_code_fence
from core.tracing import attributes as tattr
from core.tracing.operation_span import traced_operation
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_value,
    require_json_array,
    require_json_object,
)

_MARKDOWN_TO_MD_SYSTEM = (
    "You convert plain text into clean, structured Markdown. "
    "Output ONLY the Markdown for this part. No preamble, no explanation, no code fences around the whole answer. "
    "Preserve the exact text, including names, spelling, dates, numbers, URLs and their order. "
    "Never summarize, translate, add facts or remove text. Use headings, lists and emphasis only for formatting."
)

_DEFAULT_SUMMARY_INSTRUCTION = (
    "Summarize the following text clearly and concisely. Preserve the original language. "
    "Output only the summary, no preamble."
)
_INTERNAL_TEXT_TRANSFORM_LLM_CONTEXT: JsonObject = {"profile": "off", "budget": "max"}
_SUMMARIZATION_REASONING_EFFORT: ReasoningEffort = "none"
_SUMMARIZE_FIRST_TOKEN_TIMEOUT_SECONDS: float = 30.0
_SUMMARIZE_ATTEMPT_TIMEOUT_SECONDS: float = 180.0

SUBMIT_PAGE_SUMMARY_TOOL_NAME: str = "submit_page_summary"

_STRUCTURED_SUMMARY_INSTRUCTION = (
    "Extract structured data from the document page below. "
    f"Call the tool {SUBMIT_PAGE_SUMMARY_TOOL_NAME} exactly once with arguments that match "
    "the tool JSON Schema. Use both the page text and any attached images. "
    "Do not write prose outside the tool call."
)


@dataclass(slots=True)
class TextSummarySession:
    """One resolved route and a single call budget across a document's text batches."""

    llm: LLMClient | MockLLM
    profile: LLMContextProfile
    counter: TiktokenTokenCounter
    limit: int
    whole: bool
    remaining: int

    def plan(self, source: str, instruction: str, *, whole: bool = False) -> DocumentPlan:
        return plan_document(
            source, instructions=[("full", instruction)], counter=self.counter, limit=self.limit,
            schema_tokens=0, max_calls=self.remaining, whole=whole or self.whole,
        )

    def fits(self, source: str, instruction: str) -> bool:
        try:
            _ = self.plan(source, instruction, whole=True)
        except LLMContextBudgetError as exc:
            if exc.code != "document_whole":
                raise
            return False
        return True

    async def summarize(self, source: str, plan: DocumentPlan, *, turn: ProxyTurn, reserved: int = 0) -> str:
        async def generate(packet: DocumentPacket, text: str, ordinal: int) -> str | DocumentOverflow:
            self.remaining -= 1
            messages = [
                build_a2a_message(role=Role.ROLE_AGENT, parts=[Part(text=packet.instruction)], metadata={"system": True}),
                build_a2a_message(role=Role.ROLE_USER, parts=[Part(text=text)]),
            ]
            try:
                out = await self.llm.chat(
                    messages, flow_turn=turn if ordinal == 1 and len(plan.packets) == 1 else turn.part(ordinal - 1),
                    llm_context=self.profile, max_tokens=packet.output or self.profile.budget.output_reserve_tokens,
                    reasoning_effort=_SUMMARIZATION_REASONING_EFFORT,
                )
            except LLMOutputLimitError:
                return DocumentOverflow()
            result = get_message_text(out).strip()
            if not result:
                raise ValueError("summarize: empty model response")
            return result

        async with asyncio.timeout(_SUMMARIZE_ATTEMPT_TIMEOUT_SECONDS):
            result, = await execute_document(
                source, plan, counter=self.counter, schema_tokens=0, max_calls=self.remaining - reserved,
                generate=generate, reduce="\n\n".join, output=self.profile.budget.output_reserve_tokens,
                output_ceiling=self.profile.budget.output_ceiling,
            )
        return result


class TextTransformService:
    """
    Выбор через resolve_ai_model. Явная пара provider/model, затем настройка
    компании для capability, затем значение платформы.

    Текст — ``AICapability.LLM_SUMMARIZE``; при ``media_parts`` (картинки) —
    ``AICapability.LLM_VISION``, чтобы модель видела Part(raw).

    Форматирование Markdown всегда идёт через ``AICapability.LLM_FORMAT_MARKDOWN``.
    Локальный резерв участвует через тот же пул, что и в чате.
    """

    def __init__(self, llm_runtime: LLMRuntime) -> None:
        self.llm_runtime: LLMRuntime = llm_runtime

    async def _generate(
        self, capability: AICapability, messages: list[Message], *, turn: ProxyTurn,
        provider: str | None, model: str | None, max_output_tokens: int | None = None,
        tools: list[JsonObject] | None = None, extra_body: JsonObject | None = None,
    ) -> Message:
        # An interrupted response may already have incurred a charge. Never replay a generation here.
        resolved = require_llm_model(capability, provider=provider, model=model)
        if capability == AICapability.LLM_VISION:
            llm = self.llm_runtime.vision_client(resolved)
        else:
            llm = self.llm_runtime.client_from_ai_model(
                resolved, max_tokens=max_output_tokens,
            )
        if isinstance(llm, LLMClient):
            if capability in {AICapability.LLM_VISION, AICapability.LLM_SUMMARIZE}:
                llm.require_model_window = True
            llm.first_token_timeout = _SUMMARIZE_FIRST_TOKEN_TIMEOUT_SECONDS
        async with asyncio.timeout(_SUMMARIZE_ATTEMPT_TIMEOUT_SECONDS):
            return await llm.chat(
                messages, flow_turn=turn, tools=tools, extra_body=extra_body, max_tokens=max_output_tokens,
                llm_context=_INTERNAL_TEXT_TRANSFORM_LLM_CONTEXT,
                reasoning_effort=_SUMMARIZATION_REASONING_EFFORT,
            )

    async def summarize(
        self,
        text: str,
        *,
        turn: ProxyTurn,
        max_output_tokens: int | None = None,
        instruction: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        media_parts: Sequence[Part] | None = None,
    ) -> str:
        async with traced_operation(
            "core.text_transforms.summarize",
            operation_category="llm",
            extra_attributes={
                tattr.ATTR_FILES_CHARS: len(text),
                tattr.ATTR_FILES_HAS_IMAGES: bool(media_parts),
            },
        ):
            return await self._summarize_inner(
                text, turn=turn,
                max_output_tokens=max_output_tokens,
                instruction=instruction,
                provider=provider,
                model=model,
                media_parts=media_parts,
            )

    async def _summarize_inner(
        self,
        text: str,
        *,
        turn: ProxyTurn,
        max_output_tokens: int | None,
        instruction: str | None,
        provider: str | None,
        model: str | None,
        media_parts: Sequence[Part] | None,
    ) -> str:
        stripped = text.strip()
        media = list(media_parts) if media_parts is not None else []
        if not stripped and not media:
            raise ValueError('summarize: text is empty')

        sys_text = (
            instruction.strip()
            if instruction is not None and instruction.strip()
            else _DEFAULT_SUMMARY_INSTRUCTION
        )
        if not media:
            session = await self.summary_session(provider=provider, model=model, max_output_tokens=max_output_tokens)
            return await session.summarize(stripped, session.plan(stripped, sys_text), turn=turn)
        lead = sys_text if not stripped else f"{sys_text}\n\n{stripped}"
        parts: list[Part] = [Part(text=lead), *media]
        messages: list[Message] = [
            build_a2a_message(
                role=Role.ROLE_USER,
                parts=parts,
            ),
        ]
        out = await self._generate(
            AICapability.LLM_VISION,
            messages, turn=turn, provider=provider, model=model, max_output_tokens=max_output_tokens,
        )
        summary = get_message_text(out).strip()
        if not summary:
            raise ValueError('summarize: empty model response')
        return summary

    async def summary_session(
        self, *, provider: str | None = None, model: str | None = None, max_output_tokens: int | None = None,
        policy: LLMContextProfile | None = None,
    ) -> TextSummarySession:
        resolved = require_llm_model(AICapability.LLM_SUMMARIZE, provider=provider, model=model)
        llm = self.llm_runtime.client_from_ai_model(resolved, max_tokens=max_output_tokens)
        policy = policy or resolve_llm_context_policy(company=resolve_company_llm_context_patch())
        window = policy.budget.max_input_tokens
        if isinstance(llm, LLMClient):
            llm = await llm.text_route()
            if not llm.context_length:
                raise LLMContextBudgetError("Unknown summary window", code="document_window")
            window = llm.context_length
            llm.first_token_timeout = _SUMMARIZE_FIRST_TOKEN_TIMEOUT_SECONDS
        profile = LLMContextProfile.for_text_packet(policy.summary.max_output_tokens)
        budget = profile.budget.document_attempt(
            window=window, requested=max_output_tokens,
            input_cap=llm.input_token_limit if isinstance(llm, LLMClient) else None,
            output_cap=llm.max_tokens if isinstance(llm, LLMClient) else None,
        )
        limit = budget.input_limit(window, None)
        if limit <= 0:
            raise LLMContextBudgetError("Model has no room for a summary", code="document_window")
        profile = profile.model_copy(update={"budget": budget})
        return TextSummarySession(
            llm, profile, TiktokenTokenCounter(), limit, policy.document_strategy == "whole", policy.document_call_limit,
        )

    async def complete(
        self,
        prompt: str,
        *,
        turn: ProxyTurn,
        system: str | None = None,
        max_output_tokens: int | None = None,
        provider: str | None = None,
        model: str | None = None,
    ) -> str:
        """Свободное LLM-дополнение для capability llm.complete: prompt + опциональный
        system-lead. Допуск и расчёт выполняет Router."""
        async with traced_operation(
            "core.text_transforms.complete",
            operation_category="llm",
            extra_attributes={
                tattr.ATTR_FILES_CHARS: len(prompt),
            },
        ):
            stripped = prompt.strip()
            if not stripped:
                raise ValueError('complete: prompt is empty')
            lead = (
                f"{system.strip()}\n\n{stripped}"
                if system is not None and system.strip()
                else stripped
            )
            messages: list[Message] = [
                build_a2a_message(
                    role=Role.ROLE_USER,
                    parts=[Part(text=lead)],
                ),
            ]
            out = await self._generate(
                AICapability.LLM_CHAT, messages, turn=turn, provider=provider, model=model, max_output_tokens=max_output_tokens,
            )
            text = get_message_text(out).strip()
            if not text:
                raise ValueError('complete: empty model response')
            return text

    async def summarize_structured(
        self,
        text: str,
        *,
        turn: ProxyTurn,
        schema: JsonObject,
        instruction: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        media_parts: Sequence[Part] | None = None,
    ) -> JsonObject:
        """Суммаризация через forced tool_choice ``submit_page_summary`` + JSON Schema.

        ``schema`` — JSON Schema object root параметров tool. Ответ — arguments tool call.
        """
        async with traced_operation(
            "core.text_transforms.summarize_structured",
            operation_category="llm",
            extra_attributes={
                tattr.ATTR_FILES_CHARS: len(text),
                tattr.ATTR_FILES_HAS_IMAGES: bool(media_parts),
            },
        ):
            return await self._summarize_structured_inner(
                text, turn=turn,
                schema=schema,
                instruction=instruction,
                provider=provider,
                model=model,
                media_parts=media_parts,
            )

    async def _summarize_structured_inner(
        self,
        text: str,
        *,
        turn: ProxyTurn,
        schema: JsonObject,
        instruction: str | None,
        provider: str | None,
        model: str | None,
        media_parts: Sequence[Part] | None,
    ) -> JsonObject:
        schema_type = schema.get("type")
        if schema_type != "object":
            raise ValueError("summarize_structured: schema.type must be 'object'")
        stripped = text.strip()
        media = list(media_parts) if media_parts is not None else []
        if not stripped and not media:
            raise ValueError("summarize_structured: text is empty")

        focus = instruction.strip() if instruction is not None and instruction.strip() else ""
        sys_text = _STRUCTURED_SUMMARY_INSTRUCTION
        if focus:
            sys_text = f"{sys_text}\nAdditional focus: {focus}"
        lead = sys_text if not stripped else f"{sys_text}\n\n{stripped}"
        parts: list[Part] = [Part(text=lead), *media]
        messages: list[Message] = [
            build_a2a_message(
                role=Role.ROLE_USER,
                parts=parts,
            ),
        ]
        tools: list[JsonObject] = [
            {
                "type": "function",
                "function": {
                    "name": SUBMIT_PAGE_SUMMARY_TOOL_NAME,
                    "description": (
                        "Submit the structured summary for the current document page. "
                        "Call exactly once."
                    ),
                    "parameters": schema,
                },
            }
        ]
        extra_body: JsonObject = {
            "tool_choice": {
                "type": "function",
                "function": {"name": SUBMIT_PAGE_SUMMARY_TOOL_NAME},
            }
        }
        out = await self._generate(
            AICapability.LLM_VISION if media else AICapability.LLM_SUMMARIZE,
            messages, turn=turn, provider=provider, model=model, tools=tools, extra_body=extra_body,
        )
        return _submit_page_summary_arguments(out)

    async def format_markdown(self, text: str, *, turn: ProxyTurn) -> str:
        result, _ = await self.format_markdown_with_stats(text, turn=turn)
        return result

    async def format_markdown_with_stats(self, text: str, *, turn: ProxyTurn) -> tuple[str, int]:
        async with traced_operation(
            "core.text_transforms.format_markdown",
            operation_category="llm",
            extra_attributes={tattr.ATTR_FILES_CHARS: len(text)},
        ):
            return await self._format_markdown_inner(text, turn=turn)

    async def _format_markdown_inner(self, text: str, *, turn: ProxyTurn) -> tuple[str, int]:
        stripped = text.strip()
        if not stripped:
            raise ValueError('format_markdown: text is empty')

        resolved = require_llm_model(AICapability.LLM_FORMAT_MARKDOWN)
        text_transform_cfg = get_settings().text_transforms
        llm = self.llm_runtime.client_from_ai_model(resolved, temperature=0.0)
        limit = text_transform_cfg.markdown_max_chunk_chars
        policy = resolve_llm_context_policy(company=resolve_company_llm_context_patch())
        fits = None
        input_limit = policy.budget.max_input_tokens
        output_limit = None
        context: LLMContextProfile | JsonObject = _INTERNAL_TEXT_TRANSFORM_LLM_CONTEXT

        def prompt(index: int, total: int, source: str) -> str:
            return (
                f"{_MARKDOWN_TO_MD_SYSTEM}\n\nThis is part {index} of {total}. "
                f"Convert only the following text to Markdown:\n\n{source}"
            )

        if isinstance(llm, LLMClient):
            llm = await llm.text_route()
            if not llm.context_length:
                raise LLMContextBudgetError("Unknown Markdown window", code="document_window")
            room = LLMContextProfile.for_text_packet(0).budget.input_limit(llm.context_length, None)
            output_limit = min(llm.max_tokens or 4096, room // 2)
            if output_limit < 32:
                raise ValueError("Model has no room for Markdown output")
            context = LLMContextProfile.for_text_packet(output_limit)
            input_limit = context.budget.document_attempt(
                window=llm.context_length, requested=output_limit, input_cap=llm.input_token_limit,
                output_cap=llm.max_tokens,
            ).input_limit(llm.context_length, output_limit)
            counter = TiktokenTokenCounter()
            # Allow for additional Markdown punctuation and the longest possible part number.
            def fits_part(source: str) -> bool:
                return (
                    counter.count_text(source) * 5 <= output_limit * 4
                    and counter.count_message({
                        "role": "user", "content": prompt(len(stripped), len(stripped), source),
                    }) + 16 <= input_limit
                )

            fits = fits_part

        sections = plan_markdown(
            stripped, limit, fits=fits, max_calls=policy.document_call_limit, whole=policy.document_strategy == "whole",
        )
        total = sum(len(section.chunks) for section in sections)
        formatted: list[str] = []
        ordinal = 0
        remaining = total
        counter = TiktokenTokenCounter()

        async def convert(_packet: DocumentPacket, body: str, _attempt: int) -> str | DocumentOverflow:
            nonlocal ordinal
            msg = build_a2a_message(
                role=Role.ROLE_USER, parts=[Part(text=prompt(total - remaining, total, body))],
            )
            part = turn.part(ordinal)
            ordinal += 1
            try:
                out = await llm.chat([msg], flow_turn=part, llm_context=context, max_tokens=output_limit)
            except LLMOutputLimitError:
                return DocumentOverflow()
            piece = strip_outer_markdown_code_fence(get_message_text(out))
            if not piece:
                raise ValueError("format_markdown: empty part")
            validate_markdown(piece)
            return piece

        for section in sections:
            formatted.append(section.literal)
            parts: list[str] = []
            for chunk in section.chunks:
                remaining -= 1
                packet = DocumentPacket("", 0, len(chunk), -1, counter.count_text(chunk))
                plan = DocumentPlan(
                    (packet,), "markdown", packet.tokens, input_limit, policy.document_strategy == "whole",
                )
                pieces = await execute_document(
                    chunk, plan, counter=counter, schema_tokens=0, generate=convert,
                    max_calls=policy.document_call_limit - ordinal - remaining,
                )
                parts.extend(pieces)
            formatted.append(text_transform_cfg.markdown_chunk_join.join(parts))

        result = "".join(formatted)
        validate_markdown(result)
        return result, ordinal


def _submit_page_summary_arguments(message: Message) -> JsonObject:
    if not message.HasField("metadata"):
        raise ValueError(
            f"summarize_structured: model did not call {SUBMIT_PAGE_SUMMARY_TOOL_NAME}"
        )
    metadata = mapping_from_struct(message.metadata)
    raw_tool_calls = metadata.get("tool_calls")
    if raw_tool_calls is None:
        raise ValueError(
            f"summarize_structured: model did not call {SUBMIT_PAGE_SUMMARY_TOOL_NAME}"
        )
    tool_calls = require_json_array(
        raw_tool_calls,
        "summarize_structured.tool_calls",
    )
    matching: JsonObject | None = None
    for index, raw_call in enumerate(tool_calls):
        call = require_json_object(raw_call, f"summarize_structured.tool_calls[{index}]")
        name = _tool_call_name(call, f"summarize_structured.tool_calls[{index}]")
        if name != SUBMIT_PAGE_SUMMARY_TOOL_NAME:
            continue
        arguments = _tool_call_arguments(call, f"summarize_structured.tool_calls[{index}]")
        if matching is not None:
            raise ValueError(
                f"summarize_structured: {SUBMIT_PAGE_SUMMARY_TOOL_NAME} called more than once"
            )
        matching = arguments
    if matching is None:
        raise ValueError(
            f"summarize_structured: model did not call {SUBMIT_PAGE_SUMMARY_TOOL_NAME}"
        )
    return matching


def _tool_call_name(call: JsonObject, field_name: str) -> str:
    top_level = call.get("name")
    if isinstance(top_level, str) and top_level.strip():
        return top_level.strip()
    function = call.get("function")
    if isinstance(function, dict):
        nested_name = function.get("name")
        if isinstance(nested_name, str) and nested_name.strip():
            return nested_name.strip()
    raise ValueError(f"{field_name}: tool name is required")


def _tool_call_arguments(call: JsonObject, field_name: str) -> JsonObject:
    top_level = _coerce_tool_arguments(call.get("arguments"), f"{field_name}.arguments")
    function = call.get("function")
    nested: JsonObject | None = None
    if isinstance(function, dict):
        nested = _coerce_tool_arguments(
            function.get("arguments"),
            f"{field_name}.function.arguments",
        )
    if top_level is not None and nested is not None and top_level != nested:
        raise ValueError(f"{field_name}: conflicting tool arguments")
    if top_level is not None:
        return top_level
    if nested is not None:
        return nested
    raise ValueError(f"{field_name}: tool arguments are required")


def _coerce_tool_arguments(raw: JsonValue, field_name: str) -> JsonObject | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        return require_json_object(raw, field_name)
    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped == "":
            raise ValueError(f"{field_name}: empty arguments string")
        return require_json_object(parse_json_value(stripped, field_name), field_name)
    raise ValueError(f"{field_name}: expected object or JSON string")

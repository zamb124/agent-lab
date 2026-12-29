"""Bounded synthetic examples. Never read history, resolve credentials or call a model."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.llm_context.compiler import LLMContextBudgetError, LLMContextCompiler
from core.llm_context.dialogue import DialogueLine, DialogueWindow, dialogue_window, summary_packet
from core.llm_context.history import SummaryRequest, compile_history
from core.llm_context.models import LLMContextBlock, LLMContextCompileRequest, LLMContextPatch
from core.llm_context.resolver import resolve_llm_context_policy
from core.models import StrictBaseModel
from core.types import JsonObject


class ContextSample(StrictBaseModel):
    policy: LLMContextPatch
    scenario: Literal["chat", "tools", "file"] = "tools"
    window: int = Field(ge=512, le=2_000_000)
    summary_window: int = Field(ge=512, le=2_000_000)


class ContextEstimate(StrictBaseModel):
    input_limit: int
    before: int
    after: int | None = None
    instructions: int
    schemas: int
    history: int
    tools: int
    memory: int = 0
    rag: int = 0
    applied: list[str] = Field(default_factory=list)
    retained: int = 0
    summarized: int = 0
    omitted: int = 0
    tool_changes: int = 0
    calls: int = 0
    packet: int = 0
    issue: Literal["input", "prompt", "calls", "packet"] | None = None


def _sample_history(sample: ContextSample) -> list[JsonObject]:
    rows: list[JsonObject] = [{"role": "system", "content": "Answer using the approved project notes. " * 22}]
    for index in range(28 if sample.scenario == "chat" else 10):
        rows.append({"role": "user", "content": f"Review milestone {index}. " + "Check the schedule. " * 18})
        if sample.scenario == "tools":
            rows.extend([
                {"role": "assistant", "content": "", "tool_calls": [
                    {"id": str(index), "type": "function", "function": {"name": "list_dir", "arguments": "{}"}},
                ]},
                {"role": "tool", "tool_call_id": str(index), "content": "report.md notes.txt " * 180},
            ])
        rows.append({"role": "assistant", "content": "The release is scheduled for Friday. " * 42})
    current = "Which milestone changed?"
    if sample.scenario == "file":
        current += "Preserve the following attachment in full. " * 4000
    rows.append({"role": "user", "content": current})
    return rows


async def estimate_context(sample: ContextSample) -> ContextEstimate:
    policy = resolve_llm_context_policy(node=sample.policy)
    engine = LLMContextCompiler()
    rows = _sample_history(sample)
    sizes = [engine.counter.count_message(row) for row in rows]
    tools = sum(size for size, row in zip(sizes, rows, strict=True) if row["role"] == "tool")
    schemas = 640 if sample.scenario == "tools" else 0
    result = ContextEstimate(
        input_limit=max(0, policy.budget.input_limit(sample.window, None)), before=sum(sizes) + schemas,
        instructions=sizes[0], schemas=schemas, history=sum(sizes[1:]) - tools, tools=tools,
    )

    async def simulate(job: SummaryRequest) -> DialogueWindow:
        try:
            packet = summary_packet(job.policy, job.max_tokens, sample.summary_window)
        except LLMContextBudgetError:
            result.issue = "prompt"
            return DialogueWindow(incomplete=True)
        result.packet = packet.chunk_tokens

        async def estimate_digest(_: str) -> str:
            result.calls += 1
            # Reserve space for a synthetic prior digest on every subsequent request.
            return " ok" * min(packet.capacity, job.policy.max_chars // 3)

        try:
            outcome = await dialogue_window(
                [DialogueLine.from_message(row) for row in job.history], namespace=(), redis=None, cache=False,
                summarize=estimate_digest, through=job.end, output_tokens=packet.capacity,
                chunk_tokens=packet.chunk_tokens, packet_tokens=packet.input_tokens, max_calls=job.policy.max_calls,
            )
        except ValueError:
            result.issue = "packet"
            return DialogueWindow(incomplete=True)
        if outcome.incomplete:
            result.issue = "calls"
        return outcome

    request = LLMContextCompileRequest(
        policy=policy, messages=rows, model_context_length=sample.window, tools_schema_tokens=schemas,
        candidate_blocks=[
            LLMContextBlock(kind="memory", budget_scope="memory", stable_key="m", content="Project owner. " * 36),
            LLMContextBlock(kind="rag", budget_scope="rag", stable_key="r", content="Source material. " * 96),
        ],
    )
    try:
        compiled = await compile_history(request, engine, simulate)
    except LLMContextBudgetError:
        result.issue = result.issue or "input"
        return result
    for block in compiled.selected_blocks:
        cost = block.token_count or 0
        if block.kind == "memory":
            result.memory = cost
        elif block.kind == "rag":
            result.rag = cost
    usage = compiled.usage
    result.after = usage.total_input_tokens + schemas
    result.applied = usage.applied_rules
    result.retained = usage.retained_messages
    result.summarized = usage.summarized_messages
    result.omitted = usage.omitted_messages
    result.tool_changes = usage.changed_tool_results
    return result

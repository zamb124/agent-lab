from __future__ import annotations

import pytest

from core.llm_context import LLMContextBudgetError, TiktokenTokenCounter
from core.llm_context.compaction import SummaryPolicy
from core.llm_context.dialogue import summary_packet
from core.llm_context.documents import (
    DocumentOverflow,
    DocumentPacket,
    execute_document,
    plan_document,
)
from core.llm_context.models import CompanyContextPatch, LLMContextBudget, LLMContextPatch
from core.llm_context.resolver import resolve_llm_context_policy


@pytest.mark.parametrize("window", [2048, 4096, 8192, 12288, 32768, 128000, 1048576])
@pytest.mark.parametrize("reasoning", [True, False])
def test_attempt_caps_are_independent(window: int, reasoning: bool) -> None:
    base = LLMContextBudget(max_input_tokens=200000, safety_buffer_tokens=64, reasoning_reserve_tokens=160)
    budget = base.for_attempt(window=window, input_cap=12000, output=512, separate_reasoning=reasoning)
    assert budget.input_limit(window, 512) == min(window - 512 - (160 if reasoning else 0), 12000) - 64
    assert base.output_reserve_tokens == 4000
    assert budget.input_limit(window, 1024) <= budget.input_limit(window, 512)


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_schema_and_exact_threshold(offset: int) -> None:
    counter = TiktokenTokenCounter()
    text = '  Москва 京都 🚀\n\n "value": "a\\b" https://example.org/a?x=3  '
    actual = 411 + sum(counter.count_message({"role": role, "content": value}) for role, value in [
        ("system", "API"), ("user", text),
    ])

    def plan():
        return plan_document(text, instructions=[("full", "API")], counter=counter,
                             limit=actual + offset, schema_tokens=411, max_calls=1, whole=True)
    if offset < 0:
        with pytest.raises(LLMContextBudgetError) as info:
            _ = plan()
        assert info.value.code == "document_whole"
    else:
        packet, = plan().packets
        assert packet.tokens == actual and (packet.start, packet.end) == (0, len(text))


@pytest.mark.parametrize("source", [
    "  абзац   \r\n\n" * 250, "字文🧑‍💻" * 200, "a" * 18000,
    '{"path":"a\\b","key":"значение"}' * 170, "     " * 4000,
])
def test_coverage_including_boundaries_and_whitespace(source: str) -> None:
    counter = TiktokenTokenCounter()
    plan = plan_document(source, instructions=[("full", "API")], counter=counter,
                         limit=300, schema_tokens=21, max_calls=100, whole=False)
    assert "".join(source[p.start:p.end] for p in plan.packets) == source
    for part in plan.packets:
        actual = 21 + counter.count_message({"role": "system", "content": part.instruction})
        actual += counter.count_message({"role": "user", "content": source[part.start:part.end]})
        assert actual == part.tokens <= 300 and part.start < part.end


@pytest.mark.parametrize(("limit", "code"), [(1, "document_catalog"), (96, "document_calls")])
def test_no_partial_plan_on_exhaustion(limit: int, code: str) -> None:
    with pytest.raises(LLMContextBudgetError) as info:
        _ = plan_document("source " * 10000, instructions=[("full", "rules")], counter=TiktokenTokenCounter(),
                      limit=limit, schema_tokens=20, max_calls=2, whole=False)
    assert info.value.code == code


def test_document_strategy_is_not_reset_by_presets_or_history_controls() -> None:
    company = CompanyContextPatch(
        document_max_calls=13, document_strategy="whole",
        flow_overrides={"docs": LLMContextPatch(document_strategy="auto", document_max_calls=7)},
    )
    for flow, patch, strategy, calls in [
        ("docs", {"profile": "off"}, "auto", 7),
        ("other", {"profile": "compact"}, "whole", 13),
        ("docs", {"document_strategy": "whole", "document_max_calls": 1}, "whole", 1),
    ]:
        resolved = resolve_llm_context_policy(company=company, flow_id=flow, node=LLMContextPatch.model_validate(patch))
        assert (resolved.document_strategy, resolved.document_max_calls) == (strategy, calls)


def test_json_lines_are_atomic_even_with_escaped_newlines_and_unicode() -> None:
    rows = [f'{{"key":{n},"summary":"Москва\\n到着 🚀"}}' for n in range(10)]
    text = "\n".join(rows)
    counter = TiktokenTokenCounter()

    def plan(source: str):
        return plan_document(source, instructions=[("full", "records")], counter=counter,
                             limit=91, schema_tokens=13, max_calls=20, whole=False, records=True)

    packets = plan(text).packets
    assert len(packets) > 1
    assert [row for part in packets for row in text[part.start:part.end].splitlines()] == rows
    with pytest.raises(LLMContextBudgetError) as error:
        _ = plan(rows[0] + '\n{"summary":"' + "東京" * 150 + '"}')
    assert error.value.code == "document_record"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["shrink", "repeat", "increase_tokens", "empty", "limit", "failure"])
async def test_reduction_is_sequential_bounded_and_atomic(outcome: str) -> None:
    text = "abc " * 182
    counter = TiktokenTokenCounter()
    plan = plan_document(text, instructions=[("full", "rules")], counter=counter,
                         limit=102, schema_tokens=13, max_calls=10, whole=False)
    initial = len(plan.packets)
    assert 1 < initial < 9
    calls: list[str] = []

    async def generate(packet: DocumentPacket, chunk: str, ordinal: int) -> str:
        assert ordinal == len(calls) + 1
        calls.append(chunk)
        assert packet.tokens == 13 + sum(counter.count_message({"role": role, "content": value})
                                         for role, value in [("system", "rules"), ("user", chunk)])
        assert packet.tokens <= plan.limit
        if outcome == "failure" and ordinal == 2:
            raise TimeoutError
        if outcome == "increase_tokens":
            return "🚀" * 45
        if outcome == "repeat":
            return chunk
        if outcome == "empty":
            return ""
        return f"fact{ordinal}"

    async def run() -> list[str]:
        return await execute_document(
            text, plan, counter=counter, schema_tokens=13, max_calls=initial if outcome == "limit" else 10,
            generate=generate, reduce="".join,
        )

    if outcome == "shrink":
        assert await run() == [f"fact{initial + 1}"]
        assert "".join(calls[:-1]) == text
        assert calls[-1] == "".join(f"fact{i + 1}" for i in range(initial))
    elif outcome == "failure":
        with pytest.raises(TimeoutError):
            _ = await run()
        assert len(calls) == 2
    else:
        with pytest.raises(LLMContextBudgetError) as error:
            _ = await run()
        assert error.value.code == ("document_calls" if outcome == "limit" else "document_progress")
        assert len(calls) == (0 if outcome == "limit" else initial)


def test_dialogue_summarizer_uses_its_own_input_cap_once() -> None:
    packet = summary_packet(SummaryPolicy(), 512, 128000, input_cap=1400)
    cost = TiktokenTokenCounter().count_message({"role": "system", "content": packet.instruction})
    assert packet.input_tokens + cost + 256 == 1400
    assert 32 <= packet.capacity < 512
    assert packet.input_tokens >= packet.capacity * 2
    with pytest.raises(LLMContextBudgetError):
        _ = summary_packet(SummaryPolicy(), 512, 128000, input_cap=250)


@pytest.mark.parametrize("remaining", [0, -1])
def test_even_one_short_packet_requires_an_available_call(remaining: int) -> None:
    with pytest.raises(LLMContextBudgetError) as error:
        _ = plan_document(
            "ok", instructions=[("full", "prompt")], counter=TiktokenTokenCounter(),
            limit=1000, schema_tokens=0, max_calls=remaining, whole=False,
        )
    assert error.value.code == "document_calls"


@pytest.mark.asyncio
async def test_exhaustion_replaces_only_the_failed_range_and_counts_parent() -> None:
    text = "Счёт 1\nСчёт 2\nСчёт 3\nСчёт 4"
    counter = TiktokenTokenCounter()
    plan = plan_document(text, instructions=[("full", "read")], counter=counter, limit=1024, schema_tokens=7,
                         max_calls=5, whole=False, records=True)
    calls: list[str] = []

    async def generate(_packet: DocumentPacket, body: str, ordinal: int) -> str | DocumentOverflow:
        calls.append(body)
        return DocumentOverflow() if ordinal in (1, 3) else body

    results = await execute_document(text, plan, counter=counter, schema_tokens=7, max_calls=5,
                                     generate=generate, records=True)
    assert "".join(results) == text
    assert calls == [text, "Счёт 1\nСчёт 2\n", "Счёт 3\nСчёт 4", "Счёт 3\n", "Счёт 4"]
    calls.clear()
    with pytest.raises(LLMContextBudgetError) as error:
        _ = await execute_document(text, plan, counter=counter, schema_tokens=7, max_calls=2,
                                   generate=generate, records=True)
    assert error.value.code == "document_output_calls"
    assert calls == [text]


@pytest.mark.asyncio
@pytest.mark.parametrize(("whole", "records", "reason"), [
    (True, False, "document_output_whole"),
    (False, True, "document_output_record"),
    (False, False, "document_output_record"),
])
async def test_growth_is_bounded_and_never_repeats_a_failed_attempt(whole: bool, records: bool, reason: str) -> None:
    counter = TiktokenTokenCounter()
    text = "一"
    plan = plan_document(text, instructions=[("full", "read")], counter=counter, limit=1024, schema_tokens=7,
                         max_calls=5, whole=whole, records=records)
    attempted: list[tuple[int, int | None]] = []

    async def limited(packet: DocumentPacket, body: str, ordinal: int) -> str | DocumentOverflow:
        assert body == text
        attempted.append((ordinal, packet.output))
        return DocumentOverflow()

    with pytest.raises(LLMContextBudgetError) as error:
        _ = await execute_document(text, plan, counter=counter, schema_tokens=7, max_calls=5, records=records,
                                   generate=limited, output=128, output_ceiling=256)
    assert error.value.code == reason
    assert attempted == [(1, None), (2, 256)]
    attempted.clear()
    with pytest.raises(LLMContextBudgetError) as error:
        _ = await execute_document(text, plan, counter=counter, schema_tokens=7, max_calls=5, records=records,
                                   generate=limited, output=128, output_ceiling=128)
    assert error.value.code == reason
    assert attempted == [(1, None)]


@pytest.mark.asyncio
async def test_unconfirmed_transport_failure_never_changes_the_plan() -> None:
    counter = TiktokenTokenCounter()
    source = "alpha beta gamma"
    plan = plan_document(source, instructions=[("full", "read")], counter=counter, limit=512, schema_tokens=0,
                         max_calls=5, whole=False)
    calls: list[int] = []

    async def disconnected(_packet: DocumentPacket, _body: str, ordinal: int) -> str:
        calls.append(ordinal)
        raise TimeoutError

    with pytest.raises(TimeoutError):
        _ = await execute_document(source, plan, counter=counter, schema_tokens=0, max_calls=5, generate=disconnected)
    assert calls == [1]


@pytest.mark.asyncio
async def test_context_preview_uses_the_same_deployment_caps_as_document_dispatch() -> None:
    from core.llm_context.preview import ContextSample, estimate_context

    sample = ContextSample(
        scenario="document", window=12288, input_cap=12000, output_cap=1024, summary_window=4096,
        policy=LLMContextPatch(),
    )
    estimate = await estimate_context(sample)
    assert (estimate.input_limit, estimate.output_limit) == (11008, 1024)
    assert estimate.calls and estimate.calls > 1
    assert estimate.after and estimate.after <= estimate.input_limit
    smaller = await estimate_context(sample.model_copy(update={"input_cap": 5000}))
    assert smaller.input_limit == 4744 and smaller.output_limit == 1024
    assert smaller.calls and smaller.calls > estimate.calls

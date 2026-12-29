"""Cross-model context planning without local weights or paid requests."""

import json

import pytest
from pydantic import ValidationError

from core.clients.llm.context_layer import prepare_messages_for_context_layer
from core.clients.llm.messages import normalize_messages
from core.llm_context import LLMContextBudgetError, LLMContextPatch
from core.llm_context.dialogue import DialogueLine, DialogueWindow, dialogue_window
from core.llm_context.history import SummaryRequest, plan_history
from core.llm_context.models import CompanyContextPatch
from core.llm_context.resolver import resolve_llm_context_policy
from core.llm_context.token_counter import TiktokenTokenCounter
from core.types import JsonObject


def test_company_flow_node_inherit_only_explicit_compaction_fields():
    company = CompanyContextPatch.model_validate({
        "compaction": "auto",
        "summary": {"model": "company", "keep_last_messages": 7, "prompt": "Preserve owners"},
        "flow_overrides": {"lara": {"summary": {"keep_last_messages": 3}}},
    })
    def resolve(flow, **patch):
        return resolve_llm_context_policy(company=company, flow_id=flow, node={"profile": "standard", **patch})

    assert resolve("lara").summary.keep_last_messages == 3
    assert resolve("other").summary.keep_last_messages == 7
    assert resolve("lara", compaction="off").compaction == "off"
    assert resolve("lara", rules=[]).rules == []
    summary = resolve("lara", summary={"keep_last_messages": 0, "max_calls": 2}).summary
    assert summary.keep_last_messages == 0 and summary.max_calls == 2
    assert summary.model == "company" and summary.prompt == "Preserve owners"
    company.lock_summary_model = True
    assert resolve("lara", summary={"model": "current"}).summary.model == "company"
    assert resolve_llm_context_policy(company=company).mode == "window"


@pytest.mark.parametrize("data", [
    {"rules": [{"id": "test", "action": "summarize", "when": [[]]}]},
    {"rules": [{"id": "test", "action": "summarize", "when": [[{"metric": "input_percent", "value": 120}]]}]},
    {"summary": {"prompt": "{previous_summary} {previous_summary}"}},
    {"summary": {"prompt": "{credentials}"}},
    {"summary": {"model": {"provider": "p"}}},
    {"summary": {"max_calls": 0}},
])
def test_bad_plan_fails_before_generation(data):
    with pytest.raises(ValidationError):
        LLMContextPatch.model_validate(data)


def _conversation() -> list[JsonObject]:
    return [
        {"role": "user", "content": "Read both"},
        {"role": "assistant", "content": "Reading", "tool_calls": [
            {"id": "a", "function": {"name": "list_dir"}},
            {"id": "b", "function": {"name": "read_file"}},
        ]},
        {"role": "tool", "content": "private " * 2048, "tool_call_id": "b"},
        {"role": "tool", "content": "visible " * 150, "tool_call_id": "a"},
        {"role": "assistant", "content": "Finished"},
        {"role": "user", "content": "Next question"},
    ]


def _rule(action, **fields):
    return {"id": action, "action": action, "keep_waves": 0, "when": [[{"metric": "messages", "value": 1}]], **fields}


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["trim_results", "hide_results", "drop_completed_groups"])
async def test_whole_waves_with_exclusions_and_current_turn(action):
    async def perform(rows, **fields):
        policy = resolve_llm_context_policy(node={"profile": "standard", "rules": [_rule(action, **fields)]})
        return await plan_history(rows, counter=TiktokenTokenCounter(), policy=policy, limit=3000, fixed=0, summarize=None)
    original = _conversation()
    assert not (await perform(original, exclude_tools=["read_file"])).applied
    assert not (await perform(original, keep_waves=1)).applied
    assert not (await perform(original[:-1])).applied
    assert not (await perform(original[:3] + original[4:])).applied
    result = await perform(original)
    assert result.applied == [action]
    assert original == _conversation()
    assert result.messages[-1] == original[-1]
    if action == "drop_completed_groups":
        assert result.messages == [original[0], {"role": "assistant", "content": "Reading"}, *original[4:]]
    else:
        assert len(result.messages) == len(original)
        shortened, source = result.messages[2]["content"], original[2]["content"]
        assert isinstance(shortened, str) and isinstance(source, str) and len(shortened) < len(source)
        assert [m["tool_call_id"] for m in result.messages if m["role"] == "tool"] == ["b", "a"]


@pytest.mark.asyncio
async def test_conditions_reevaluated_after_edits_and_combined_once():
    calls = []
    async def summarize(request: SummaryRequest):
        calls.append(request)
        return DialogueWindow(request.end, "Done", calls=1)
    rows = _conversation()
    summary = _rule("summarize", when=[
        [{"metric": "tool_tokens", "value": 500}, {"metric": "turns", "value": 1}],
        [{"metric": "messages", "value": 80}],
    ])
    async def run(rules):
        return await plan_history(
            rows, policy=resolve_llm_context_policy(node={"profile": "standard", "rules": rules}),
            counter=TiktokenTokenCounter(), limit=4000, fixed=0, summarize=summarize,
        )
    cleaned = await run([_rule("drop_completed_groups"), summary])
    assert not calls and cleaned.applied == ["drop_completed_groups"]
    result = await run([summary, {**summary, "id": "second"}])
    assert len(calls) == 1 and result.covered == 5
    assert result.applied == ["summarize", "second"]
    assert result.messages[-1] == rows[-1]
    assert "private" not in str(result.messages)


@pytest.mark.asyncio
async def test_full_request_includes_compact_json_even_without_spaces():
    with pytest.raises(LLMContextBudgetError):
        await prepare_messages_for_context_layer(
            normalize_messages("ok"), model_context_length=2048, non_reasoning_output_cap=128,
            llm_context={"profile": "off"}, tools=[{"parameters": {"options": list(range(2500))}}],
        )


@pytest.mark.asyncio
async def test_small_summary_route_counts_envelope_and_previous_for_every_part(di, unique_id):
    lines = [DialogueLine("user", "Один вопрос"), DialogueLine("assistant", 'файл "Имя" 🌱\n' * 180),
             DialogueLine("user", "Что дальше?")]
    counter = TiktokenTokenCounter()
    packets = []
    progress: list[int] = []

    async def report(percent: int) -> None:
        progress.append(percent)

    async def summarize(payload):
        assert counter.count_message({"role": "user", "content": payload}) <= 256
        packets.append(json.loads(payload))
        return "сводка " * 18

    async def reduce_history(max_calls: int = 128):
        return await dialogue_window(
            lines, namespace=(unique_id,), redis=di.redis_client, through=2, max_calls=max_calls,
            summarize=summarize, on_progress=report, cache=True, packet_tokens=256, chunk_tokens=1024, output_tokens=96,
        )

    failed = await reduce_history(1)
    assert failed.incomplete and failed.start == 0
    assert progress == [0]
    packets.clear()
    progress.clear()
    result = await reduce_history()
    assert not result.incomplete and result.start == 2 and result.calls > 1
    assert packets[0]["previous"] == "" and all(p["previous"] for p in packets[1:])
    assert "".join(json.loads(row)[1] for p in packets for row in p["dialogue"].splitlines()
                   if json.loads(row)[0] == "assistant") == lines[1].text
    total = sum(len(line.text) for line in lines[:2])
    processed = 0
    for packet, percent in zip(packets, progress, strict=True):
        assert percent == processed * 100 // total
        processed += sum(len(json.loads(row)[1]) for row in packet["dialogue"].splitlines())
    assert processed == total and 0 < progress[-1] < 100
    progress.clear()
    assert (await reduce_history()).calls == 0
    assert not progress


@pytest.mark.asyncio
async def test_desktop_window_with_31_tools_preserves_parameters_and_user():
    tools: list[JsonObject] = [{"type": "function", "function": {
        "name": f"get_file_{i}", "description": "Список файлов " * 480,
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    }} for i in range(31)]
    prepared = await prepare_messages_for_context_layer(
        normalize_messages("список файлов покажи"), model_context_length=12288,
        non_reasoning_output_cap=1024, llm_context={"profile": "standard"}, tools=tools,
    )
    assert prepared.compiled_context is not None and prepared.tools is not None
    assert prepared.compiled_context.usage.schema_tokens_saved > 0
    assert len(prepared.tools) == len(tools)
    for before, after in zip(tools, prepared.tools, strict=True):
        source, shortened = before["function"], after["function"]
        assert isinstance(source, dict) and isinstance(shortened, dict)
        full, brief = source["description"], shortened["description"]
        assert isinstance(full, str) and isinstance(brief, str) and len(full) > len(brief)
        assert source["name"] == shortened["name"]
        assert source["parameters"] == shortened["parameters"]
    assert prepared.openai_messages[-1]["content"] == "список файлов покажи"
    assert prepared.compiled_context.usage.reserved_tokens + prepared.compiled_context.usage.total_input_tokens <= 12288


@pytest.mark.asyncio
async def test_incomplete_summary_never_consumes_the_prefix_or_silently_truncates():
    async def incomplete(request):
        return DialogueWindow(1, "partial", incomplete=True, calls=1)
    rows = _conversation()
    async def run(limit):
        policy = resolve_llm_context_policy(node={"profile": "standard", "rules": [_rule("summarize")]})
        return await plan_history(rows, counter=TiktokenTokenCounter(), policy=policy,
                                  limit=limit, fixed=0, summarize=incomplete)
    unchanged = await run(5000)
    assert unchanged.messages == rows and unchanged.calls == 1 and not unchanged.covered
    with pytest.raises(LLMContextBudgetError, match="incomplete"):
        await run(1800)


@pytest.mark.asyncio
async def test_tools_in_canonical_shape_protect_work_receipts_and_explicit_exclusions():
    for name in ("work_item_create", "export"):
        rows = _conversation()
        calls = rows[1]["tool_calls"]
        assert isinstance(calls, list)
        calls[1] = {"id": "b", "name": name, "arguments": {}}
        rule = _rule("drop_completed_groups", exclude_tools=["export"])
        policy = resolve_llm_context_policy(node={"profile": "standard", "rules": [rule]})
        result = await plan_history(rows, policy=policy, counter=TiktokenTokenCounter(),
                                    limit=5000, fixed=0, summarize=None)
        assert not result.applied and result.messages == rows


@pytest.mark.asyncio
async def test_summary_never_contains_system_data_or_an_unfinished_tool_wave():
    rows: list[JsonObject] = [{"role": "system", "content": "private system instructions"}, *_conversation()]
    rows.pop(4)
    seen = []

    async def summarize(request):
        seen.extend(request.history[:request.end])
        return DialogueWindow(request.end, "Done", calls=1)

    policy = resolve_llm_context_policy(node={"profile": "standard", "rules": [_rule("summarize")]})
    result = await plan_history(rows, counter=TiktokenTokenCounter(), policy=policy,
                                limit=6000, fixed=0, summarize=summarize)
    assert result.messages == rows and not seen
    rows.extend([{"role": "assistant", "content": "safe " * 200}, {"role": "user", "content": "next"}])
    result = await plan_history(rows, counter=TiktokenTokenCounter(), policy=policy,
                                limit=6000, fixed=0, summarize=summarize)
    assert result.covered == 2 and seen == rows[-3:-1]


def test_prompt_only_expands_safe_fields():
    from core.llm_context.compaction import SummaryPolicy
    from core.llm_context.dialogue import summary_instruction

    settings = SummaryPolicy(prompt="Use {previous_summary}, {dialog_text}, {max_chars}, {max_tokens}")
    assert "Use previous, dialogue, 4000, 91" in summary_instruction(settings, 91)


@pytest.mark.asyncio
async def test_short_followup_reuses_valid_digest_until_working_window_hits_threshold(di, unique_id):
    policy = resolve_llm_context_policy(node={
        "profile": "standard", "summary": {"keep_last_messages": 1},
        "rules": [_rule("summarize", when=[[{"metric": "input_percent", "value": 70}]])],
    })
    packets = []

    async def summarize(request):
        async def generate(payload):
            packets.append(json.loads(payload))
            return "Deadline is Friday"
        return await dialogue_window(
            [DialogueLine(row["role"], row["content"]) for row in request.history], namespace=(unique_id,),
            redis=di.redis_client, summarize=generate, cache=True, through=request.end, can_reuse=request.can_reuse,
            chunk_tokens=4096, output_tokens=request.max_tokens,
        )

    rows: list[JsonObject] = [{"role": "user", "content": "Question"}, {"role": "assistant", "content": "old " * 1650},
            {"role": "user", "content": "Which date?"}]

    async def run():
        return await plan_history(rows, counter=TiktokenTokenCounter(), policy=policy,
                                  limit=2000, fixed=0, summarize=summarize)

    assert (await run()).calls == 1
    rows.extend([{"role": "assistant", "content": "Friday"}, {"role": "user", "content": "Whose deadline?"}])
    repeated = await run()
    assert repeated.calls == 0 and repeated.covered == 2 and repeated.messages[1:] == rows[2:]
    rows.extend([{"role": "assistant", "content": "new " * 1470}, {"role": "user", "content": "Next?"}])
    assert (await run()).calls == 1
    assert len(packets) == 2 and packets[-1]["previous"] == "Deadline is Friday"
    assert "old " not in packets[-1]["dialogue"]


@pytest.mark.asyncio
async def test_desktop_large_current_result_leaves_room_for_prior_turns_and_answer():
    rows: list[JsonObject] = [{"role": "system", "content": "Desktop instructions"}]
    for i in range(10):
        rows.extend([{"role": "user", "content": f"File {i}"}, {"role": "assistant", "content": "detail " * 920}])
    rows.extend([
        {"role": "user", "content": "список файлов покажи"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "d", "name": "list_dir", "arguments": {}}]},
        {"role": "tool", "content": "FIRST " + "file.txt " * 9000 + "LAST", "tool_call_id": "d"},
    ])
    tools: list[JsonObject] = [{"type": "function", "function": {"name": f"read_{i}", "description": "help " * 180}} for i in range(31)]
    async def summarize(request):
        assert request.history[request.end - 1]["role"] == "assistant"
        assert "FIRST" not in str(request.history[:request.end])
        return DialogueWindow(request.end, "Prior agreements", calls=1)
    prepared = await prepare_messages_for_context_layer(
        normalize_messages(rows), tools=tools, model_context_length=12288, non_reasoning_output_cap=1024,
        llm_context={"profile": "standard"}, summarize=summarize,
    )
    assert prepared.compiled_context is not None
    usage = prepared.compiled_context.usage
    assert usage.total_input_tokens + usage.reserved_tokens <= 12288
    assert usage.summary_calls == 1 and usage.summarized_messages > 0
    assert usage.tool_result_compacted_messages == 1
    assert len(rows) == 24 and "Prior agreements" in str(prepared.openai_messages)
    assert prepared.openai_messages[-3]["content"] == rows[-3]["content"]
    calls = prepared.openai_messages[-2]["tool_calls"]
    assert isinstance(calls, list) and isinstance(calls[0], dict) and calls[0]["id"] == "d"
    result = prepared.openai_messages[-1]
    content = result["content"]
    assert result["tool_call_id"] == "d" and isinstance(content, str) and "FIRST" in content and "LAST" in content


def test_explicit_disabled_layer_wins_over_auto_inherited_from_company():
    company = CompanyContextPatch.model_validate({
        "compaction": "auto",
        "flow_overrides": {"small": {"profile": "off"}},
    })
    for resolved in (
        resolve_llm_context_policy(company=company, resource={"mode": "off"}),
        resolve_llm_context_policy(company=company, node={"profile": "off"}),
        resolve_llm_context_policy(company=company, flow_id="small"),
    ):
        assert resolved.mode == "off" and resolved.compaction == "off"
    assert resolve_llm_context_policy(company=company, flow_id="small", node={"profile": "standard"}).compaction == "off"
    assert resolve_llm_context_policy(company=company, flow_id="small", node={"compaction": "auto"}).mode == "window"


@pytest.mark.asyncio
@pytest.mark.parametrize("window", [4096, 8192, 32768, 131072])
@pytest.mark.parametrize("summary_window", [4096, 8192, 32768, 131072])
async def test_answer_and_summary_windows_are_independent(window, summary_window):
    from core.llm_context.preview import ContextSample, estimate_context

    sample = ContextSample(
        scenario="chat", window=window, summary_window=summary_window,
        policy=LLMContextPatch.model_validate({
            "profile": "standard", "compaction": "force", "summary": {"keep_last_messages": 6},
            "budget": {"max_input_tokens": 131072, "active_window_tokens": 64000,
                       "safety_buffer_tokens": 256, "output_reserve_tokens": 1024, "reasoning_reserve_tokens": 0},
        }),
    )
    report = await estimate_context(sample)
    assert report.issue is None
    assert report.input_limit == window - 1280
    assert report.after is not None and 0 < report.after < report.input_limit
    assert report.summarized + report.retained == 57 and report.omitted == 0
    assert report.retained >= 1
    assert 0 < report.packet < summary_window
    assert report.calls > 1 if summary_window <= 8192 else report.calls == 1

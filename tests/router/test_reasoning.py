"""SDK contracts for stateless Responses, reasoning metadata and streaming tools."""

from __future__ import annotations

import pytest
from openai import APIError, BadRequestError

from core.types import JsonObject, require_json_array, require_json_object
from tests.router.client import Router, sdk
from tests.router.provider_events import DETAILS


def check_usage(record: JsonObject) -> None:
    usage = require_json_object(record["usage"], "usage")
    assert usage["prompt_tokens"] == 40 and usage["completion_tokens"] == 15 and usage["total_tokens"] == 55
    assert require_json_object(usage["prompt_tokens_details"], "prompt")["cached_tokens"] == 32
    assert require_json_object(usage["completion_tokens_details"], "output")["reasoning_tokens"] == 9
    assert "opaque" not in str(record) and "summary" not in str(record)


@pytest.mark.parametrize("key", ["personal", "managed"])
@pytest.mark.parametrize("case", ["private", "limit", "cache-ttl"])
@pytest.mark.parametrize("stream", [True, False])
async def test_responses_protocol(router_url: Router, key: str, case: str, stream: bool) -> None:
    url, sends, receipts = router_url
    status = "incomplete" if case == "limit" else "completed"
    async with sdk(url, key) as client:
        if stream:
            events = await client.responses.create(
                model="test/gpt", input=case, max_output_tokens=100, stream=True,
                reasoning={"summary": "auto"}, store=False,
            )
            frames = [evt.to_dict() async for evt in events]
            assert [item["type"] for item in frames] == [
                "response.created", "response.reasoning_summary_text.delta",
                "response.output_text.delta", f"response.{status}",
            ]
            assert frames[1]["delta"] == "summary" and frames[2]["delta"] == "ответ"
            response = require_json_object(frames[-1]["response"], "terminal response")
        else:
            result = await client.responses.create(model="test/gpt", input=case, max_output_tokens=100)
            assert result.output_text == "ответ"
            response = require_json_object(result.to_dict(), "response")
        assert response["model"] == "test/gpt" and response["status"] == status
        output = require_json_array(response["output"], "output")
        assert require_json_object(output[0], "reasoning")["encrypted_content"] == "opaque-1"
    assert sends == ["Bearer provider-key" if key == "managed" else "Bearer client-key"]
    assert len(receipts) == 1 and receipts[0]["outcome"] == ("unknown" if case == "limit" else "completed")
    check_usage(receipts[0])
    if case == "cache-ttl":
        details = require_json_object(require_json_object(response["usage"])["input_tokens_details"])
        assert details["cache_write_tokens_details"] == {"ttl_30m_tokens": 3, "ttl_12h_tokens": 2}
        sent = require_json_object(require_json_object(receipts[0]["usage"])["prompt_tokens_details"])
        assert sent["cache_write_tokens_details"] == details["cache_write_tokens_details"]


@pytest.mark.parametrize("case", ["gap", "duplicate", "changed-id", "cut", "failed"])
async def test_bad_responses_sequence_cannot_finish(router_url: Router, case: str) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "managed") as client:
        events = await client.responses.create(model="test/gpt", input=case, max_output_tokens=100, stream=True)
        with pytest.raises(APIError, match="Stream interrupted"):
            async for event in events:
                assert event.type != "response.completed"
    assert len(sends) == len(receipts) == 1 and receipts[0]["outcome"] == "unknown"


@pytest.mark.parametrize("fields", [
    {"store": True}, {"previous_response_id": "resp_1"}, {"conversation": "conv_1"},
    {"input": [{"type": "item_reference", "id": "item_1"}]}, {"background": True},
    {"max_output_tokens": 0}, {"max_tokens": 100},
])
async def test_responses_deny_unbound_state_and_conflicting_limits(router_url: Router, fields: JsonObject) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "managed") as client:
        with pytest.raises(BadRequestError):
            _ = await client.responses.create(
                model="test/gpt", input="private", max_output_tokens=100, extra_body=fields,
            )
    assert sends == receipts == []


@pytest.mark.parametrize("case", ["openrouter", "deepseek", "parsed", "refusal"])
@pytest.mark.parametrize("stream", [False, True])
async def test_chat_extensions_remain_separate(router_url: Router, case: str, stream: bool) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "personal") as client:
        if stream:
            chunks = await client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "hello"}], stream=True,
                extra_body={"fixture_case": case},
            )
            messages = [chunk.choices[0].delta.to_dict() async for chunk in chunks if chunk.choices]
            message = messages[0]
        else:
            result = await client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "hello"}], extra_body={"fixture_case": case},
            )
            message = result.choices[0].message.to_dict()
        if case == "refusal":
            assert message["refusal"] == "not available" and not message.get("content")
        else:
            assert message["content"] == "answer"
            if case == "openrouter":
                assert message["reasoning_details"] == DETAILS["reasoning_details"]
            else:
                assert message["reasoning_content" if case == "deepseek" else "reasoning"] == "fixture"
    assert len(sends) == len(receipts) == 1
    check_usage(receipts[0])


@pytest.mark.parametrize("case", ["duplicate-usage", "late-delta"])
async def test_chat_protocol_violation(router_url: Router, case: str) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "managed") as client:
        chunks = await client.chat.completions.create(
            model="test/chat", messages=[{"role": "user", "content": "hello"}], stream=True,
            extra_body={"fixture_case": case},
        )
        with pytest.raises(APIError, match="Stream interrupted"):
            _ = [chunk async for chunk in chunks]
    assert len(sends) == len(receipts) == 1 and receipts[0]["outcome"] == "unknown"


async def test_parallel_tool_arguments_and_opaque_followup(router_url: Router) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "personal") as client:
        chunks = await client.chat.completions.create(
            model="test/chat", messages=[{"role": "user", "content": "hello"}], stream=True,
            extra_body={"fixture_case": "tools"},
        )
        calls: dict[int, JsonObject] = {}
        args = ["", ""]
        async for chunk in chunks:
            if not chunk.choices:
                continue
            for call in chunk.choices[0].delta.tool_calls or []:
                index = call.index
                if call.id:
                    calls[index] = require_json_object(call.to_dict(), "tool call")
                    _ = calls[index].pop("index")
                assert call.function and call.function.arguments
                args[index] += call.function.arguments
        assert args == ['{"x":1}', '{"x":2}']
        for index in calls:
            calls[index]["function"] = {"name": "lookup", "arguments": args[index]}
        followup = await client.chat.completions.create(
            model="test/chat", messages=[{"role": "user", "content": "hello"}],
            extra_body={"fixture_case": "followup", "messages": [
                {"role": "user", "content": "hello"},
                {"role": "assistant", "tool_calls": list(calls.values()), **DETAILS},
                {"role": "tool", "tool_call_id": "c0", "content": "A"},
                {"role": "tool", "tool_call_id": "c1", "content": "B"},
            ]},
        )
        assert followup.choices[0].message.content == "answer"
    assert sends == ["Bearer client-key"] * 2
    assert len(receipts) == 2 and all(r["outcome"] == "completed" for r in receipts)
    for receipt in receipts:
        check_usage(receipt)

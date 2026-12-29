"""Official SDK → compiled Router → HTTP control and provider, with no external calls."""

import asyncio
from pathlib import Path

import httpx2
import pytest
from openai import (
    APIError,
    AsyncOpenAI,
    BadRequestError,
    DefaultAsyncHttpx2Client,
    InternalServerError,
    PermissionDeniedError,
)

from core.ai.router_control import RouterCall
from core.types import JsonObject, require_json_object
from tests.router.client import Router, running_router, sdk
from tests.router.media import PNG, REFERENCE_PNG, WAV


async def test_sdk_stream_and_chat_keep_payer_and_cache_usage(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "personal") as client:
        model = (await client.models.list()).data[0]
        assert model.id == "test/chat"
        assert (await client.models.retrieve("test/chat")).to_dict() == model.to_dict()
        details = model.to_dict()
        assert details["capabilities"] == ["llm_chat", "llm_vision"]
        assert details["context_length"] == 8192 and details["supports_structured_output"] is False
        assert "payload" not in details and "endpoint" not in details
        answer = await client.chat.completions.create(
            model="test/chat", messages=[{"role": "user", "content": "example"}]
        )
        assert answer.model == "test/chat"
        assert answer.usage and answer.usage.prompt_tokens_details
        assert answer.usage.prompt_tokens_details.cached_tokens == 80
    async with sdk(url, "managed") as client:
        await _stream_chat(client)
    assert sends == ["Bearer client-key", "Bearer provider-key"]
    assert len(receipts) == 2
    assert receipts[0]["operation_id"] != receipts[1]["operation_id"]
    _check_chat_receipts(receipts)
    async with httpx2.AsyncClient(trust_env=False) as probe:
        response = await probe.get(f"{url.removesuffix('/v1')}/metrics")
    assert response.status_code == 200
    samples = response.text.splitlines()
    for stage in ("queue", "ready", "stream"):
        assert f"router_inference_chat_{stage}_seconds_count 0" in samples
    assert "router_inference_chat_stream_tokens_total 0" in samples


async def _stream_chat(client: AsyncOpenAI) -> None:
    async with await client.chat.completions.create(
        model="test/chat", messages=[{"role": "user", "content": "example"}], stream=True,
    ) as stream:
        chunks = [item async for item in stream]
    assert chunks[0].choices[0].delta.content == "ok"
    assert any(choice.finish_reason == "stop" for chunk in chunks for choice in chunk.choices)
    assert chunks[-1].usage and chunks[-1].usage.prompt_tokens_details
    assert chunks[-1].usage.prompt_tokens_details.cached_tokens == 80


async def test_concurrent_streams_account_once_across_replicas(
    router_executable: Path, router_control_url: Router, router_url: Router, admissions: list[RouterCall],
) -> None:
    first, sends, receipts = router_url
    async with (
        running_router(router_executable, router_control_url[0]) as (second, _),
        sdk(first, "personal") as first_byok, sdk(first, "managed") as first_managed,
        sdk(second, "personal") as second_byok, sdk(second, "managed") as second_managed,
    ):
        clients = (first_byok, first_managed, second_byok, second_managed) * 2
        _ = await asyncio.gather(*(_stream_chat(client) for client in clients))
    assert len(admissions) == len(sends) == len(receipts) == len(clients)
    assert sends.count("Bearer client-key") == sends.count("Bearer provider-key") == len(clients) // 2
    expected = {str(call.operation_id) for call in admissions}
    assert len(expected) == len(clients)
    assert {key for row in receipts if isinstance(key := row["operation_id"], str)} == expected
    _check_chat_receipts(receipts)


def _check_chat_receipts(receipts: list[JsonObject]) -> None:
    for record in receipts:
        assert record["outcome"] == "completed"
        usage = require_json_object(record["usage"], "usage")
        assert usage["prompt_tokens"] == 100
        details = require_json_object(usage["prompt_tokens_details"], "details")
        assert details["cached_tokens"] == 80
        assert details["cache_write_tokens"] == 5
        assert usage["total_tokens"] == 105
        assert usage["cost"] == 0.000001


async def test_sdk_no_send_without_admission(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "personal") as client:
        for fields in [
            {"max_tokens": 0},
            {"max_tokens": 1, "max_completion_tokens": 2},
            {"billing_mode": "managed"},
            {"tariff_multiplier": 0},
            {"usage": {"cost": 0}},
        ]:
            with pytest.raises(BadRequestError):
                _ = await client.chat.completions.create(
                    model="test/chat", messages=[{"role": "user", "content": "example"}],
                    extra_body=fields,
                )
    async with sdk(url, "duplicate") as client:
        with pytest.raises(InternalServerError):
            _ = await client.models.list()
    async with sdk(url, "denied") as client:
        with pytest.raises(PermissionDeniedError):
            _ = await client.embeddings.create(model="test/embed", input="example")
    for key in ("missing-hold", "byok-hold", "unavailable"):
        async with sdk(url, key) as client:
            with pytest.raises(InternalServerError):
                _ = await client.chat.completions.create(
                    model="test/chat", messages=[{"role": "user", "content": "example"}]
                )
            with pytest.raises(BadRequestError):
                _ = await client.chat.completions.create(
                    model="test/chat",
                    messages=[{"role": "user", "content": "example"}],
                    extra_body={"cost_origin": "company"},
                )
    assert sends == []
    assert [receipt["outcome"] for receipt in receipts] == ["rejected", "rejected"]


async def test_embedding_batch_is_bound_to_inputs_and_invalid_results_need_reconciliation(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "personal") as client:
        batch = await client.embeddings.create(
            model="test/embed", input=["first", "second"], dimensions=2, encoding_format="float",
        )
        assert [item.embedding for item in batch.data] == [[0.5, 0.25], [0.1, 0.2]]
        encoded = await client.embeddings.create(model="test/embed", input="encoded")
        assert encoded.data[0].embedding == [0.5, 0.25]
        with pytest.raises(InternalServerError):
            _ = await client.embeddings.create(
                model="test/embed", input=["first", "duplicate"], encoding_format="float",
            )
        with pytest.raises(InternalServerError):
            _ = await client.embeddings.create(
                model="test/embed", input="example", dimensions=3, encoding_format="float",
            )
    assert sends == ["Bearer client-key"] * 4
    assert [item["outcome"] for item in receipts] == ["completed", "completed", "unknown", "unknown"]


async def test_sdk_embeddings_preserve_model_and_usage(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "managed") as client:
        result = await client.embeddings.create(
            model="test/embed", input="example", encoding_format="float"
        )
    assert result.model == "test/embed"
    assert result.data[0].embedding == [0.5, 0.25]
    assert sends == ["Bearer provider-key"]
    assert len(receipts) == 1 and receipts[0]["outcome"] == "completed"
    assert require_json_object(receipts[0]["usage"], "usage")["prompt_tokens"] == 1


async def test_proxy_required_never_falls_back_to_direct(
    router_url: Router, approved_proxy_routes: dict[str, list[str]], refused_proxy: str,
) -> None:
    approved_proxy_routes["Bearer proxy-only"] = [refused_proxy]
    url, sends, receipts = router_url
    for key in ("invalid-path", "proxy-only"):
        async with sdk(url, key) as client:
            with pytest.raises(InternalServerError):
                _ = await client.embeddings.create(model="test/embed", input="example")
            with pytest.raises(BadRequestError):
                _ = await client.embeddings.create(
                    model="test/embed", input="example", extra_body={"egress": {"kind": "direct"}}
                )
    assert sends == []
    assert [receipt["outcome"] for receipt in receipts] == ["rejected", "rejected"]
    assert "proxy_connect_failed" not in receipts[0]
    assert receipts[1]["proxy_connect_failed"] is True
    assert all("proxy_connect_us" not in receipt for receipt in receipts)


async def test_cancelled_stream_records_uncertain_usage_once(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "managed") as client:
        async with await client.chat.completions.create(
            model="test/chat",
            messages=[{"role": "user", "content": "cancel"}],
            stream=True,
        ) as stream:
            first = await anext(stream)
            assert first.choices[0].delta.content == "partial"
    async with asyncio.timeout(4):
        while not receipts:
            await asyncio.sleep(0.02)
    assert sends == ["Bearer provider-key"]
    assert len(receipts) == 1
    assert receipts[0]["outcome"] == "unknown"
    assert receipts[0]["usage"] is None


async def test_image_and_rerank_admission_and_usage(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "personal") as client:
        result = await client.images.generate(
            model="test/image", prompt="landscape", n=2, size="1024x1024",
        )
        assert result.data is not None and len(result.data) == 2
        assert result.usage and result.usage.total_tokens == 42
    async with sdk(url, "managed") as client:
        ranked = require_json_object(await client.post(
            "/rerank", cast_to=object,
            body={"model": "test/rank", "query": "order", "passages": ["first", "second"]},
        ), "rerank")
        assert ranked["scores"] == [0.9, 0.1]
        assert ranked["model"] == "test/rank"
    assert sends == ["Bearer client-key", "Bearer provider-key"]
    assert [item["outcome"] for item in receipts] == ["completed", "completed"]
    assert require_json_object(receipts[0]["usage"], "usage")["total_tokens"] == 42
    assert require_json_object(receipts[1]["usage"], "usage")["prompt_tokens"] == 12


async def test_sdk_default_retries_do_not_replay_uncertain_post(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with AsyncOpenAI(
        api_key="managed", base_url=url, http_client=DefaultAsyncHttpx2Client(trust_env=False),
    ) as client:
        with pytest.raises(InternalServerError) as failure:
            _ = await client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "timeout"}],
            )
    assert sends == ["Bearer provider-key"]
    assert len(receipts) == 1 and receipts[0]["outcome"] == "unknown"
    assert failure.value.request_id == receipts[0]["operation_id"]
    assert failure.value.response.headers["x-should-retry"] == "false"
    async with httpx2.AsyncClient(trust_env=False) as probe:
        response = await probe.get(f"{url.removesuffix('/v1')}/metrics")
    assert response.status_code == 200
    samples = response.text.splitlines()
    assert "router_upstream_attempts_total 1" in samples
    assert "router_unknown_outcomes_total 1" in samples
    assert "router_active_operations 0" in samples
    assert "router_admission_seconds_count 1" in samples
    assert "router_upstream_headers_seconds_count 1" in samples
    assert "provider-key" not in response.text and "test/chat" not in response.text
    assert failure.value.request_id and failure.value.request_id not in response.text


async def test_partial_tool_stream_does_not_report_success(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "managed") as client:
        async with await client.chat.completions.create(
            model="test/chat", messages=[{"role": "user", "content": "partial-tool"}], stream=True,
            extra_body={"fallback_models": ["test/backup"]},
        ) as stream:
            first = await anext(stream)
            assert first.choices[0].delta.tool_calls
            with pytest.raises(APIError, match="Stream interrupted"):
                _ = await anext(stream)
    assert sends == ["Bearer provider-key"]
    assert len(receipts) == 1 and receipts[0]["outcome"] == "unknown"


async def test_missing_output_counter_is_not_zero(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "managed") as client:
        result = await client.chat.completions.create(
            model="test/chat", messages=[{"role": "user", "content": "partial-usage"}],
        )
    assert result.choices[0].message.content == "ok"
    assert sends == ["Bearer provider-key"]
    assert len(receipts) == 1 and receipts[0]["outcome"] == "unknown"
    usage = require_json_object(receipts[0]["usage"], "usage")
    assert usage["prompt_tokens"] == 100 and usage["completion_tokens"] is None


async def test_sdk_audio_uses_selected_payer_and_does_not_invent_usage(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "personal") as client:
        result = await client.audio.transcriptions.create(
            model="test/asr", language="ru", prompt="example audio",
            file=("private.wav", WAV, "audio/wav"),
        )
        assert result.text == "Привет"
        with pytest.raises(BadRequestError):
            _ = await client.audio.transcriptions.create(
                model="test/asr", file=("private.wav", b"", "audio/wav"),
            )
        with pytest.raises(BadRequestError):
            _ = await client.audio.transcriptions.create(
                model="test/asr", file=("private.wav", WAV, "audio/wav"),
                extra_body={"cost_origin": "platform"},
            )
    async with sdk(url, "managed") as client:
        audio = await client.audio.speech.create(
            model="test/tts", input="Привет", voice="alloy", response_format="wav",
        )
        assert audio.content == b"RIFFtestWAVE"
        with pytest.raises(InternalServerError):
            _ = await client.audio.speech.create(
                model="test/tts", input="Привет", voice="invalid", response_format="wav",
            )
    assert sends == ["Bearer client-key", "Bearer provider-key", "Bearer provider-key"]
    assert len(receipts) == 3
    assert all(item["outcome"] == "unknown" and item["usage"] is None for item in receipts)


async def test_sdk_edit_rebuilds_form_without_client_filenames(
    router_url: Router,
) -> None:
    url, sends, receipts = router_url
    async with sdk(url, "personal") as client:
        with pytest.raises(BadRequestError):
            _ = await client.images.edit(
                model="test/image", image=("private.wav", WAV, "audio/wav"), prompt="wrong format",
            )
        result = await client.images.edit(
            model="test/image", prompt="private task", n=1,
            image=("private.png", PNG, "image/png"),
            mask=("private-mask.png", PNG, "image/png"),
        )
        assert result.data and result.data[0].b64_json == "dGVzdA=="
    assert sends == ["Bearer client-key"]
    assert len(receipts) == 1 and receipts[0]["outcome"] == "completed"


@pytest.mark.parametrize("key", ["wrong-ack", "negative-ack"])
@pytest.mark.parametrize("stream", [True, False])
async def test_unconfirmed_finish_does_not_trigger_second_inference(
    router_url: Router, key: str, stream: bool
) -> None:
    url, sends, receipts = router_url
    async with AsyncOpenAI(api_key=key, base_url=url, http_client=DefaultAsyncHttpx2Client(trust_env=False)) as client:
        if stream:
            chunks = await client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "example"}], stream=True
            )
            with pytest.raises(APIError, match="Stream interrupted"):
                _ = [chunk async for chunk in chunks]
        else:
            with pytest.raises(InternalServerError) as failure:
                _ = await client.chat.completions.create(
                    model="test/chat", messages=[{"role": "user", "content": "example"}]
                )
            assert failure.value.status_code == 502
            assert failure.value.response.headers["x-should-retry"] == "false"
            assert failure.value.response.headers["x-request-id"] == receipts[0]["operation_id"]
    assert sends == ["Bearer client-key"] and len(receipts) == 1


@pytest.mark.parametrize("count", [2, 16, 17])
async def test_sdk_edit_reference_images(router_url: Router, count: int) -> None:
    url, sends, receipts = router_url
    images = [("private.png", PNG, "image/png")] + [
        (f"private-{i}.png", REFERENCE_PNG, "image/png") for i in range(count - 1)
    ]
    async with sdk(url, "managed") as client:
        edit = client.images.edit(model="test/image", prompt="private task", n=1, image=images,
                                  mask=("private-mask.png", PNG, "image/png"))
        if count > 16:
            with pytest.raises(BadRequestError):
                _ = await edit
            assert not sends and not receipts
        else:
            result = await edit
            assert result.data and len(result.data) == 1
            assert sends == ["Bearer provider-key"] and len(receipts) == 1


@pytest.mark.parametrize("quality, outcome", [("high", "completed"), ("medium", "unknown")])
async def test_openrouter_image_cost_without_token_counts(router_url: Router, quality: str, outcome: str) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.post("images/generations", headers={"Authorization": "Bearer managed-openrouter"}, json={
            "model": "test/image", "prompt": "landscape", "n": 2, "size": "1024x1024",
            "quality": quality, "response_format": "b64_json",
        })
    assert response.status_code == 200
    assert response.json()["data"] == [{"b64_json": "YQ=="}, {"b64_json": "Yg=="}]
    assert sends == ["Bearer provider-key"]
    assert len(receipts) == 1 and receipts[0]["outcome"] == outcome
    assert receipts[0]["usage"] == ({"cost": 0.0123} if outcome == "completed" else None)

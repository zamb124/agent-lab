"""Integrity, request isolation and scheduling for a local chat placement."""

import asyncio
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from fastapi import Response
from huggingface_hub.errors import LocalEntryNotFoundError
from pydantic import ValidationError

from apps.inference import artifacts
from apps.inference.chat import (
    ChatContextExceeded,
    LocalChatEngine,
    chat_request,
    check_chat_budget,
)
from apps.inference.inference_http_schemas import V1ModelsResponseBody
from apps.inference.openai_server_contracts import build_inference_v1_models_response
from apps.inference.scheduler import DeviceStream, Scheduler
from core.ai.model_limits import ModelTokenLimits
from core.config.models import InferenceChatModelEntry, InferenceInfraConfig
from core.models.inference_model import (
    InferenceModel,
    build_inference_entry,
    inference_entry_params,
)
from core.types import JsonObject

pytestmark = pytest.mark.inference_cpu


@pytest.fixture
def entry() -> InferenceChatModelEntry:
    return InferenceChatModelEntry(
        api_model_id="test/chat", hf_model_id="test/model", filename="chat.gguf", revision="a" * 40,
        sha256=hashlib.sha256(b"GGUF").hexdigest(), size_bytes=4, context_length=12288, max_tokens=1024,
    )


def test_local_catalog_publishes_actual_placement_limits(entry: InferenceChatModelEntry) -> None:
    model = entry.model_copy(update={"context_length": 6144, "max_tokens": 768})
    response = build_inference_v1_models_response(
        chat_entries=[model], embedding_entries=[], rerank_entries=[], stt_model_ids=[], tts_model_ids=[],
        vad_model_ids=[], created=0, max_length=512,
    )
    row, = response.data
    assert ModelTokenLimits.from_catalog(row.model_dump(mode="json")) == ModelTokenLimits(6144, None, 768)


@pytest.mark.parametrize(("window", "output"), [
    (None, 128), (8192, None), (0, 256), (2047, 64), (4096, 31), (2048, 2048), (4096, 4097),
    (True, 64), (8192, False), ("4096", 512), (8192, 512.1), (2**31, 128),
])
def test_local_chat_has_no_invented_token_limits(
    entry: InferenceChatModelEntry, window: object, output: object,
) -> None:
    data = entry.model_dump(exclude={"context_length", "max_tokens"})
    if window is not None:
        data["context_length"] = window
    if output is not None:
        data["max_tokens"] = output
    with pytest.raises(ValidationError):
        _ = InferenceChatModelEntry.model_validate(data)


@pytest.mark.parametrize(("window", "output"), [(2048, 32), (12288, 1024), (131072, 16384)])
def test_custom_placement_limits_round_trip_through_registry_and_wire(
    entry: InferenceChatModelEntry, window: int, output: int,
) -> None:
    from core.ai.free_pool import LocalChat

    params = {**inference_entry_params(entry), "context_length": window, "max_tokens": output}
    selected = build_inference_entry(kind="chat", api_model_id=entry.api_model_id, hf_model_id=entry.hf_model_id, params=params)
    assert isinstance(selected, InferenceChatModelEntry)
    assert inference_entry_params(selected) == params
    record = LocalChat(selected, "generation").record()
    assert (record.context_length, record.max_tokens) == (window, output)
    request: JsonObject = {"messages": [{"role": "user", "content": "ok"}], "max_tokens": output}
    assert chat_request(selected, request)["max_tokens"] == output
    with pytest.raises(ValueError, match="output limit"):
        _ = chat_request(selected, {**request, "max_tokens": output + 1})


@pytest.mark.usefixtures("setup_database_before_tests")
@pytest.mark.parametrize("missing", ["context_length", "max_tokens"])
async def test_ready_flag_without_placement_limits_never_grants_auto(
    entry: InferenceChatModelEntry, missing: str,
) -> None:
    from core.ai.free_pool import local_chat
    from core.config.models import PlatformFreePoolConfig

    name = f"test/{uuid4().hex}"
    params = inference_entry_params(entry)
    _ = params.pop(missing)
    row = InferenceModel(
        model_id=uuid4().hex, api_model_id=name, kind="chat", hf_model_id=entry.hf_model_id,
        params=params, status="ready", generation=uuid4().hex, ready_until=InferenceModel.deadline(),
        artifact_revision=entry.revision, artifact_digest=entry.sha256,
    )
    pool = PlatformFreePoolConfig(local_fallback=name)
    assert await InferenceModel.set(row)
    try:
        assert row.routable
        assert await local_chat(pool) is None
        row.params = inference_entry_params(entry)
        assert await InferenceModel.set(row)
        placement = await local_chat(pool)
        assert placement is not None
        assert placement.record().context_length == entry.context_length
    finally:
        _ = await row.delete()


def test_gguf_integrity(entry: InferenceChatModelEntry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / entry.filename
    row = InferenceModel(
        model_id=uuid4().hex, api_model_id=entry.api_model_id, kind="chat", hf_model_id=entry.hf_model_id,
        params=inference_entry_params(entry),
    )
    cfg = InferenceInfraConfig(accelerator="cpu")

    def offline(model: InferenceChatModelEntry) -> Path:
        assert model == entry
        if not path.exists():
            raise LocalEntryNotFoundError("missing")
        return path

    monkeypatch.setattr(artifacts, "HF_HUB_OFFLINE", True)
    monkeypatch.setattr(artifacts, "gguf_file", offline)
    with pytest.raises(LocalEntryNotFoundError):
        _ = artifacts.install_snapshot(row, cfg)
    _ = path.write_bytes(b"GGUF")
    assert artifacts.install_snapshot(row, cfg) == (entry.revision, entry.sha256)
    _ = path.write_bytes(b"GG")
    with pytest.raises(ValueError, match="size"):
        _ = artifacts.install_snapshot(row, cfg)
    _ = path.write_bytes(b"gguf")
    with pytest.raises(ValueError, match="checksum"):
        _ = artifacts.install_snapshot(row, cfg)


def test_native_options_are_private(entry: InferenceChatModelEntry) -> None:
    payload: JsonObject = {
        "model": "other", "messages": [{"role": "user", "content": "Привет"}],
        "stream": True, "cache_prompt": True, "chat_template": "other", "n_predict": 9000,
    }
    body = chat_request(entry, payload)
    assert body["model"] == entry.api_model_id and body["max_tokens"] == 256
    assert body["cache_prompt"] is False and "chat_template" not in body and "n_predict" not in body
    assert body["stream_options"] == {"include_usage": True}
    for invalid in (False, 0, -1, 1025):
        with pytest.raises(ValueError, match="limit"):
            _ = chat_request(entry, {**payload, "max_tokens": invalid})
    with pytest.raises(ValueError, match="text"):
        _ = chat_request(entry, {"messages": [{"role": "user", "content": [{"type": "image_url"}]}]})


def test_server_template_and_generation_reserve(entry: InferenceChatModelEntry) -> None:
    body = chat_request(entry, {
        "messages": [{"role": "user", "content": "Какие файлы?"}],
        "tools": [{"type": "function", "function": {"name": "list_dir"}}], "max_tokens": 64,
    })

    def server(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/apply-template":
            assert json.loads(request.content) == body
            return httpx2.Response(200, json={"prompt": "rendered with list_dir"})
        assert request.url.path == "/tokenize"
        assert json.loads(request.content) == {
            "content": "rendered with list_dir", "add_special": True, "parse_special": True,
        }
        return httpx2.Response(200, json={"tokens": list(range(36))})

    with httpx2.Client(transport=httpx2.MockTransport(server), base_url="http://llama", trust_env=False) as client:
        check_chat_budget(client, body, 100)
        with pytest.raises(ChatContextExceeded, match="context length"):
            check_chat_budget(client, body, 99)


def test_native_budget_rejection_is_observable_and_never_issues_generation(
    entry: InferenceChatModelEntry, monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths: list[str] = []

    def server(request: httpx2.Request) -> httpx2.Response:
        paths.append(request.url.path)
        if request.url.path == "/apply-template":
            return httpx2.Response(200, json={"prompt": "private text"})
        assert request.url.path == "/tokenize"
        return httpx2.Response(200, json={"tokens": [1] * (entry.context_length - entry.max_tokens + 1)})

    engine = object.__new__(LocalChatEngine)
    engine.entry = entry

    def alive(_: LocalChatEngine) -> bool:
        return True

    monkeypatch.setattr(LocalChatEngine, "alive", property(alive))
    with httpx2.Client(transport=httpx2.MockTransport(server), base_url="http://llama", trust_env=False) as client:
        engine.client = client
        response = engine.complete({
            "messages": [{"role": "user", "content": "private text"}], "max_tokens": entry.max_tokens,
        })
    assert response.status_code == 422
    assert json.loads(bytes(response.body)) == {"error": {"code": "context_length_exceeded"}}
    assert paths == ["/apply-template", "/tokenize"]


def test_strict_schema_preserves_open_attributes(entry: InferenceChatModelEntry) -> None:
    attrs: JsonObject = {"type": "object", "additionalProperties": {"type": "string"}}
    item: JsonObject = {"type": "object", "properties": {"attributes": attrs}, "additionalProperties": True}
    fmt: JsonObject = {"type": "json_schema", "json_schema": {"strict": True, "schema": {"items": item}}}
    body = chat_request(entry, {"messages": [{"role": "user", "content": "Extract"}], "response_format": fmt})
    assert body["max_tokens"] == entry.max_tokens
    assert body["response_format"] == {"type": "json_schema", "json_schema": {
        "strict": True, "schema": {"items": {**item, "additionalProperties": False}},
    }}
    assert item["additionalProperties"] is True


async def test_device_lease_follows_stream() -> None:
    queue = Scheduler(2, 10)
    worker = asyncio.create_task(queue.serve())
    closed: list[bool] = []
    stream = DeviceStream(iter([b"data"]), lambda: closed.append(True))
    try:
        assert await queue.submit("tenant", 1, lambda: stream) is stream
        barrier = asyncio.create_task(queue.drain(Response))
        await asyncio.sleep(0)
        assert not barrier.done() and not closed
        stream.finished.set()
        await asyncio.wait_for(barrier, 2)
        assert closed == [True]
    finally:
        stream.finished.set()
        queue.close()
        await worker


def test_warmup_needs_complete_schema(entry: InferenceChatModelEntry) -> None:
    from apps.inference.model_ops import _check_probe

    row = InferenceModel(
        model_id=uuid4().hex, api_model_id=entry.api_model_id, kind="chat", hf_model_id=entry.hf_model_id,
        params=inference_entry_params(entry),
    )

    def result(content: str, finish: str = "stop") -> httpx2.Response:
        return httpx2.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": finish}]})

    valid = '{"status":"ready"}'
    _check_probe(row, result(valid))
    for reply in (result(valid, "length"), result('{"status":"loading"}'), result("")):
        with pytest.raises(ValueError):
            _check_probe(row, reply)


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.timeout(540)
async def test_local_chat_snapshot(live_chat_model: InferenceModel) -> None:
    """The placement is published only after the actual GGUF passes its JSON generation probe."""
    from core.ai.inference import invoke

    catalog = await invoke("models", {"model": "catalog"}, timeout=10, purpose="discovery")
    assert catalog.status_code == 200
    models = V1ModelsResponseBody.model_validate(catalog.json())
    row, = [model for model in models.data if model.id == live_chat_model.api_model_id]
    entry = live_chat_model.to_entry()
    assert isinstance(entry, InferenceChatModelEntry)
    assert live_chat_model.artifact_digest == entry.sha256
    assert ModelTokenLimits.from_catalog(row.model_dump(mode="json")) == ModelTokenLimits(
        entry.context_length, None, entry.max_tokens,
    )


def test_parallel_windows_are_per_slot_and_capacity_is_verified(entry: InferenceChatModelEntry) -> None:
    from apps.inference.chat import chat_capacity, verify_chat_capacity
    from apps.inference.scheduler import Overloaded

    original = entry.model_dump()
    assert "parallel_slots" not in inference_entry_params(entry)
    for count in (0, 9, True, "2", 1.5):
        with pytest.raises(ValidationError):
            InferenceChatModelEntry.model_validate({**original, "parallel_slots": count})
    for key in ("host_mib", "gpu_mib"):
        with pytest.raises(ValidationError, match="explicit peak"):
            InferenceChatModelEntry.model_validate({**entry.model_dump(exclude={key}), "parallel_slots": 2})
    for count in (1, 2, 4, 8):
        placement = InferenceChatModelEntry.model_validate({**original, "parallel_slots": count})
        command = chat_capacity(placement)
        assert command[command.index("--parallel") + 1] == str(count)
        assert int(command[command.index("--ctx-size") + 1]) == count * entry.context_length
        props = {"total_slots": count, "default_generation_settings": {"n_ctx": entry.context_length}}
        verify_chat_capacity(placement, props)
        for override in (
            {"total_slots": None}, {"total_slots": count + 1}, {"total_slots": True},
            {"default_generation_settings": {"n_ctx": entry.context_length - 1}},
            {"default_generation_settings": {}},
        ):
            with pytest.raises(Overloaded):
                verify_chat_capacity(placement, {**props, **override})

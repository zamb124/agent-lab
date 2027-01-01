"""RAG execution at the admitted boundary. Full HTTP exchange lives in tests/router."""

from time import time
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from pydantic import SecretStr

from apps.inference.scheduler import Overloaded
from core.ai.inference_contracts import Intent, Method, Permit, Purpose
from core.ai.retrieval_contracts import OpenAIEmbeddingsResponseBody
from core.config.models import InferenceInfraConfig, InferenceTextModelEntry
from core.types import parse_json_object
from core.websocket import WsCommandError
from tests.fixtures.test_database_env import TEST_PERMIT_PUBLIC, TEST_WARMUP_PRIVATE

if TYPE_CHECKING:
    from apps.inference.runtime import Runtime

pytestmark = pytest.mark.inference_cpu


def permit(model: str, method: Method, revision: str = "one", purpose: Purpose = "warmup") -> Permit:
    expires = int(time()) + 10
    return Permit(
        audience="inference.execute", exp=expires, generation=revision, revision=revision,
        intent=Intent(
            exp=expires, audience="router.inference", method=method, model=model,
            digest="0" * 64, company="test", principal="test", purpose=purpose, attempt=uuid4().hex,
        ),
    )


@pytest.fixture
def runtime() -> Runtime:
    from apps.inference.runtime import Runtime

    return Runtime(InferenceInfraConfig(backend="placeholder", accelerator="cpu", max_passages=2), permit_public_key=TEST_PERMIT_PUBLIC, warmup_key=SecretStr(TEST_WARMUP_PRIVATE), replica_token=SecretStr(""))


def test_same_artifact_aliases_share_residency_and_drain_independently(runtime: Runtime) -> None:
    for name, revision in [("first", "one"), ("alias", "one"), ("second", "two")]:
        entry = InferenceTextModelEntry(hf_model_id="test/model", api_model_id=name, dimension=32)
        grant = permit(name, "embeddings", revision)
        runtime.consume(grant)
        with pytest.raises(ValueError, match="repeated"):
            runtime.consume(grant)
        response = runtime.execute(grant, entry, {"model": name, "input": ["a", "b", "a"]}, b"")
        data = OpenAIEmbeddingsResponseBody.model_validate_json(bytes(response.body)).data
        assert len(data) == 3
        assert [item.index for item in data] == [0, 1, 2]
        assert data[0].embedding == data[2].embedding
        assert len(data[1].embedding) == 32
    assert len(runtime.residents) == 2
    runtime.drop("first")
    assert len(runtime.residents) == 2
    runtime.drop("alias")
    assert len(runtime.residents) == 1
    runtime.drop("second")
    assert not runtime.residents


def test_cold_route_and_model_mismatch_rejected(runtime: Runtime) -> None:
    entry = InferenceTextModelEntry(hf_model_id="test/model", api_model_id="first", dimension=32)
    with pytest.raises(Overloaded):
        runtime.execute(permit("first", "embeddings", purpose="execute"), entry, {"model": "first", "input": "x"}, b"")
    with pytest.raises(ValueError):
        runtime.execute(permit("first", "embeddings"), entry, {"model": "second", "input": "x"}, b"")
    assert not runtime.residents


def test_rerank_order_and_limits(runtime: Runtime) -> None:
    entry = InferenceTextModelEntry(hf_model_id="test/model", api_model_id="test")
    result = runtime.execute(permit("test", "rerank"), entry,
                             {"model": "test", "query": "a", "passages": ["a", "b"]}, b"")
    assert parse_json_object(bytes(result.body)) == {"scores": [1, 0]}
    with pytest.raises(WsCommandError):
        runtime.execute(permit("test", "rerank"), entry,
                        {"model": "test", "query": "a", "passages": ["a", "b", "c"]}, b"")


def test_qwen_last_position_matches_full_projection() -> None:
    import torch
    from transformers import Qwen3Config, Qwen3ForCausalLM

    cfg = Qwen3Config(
        vocab_size=96, hidden_size=32, intermediate_size=64, num_hidden_layers=1,
        num_attention_heads=4, num_key_value_heads=2, head_dim=8, pad_token_id=0,
    )
    model = Qwen3ForCausalLM(cfg).eval()
    batch = torch.tensor([[0, 0, 5, 6], [1, 2, 3, 4]])
    mask = batch.ne(0)
    with torch.inference_mode():
        full = model(batch, attention_mask=mask, use_cache=False).logits
        last = model(batch, attention_mask=mask, use_cache=False, logits_to_keep=1).logits
    assert last.shape == (2, 1, 96)
    torch.testing.assert_close(last[:, -1], full[:, -1])


async def test_backlog_batches_only_compatible_embeddings_and_splits_indices(runtime: Runtime, monkeypatch):
    import asyncio

    from apps.inference.embedding.engines import LocalEmbeddingEngine

    entry = InferenceTextModelEntry(hf_model_id="test/model", api_model_id="a", dimension=24)
    runtime.execute(permit("a", "embeddings"), entry, {"model": "a", "input": "warm"}, b"")
    calls = []
    original = LocalEmbeddingEngine.embed

    def count(engine, model, inputs):
        calls.append(inputs)
        return original(engine, model, inputs)

    monkeypatch.setattr(LocalEmbeddingEngine, "embed", count)
    jobs = []
    for texts, principal in [(["one", "two"], "A"), (["two"], "A"), (["three"], "B")]:
        grant = permit("a", "embeddings", purpose="execute")
        grant = grant.model_copy(update={"intent": grant.intent.model_copy(update={"company": principal, "units": len(texts)})})
        jobs.append(asyncio.create_task(runtime.submit(grant, entry, {"model": "a", "input": texts}, b"")))
    await asyncio.sleep(0)
    async with runtime.serving():
        replies = [OpenAIEmbeddingsResponseBody.model_validate_json(bytes(r.body)) for r in await asyncio.gather(*jobs)]
        assert [reply.usage and reply.usage["prompt_tokens"] for reply in replies] == [2, 1, 1]
        first, second, third = [reply.data for reply in replies]
        assert calls == [["one", "two", "two"], ["three"]]
        assert [item.index for item in first] == [0, 1]
        assert second[0].index == third[0].index == 0
        assert first[1].embedding == second[0].embedding != third[0].embedding
    assert not runtime.profiles and not runtime.residents


async def test_too_long_request_is_isolated_in_a_shared_batch(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from apps.inference.embedding.engines import LocalEmbeddingEngine
    from apps.inference.shared import InputTooLong

    entry = InferenceTextModelEntry(hf_model_id="test/model", api_model_id="a", dimension=24)
    runtime.execute(permit("a", "embeddings"), entry, {"model": "a", "input": "warm"}, b"")
    sent: list[list[str]] = []
    encoded: list[list[str]] = []
    original = LocalEmbeddingEngine.embed

    def bounded(engine: LocalEmbeddingEngine, model: str, inputs: list[str]) -> OpenAIEmbeddingsResponseBody:
        sent.append(inputs)
        if "oversized" in inputs:
            raise InputTooLong({inputs.index("oversized")})
        encoded.append(inputs)
        return original(engine, model, inputs)

    monkeypatch.setattr(LocalEmbeddingEngine, "embed", bounded)
    jobs = []
    for texts in [["first"], ["valid", "oversized"], ["last"]]:
        grant = permit("a", "embeddings", purpose="execute")
        grant = grant.model_copy(update={"intent": grant.intent.model_copy(update={"units": len(texts)})})
        jobs.append(asyncio.create_task(runtime.submit(grant, entry, {"model": "a", "input": texts}, b"")))
    await asyncio.sleep(0)
    async with runtime.serving():
        first, bad, last = await asyncio.gather(*jobs)
        assert first.status_code == last.status_code == 200
        assert bad.status_code == 422 and not bad.body
        assert sent == [["first", "valid", "oversized", "last"], ["first", "last"]]
        assert encoded == [["first", "last"]]
        for response in first, last:
            body = OpenAIEmbeddingsResponseBody.model_validate_json(bytes(response.body))
            assert body.usage == {"prompt_tokens": 1, "total_tokens": 1}
            assert len(body.data) == 1 and body.data[0].index == 0
    assert not runtime.profiles and not runtime.residents

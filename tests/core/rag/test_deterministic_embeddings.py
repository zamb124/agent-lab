"""Режим тестов сохраняет допуск Router и его границу ошибок."""

import math

import pytest

from core.config import get_settings
from core.context import get_context, reset_context, set_context
from core.errors.boundary import PlatformUnavailableError
from core.models.context_models import Context
from core.models.identity_models import User


async def test_pgvector_reaches_inference_via_router(rag_provider_pgvector, monkeypatch, unused_tcp_port):
    client = rag_provider_pgvector.embedding_client
    vectors = await client.generate_embeddings(["Paris", "Rome", "Paris"])
    assert len(vectors) == 3 and vectors[0] == vectors[2] and vectors[0] != vectors[1]
    assert all(len(v) == 1024 and math.isclose(math.hypot(*v), 1, abs_tol=1e-5) for v in vectors)
    monkeypatch.setattr(get_settings().server, "router_service_url", f"http://127.0.0.1:{unused_tcp_port}")
    with pytest.raises(PlatformUnavailableError, match="Embedding request failed"):
        await client.generate_embedding("Paris")


async def test_pgvector_cannot_embed_for_an_unknown_actor(rag_provider_pgvector, unique_id):
    ctx = get_context()
    assert ctx and ctx.active_company
    token = set_context(Context(
        user=User(user_id=f"missing-{unique_id}", name="Unknown"), active_company=ctx.active_company, channel="test",
    ))
    try:
        client = rag_provider_pgvector.embedding_client
        with pytest.raises(PlatformUnavailableError, match="returned status 403") as denied:
            await client.generate_embedding("Paris")
        assert denied.value.error_code == "embedding_request_failed"
        assert denied.value.error_params == {"model": client.model, "status": 403}
    finally:
        reset_context(token)

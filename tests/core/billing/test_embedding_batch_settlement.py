"""Каждый подтверждённый HTTP-пакет имеет собственный расчёт."""

import pytest
from fastapi import FastAPI, Request

from core.ai.embedding_client import AIEmbeddingClient
from core.ai.models import ResolvedAIModel
from core.ai.providers import AICapability
from core.ai.runtime import create_embedding_client_from_ai_model
from core.config import get_settings
from core.context import reset_context, set_context
from core.errors.boundary import PlatformUnavailableError
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.tracing import attributes as attr
from core.tracing.models import Span
from core.types import JsonObject, parse_json_object, require_json_array
from tests.fixtures.billing import make_test_billing_service
from tests.fixtures.emulators import EmulatorServer


@pytest.mark.asyncio
async def test_partial_batch_only_settles_confirmed_inputs(
    emulator_server: EmulatorServer, unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = FastAPI()
    requests: list[list[str]] = []

    @app.post("/internal/inference/v1/embeddings")
    async def embeddings(request: Request) -> JsonObject:
        items = require_json_array(parse_json_object(await request.body())["input"])
        batch: list[str] = []
        for item in items:
            assert isinstance(item, str)
            batch.append(item)
        requests.append(batch)
        if len(requests) > 1:
            return {"data": []}
        return {"data": [{"index": i, "embedding": [1, 2]} for i in range(len(requests[0]))]}

    company = Company(company_id=f"embed_{unique_id}", name="Embeddings")
    user = User(user_id=f"user_{unique_id}", name="User", active_company_id=company.company_id)
    token = set_context(Context(user=user, active_company=company, channel="test"))
    batch_size = AIEmbeddingClient.BATCH_SIZE
    texts = [str(i) for i in range(batch_size * 2 + 1)]
    try:
        with emulator_server.serve(app) as base_url:
            monkeypatch.setattr(get_settings().server, "router_turns_url", base_url)
            client = create_embedding_client_from_ai_model(
                ResolvedAIModel(
                    capability=AICapability.EMBEDDING,
                    provider="custom_openai_compatible",
                    model="test",
                    cost_origin="company",
                    api_key="fixture-only",
                    base_url=base_url,
                    dimension=2,
                ),
                billing_service=make_test_billing_service(balance_enforcement_enabled=True),
            )
            with pytest.raises(PlatformUnavailableError) as rejected:
                _ = await client.generate_embeddings(texts)
            assert rejected.value.error_code == "embedding_invalid_response"
            assert rejected.value.error_params == {"model": "test"}
            assert isinstance(rejected.value.__cause__, ValueError)
    finally:
        reset_context(token)
    assert requests == [texts[:batch_size], texts[batch_size:-1]]
    rows = await Span.objects.filter(
        company_id=company.company_id, operation_name="rag.embed.batch"
    ).order_by("start_time").all()
    assert [row.status for row in rows] == ["OK", "ERROR"]
    assert rows[0].billing_quantity_or_default() == client.count_tokens(texts[:batch_size])
    assert rows[0].billing_cost_origin_or_default() == "company"
    assert not rows[0].attributes.get(attr.ATTR_BILLING_PENDING_SETTLEMENT)
    assert attr.ATTR_BILLING_PENDING_SETTLEMENT not in rows[1].attributes

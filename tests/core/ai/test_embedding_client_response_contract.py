"""Контракт ответа OpenAI-compatible embeddings для AIEmbeddingClient."""

import pytest
from fastapi import FastAPI, Request
from pydantic import ValidationError

from core.ai.embedding_client import EmbeddingResponsePayload
from core.ai.models import ResolvedAIModel
from core.ai.providers import AICapability
from core.ai.runtime import create_embedding_client_from_ai_model
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject
from tests.fixtures.billing import make_test_billing_service
from tests.fixtures.emulators import EmulatorServer


def test_embedding_response_payload_accepts_openai_compatible_fields() -> None:
    payload = EmbeddingResponsePayload.model_validate(
        {
            "object": "list",
            "model": "qwen/qwen3-embedding-0.6b",
            "data": [
                {
                    "object": "embedding",
                    "embedding": [0.1, 0.2, 0.3],
                    "index": 0,
                }
            ],
            "usage": {"prompt_tokens": 0, "total_tokens": 0},
        }
    )

    assert payload.data[0].embedding == [0.1, 0.2, 0.3]


@pytest.mark.parametrize(
    ("indices", "sizes"),
    [
        ([0], [2]),
        ([0, 0], [2, 2]),
        ([0, 2], [2, 2]),
        ([0, 1], [2, 1]),
    ],
)
def test_embedding_batch_rejects_invalid_mapping(indices: list[int], sizes: list[int]) -> None:
    payload = EmbeddingResponsePayload.model_validate({
        "data": [
            {"index": index, "embedding": [0.1] * size}
            for index, size in zip(indices, sizes, strict=True)
        ]
    })
    with pytest.raises(ValueError, match="Embedding response"):
        payload.ordered_vectors(2)


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), float("-inf")])
def test_embeddings_require_finite_values(invalid: float) -> None:
    with pytest.raises(ValidationError):
        EmbeddingResponsePayload.model_validate({"data": [{"index": 0, "embedding": [invalid]}]})


def test_company_embedding_never_substitutes_a_platform_key() -> None:
    with pytest.raises(ValueError, match="own API key"):
        create_embedding_client_from_ai_model(
            ResolvedAIModel(
                capability=AICapability.EMBEDDING,
                model="test",
                provider="openrouter",
                cost_origin="company",
                base_url="https://provider.example.test/v1",
            ),
            billing_service=make_test_billing_service(),
        )


@pytest.mark.parametrize(
    ("provider", "authorization"),
    [("custom_openai_compatible", "Bearer company-key"), ("yandex", "Api-Key company-key")],
)
async def test_company_embeddings_use_customer_credentials_and_input_order(
    emulator_server: EmulatorServer, provider: str, authorization: str,
) -> None:
    app = FastAPI()
    calls: list[str] = []

    @app.post("/embeddings")
    async def embeddings(request: Request) -> JsonObject:
        calls.append(request.headers["authorization"])
        return {"data": [{"index": 1, "embedding": [3, 4]}, {"index": 0, "embedding": [1, 2]}]}

    company = Company(company_id="embedding-test", name="Embeddings")
    user = User(user_id="embedding-user", name="User", active_company_id=company.company_id)
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        with emulator_server.serve(app) as base_url:
            client = create_embedding_client_from_ai_model(
                ResolvedAIModel(
                    capability=AICapability.EMBEDDING,
                    provider=provider,
                    model="test",
                    cost_origin="company",
                    api_key="company-key",
                    base_url=base_url,
                    dimension=2,
                ),
                billing_service=make_test_billing_service(balance_enforcement_enabled=True),
            )
            assert await client.generate_embeddings(["first", "second"]) == [[1, 2], [3, 4]]
            assert calls == [authorization]
    finally:
        reset_context(token)

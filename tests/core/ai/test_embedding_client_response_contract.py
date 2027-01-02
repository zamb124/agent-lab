"""Контракт ответа OpenAI-compatible embeddings для AIEmbeddingClient."""

import pytest
from fastapi import FastAPI, Request
from pydantic import ValidationError

from core.ai.models import ResolvedAIModel
from core.ai.providers import AICapability
from core.ai.retrieval_contracts import EmbeddingResponsePayload
from core.ai.runtime import create_embedding_client_from_ai_model
from core.config import get_settings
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
        _ = payload.ordered_vectors(2)


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), float("-inf"), True, "0.25"])
def test_embeddings_require_finite_values(invalid: object) -> None:
    with pytest.raises(ValidationError):
        _ = EmbeddingResponsePayload.model_validate({"data": [{"index": 0, "embedding": [invalid]}]})


@pytest.mark.parametrize("provider", ["custom_openai_compatible", "openai"])
async def test_company_embeddings_sign_owner_and_preserve_input_order(
    emulator_server: EmulatorServer, provider: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from linnex_native import inference_digest

    from core.ai.inference_contracts import Intent
    from core.capabilities.tokens import verify_execution_claims

    app = FastAPI()
    calls: list[str] = []

    @app.post("/internal/inference/v1/embeddings")
    async def embeddings(request: Request) -> JsonObject:
        intent = verify_execution_claims(request.headers["authorization"].removeprefix("Bearer "), Intent)
        assert intent.byok and intent.company == "embedding-test"
        assert intent.digest == inference_digest("application/json", await request.body())
        calls.append(intent.provider)
        return {"data": [{"index": 1, "embedding": [3, 4]}, {"index": 0, "embedding": [1, 2]}]}

    company = Company(company_id="embedding-test", name="Embeddings")
    user = User(user_id="embedding-user", name="User", active_company_id=company.company_id)
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        with emulator_server.serve(app) as base_url:
            monkeypatch.setattr(get_settings().server, "router_turns_url", base_url)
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
            assert calls == [provider] and "company-key" not in vars(client).values()
    finally:
        reset_context(token)

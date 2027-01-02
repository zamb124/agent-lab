"""Rerank through the signed HTTP gateway with one provider response per test."""

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from linnex_native import inference_digest

import core.tracing.attributes as trace_attributes
from core.ai.inference_contracts import Intent
from core.ai.rerank_client import AIRerankerClientError
from core.ai.runtime import rerank_scores
from core.capabilities.tokens import verify_execution_claims
from core.config import get_settings
from core.context import reset_context, set_context
from core.models.billing_models import UsageType
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.rag.models import RAGSearchResult
from core.tracing import setup_tracing
from core.tracing.config import TracingConfig
from core.tracing.models import Span
from core.tracing.provider import set_tracing_enabled
from core.tracing.tracer import set_tracing_service_name
from tests.fixtures.emulators import EmulatorServer


def test_platform_reranker_uses_explicit_model(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.ai.company_settings import CompanyAIProviders
    from core.ai.platform_config import require_ai_platform
    from core.ai.providers import AICapability
    from core.ai.resolver import resolve_ai_model
    from core.config.models import RerankerApiRuntimeConfig, RerankerRuntimeConfig

    rag = require_ai_platform().rag
    monkeypatch.setattr(rag, "reranker", RerankerRuntimeConfig(
        provider="openrouter", api=RerankerApiRuntimeConfig(model="vendor/rank-v2"),
    ))
    route = resolve_ai_model(AICapability.RERANK, providers=CompanyAIProviders())
    assert route and route.provider == "openrouter" and route.model == "vendor/rank-v2"
    assert route.billing_resource_name == "rerank:vendor/rank-v2"


@pytest.fixture
def rerank_gateway(
    emulator_server: EmulatorServer, monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[[Response], None]]:
    app = FastAPI()
    replies: list[Response] = []
    calls: list[str] = []

    @app.post("/internal/inference/v1/rerank")
    async def predict(request: Request) -> Response:
        intent = verify_execution_claims(request.headers["authorization"].removeprefix("Bearer "), Intent)
        calls.append(intent.attempt)
        assert intent.provider == "openrouter" and intent.model == "bge-test"
        assert intent.method == "rerank" and intent.purpose == "execute"
        assert intent.units and intent.units > 0
        assert intent.digest == inference_digest("application/json", await request.body())
        return replies.pop()

    with emulator_server.serve(app) as base_url:
        monkeypatch.setattr(get_settings().server, "router_turns_url", base_url)
        yield replies.append
    assert len(calls) == 1 and not replies


def _sample_results() -> list[RAGSearchResult]:
    return [
        RAGSearchResult(
            content="a",
            score=0.9,
            document_id="d1",
            document_name="n1",
            namespace="ns",
            chunk_id="c1",
            provenance={"channel": "semantic"},
        ),
        RAGSearchResult(
            content="b",
            score=0.1,
            document_id="d2",
            document_name="n2",
            namespace="ns",
            chunk_id="c2",
            provenance={"channel": "semantic"},
        ),
    ]


@pytest.mark.asyncio
async def test_rerank_reorders_by_scores_gateway(rerank_gateway: Callable[[Response], None]) -> None:
    """Подменённый upstream: второй пассаж ранжируется выше по ``scores``."""

    rerank_gateway(JSONResponse({"scores": [0.01, 0.99]}))

    results = [
        RAGSearchResult(
            content="noise only",
            score=0.99,
            document_id="d1",
            document_name="n1",
            namespace="ns",
            chunk_id="c1",
            provenance={"channel": "semantic"},
        ),
        RAGSearchResult(
            content="alpha beta gamma",
            score=0.01,
            document_id="d2",
            document_name="n2",
            namespace="ns",
            chunk_id="c2",
            provenance={"channel": "semantic"},
        ),
    ]
    scores = await rerank_scores(
        provider="openrouter", model="bge-test",
        query="alpha beta",
        passages=[item.content for item in results],
        timeout_seconds=30.0,
    )
    out = sorted(zip(scores, results), key=lambda item: item[0], reverse=True)
    assert {
        "len": len(out),
        "first_content": out[0][1].content,
        "scores_desc": out[0][0] > out[1][0],
    } == {
        "len": 2,
        "first_content": "alpha beta gamma",
        "scores_desc": True,
    }


@pytest.mark.asyncio
async def test_rerank_reorders_by_scores(rerank_gateway: Callable[[Response], None]) -> None:
    """Успешный ответ: порядок по убыванию scores, provenance с rerank_score."""

    rerank_gateway(JSONResponse({"scores": [0.2, 0.8]}))

    scores = await rerank_scores(
        provider="openrouter", model="bge-test",
        query="q",
        passages=[item.content for item in _sample_results()],
        timeout_seconds=5.0,
    )
    out = sorted(zip(scores, _sample_results()), key=lambda item: item[0], reverse=True)
    assert {
        "len": len(out),
        "first_content": out[0][1].content,
        "second_content": out[1][1].content,
    } == {"len": 2, "first_content": "b", "second_content": "a"}
    assert out[0][0] == pytest.approx(0.8)


@pytest.mark.asyncio
async def test_rerank_503_raises(rerank_gateway: Callable[[Response], None]) -> None:
    """503 от upstream — AIRerankerClientError с status_code 503 и телом."""

    rerank_gateway(JSONResponse({"reason": "overload"}, status_code=503))

    with pytest.raises(AIRerankerClientError) as ei:
        _ = await rerank_scores(
            provider="openrouter", model="bge-test",
            query="q",
            passages=[item.content for item in _sample_results()],
            timeout_seconds=5.0,
        )
    assert ei.value.status_code == 503
    assert ei.value.detail == {"reason": "overload"}


@pytest.mark.parametrize("invalid", [b"true", b'"0.5"', b"NaN", b"1e999", b"null"])
async def test_rerank_rejects_invalid_score_before_use(rerank_gateway: Callable[[Response], None], invalid: bytes) -> None:
    rerank_gateway(Response(b'{"scores":[0.25,' + invalid + b']}', media_type="application/json"))
    with pytest.raises(AIRerankerClientError) as error:
        _ = await rerank_scores(provider="openrouter", model="bge-test", query="q", passages=["a", "b"], timeout_seconds=5.0)
    assert error.value.status_code == 422
    assert error.value.detail == {"reason": "invalid_rerank_response"}


@pytest.mark.asyncio
async def test_rerank_scores_length_mismatch(rerank_gateway: Callable[[Response], None]) -> None:
    """Несовпадение длины scores с passages — 422."""

    rerank_gateway(JSONResponse({"scores": [0.5]}))

    with pytest.raises(AIRerankerClientError) as ei:
        _ = await rerank_scores(
            provider="openrouter", model="bge-test",
            query="q",
            passages=[item.content for item in _sample_results()],
            timeout_seconds=5.0,
        )
    assert ei.value.status_code == 422
    assert ei.value.detail == {"reason": "scores_length_mismatch", "expected": 2, "got": 1}


@pytest.mark.asyncio
@pytest.mark.usefixtures("di")
async def test_rerank_trace_does_not_duplicate_router_settlement(
    rerank_gateway: Callable[[Response], None], unique_id: str
) -> None:
    """При контексте user/company реранк записывает расход в трассировку без повторного списания."""
    setup_tracing(
        TracingConfig(
            enabled=True,
            postgres_enabled=True,
            tempo_enabled=False,
            service_name="platform-test",
        )
    )
    set_tracing_service_name("platform-test")
    set_tracing_enabled(True)

    rerank_gateway(JSONResponse({"scores": [0.1, 0.9]}))

    user_id = f"u-rerank-bill-{unique_id}"
    user = User(user_id=user_id, name="U", companies={"c1": ["admin"]}, active_company_id="c1")
    company = Company(company_id="c1", name="C")
    token = set_context(
        Context(
            user=user,
            active_company=company,
            user_companies=[company],
            channel="test",
            language=Language.RU,
        )
    )
    try:
        _ = await rerank_scores(
            provider="openrouter", model="bge-test",
            query="query text",
            passages=[item.content for item in _sample_results()],
            timeout_seconds=5.0,
        )
    finally:
        reset_context(token)

    spans = await Span.list_by_user_id_desc(user_id)
    rerank_spans = [span for span in spans if span.operation_name == "rerank.bge-test"]
    assert len(rerank_spans) == 1, [span.operation_name for span in spans]
    attributes = rerank_spans[0].attributes
    assert not attributes.get(trace_attributes.ATTR_BILLING_PENDING_SETTLEMENT)
    assert attributes[trace_attributes.ATTR_BILLING_RESOURCE_NAME] == "rerank:bge-test"
    assert attributes[trace_attributes.ATTR_BILLING_USAGE_TYPE] == UsageType.RERANK_REQUEST.value
    quantity = attributes[trace_attributes.ATTR_BILLING_QUANTITY]
    assert isinstance(quantity, int) and quantity > 0

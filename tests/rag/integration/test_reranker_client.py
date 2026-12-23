"""
Интеграция runtime rerank с ASGI POST ``/v1/rerank`` (RAG-60): без тихого fallback при ошибках.

Трафик: ``core.ai.runtime.rerank_scores`` -> ASGI-заглушка ``rerank_v1_rerank_stub``;
ответ upstream подменяется через ``Depends``.
"""


import httpx2
import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport

import core.tracing.attributes as trace_attributes
from core.ai.rerank_client import AIRerankerClientError
from core.ai.runtime import rerank_scores
from core.context import clear_context, set_context
from core.models.billing_models import UsageType
from core.models.context_models import Context, Language
from core.models.identity_models import Company, User
from core.rag.models import RAGSearchResult
from core.tracing import setup_tracing
from core.tracing.config import TracingConfig
from core.tracing.models import Span
from core.tracing.provider import set_tracing_enabled
from core.tracing.tracer import set_tracing_service_name

from .rerank_v1_rerank_stub import create_v1_rerank_stub_app, get_rerank_upstream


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


class _ASGIClientCM:
    """Контекстный менеджер ``get_httpx_client``: реальный HTTP к ASGI-приложению."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app
        self._client: httpx2.AsyncClient | None = None

    async def __aenter__(self) -> httpx2.AsyncClient:
        self._client = httpx2.AsyncClient(
            transport=ASGITransport(app=self._app),
            base_url="http://test",
        )
        return self._client

    async def __aexit__(self, *args: object) -> None:
        if self._client is not None:
            await self._client.aclose()


def _install_gateway_client(monkeypatch: pytest.MonkeyPatch, app: FastAPI) -> None:
    monkeypatch.setattr("core.ai.inference.router_root", lambda: "http://test/v1")
    monkeypatch.setattr(
        "core.ai.inference.get_httpx_client",
        lambda **kw: _ASGIClientCM(app),
    )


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
async def test_rerank_reorders_by_scores_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменённый upstream: второй пассаж ранжируется выше по ``scores``."""

    class _MockUpstream:
        async def post_predict(self, body: bytes, content_type: str) -> httpx2.Response:
            return httpx2.Response(200, json={"scores": [0.01, 0.99]})

    app = create_v1_rerank_stub_app()
    app.dependency_overrides[get_rerank_upstream] = lambda: _MockUpstream()
    _install_gateway_client(monkeypatch, app)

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
async def test_rerank_reorders_by_scores(monkeypatch: pytest.MonkeyPatch) -> None:
    """Успешный ответ: порядок по убыванию scores, provenance с rerank_score."""

    class _MockUpstream:
        async def post_predict(self, body: bytes, content_type: str) -> httpx2.Response:
            return httpx2.Response(200, json={"scores": [0.2, 0.8]})

    app = create_v1_rerank_stub_app()
    app.dependency_overrides[get_rerank_upstream] = lambda: _MockUpstream()
    _install_gateway_client(monkeypatch, app)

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
async def test_rerank_503_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """503 от upstream — AIRerankerClientError с status_code 503 и телом."""

    class _MockUpstream:
        async def post_predict(self, body: bytes, content_type: str) -> httpx2.Response:
            return httpx2.Response(503, json={"reason": "overload"})

    app = create_v1_rerank_stub_app()
    app.dependency_overrides[get_rerank_upstream] = lambda: _MockUpstream()
    _install_gateway_client(monkeypatch, app)

    with pytest.raises(AIRerankerClientError) as ei:
        await rerank_scores(
            provider="openrouter", model="bge-test",
            query="q",
            passages=[item.content for item in _sample_results()],
            timeout_seconds=5.0,
        )
    assert ei.value.status_code == 503
    assert ei.value.detail == {"reason": "overload"}


@pytest.mark.parametrize("invalid", [b"true", b'"0.5"', b"NaN", b"1e999", b"null"])
async def test_rerank_rejects_invalid_score_before_use(monkeypatch: pytest.MonkeyPatch, invalid: bytes) -> None:
    class InvalidUpstream:
        async def post_predict(self, body: bytes, content_type: str) -> httpx2.Response:
            return httpx2.Response(200, content=b'{"scores":[0.25,' + invalid + b']}')

    app = create_v1_rerank_stub_app()
    app.dependency_overrides[get_rerank_upstream] = InvalidUpstream
    _install_gateway_client(monkeypatch, app)
    with pytest.raises(AIRerankerClientError) as error:
        await rerank_scores(provider="openrouter", model="bge-test", query="q", passages=["a", "b"], timeout_seconds=5.0)
    assert error.value.status_code == 422
    assert error.value.detail == {"reason": "invalid_rerank_response"}


@pytest.mark.asyncio
async def test_rerank_scores_length_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Несовпадение длины scores с passages — 422."""

    class _MockUpstream:
        async def post_predict(self, body: bytes, content_type: str) -> httpx2.Response:
            return httpx2.Response(200, json={"scores": [0.5]})

    app = create_v1_rerank_stub_app()
    app.dependency_overrides[get_rerank_upstream] = lambda: _MockUpstream()
    _install_gateway_client(monkeypatch, app)

    with pytest.raises(AIRerankerClientError) as ei:
        await rerank_scores(
            provider="openrouter", model="bge-test",
            query="q",
            passages=[item.content for item in _sample_results()],
            timeout_seconds=5.0,
        )
    assert ei.value.status_code == 422
    assert ei.value.detail == {"reason": "scores_length_mismatch", "expected": 2, "got": 1}


@pytest.mark.asyncio
async def test_rerank_trace_does_not_duplicate_router_settlement(
    monkeypatch: pytest.MonkeyPatch, di, unique_id: str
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

    class _MockUpstream:
        async def post_predict(self, body: bytes, content_type: str) -> httpx2.Response:
            return httpx2.Response(200, json={"scores": [0.1, 0.9]})

    app = create_v1_rerank_stub_app()
    app.dependency_overrides[get_rerank_upstream] = lambda: _MockUpstream()
    _install_gateway_client(monkeypatch, app)

    user_id = f"u-rerank-bill-{unique_id}"
    user = User(user_id=user_id, name="U", companies={"c1": ["admin"]}, active_company_id="c1")
    company = Company(company_id="c1", name="C")
    set_context(
        Context(
            user=user,
            active_company=company,
            user_companies=[company],
            channel="test",
            language=Language.RU,
        )
    )
    try:
        await rerank_scores(
            provider="openrouter", model="bge-test",
            query="query text",
            passages=[item.content for item in _sample_results()],
            timeout_seconds=5.0,
        )
    finally:
        clear_context()

    spans = await Span.list_by_user_id_desc(user_id)
    rerank_spans = [span for span in spans if span.operation_name == "rerank.bge-test"]
    assert len(rerank_spans) == 1, [span.operation_name for span in spans]
    attributes = rerank_spans[0].attributes
    assert not attributes.get(trace_attributes.ATTR_BILLING_PENDING_SETTLEMENT)
    assert attributes[trace_attributes.ATTR_BILLING_RESOURCE_NAME] == "rerank:bge-test"
    assert attributes[trace_attributes.ATTR_BILLING_USAGE_TYPE] == UsageType.RERANK_REQUEST.value
    quantity = attributes[trace_attributes.ATTR_BILLING_QUANTITY]
    assert isinstance(quantity, int) and quantity > 0

"""``resolve_rag_provider_bundle`` отдаёт каноничный ``base_url`` эмбеддингов по ``rag.embedding.provider``."""

from __future__ import annotations

import pytest

from core.ai.company_settings import (
    METADATA_KEY,
    CompanyAIProviders,
    CompanyEmbeddingOverride,
    encrypt_secret,
)
from core.config.base import BaseSettings
from core.config.models import (
    EmbeddingApiConfig,
    EmbeddingConfig,
    LLMConfig,
    RAGConfig,
    RAGProviderConfig,
    ServerConfig,
)
from core.config.rag_provider_factory import get_rag_provider, resolve_rag_provider_bundle
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.rag.embedding_runtime import resolve_rag_embedding_runtime
from core.rag.providers.pgvector_provider import PgVectorProvider
from tests.fixtures.billing import make_test_billing_service


def _minimal_settings(
    *,
    embedding: EmbeddingConfig,
    server: ServerConfig | None = None,
    llm: LLMConfig | None = None,
) -> BaseSettings:
    rag = RAGConfig(
        enabled=True,
        default_provider="pgvector",
        embedding=embedding,
        providers={"pgvector": RAGProviderConfig(enabled=True)},
    )
    return BaseSettings(
        rag=rag,
        llm=llm if llm is not None else LLMConfig(),
        server=server if server is not None else ServerConfig(),
    )


def test_resolve_rag_provider_bundle_litserve_uses_canonical_service_url() -> None:
    server = ServerConfig(
        provider_litserve_service_url="http://127.0.0.1:8014"
    )
    emb = EmbeddingConfig(
        provider="provider_litserve",
        api=EmbeddingApiConfig(model="qwen/qwen3-embedding-0.6b", dimension=1024, base_url=None, mrl_output_dimension=1024),
    )
    settings = _minimal_settings(embedding=emb, server=server)
    bundle = resolve_rag_provider_bundle(settings)
    assert bundle.embedding_runtime is not None
    assert bundle.embedding_runtime.provider == "provider_litserve"
    assert bundle.embedding_runtime.base_url == "http://127.0.0.1:8014/v1"
    assert bundle.embedding_runtime.model == "qwen/qwen3-embedding-0.6b"
    assert bundle.embedding_runtime.dimension == 1024


def test_resolve_rag_embedding_runtime_litserve_prefers_embedding_api_base_url() -> None:
    emb = EmbeddingConfig(
        provider="provider_litserve",
        api=EmbeddingApiConfig(
            model="qwen/qwen3-embedding-0.6b",
            dimension=1024,
            base_url="http://192.168.1.2:8014/v1",
            mrl_output_dimension=1024,
        ),
    )
    rt = resolve_rag_embedding_runtime(emb, LLMConfig(), "http://127.0.0.1:8014/v1")
    assert rt.base_url == "http://192.168.1.2:8014/v1"


def test_resolve_rag_embedding_runtime_litserve_falls_back_to_canonical_url() -> None:
    emb = EmbeddingConfig(
        provider="provider_litserve",
        api=EmbeddingApiConfig(model="qwen/qwen3-embedding-0.6b", dimension=1024, base_url=None, mrl_output_dimension=1024),
    )
    rt = resolve_rag_embedding_runtime(emb, LLMConfig(), "http://provider-litserve:8014/v1")
    assert rt.base_url == "http://provider-litserve:8014/v1"


def _company_context(override: CompanyEmbeddingOverride) -> Context:
    metadata = CompanyAIProviders(embedding=override).to_metadata_dict()
    company = Company(company_id="embedding-owner", name="Owner", metadata={METADATA_KEY: metadata})
    user = User(user_id="user", name="User", active_company_id=company.company_id)
    return Context(user=user, active_company=company, channel="test")


def test_embedding_company_key_rotation_and_managed_default() -> None:
    settings = _minimal_settings(embedding=EmbeddingConfig(
        provider="provider_litserve",
        api=EmbeddingApiConfig(model="platform", dimension=2, base_url="https://platform.example.test/v1"),
    ))
    settings.rag.providers["pgvector"].embedding_api_key = "platform-key"
    billing_service = make_test_billing_service()
    for key in ("company-one", "company-two"):
        token = set_context(_company_context(CompanyEmbeddingOverride(
            provider="openrouter", model="test", dimension=2, api_key_encrypted=encrypt_secret(key),
        )))
        try:
            provider = get_rag_provider(settings=settings, billing_service=billing_service)
            assert isinstance(provider, PgVectorProvider)
            client = provider.embedding_client
            assert client.api_key == key
            assert client.cost_origin == "company"
            assert client.api_url == "https://openrouter.ai/api/v1/embeddings"
        finally:
            reset_context(token)
    managed = get_rag_provider(settings=settings, billing_service=billing_service)
    assert isinstance(managed, PgVectorProvider)
    assert managed.embedding_client.cost_origin == "platform"
    assert managed.embedding_client.api_key == "platform-key"
    assert managed.embedding_client.api_url == "https://platform.example.test/v1/embeddings"


def test_company_url_without_key_does_not_receive_platform_credentials() -> None:
    settings = _minimal_settings(embedding=EmbeddingConfig(
        provider="provider_litserve", api=EmbeddingApiConfig(model="platform", dimension=2),
    ))
    settings.rag.providers["pgvector"].embedding_api_key = "platform-key"
    token = set_context(_company_context(CompanyEmbeddingOverride(
        provider="openrouter", model="test", dimension=2, base_url="https://customer.example.test/v1",
    )))
    try:
        with pytest.raises(ValueError, match="own API key"):
            resolve_rag_provider_bundle(settings)
    finally:
        reset_context(token)


@pytest.mark.parametrize(
    ("provider", "endpoint", "key"),
    [
        ("provider_litserve", "https://platform.example.test/v1", "platform-key"),
        ("openrouter", "https://openrouter.ai/api/v1", None),
    ],
)
def test_managed_embedding_override_keeps_credentials_bound_to_provider(
    provider: str, endpoint: str, key: str | None,
) -> None:
    settings = _minimal_settings(embedding=EmbeddingConfig(
        provider="provider_litserve",
        api=EmbeddingApiConfig(model="platform", dimension=2, base_url="https://platform.example.test/v1"),
    ))
    settings.rag.providers["pgvector"].embedding_api_key = "platform-key"
    token = set_context(_company_context(CompanyEmbeddingOverride(provider=provider, model="selected", dimension=2)))
    try:
        bundle = resolve_rag_provider_bundle(settings)
        assert bundle.embedding_runtime is not None
        assert bundle.embedding_runtime.cost_origin == "platform"
        assert bundle.embedding_runtime.base_url == endpoint
        assert bundle.provider_config.embedding_api_key == key
    finally:
        reset_context(token)

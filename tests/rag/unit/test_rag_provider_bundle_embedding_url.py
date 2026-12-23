"""Провайдер pgvector получает профиль модели без адреса исполнителя и ключа."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from pydantic import ValidationError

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
    RAGConfig,
    RAGProviderConfig,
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
) -> BaseSettings:
    rag = RAGConfig(
        enabled=True,
        default_provider="pgvector",
        embedding=embedding,
        providers={"pgvector": RAGProviderConfig(enabled=True)},
    )
    return BaseSettings(rag=rag)


def test_inference_bundle_only_contains_model_settings() -> None:
    emb = EmbeddingConfig(
        provider="inference",
        api=EmbeddingApiConfig(model="qwen/qwen3-embedding-0.6b", dimension=1024, base_url=None, mrl_output_dimension=1024),
    )
    settings = _minimal_settings(embedding=emb)
    bundle = resolve_rag_provider_bundle(settings)
    assert bundle.embedding_runtime is not None
    assert bundle.embedding_runtime.provider == "inference"
    assert "base_url" not in vars(bundle.embedding_runtime)
    assert bundle.embedding_runtime.model == "qwen/qwen3-embedding-0.6b"
    assert bundle.embedding_runtime.dimension == 1024


def test_resolve_rag_embedding_runtime_inference_rejects_endpoint_override() -> None:
    with pytest.raises(ValueError, match="Router"):
        EmbeddingConfig(
            provider="inference",
            api=EmbeddingApiConfig(model="local", dimension=1024, base_url="http://192.168.1.2:8014/v1"),
        )


def test_external_transport_is_not_part_of_the_pgvector_profile() -> None:
    emb = EmbeddingConfig(
        provider="openrouter",
        api=EmbeddingApiConfig(model="vectors", dimension=1024, base_url="https://provider.example/v1"),
    )
    profile = resolve_rag_embedding_runtime(emb)
    emb.api.base_url = "https://other.example/v1"
    assert profile == resolve_rag_embedding_runtime(emb)
    assert "base_url" not in vars(profile)


def _company_context(override: CompanyEmbeddingOverride) -> Context:
    metadata = CompanyAIProviders(embedding=override).to_metadata_dict()
    company = Company(company_id="embedding-owner", name="Owner", metadata={METADATA_KEY: metadata})
    user = User(user_id="user", name="User", active_company_id=company.company_id)
    return Context(user=user, active_company=company, channel="test")


def test_embedding_company_key_rotation_and_managed_default() -> None:
    settings = _minimal_settings(embedding=EmbeddingConfig(
        provider="inference",
        api=EmbeddingApiConfig(model="platform", dimension=2),
    ))
    settings.rag.providers["pgvector"].embedding_api_key = "platform-key"
    billing_service = make_test_billing_service()
    for key in ("company-one", "company-two"):
        token = set_context(_company_context(CompanyEmbeddingOverride(
            provider="openrouter", model="test", dimension=2, api_key_encrypted=encrypt_secret(key),
        )))
        try:
            with patch("core.ai.company_settings.resolver.decrypt_secret", side_effect=AssertionError("domain decrypted key")):
                provider = get_rag_provider(settings=settings, billing_service=billing_service)
            assert isinstance(provider, PgVectorProvider)
            client = provider.embedding_client
            assert key not in vars(client).values()
            assert client.cost_origin == "company"
            assert client.provider == "openrouter"
            explicit = resolve_rag_provider_bundle(settings, "pgvector")
            assert explicit.embedding_runtime and explicit.embedding_runtime.model == "test"
            assert explicit.embedding_runtime.cost_origin == "company"
        finally:
            reset_context(token)
    managed = get_rag_provider(settings=settings, billing_service=billing_service)
    assert isinstance(managed, PgVectorProvider)
    assert managed.embedding_client.cost_origin == "platform"
    assert "platform-key" not in vars(managed.embedding_client).values()
    assert managed.embedding_client.provider == "inference"


def test_company_url_without_key_does_not_receive_platform_credentials() -> None:
    settings = _minimal_settings(embedding=EmbeddingConfig(
        provider="inference", api=EmbeddingApiConfig(model="platform", dimension=2),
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


@pytest.mark.parametrize("provider", ["inference", "openrouter"])
def test_managed_embedding_override_keeps_credentials_bound_to_provider(provider: str) -> None:
    settings = _minimal_settings(embedding=EmbeddingConfig(
        provider="inference",
        api=EmbeddingApiConfig(model="platform", dimension=2),
    ))
    settings.rag.providers["pgvector"].embedding_api_key = "platform-key"
    token = set_context(_company_context(CompanyEmbeddingOverride(provider=provider, model="selected", dimension=2)))
    try:
        bundle = resolve_rag_provider_bundle(settings)
        assert bundle.embedding_runtime is not None
        assert bundle.embedding_runtime.cost_origin == "platform"
        assert bundle.embedding_runtime.provider == provider
        assert "base_url" not in vars(bundle.embedding_runtime)
        assert bundle.provider_config.embedding_api_key is None
    finally:
        reset_context(token)


@pytest.mark.parametrize("field", ["base_url", "api_key_encrypted", "extra_request_headers"])
def test_local_transport_does_not_accept_tenant_credentials(field):
    from core.ai.company_settings.schema import CompanyRerankOverride, CompanyVoiceOverride

    override = {field: {"X-Extra": "unused"} if field == "extra_request_headers" else "https://ignored.invalid"}
    for schema, values in (
        (CompanyVoiceOverride, {}), (CompanyRerankOverride, {}), (CompanyEmbeddingOverride, {"dimension": 1024}),
    ):
        with pytest.raises(ValidationError) as denied:
            schema.model_validate({"provider": "inference", "model": "local", **override, **values})
        error, = denied.value.errors(include_input=False)
        if schema is CompanyVoiceOverride and field != "api_key_encrypted":
            assert field not in CompanyVoiceOverride.model_fields
            assert (error["loc"], error["type"]) == ((field,), "extra_forbidden")
        else:
            assert error["type"] == "value_error" and "Router" in error["msg"]


@pytest.mark.parametrize(("provider", "field"), [
    ("pgvector", "db_url"), ("pgvector", "extra_params"), ("pgvector", "base_url"),
    ("pgvector", "api_key"), ("agentset", "embedding_api_key"),
])
def test_rejects_unused_provider_parameters(provider: str, field: str) -> None:
    with pytest.raises(ValidationError):
        RAGConfig.model_validate({"providers": {provider: {field: "unused"}}})

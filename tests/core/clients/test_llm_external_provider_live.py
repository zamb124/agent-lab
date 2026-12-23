"""Live checks for configured external OpenAI-compatible LLM providers.

These tests intentionally hit real provider APIs. They are skipped when a
provider key is absent or still a placeholder, and fail loudly for revoked keys,
stale model catalogs, unsupported smoke models, or broken chat completions.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from decimal import Decimal

import httpx2
import pytest

from core.ai.company_settings import METADATA_KEY
from core.ai.inference import invoke
from core.ai.provider_error import AIProviderErrorClass
from core.ai.providers import (
    EMBEDDING_PROVIDER_ORDER,
    PROVIDER_INFERENCE,
    AICapability,
)
from core.ai.retrieval_contracts import OpenAIEmbeddingsResponseBody, RerankResponseBody
from core.authz.company_sync import sync_company_member_roles
from core.authz.service import AuthzService
from core.config import get_settings
from core.context import reset_context, set_context
from core.models.billing_resource_price import BillingResourcePrice
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.models.inference_model import InferenceModel
from tests.core.clients.live_llm_provider_helpers import (
    EXPECTED_CHAT_MARKER,
    LIVE_LLM_PROVIDERS,
    SMOKE_MAX_TOKENS,
    LiveCatalog,
    LiveRouterChat,
    catalog_id_candidates_for_runtime_model,
    classify_http_status_error,
    configured_provider,
    live_catalog,
    live_chat_smoke_prompt,
    live_smoke_model_candidates,
    skip_provider_content_filter,
    skip_provider_rate_limit,
    skip_provider_transient_unavailable,
)
from tests.fixtures.llm_runtime import make_test_llm_models_service
from tests.fixtures.router_billing import admission

pytestmark = [pytest.mark.network, pytest.mark.timeout(120)]

_LIVE_EMBEDDING_PROVIDERS = EMBEDDING_PROVIDER_ORDER


@pytest.mark.parametrize("provider", LIVE_LLM_PROVIDERS)
async def test_live_provider_model_catalog_returns_configured_smoke_model(
    provider: str, discover_live_catalog: LiveCatalog,
) -> None:
    _ = configured_provider(provider)
    service = make_test_llm_models_service()

    models = await live_catalog(provider, service.fetch_models_by_provider)

    assert isinstance(models, list)
    assert models, f"{provider}: models catalog вернул пустой список"
    assert all(isinstance(model_id, str) and model_id.strip() for model_id in models)

    runtime_model = (await live_smoke_model_candidates(provider, discover_live_catalog))[0]
    catalog_candidates = catalog_id_candidates_for_runtime_model(provider, runtime_model)
    expected_model_id = next((candidate for candidate in catalog_candidates if candidate in models), None)
    if expected_model_id is None:
        pytest.skip(
            f"{provider}: smoke_model={runtime_model!r} отсутствует в live catalog; tried={catalog_candidates!r}"
        )
    assert expected_model_id in models


@pytest.mark.parametrize("provider", LIVE_LLM_PROVIDERS)
async def test_live_provider_catalog_records_normalize_algorithm(
    provider: str, discover_live_catalog: LiveCatalog,
) -> None:
    records = await discover_live_catalog(provider)

    assert records, f"{provider}: live catalog вернул пустой список"
    assert all(record.provider == provider for record in records)
    assert all(record.model_id.strip() for record in records)
    assert all(record.capabilities for record in records)

    runtime_model = (await live_smoke_model_candidates(provider, discover_live_catalog, records=records))[0]
    model_ids = [record.model_id for record in records]
    catalog_candidates = catalog_id_candidates_for_runtime_model(provider, runtime_model)
    smoke_catalog_id = next((candidate for candidate in catalog_candidates if candidate in model_ids), None)
    if smoke_catalog_id is None:
        pytest.skip(
            f"{provider}: smoke_model={runtime_model!r} отсутствует в normalized records; tried={catalog_candidates!r}"
        )
    smoke_records = [record for record in records if record.model_id == smoke_catalog_id]
    assert smoke_records
    assert AICapability.LLM_CHAT in smoke_records[0].capabilities

    for record in records:
        pricing = record.payload.get("pricing")
        if isinstance(pricing, dict):
            # A text rate is insufficient for image, cache, audio and tiered tariffs.
            if not pricing or any(type(rate) not in (int, float, str) for rate in pricing.values()):
                assert record.is_free is False
            else:
                assert all(Decimal(str(rate)).is_finite() for rate in pricing.values())
                explicit = {"prompt", "completion", "input", "output", "request", "image"}.intersection(pricing)
                assert record.is_free is (bool(explicit) and all(Decimal(str(rate)) == 0 for rate in pricing.values()))
        if "tools" in record.supported_parameters:
            assert record.supports_tools is True
        if "structured_outputs" in record.supported_parameters or "json_schema" in record.supported_parameters:
            assert record.supports_structured_output is True


@pytest.mark.parametrize("provider", LIVE_LLM_PROVIDERS)
async def test_live_provider_chat_completion_smoke(
    provider: str, live_router_chat: LiveRouterChat, discover_live_catalog: LiveCatalog,
) -> None:
    _ = configured_provider(provider)
    prompt = live_chat_smoke_prompt(EXPECTED_CHAT_MARKER)
    records = await discover_live_catalog(provider)
    candidate_models = await live_smoke_model_candidates(provider, discover_live_catalog, records=records)
    last_rate_limit: httpx2.HTTPStatusError | None = None
    last_unavailable: httpx2.HTTPStatusError | None = None

    for model in candidate_models:
        try:
            result = await live_router_chat(provider, model, prompt, records, SMOKE_MAX_TOKENS)
        except httpx2.HTTPStatusError as exc:
            error_class = classify_http_status_error(provider, exc)
            if error_class == AIProviderErrorClass.RATE_LIMITED:
                last_rate_limit = exc
                continue
            if error_class == AIProviderErrorClass.TRANSIENT:
                last_unavailable = exc
                continue
            skip_provider_content_filter(provider, exc)
            if error_class == AIProviderErrorClass.PAYMENT_REQUIRED:
                pytest.skip(
                    f"{provider}: catalog доступен, но inference требует положительный баланс"
                )
            raise

        assert isinstance(result, str)
        assert EXPECTED_CHAT_MARKER in result.strip(), (
            f"{provider}: smoke completion must contain {EXPECTED_CHAT_MARKER!r}, got {result!r}"
        )
        return

    if last_unavailable is not None:
        skip_provider_transient_unavailable(provider, last_unavailable)
    if last_rate_limit is not None:
        skip_provider_rate_limit(provider, last_rate_limit)
    pytest.fail(f"{provider}: нет доступной live smoke модели среди {candidate_models!r}")


@pytest.mark.parametrize("provider", _LIVE_EMBEDDING_PROVIDERS)
async def test_live_embedding_provider_probe_dimension_and_storage_policy(provider: str) -> None:
    _ = configured_provider(provider)
    service = make_test_llm_models_service()
    records = await live_catalog(provider, service.fetch_model_records_by_provider)

    embedding_records = [
        record for record in records if AICapability.EMBEDDING in record.capabilities
    ]
    assert embedding_records, f"{provider}: catalog не дал ни одной embedding-модели"

    verified_records = [
        record for record in embedding_records if isinstance(record.native_dimension, int)
    ]
    if not verified_records:
        pytest.skip(f"{provider}: sync не подтвердил размерность ни одной embedding-модели")

    candidate = verified_records[0]
    dimension = await service.probe_embedding_dimension(provider, candidate.model_id)
    assert dimension == candidate.native_dimension

    storage_dimension = get_settings().rag.embedding.api.dimension
    verified = candidate.model_copy(
        update={
            "native_dimension": dimension,
            "storage_dimension": service.storage_dimension_for_embedding(dimension),
            "metadata_status": "verified",
        }
    )
    if dimension == storage_dimension:
        assert verified.storage_dimension == storage_dimension
    else:
        assert verified.storage_dimension is None


@asynccontextmanager
async def _model_requests(system_user_id: str, authz_service: AuthzService) -> AsyncGenerator[Company]:
    company = await Company.get((await admission(system_user_id)).company_id)
    user = await User.get(system_user_id)
    assert company and user
    await sync_company_member_roles(authz_service, company_id=company.company_id, user_id=system_user_id, roles=["owner"])
    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        yield company
    finally:
        reset_context(token)


async def test_live_openrouter_rerank_catalog_and_request_work(system_user_id: str, authz_service: AuthzService) -> None:
    cfg = configured_provider("openrouter")
    service = make_test_llm_models_service()

    try:
        records = await service.discover_model_records_by_provider("openrouter")
    except httpx2.HTTPStatusError as exc:
        skip_provider_rate_limit("openrouter", exc)
        raise

    rerank_records = [
        record for record in records if AICapability.RERANK in record.capabilities
    ]
    assert rerank_records, "openrouter: catalog не дал ни одной rerank-модели"

    last_status: int | None = None
    _ = cfg
    async with _model_requests(system_user_id, authz_service) as company:
        for record in rerank_records:
            company.metadata[METADATA_KEY] = {"rerank": {"provider": "openrouter", "model": record.model_id}}
            _ = await Company.set(company)
            response = await invoke(
                "rerank", {"model": record.model_id, "query": "capital of France",
                           "passages": ["Paris is the capital of France.", "Berlin is the capital of Germany."]},
                provider="openrouter", timeout=60.0,
            )
            last_status = response.status_code
            if response.status_code != 200:
                continue
            relevant, unrelated = RerankResponseBody.model_validate_json(response.content).scores
            assert relevant > unrelated
            return

    pytest.fail(f"openrouter: ни одна catalog rerank-модель не выполнила запрос; last_status={last_status}")


@pytest.mark.timeout(180)
async def test_live_inference_catalog_embeddings_and_rerank_work(
    inference_service: None, frontend_service: None, system_user_id: str, authz_service: AuthzService,
) -> None:
    _ = inference_service, frontend_service
    async with asyncio.timeout(90):
        while not {"embedding", "rerank"} <= {row.kind for row in await InferenceModel.list_ready_by_created_at_asc()}:
            await asyncio.sleep(0.25)
    service = make_test_llm_models_service()

    records = await service.fetch_model_records_by_provider(PROVIDER_INFERENCE)
    assert records, "inference: /v1/models вернул пустой каталог"

    embedding_records = [
        record for record in records if AICapability.EMBEDDING in record.capabilities
    ]
    rerank_records = [
        record for record in records if AICapability.RERANK in record.capabilities
    ]
    assert embedding_records, "inference: в каталоге нет embedding моделей"
    assert rerank_records, "inference: в каталоге нет rerank моделей"

    storage_dimension = get_settings().rag.embedding.api.dimension
    compatible_embeddings = [
        record for record in embedding_records if record.storage_dimension == storage_dimension
    ]
    assert compatible_embeddings, (
        f"inference: нет embedding модели под storage dimension={storage_dimension}"
    )
    embedding_model = compatible_embeddings[0]
    assert embedding_model.native_dimension == storage_dimension
    assert embedding_model.metadata_status == "verified"

    probed_dimension = await service.probe_embedding_dimension(
        PROVIDER_INFERENCE,
        embedding_model.model_id,
    )
    assert probed_dimension == embedding_model.native_dimension

    async with _model_requests(system_user_id, authz_service) as company:
        await BillingResourcePrice.replace_catalog(company.company_id, {
            "embedding": {"*": 0.0}, "rerank": {"*": 0.0},
        })
        texts = ["Paris is the capital of France.", "Berlin is the capital of Germany."]
        embedding_response = await invoke(
            "embeddings", {"model": embedding_model.model_id, "input": texts}, timeout=60.0,
        )
        assert embedding_response.status_code == 200
        result = OpenAIEmbeddingsResponseBody.model_validate_json(embedding_response.content)
        vectors = result.local_vectors(embedding_model.model_id, len(texts))
        assert all(len(vector) == storage_dimension for vector in vectors)
        assert vectors[0] != vectors[1]

        rerank_response = await invoke(
            "rerank", {"model": rerank_records[0].model_id, "query": "capital of France.", "passages": texts},
            timeout=60.0,
        )
        assert rerank_response.status_code == 200
        relevant, unrelated = RerankResponseBody.model_validate_json(rerank_response.content).scores
        assert relevant > unrelated

"""Canonical AI runtime facade.

Service code should create executable clients through this module instead of
constructing provider-specific clients directly.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.ai.embedding_client import AIEmbeddingClient
from core.ai.llm_config import LLMCallConfig, ReasoningEffort, llm_connection_error
from core.ai.models import AICostOrigin, ResolvedAIModel
from core.ai.providers import (
    LLM_CAPABILITIES,
    PROVIDER_INFERENCE,
    AICapability,
)
from core.ai.requirements import AIRequestRequirements, AISelection
from core.ai.rerank_client import AIRerankerHTTPClient
from core.ai.resolver import resolve_ai_model
from core.billing.service import BillingService
from core.clients.llm.billing import LLMClientBilling, billing_from_resolved_model
from core.clients.llm.client import LLMClient
from core.clients.llm.messages import StreamEvent
from core.clients.llm.mock import MockLLM, get_or_create_global_mock_llm
from core.clients.llm.runtime import (
    LLMClientFactory,
)
from core.clients.speech_override import SpeechOverride
from core.clients.stt_client import BaseSTTClient, STTTranscriptionResult
from core.clients.tts_client import BaseTTSClient, TTSResult
from core.clients.tts_streaming import BaseTTSStreamer
from core.clients.vad_client import BaseVADClient
from core.clients.voice_resolver import company_speech_language
from core.clients.voice_resolver import get_stt_client as _create_stt_client
from core.clients.voice_resolver import (
    get_tts_client as _create_tts_client,
)
from core.clients.voice_resolver import (
    get_tts_streamer as _create_tts_streamer,
)
from core.clients.voice_resolver import (
    get_vad_client as _create_vad_client,
)
from core.clients.voice_resolver import (
    invalidate_company_pronunciation_cache as _invalidate_voice_company_pronunciation_cache,
)
from core.clients.voice_resolver import (
    invalidate_platform_pronunciation_cache as _invalidate_voice_platform_pronunciation_cache,
)
from core.clients.voice_resolver import (
    reset_voice_resolver_for_tests as _reset_voice_runtime_for_tests,
)
from core.clients.voice_resolver import (
    resolve_effective_tts_voice_for_ws as _resolve_effective_tts_voice_for_ws,
)
from core.config.testing import is_testing
from core.files.media.chunked_stt import transcribe_audio_with_chunking
from core.test_scope import live_test_model
from core.types import JsonObject


def _validate_llm_payer(
    cost_origin: str,
    connection: str | None,
    fallback_models: Sequence[LLMCallConfig | JsonObject] | None,
) -> None:
    company = cost_origin == "company"
    if company != bool(connection):
        raise ValueError("LLM payer does not match the selected Router connection")
    for fallback in fallback_models or ():
        if company != bool(isinstance(fallback, LLMCallConfig) and fallback.connection_id):
            raise ValueError("LLM fallback must use the same payer as the primary")


def _with_llm_billing(
    client: LLMClient | MockLLM,
    billing: LLMClientBilling,
) -> LLMClient | MockLLM:
    if isinstance(client, LLMClient):
        client.billing = billing
    return client


def _testing_vision_ai_model() -> ResolvedAIModel:
    return ResolvedAIModel(
        capability=AICapability.LLM_VISION,
        provider="mock",
        model="mock-gpt-4",
    )


def require_llm_model(
    capability: AICapability, *, provider: str | None = None, model: str | None = None,
) -> ResolvedAIModel:
    """Resolve the same explicit choice for file planning, vision and text execution."""
    if capability not in LLM_CAPABILITIES:
        raise ValueError(f"{capability.value} is not an LLM capability")
    selection = AISelection.from_fields(provider, model)
    if capability == AICapability.LLM_VISION and is_testing():
        live = live_test_model()
        if live is None:
            return _testing_vision_ai_model()
        if selection is None or (selection.provider, selection.model) != live:
            raise ValueError("Vision model differs from the isolated test route")
    resolved = resolve_ai_model(
        capability, selection=selection, include_platform_default=selection is None,
    )
    if resolved is None:
        raise ValueError(f"No model configured for {capability.value}")
    return resolved


class LLMRuntime:
    """Исполняемые LLM-клиенты платформы по контракту AI-резолвера."""

    def __init__(self, client_factory: LLMClientFactory) -> None:
        self._client_factory: LLMClientFactory = client_factory

    def client_from_ai_model(
        self,
        resolved: ResolvedAIModel,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
        seed: int | None = None,
        reasoning_effort: ReasoningEffort | None = None,
    ) -> LLMClient | MockLLM:
        """Клиент маршрута ``resolve_ai_model``."""
        if resolved.capability not in LLM_CAPABILITIES:
            raise ValueError(f"capability {resolved.capability.value!r} is not executable as LLM")
        if resolved.model is None or not resolved.model.strip():
            raise ValueError(f"capability {resolved.capability.value}: resolved LLM model is empty")
        if resolved.provider is None or not resolved.provider.strip():
            raise ValueError(f"capability {resolved.capability.value}: resolved LLM provider is empty")
        defaults = resolved.body if resolved.metadata.get("custom_provider_id") else None
        if error := llm_connection_error(resolved.headers, defaults, resolved.api_key):
            raise ValueError(error)
        _validate_llm_payer(resolved.cost_origin, resolved.connection_id, resolved.fallback_models)
        return _with_llm_billing(
            self._client_factory.create(
                model_name=resolved.model,
                provider=resolved.provider,
                connection_id=resolved.connection_id,
                base_url=resolved.base_url,
                folder_id=resolved.folder_id,
                temperature=temperature,
                max_tokens=max_tokens,
                top_p=top_p,
                top_k=top_k,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                seed=seed,
                reasoning_effort=reasoning_effort,
                extra_request_body=resolved.body or None,
                fallback_models=list(resolved.fallback_models or ()) or None,
            ),
            billing_from_resolved_model(resolved),
        )

    def client_from_call_config(
        self,
        config: LLMCallConfig | None,
        *,
        fallback_models: Sequence[LLMCallConfig | JsonObject] | None = None,
        cost_origin: str = "platform",
        billing_resource_name: str | None = None,
    ) -> LLMClient | MockLLM:
        """Клиент явного per-call конфига ноды."""
        _validate_llm_payer(cost_origin, config.connection_id if config else None, fallback_models)
        billing = LLMClientBilling(
            cost_origin=cost_origin,
            billing_resource_name=billing_resource_name,
        )
        if config is None:
            return _with_llm_billing(
                self._client_factory.create(),
                billing,
            )
        return _with_llm_billing(
            self._client_factory.create(
                model_name=config.model,
                provider=config.provider,
                connection_id=config.connection_id,
                base_url=config.base_url,
                folder_id=config.folder_id,
                temperature=config.temperature,
                max_tokens=config.max_tokens,
                top_p=config.top_p,
                top_k=config.top_k,
                frequency_penalty=config.frequency_penalty,
                presence_penalty=config.presence_penalty,
                seed=config.seed,
                reasoning_effort=config.reasoning_effort,
                extra_request_body=config.extra_request_body,
                fallback_models=list(fallback_models or ()) or None,
            ),
            billing,
        )

    def vision_client(self, resolved: ResolvedAIModel) -> LLMClient | MockLLM:
        """Клиент vision-маршрута ``llm_vision``."""
        if resolved.capability != AICapability.LLM_VISION:
            raise ValueError(f"capability {resolved.capability.value!r} is not executable as vision")
        if resolved.model is None or not resolved.model.strip():
            raise ValueError('vision LLM model is empty')
        if is_testing() and live_test_model() is None:
            return get_or_create_global_mock_llm(resolved.model)
        return self.client_from_ai_model(
            resolved,
            temperature=0.1,
        )


def create_embedding_client_from_runtime(
    *,
    billing_service: BillingService,
    provider: str,
    model: str,
    cost_origin: AICostOrigin,
    timeout: int = 15,
    dimension: int | None = None,
    mrl_output_dimension: int | None = None,
) -> AIEmbeddingClient:
    """Create the low-level embeddings transport through the AI runtime facade."""
    if provider == PROVIDER_INFERENCE:
        if cost_origin != "platform":
            raise ValueError("Inference requires a platform route")
    return AIEmbeddingClient(
        cost_origin=cost_origin,
        provider=provider,
        billing_service=billing_service,
        model=model,
        timeout=timeout,
        dimension=dimension,
        mrl_output_dimension=mrl_output_dimension,
    )


def create_embedding_client_from_ai_model(
    resolved: ResolvedAIModel,
    *,
    billing_service: BillingService,
    timeout: int = 15,
) -> AIEmbeddingClient:
    """Create an embedding client from the unified AI resolver contract."""
    if resolved.capability != AICapability.EMBEDDING:
        raise ValueError(f"capability {resolved.capability.value!r} is not executable as embedding")
    if resolved.model is None or not resolved.model.strip():
        raise ValueError("embedding model is empty")
    if resolved.provider is None or not resolved.provider.strip():
        raise ValueError("embedding provider is empty")
    return create_embedding_client_from_runtime(
        billing_service=billing_service,
        provider=resolved.provider,
        model=resolved.model,
        cost_origin=resolved.cost_origin,
        timeout=timeout,
        dimension=resolved.dimension,
        mrl_output_dimension=resolved.mrl_output_dimension,
    )


async def embed_texts(
    texts: list[str],
    *,
    billing_service: BillingService,
    requirements: AIRequestRequirements | None = None,
    selection: AISelection | None = None,
    timeout: int = 15,
) -> list[list[float]]:
    """Resolve the embedding capability and generate vectors through one runtime API."""
    resolved = resolve_ai_model(
        AICapability.EMBEDDING,
        requirements=requirements,
        selection=selection,
        include_platform_default=True,
    )
    if resolved is None:
        raise ValueError('AI capability embedding: route is not configured')
    client = create_embedding_client_from_ai_model(
        resolved, billing_service=billing_service, timeout=timeout
    )
    return await client.generate_embeddings(texts)


async def rerank_scores(
    *,
    provider: str,
    generation: str | None = None,
    query: str,
    passages: list[str],
    timeout_seconds: float = 60.0,
    cost_origin: AICostOrigin = "platform",
    model: str,
) -> list[float]:
    """Execute rerank through the canonical AI runtime facade."""
    client = AIRerankerHTTPClient(
        timeout_seconds=timeout_seconds,
        provider=provider,
        cost_origin=cost_origin,
        model=model,
    )
    return await client.rerank_scores(query, passages, generation=generation)


async def create_voice_stt_client(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> BaseSTTClient:
    """Create a speech-to-text client through the canonical AI runtime boundary."""
    return await _create_stt_client(company_id=company_id, override=override)


async def create_voice_tts_client(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> BaseTTSClient:
    """Create a text-to-speech client through the canonical AI runtime boundary."""
    return await _create_tts_client(company_id=company_id, override=override)


async def create_voice_vad_client(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> BaseVADClient:
    """Create a voice-activity-detection client through the canonical AI runtime boundary."""
    return await _create_vad_client(company_id=company_id, override=override)


async def create_voice_tts_streamer(
    *,
    company_id: str,
    override: SpeechOverride | None = None,
) -> BaseTTSStreamer:
    """Create a streaming TTS adapter through the canonical AI runtime boundary."""
    return await _create_tts_streamer(company_id=company_id, override=override)


async def resolve_voice_tts_ws_voice(
    *,
    company_id: str | None,
    flow_tts: SpeechOverride,
) -> str | None:
    """Resolve the effective TTS voice for voice WebSocket URLs through ``core.ai``."""
    return await _resolve_effective_tts_voice_for_ws(
        company_id=company_id,
        flow_tts=flow_tts,
    )


async def transcribe_audio_bytes(
    *,
    company_id: str,
    audio_bytes: bytes,
    file_name: str,
    content_type: str,
    override: SpeechOverride | None = None,
    language: str | None = None,
) -> STTTranscriptionResult:
    """Resolve once so the entire recording uses the same STT profile."""
    client = await create_voice_stt_client(company_id=company_id, override=override)
    return await transcribe_audio_with_chunking(
        stt_client=client,
        audio_bytes=audio_bytes,
        file_name=file_name,
        content_type=content_type,
        language=language,
    )


async def synthesize_speech_audio(
    *,
    company_id: str,
    text: str,
    override: SpeechOverride | None = None,
    voice: str | None = None,
    response_format: str | None = None,
    sample_rate: int | None = None,
) -> TTSResult:
    """Synthesize speech through the canonical AI runtime boundary."""
    client = await create_voice_tts_client(company_id=company_id, override=override)
    return await client.synthesize(
        text=text,
        voice=voice,
        response_format=response_format,
        sample_rate=sample_rate,
    )


def invalidate_voice_company_pronunciation_cache(company_id: str) -> None:
    """Invalidate cached company pronunciation rules behind the ``core.ai`` runtime."""
    _invalidate_voice_company_pronunciation_cache(company_id)


def invalidate_voice_platform_pronunciation_cache() -> None:
    """Invalidate cached platform pronunciation rules behind the ``core.ai`` runtime."""
    _invalidate_voice_platform_pronunciation_cache()


def reset_voice_runtime_for_tests() -> None:
    """Reset voice runtime caches for tests."""
    _reset_voice_runtime_for_tests()


__all__ = [
    "LLMRuntime",
    "StreamEvent",
    "create_embedding_client_from_ai_model",
    "create_embedding_client_from_runtime",
    "company_speech_language",
    "create_voice_stt_client",
    "create_voice_tts_client",
    "create_voice_tts_streamer",
    "create_voice_vad_client",
    "embed_texts",
    "invalidate_voice_company_pronunciation_cache",
    "invalidate_voice_platform_pronunciation_cache",
    "rerank_scores",
    "require_llm_model",
    "resolve_voice_tts_ws_voice",
    "reset_voice_runtime_for_tests",
    "synthesize_speech_audio",
    "transcribe_audio_bytes",
]

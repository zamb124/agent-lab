"""Платформенный default-route для AI capabilities."""

from __future__ import annotations

from core.ai.platform_config import require_ai_platform
from core.ai.providers import (
    FREE_POOL_CAPABILITIES,
    IMAGE_CAPABILITIES,
    LINNEX_LLM_AUTO_MODEL,
    LINNEX_LLM_PROVIDER,
    AICapability,
)
from core.clients.voice_resolver import require_voice_resolver
from core.config.models import parse_image_gen_model


def platform_default_model(capability: AICapability, provider: str | None = None) -> str | None:
    """Платформенная модель по умолчанию без provider-specific hardcode."""
    if capability in IMAGE_CAPABILITIES:
        route_provider, route_model = parse_image_gen_model(require_ai_platform().image_gen.model)
        if provider is None or provider == route_provider:
            return route_model
        return None
    if capability in FREE_POOL_CAPABILITIES and provider in (None, LINNEX_LLM_PROVIDER):
        return LINNEX_LLM_AUTO_MODEL
    return None


def platform_default_provider_for_capability(capability: AICapability) -> str:
    """Платформенный провайдер по умолчанию для capability без company override."""
    platform = require_ai_platform()
    if capability in IMAGE_CAPABILITIES:
        route_provider, _route_model = parse_image_gen_model(platform.image_gen.model)
        return route_provider
    if capability in FREE_POOL_CAPABILITIES:
        return LINNEX_LLM_PROVIDER
    if capability == AICapability.EMBEDDING:
        return platform.rag.embedding.provider
    if capability == AICapability.RERANK:
        return platform.rag.reranker.provider
    if capability not in (AICapability.VOICE_STT, AICapability.VOICE_TTS, AICapability.VOICE_VAD):
        return platform.llm.provider

    voice = require_voice_resolver().voice
    if capability == AICapability.VOICE_STT:
        return voice.stt.provider
    if capability == AICapability.VOICE_TTS:
        return voice.tts.provider
    return voice.vad.provider


__all__ = [
    "platform_default_model",
    "platform_default_provider_for_capability",
]

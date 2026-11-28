"""Платформенный default-route для AI capabilities."""

from __future__ import annotations

from core.ai.platform_config import require_ai_platform
from core.ai.providers import LINNEX_LLM_AUTO_MODEL, LINNEX_LLM_PROVIDER, AICapability
from core.clients.voice_resolver import require_voice_resolver
from core.config.models import parse_image_gen_model

_LLM_CAPABILITIES: frozenset[AICapability] = frozenset(
    {
        AICapability.LLM_CHAT,
        AICapability.LLM_SUMMARIZE,
        AICapability.LLM_FORMAT_MARKDOWN,
        AICapability.LLM_CODEGEN,
        AICapability.LLM_VISION,
    }
)
_IMAGE_CAPABILITIES: frozenset[AICapability] = frozenset(
    {
        AICapability.IMAGE_GEN,
        AICapability.IMAGE_EDIT,
    }
)


def platform_default_model(capability: AICapability, provider: str | None = None) -> str | None:
    """Платформенная модель по умолчанию без provider-specific hardcode."""
    if capability in _IMAGE_CAPABILITIES:
        route_provider, route_model = parse_image_gen_model(require_ai_platform().image_gen.model)
        if provider is None or provider == route_provider:
            return route_model
        return None
    if capability in _LLM_CAPABILITIES and provider in (None, LINNEX_LLM_PROVIDER):
        return LINNEX_LLM_AUTO_MODEL
    return None


def platform_default_provider_for_capability(capability: AICapability) -> str:
    """Платформенный провайдер по умолчанию для capability без company override."""
    platform = require_ai_platform()
    voice = require_voice_resolver().voice
    if capability in _IMAGE_CAPABILITIES:
        route_provider, _route_model = parse_image_gen_model(platform.image_gen.model)
        return route_provider
    if capability in _LLM_CAPABILITIES:
        return LINNEX_LLM_PROVIDER
    if capability == AICapability.EMBEDDING:
        return platform.rag.embedding.provider
    if capability == AICapability.RERANK:
        return platform.rag.reranker.provider
    if capability == AICapability.VOICE_STT:
        return voice.stt.provider
    if capability == AICapability.VOICE_TTS:
        return voice.tts.provider
    if capability == AICapability.VOICE_VAD:
        return voice.vad.provider
    return platform.llm.provider


__all__ = [
    "platform_default_model",
    "platform_default_provider_for_capability",
]

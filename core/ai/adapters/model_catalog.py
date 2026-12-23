from __future__ import annotations

from core.ai.adapters.base import AIProviderAdapter
from core.ai.adapters.bothub import BotHubModelCatalogAdapter
from core.ai.adapters.caila import CailaModelCatalogAdapter
from core.ai.adapters.huggingface import HuggingFaceModelCatalogAdapter
from core.ai.adapters.inference import InferenceModelCatalogAdapter
from core.ai.adapters.openai_compatible import OpenAICompatibleModelCatalogAdapter
from core.ai.adapters.openrouter import OpenRouterModelCatalogAdapter
from core.ai.adapters.registry import AIProviderAdapterRegistry
from core.ai.platform_config import AiPlatformConfig
from core.ai.providers import OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER


def create_model_catalog_adapter_registry(
    settings: AiPlatformConfig,
) -> AIProviderAdapterRegistry:
    special_adapters: tuple[AIProviderAdapter, ...] = (
        BotHubModelCatalogAdapter(settings),
        OpenRouterModelCatalogAdapter(settings),
        HuggingFaceModelCatalogAdapter(settings),
        CailaModelCatalogAdapter(settings),
    )
    special_providers = frozenset(adapter.provider for adapter in special_adapters)
    adapters: list[AIProviderAdapter] = [*special_adapters]
    adapters.extend(
        OpenAICompatibleModelCatalogAdapter(provider, settings)
        for provider in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER
        if provider not in special_providers
    )
    adapters.append(InferenceModelCatalogAdapter(settings))
    return AIProviderAdapterRegistry(adapters)


__all__ = ["create_model_catalog_adapter_registry"]

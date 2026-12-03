from __future__ import annotations

from typing import override

from core.ai.adapters.catalog_base import BaseModelCatalogAdapter, ConfiguredLLMProvider
from core.ai.models import AIModelRecord
from core.ai.platform_config import AiPlatformConfig
from core.ai.providers import OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS
from core.config.models import GoogleLLMProviderConfig
from core.logging import get_logger

logger = get_logger(__name__)


def google_image_model_seeds(provider: str, cfg: ConfiguredLLMProvider) -> list[str]:
    """Сиды image-моделей Google: `/models` не отдаёт output_modalities."""
    if provider != "google":
        return []
    if not isinstance(cfg, GoogleLLMProviderConfig):
        raise TypeError(
            "google model catalog requires GoogleLLMProviderConfig, "
            + f"got {type(cfg).__name__}"
        )
    seeds: list[str] = []
    for model_id in cfg.image_models:
        stripped = model_id.strip()
        if stripped == "":
            raise ValueError("llm.google.image_models entries must be non-empty")
        seeds.append(stripped)
    return seeds


class OpenAICompatibleModelCatalogAdapter(BaseModelCatalogAdapter):
    provider: str

    def __init__(self, provider: str, settings: AiPlatformConfig) -> None:
        if provider not in OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS:
            raise ValueError(f"unknown OpenAI-compatible model catalog provider: {provider!r}")
        self.provider = provider
        super().__init__(settings)

    @override
    async def list_models(self, *, probe_embeddings: bool = True) -> list[AIModelRecord]:
        if not self.is_configured():
            raise ValueError(f"{self.provider} model provider is not configured")
        cfg = self._configured_llm_provider()
        if cfg is None:
            raise ValueError(f"{self.provider} provider config is not configured")
        payload = await self._fetch_provider_catalog_payload(
            url=self._provider_models_url(cfg),
            headers=self.provider_model_list_headers(),
            response_label=f"{self.provider}.models.response",
        )
        records = self._with_image_model_seed_records(
            self._extract_provider_model_records(payload, self.provider),
            google_image_model_seeds(self.provider, cfg),
        )
        if probe_embeddings:
            records = await self._probe_embedding_dimensions(records)
        logger.info("ai.event", provider=self.provider, records_count=len(records))
        return records


__all__ = ["OpenAICompatibleModelCatalogAdapter"]

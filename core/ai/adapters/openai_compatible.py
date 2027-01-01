from __future__ import annotations

from typing import override

from core.ai.adapters.catalog_base import BaseModelCatalogAdapter
from core.ai.models import AIModelRecord
from core.ai.platform_config import AiPlatformConfig
from core.ai.providers import (
    KEY_SCOPED_MODEL_CATALOGS,
    OPENAI_COMPATIBLE_LLM_PROVIDER_SLUGS,
    PUBLIC_MODEL_CATALOGS,
)
from core.config.llm_openai_compat import ConfiguredLLMProvider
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
        self.authoritative_catalog: bool = provider in KEY_SCOPED_MODEL_CATALOGS
        super().__init__(settings)

    @override
    def can_discover(self) -> bool:
        if self.provider in PUBLIC_MODEL_CATALOGS:
            return self._configured_llm_provider() is not None
        return self.is_configured()

    @override
    async def list_models(self, *, probe_embeddings: bool = True) -> list[AIModelRecord]:
        if not self.can_discover():
            raise ValueError(f"{self.provider} model provider is not configured")
        cfg = self._configured_llm_provider()
        if cfg is None:
            raise ValueError(f"{self.provider} provider config is not configured")
        records = self._with_image_model_seed_records(
            await self._discover_records(),
            google_image_model_seeds(self.provider, cfg),
        )
        # Public metadata sync must stay a GET even when platform credentials exist.
        if probe_embeddings and self.provider not in PUBLIC_MODEL_CATALOGS:
            records = await self._probe_embedding_dimensions(records)
        logger.info("ai.event", provider=self.provider, records_count=len(records))
        return records

    async def _discover_records(self) -> list[AIModelRecord]:
        payload = await self._fetch_provider_catalog_payload(response_label=f"{self.provider}.models.response")
        return self._extract_provider_model_records(payload)


__all__ = ["OpenAICompatibleModelCatalogAdapter"]

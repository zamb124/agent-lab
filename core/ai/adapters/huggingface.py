from __future__ import annotations

from typing import override

from core.ai.adapters.openai_compatible import OpenAICompatibleModelCatalogAdapter
from core.ai.models import AIModelRecord
from core.ai.platform_config import AiPlatformConfig
from core.ai.providers import AICapability
from core.types import JsonValue


class HuggingFaceModelCatalogAdapter(OpenAICompatibleModelCatalogAdapter):
    def __init__(self, settings: AiPlatformConfig) -> None:
        super().__init__("huggingface", settings)

    def _extract_feature_extraction_model_records(
        self,
        payload: JsonValue,
    ) -> list[AIModelRecord]:
        if not isinstance(payload, list):
            raise ValueError("huggingface feature-extraction models response must be an array")
        return self._records_from_array(
            payload,
            provider="huggingface",
            forced_capabilities=(AICapability.EMBEDDING,),
            forced_input_modalities=("text",),
            forced_output_modalities=("embeddings",),
        )

    @override
    async def list_models(self, *, probe_embeddings: bool = True) -> list[AIModelRecord]:
        if not self.is_configured():
            raise ValueError('huggingface model provider is not configured')
        payload = await self._fetch_provider_catalog_payload(
            response_label="huggingface.models.response",
        )
        records = self._extract_provider_model_records(payload)

        feature_payload = await self._fetch_provider_catalog_payload(
            section="feature-extraction",
            response_label="huggingface.feature_extraction_models.response",
        )
        records.extend(self._extract_feature_extraction_model_records(feature_payload))

        merged_records = self._merge_model_records(records)
        if probe_embeddings:
            merged_records = await self._probe_embedding_dimensions(merged_records)
        return merged_records


__all__ = ["HuggingFaceModelCatalogAdapter"]

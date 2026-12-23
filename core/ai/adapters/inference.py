from __future__ import annotations

from typing import override

from core.ai.adapters.catalog_base import BaseModelCatalogAdapter
from core.ai.models import AIModelRecord
from core.ai.providers import PROVIDER_INFERENCE


class InferenceModelCatalogAdapter(BaseModelCatalogAdapter):
    provider: str = PROVIDER_INFERENCE

    @override
    def embedding_probe_timeout_seconds(self) -> float:
        return 60.0

    @override
    async def list_models(self, *, probe_embeddings: bool = True) -> list[AIModelRecord]:
        if not self.is_configured():
            raise ValueError('inference model provider is not configured')
        payload = await self._fetch_provider_catalog_payload(response_label="inference.models.response")
        records = self._extract_provider_model_records(payload)
        if probe_embeddings:
            records = await self._probe_embedding_dimensions(records)
        return records


__all__ = ["InferenceModelCatalogAdapter"]

from __future__ import annotations

from abc import ABC, abstractmethod

from core.ai.models import AIModelRecord
from core.ai.providers import AICapability, provider_supports_capability


class AIProviderAdapter(ABC):
    provider: str
    authoritative_catalog: bool = False

    @abstractmethod
    async def list_models(self, *, probe_embeddings: bool = True) -> list[AIModelRecord]:
        raise NotImplementedError

    @abstractmethod
    def is_configured(self) -> bool:
        raise NotImplementedError

    def can_discover(self) -> bool:
        return self.is_configured()

    def probe_embeddings_on_sync(self) -> bool:
        return provider_supports_capability(self.provider, AICapability.EMBEDDING)

    async def probe_model(self, record: AIModelRecord) -> AIModelRecord:
        return record

    async def probe_embedding_dimension(self, model_id: str) -> int | None:
        _ = model_id
        return None

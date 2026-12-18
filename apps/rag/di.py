"""DI процесса rag: документы и семантический поиск."""

from typing import Annotated

from core.billing.service import BillingService
from core.config import BaseSettings
from core.di import http_di, recipe, task_di
from core.di.platform import PlatformDi
from core.rag.base_provider import BaseRAGProvider
from core.rag.factory import get_rag_provider
from core.rag.post_retrieval_rerank import RerankScoreCache


@recipe
def rag_provider(settings: BaseSettings, billing_service: BillingService) -> BaseRAGProvider:
    """Активный провайдер ``rag.default_provider``. ``BaseRAGProvider`` — ABC, экземпляр даёт фабрика."""
    return get_rag_provider(settings=settings, billing_service=billing_service)


class RagDi(PlatformDi, recipes=(rag_provider,)):
    rag_provider: BaseRAGProvider
    rerank_score_cache: RerankScoreCache


Di = Annotated[RagDi, http_di(RagDi), task_di(RagDi)]

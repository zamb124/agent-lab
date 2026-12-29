"""
Canonical embeddings client for OpenAI-compatible POST .../embeddings providers.

Подтверждение и расчёт каждой партии выполняет Router.
"""

from __future__ import annotations

import math
from typing import ClassVar, final

from httpx2 import HTTPError

import core.tracing.attributes as trace_attributes
from core.ai.inference import count_input_tokens, invoke
from core.ai.models.contracts import AICostOrigin
from core.ai.providers import PROVIDER_INFERENCE
from core.ai.retrieval_contracts import EmbeddingResponsePayload
from core.billing.exceptions import BillingBalanceBlockedError
from core.billing.router import is_free_local_retrieval
from core.billing.service import BALANCE_BLOCK_OPERATION_EMBEDDING, BillingService
from core.context import get_context
from core.errors.boundary import PlatformUnavailableError
from core.logging import get_logger
from core.models.billing_models import UsageType
from core.models.inference_model import InferenceModel
from core.tracing.operation_span import traced_operation
from core.types import JsonObject

logger = get_logger(__name__)


@final
class AIEmbeddingClient:
    """
    Canonical OpenAI-compatible embeddings transport.
    """

    BATCH_SIZE: ClassVar[int] = 50  # Максимум текстов в одном запросе

    def __init__(
        self,
        provider: str,
        *,
        billing_service: BillingService,
        cost_origin: AICostOrigin,
        model: str,
        timeout: int = 15,
        dimension: int | None = None,
        mrl_output_dimension: int | None = None,
    ) -> None:
        if not provider.strip():
            raise ValueError('Embedding provider is required')
        if not model.strip():
            raise ValueError('Embedding model is required for AIEmbeddingClient')

        self.provider: str = provider
        self.billing_service: BillingService = billing_service
        self.cost_origin: AICostOrigin = cost_origin
        self.model_name: str = model.strip()
        self.timeout: int = timeout
        self.dimension: int | None = dimension
        self.mrl_output_dimension: int | None = mrl_output_dimension

        if mrl_output_dimension is not None and dimension is not None:
            if mrl_output_dimension > dimension:
                message = (
                    f"mrl_output_dimension ({mrl_output_dimension}) "
                    + f"не может быть больше полной размерности ({dimension})"
                )
                raise ValueError(message)

        self._response_dimension: int | None = None
        logger.info("embedding.service_initialized", model=self.model_name)

    def _embedding_lengths_ok(self, model: str, actual_dim: int) -> bool:
        """
        Допускает ответ API полной размерности модели (напр. 1024 у Qwen3-Embedding-0.6B) при хранении MRL N:
        ``dimension`` и ``mrl_output_dimension`` задают размер в pgvector, не длину ответа.
        """
        if self.mrl_output_dimension is not None:
            if actual_dim < self.mrl_output_dimension:
                logger.warning(
                    "embedding.model_dimension_too_short",
                    model=model,
                    actual_dimension=actual_dim,
                    mrl_output_dimension=self.mrl_output_dimension,
                )
                return False
            return True
        if self.dimension is not None and actual_dim != self.dimension:
            logger.warning(
                "embedding.model_dimension_mismatch",
                model=model,
                actual_dimension=actual_dim,
                expected_dimension=self.dimension,
                mode="storage_dimension",
            )
            return False
        return True

    @property
    def model(self) -> str:
        """Модель embeddings."""
        return self.model_name

    @property
    def requires_balance(self) -> bool:
        return self.cost_origin == "platform" and not is_free_local_retrieval(self.provider, "embeddings")

    async def defer_background_batch(self) -> bool:
        return self.provider == PROVIDER_INFERENCE and await InferenceModel.preparing_for_background_work(self.model)

    def count_tokens(self, texts: list[str]) -> int:
        return count_input_tokens(texts)

    async def _request_embeddings(self, texts: list[str]) -> list[list[float]]:
        try:
            response = await invoke(
                "embeddings", {"model": self.model_name, "input": texts}, timeout=self.timeout,
                provider=self.provider, byok=self.cost_origin == "company",
            )
        except (HTTPError, OSError) as exc:
            raise PlatformUnavailableError(
                f"Embedding request failed for model {self.model_name!r}",
                error_code="embedding_unavailable",
                error_params={"model": self.model_name},
            ) from exc

        if response.status_code == 402 and self.cost_origin == "platform":
            raise BillingBalanceBlockedError("Router declined the platform embedding charge")
        if response.status_code != 200:
            raise PlatformUnavailableError(
                f"Embedding model {self.model_name!r} returned status {response.status_code}",
                error_code="embedding_request_failed",
                error_params={"model": self.model_name, "status": response.status_code},
            )

        try:
            payload = EmbeddingResponsePayload.model_validate_json(response.text)
            embeddings = payload.ordered_vectors(len(texts))
            dimension = len(embeddings[0])
            if not self._embedding_lengths_ok(self.model_name, dimension):
                raise ValueError(f"Unexpected embedding dimension {dimension}")
            if self._response_dimension is not None and dimension != self._response_dimension:
                raise ValueError("Embedding dimension changed between batches")
        except ValueError as exc:
            raise PlatformUnavailableError(
                f"Embedding model {self.model_name!r} returned invalid response",
                error_code="embedding_invalid_response",
                error_params={"model": self.model_name},
            ) from exc
        self._response_dimension = dimension
        return embeddings

    async def generate_embedding(self, text: str) -> list[float]:
        """
        Генерирует embedding для одного текста.

        Аргументы:
            text: Текст для embedding

        Возвращает:
            Вектор embedding
        """
        embeddings = await self.generate_embeddings([text])
        return embeddings[0]

    async def generate_embeddings(self, texts: list[str]) -> list[list[float]]:
        """
        Генерирует embeddings для списка текстов (batch).
        Автоматически разбивает на батчи если текстов много.

        Аргументы:
            texts: Список текстов

        Возвращает:
            Список векторов embedding
        """
        if not texts:
            return []

        actx = get_context()
        if actx is None or actx.active_company is None:
            raise ValueError('Context with active_company is required for generate_embeddings')
        user_id = str(actx.user.user_id).strip()
        if not user_id:
            raise ValueError('Context with user is required for generate_embeddings (billing and notifications)')

        company_id = actx.active_company.company_id
        resource_hint = "byok" if self.cost_origin == "company" else self.model_name
        all_embeddings: list[list[float]] = []
        for offset in range(0, len(texts), self.BATCH_SIZE):
            batch = texts[offset : offset + self.BATCH_SIZE]
            token_count = self.count_tokens(batch)
            if self.requires_balance:
                await self.billing_service.require_balance_for_billable_operation(
                    company_id,
                    user_id,
                    operation_code=BALANCE_BLOCK_OPERATION_EMBEDDING,
                    notification_service="rag",
                    cost_origin=self.cost_origin,
                )
            async with traced_operation(
                "rag.embed.batch",
                event_type="rag.embeddings",
                operation_category="embedding",
                billing_usage_type=UsageType.EMBEDDING_REQUEST.value,
                billing_resource_name=f"embedding:{resource_hint}",
                billing_quantity=token_count,
                billing_pending_settlement=False,
                billing_on_success_only=True,
                billing_cost_origin=self.cost_origin,
                extra_attributes={
                    trace_attributes.ATTR_EMBED_MODEL: self.model_name,
                    trace_attributes.ATTR_EMBED_TEXT_COUNT: len(batch),
                    trace_attributes.ATTR_EMBED_BATCH_SIZE: self.BATCH_SIZE,
                    trace_attributes.ATTR_LLM_INPUT_TOKENS: token_count,
                    trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
                    trace_attributes.ATTR_USER_ID: user_id,
                },
            ):
                embeddings = await self._request_embeddings(batch)
                if self.mrl_output_dimension is not None:
                    embeddings = self._truncate_vectors(embeddings)
                all_embeddings.extend(embeddings)
            logger.debug(
                "embedding.batch_finished",
                batch_num=offset // self.BATCH_SIZE + 1,
                embedding_count=len(embeddings),
                model=self.model_name,
                token_count=token_count,
            )
        return all_embeddings

    def _truncate_vectors(
        self,
        vectors: list[list[float]],
    ) -> list[list[float]]:
        """
        MRL: первые ``mrl_output_dimension`` компонент — L2 по префиксу.

        Если ``dimension == mrl_output_dimension``, в БД пишется плотный вектор длины N.
        Если ``dimension > mrl_output_dimension``, хвост добивается нулями до ``dimension``.
        """
        if self.mrl_output_dimension is None:
            return vectors
        n = self.mrl_output_dimension
        dense_storage = self.dimension is not None and self.dimension == n
        padded: list[list[float]] = []
        for vec in vectors:
            if len(vec) < n:
                raise ValueError(
                    f"Vector length {len(vec)} is shorter than mrl_output_dimension ({n})"
                )
            tail: list[float] = vec[:n]
            norm = math.hypot(*tail)
            if not math.isfinite(norm):
                raise ValueError("Embedding prefix norm exceeds floating-point range")
            if norm > 0.0:
                tail = [v / norm for v in tail]
            if dense_storage:
                padded.append(tail)
                continue
            full = self.dimension or self._response_dimension
            if full is None or full <= 0:
                message = (
                    "Для MRL с паддингом задайте dimension в конфиге "
                    + "или выполните запрос к API для определения размерности модели"
                )
                raise ValueError(message)
            if n > full:
                raise ValueError('mrl_output_dimension cannot exceed the full vector dimension')
            padded.append(tail + [0.0] * (full - n))
        return padded

    def get_embedding_dimension(self) -> int:
        """Размерность вектора в pgvector (поле ``dimension`` конфига — размер столбца)."""
        if self.dimension is not None:
            return self.dimension
        if self._response_dimension is not None:
            return self._response_dimension
        raise ValueError(
            'embedding dimension is not set: set dimension in config or persist verified metadata in the model catalog'
        )

    def runtime_snapshot(self, *, embedding_tokens: int) -> JsonObject:
        """Хранить идентификатор провайдера и модель без адреса и ключа."""
        snap: JsonObject = {
            "provider": self.provider,
            "model_used": self.model,
            "dimension": self.get_embedding_dimension(),
            "embedding_tokens": embedding_tokens,
        }
        if self.mrl_output_dimension is not None:
            snap["mrl_output_dimension"] = self.mrl_output_dimension
        return snap

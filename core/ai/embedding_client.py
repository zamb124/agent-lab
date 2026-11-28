"""
Canonical embeddings client for OpenAI-compatible POST .../embeddings providers.

Биллинг: span'ы с billing_pending_settlement — фоновая джоба settlement.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import ClassVar, override

import httpx2
import tiktoken
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import core.tracing.attributes as trace_attributes
from core.billing.service import BALANCE_BLOCK_OPERATION_EMBEDDING, BillingService
from core.context import get_context
from core.http import ProxyStrategy, get_httpx_client
from core.logging import get_logger
from core.models.billing_models import UsageType
from core.platform_brand.resolver import (
    UnknownPlatformDomainError,
    require_brand_resolver,
    resolve_brand,
    resolve_context_host,
    resolve_public_base_url,
)
from core.tracing.operation_span import traced_operation
from core.types import JsonObject, OtelAttributeValue

logger = get_logger(__name__)


def _embedding_openrouter_attribution_headers() -> dict[str, str]:
    host = resolve_context_host()
    brand_resolver = require_brand_resolver()
    primary_domain = brand_resolver.primary_platform_domain
    brand = brand_resolver.platform_brands[primary_domain]
    referer = f"https://{primary_domain}"
    if host is not None and host.strip() != "":
        normalized = host.strip()
        try:
            brand = resolve_brand(normalized)
            referer = resolve_public_base_url(normalized)
        except UnknownPlatformDomainError as exc:
            logger.info(
                "platform_brand_unknown_host",
                host=normalized,
                error=str(exc),
            )
    return {
        "HTTP-Referer": referer,
        "X-Title": f"{brand.platform_name} RAG",
    }


class EmbeddingResponseItem(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")

    embedding: list[float] = Field(min_length=1)


class EmbeddingResponsePayload(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")

    data: list[EmbeddingResponseItem]


class AIEmbeddingClient:
    """
    Canonical OpenAI-compatible embeddings transport.
    """

    OPENROUTER_URL: ClassVar[str] = "https://openrouter.ai/api/v1/embeddings"
    BATCH_SIZE: ClassVar[int] = 50  # Максимум текстов в одном запросе

    def __init__(
        self,
        api_key: str,
        *,
        billing_service: BillingService,
        model: str = "openai/text-embedding-3-small",
        base_url: str | None = None,
        timeout: int = 15,
        dimension: int | None = None,
        mrl_output_dimension: int | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if not api_key:
            raise ValueError('API key is required for AIEmbeddingClient')
        if not model.strip():
            raise ValueError('Embedding model is required for AIEmbeddingClient')

        self.api_key: str = api_key
        self.billing_service: BillingService = billing_service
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

        self._tokenizer: tiktoken.Encoding = tiktoken.get_encoding("cl100k_base")
        self._extra_headers: dict[str, str] = dict(extra_headers) if extra_headers else {}
        self._response_dimension: int | None = None

        if base_url:
            self.api_url: str = base_url.rstrip("/")
            if not self.api_url.endswith("/embeddings"):
                self.api_url = f"{self.api_url}/embeddings"
        else:
            self.api_url = self.OPENROUTER_URL

        logger.info("embedding.service_initialized", model=self.model_name, url=self.api_url)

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

    def count_tokens(self, texts: list[str]) -> int:
        total = 0
        for text in texts:
            total += len(self._tokenizer.encode(text))
        return total

    async def _request_embeddings(self, texts: list[str]) -> list[list[float]]:
        """Запрашивает embeddings у единственного настроенного model."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            **_embedding_openrouter_attribution_headers(),
        }
        if self._extra_headers:
            headers = {**headers, **self._extra_headers}

        try:
            async with get_httpx_client(
                timeout=self.timeout,
                strategy=ProxyStrategy.SMART,
            ) as client:
                response = await client.post(
                    self.api_url,
                    headers=headers,
                    json={
                        "model": self.model_name,
                        "input": texts,
                    },
                )
        except (httpx2.HTTPError, OSError) as exc:
            raise ValueError(f"Embedding request failed for model {self.model_name!r}: {exc}") from exc

        if response.status_code != 200:
            error_text = response.text[:200]
            raise ValueError(
                f"Embedding model {self.model_name!r} returned status {response.status_code}: {error_text}"
            )

        try:
            payload = EmbeddingResponsePayload.model_validate_json(response.text)
        except ValidationError as exc:
            raise ValueError(
                f"Embedding model {self.model_name!r} returned invalid response: {response.text[:200]}"
            ) from exc

        embeddings = [item.embedding for item in payload.data]

        if embeddings and not self._embedding_lengths_ok(self.model_name, len(embeddings[0])):
            raise ValueError(
                f"Embedding model {self.model_name!r} returned vector dimension {len(embeddings[0])}"
            )
        if embeddings:
            self._response_dimension = len(embeddings[0])

        return embeddings

    async def _generate_embeddings_batch(self, texts: list[str]) -> list[list[float]]:
        """Генерирует embeddings для одного батча текстов."""
        return await self._request_embeddings(texts)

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

        token_count = self.count_tokens(texts)
        resource_hint = self.model_name

        trace_extra: dict[str, OtelAttributeValue] = {
            trace_attributes.ATTR_EMBED_TEXT_COUNT: len(texts),
            trace_attributes.ATTR_EMBED_BATCH_SIZE: self.BATCH_SIZE,
            trace_attributes.ATTR_LLM_INPUT_TOKENS: token_count,
        }
        actx = get_context()
        if actx is None or actx.active_company is None:
            raise ValueError('Context with active_company is required for generate_embeddings')
        user_id = str(actx.user.user_id).strip()
        if not user_id:
            raise ValueError('Context with user is required for generate_embeddings (billing and notifications)')

        await self.billing_service.require_balance_for_billable_operation(
            actx.active_company.company_id,
            user_id,
            operation_code=BALANCE_BLOCK_OPERATION_EMBEDDING,
            notification_service="rag",
        )
        trace_extra[trace_attributes.ATTR_TENANT_COMPANY_ID] = actx.active_company.company_id
        trace_extra[trace_attributes.ATTR_USER_ID] = user_id

        async with traced_operation(
            "rag.embed.batch",
            event_type="rag.embeddings",
            operation_category="embedding",
            billing_usage_type=UsageType.EMBEDDING_REQUEST.value,
            billing_resource_name=f"embedding:{resource_hint}",
            billing_quantity=token_count,
            billing_pending_settlement=True,
            extra_attributes=trace_extra,
        ) as span:
            logger.info(
                "embedding.batch_started",
                text_count=len(texts),
                token_count=token_count,
            )

            all_embeddings: list[list[float]] = []
            total_batches = (len(texts) + self.BATCH_SIZE - 1) // self.BATCH_SIZE

            for i in range(0, len(texts), self.BATCH_SIZE):
                batch = texts[i : i + self.BATCH_SIZE]
                batch_num = i // self.BATCH_SIZE + 1
                logger.debug(
                    "embedding.batch_chunk_started",
                    batch_num=batch_num,
                    total_batches=total_batches,
                    text_count=len(batch),
                )

                batch_embeddings = await self._generate_embeddings_batch(batch)
                all_embeddings.extend(batch_embeddings)

            span.set_attribute(trace_attributes.ATTR_EMBED_MODEL, self.model_name)
            span.set_attribute(
                trace_attributes.ATTR_BILLING_RESOURCE_NAME,
                f"embedding:{self.model_name}",
            )

            logger.info(
                "embedding.batch_finished",
                embedding_count=len(all_embeddings),
                model=self.model_name,
                token_count=token_count,
            )

            if self.mrl_output_dimension is not None and all_embeddings:
                all_embeddings = self._truncate_vectors(all_embeddings)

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
            norm = math.sqrt(sum(value * value for value in tail))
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

    def get_active_model(self) -> str | None:
        """Возвращает настроенную модель."""
        return self.model_name

    def runtime_snapshot(self, *, embedding_tokens: int) -> JsonObject:
        """Текущее состояние runtime для записи в indexing_runtime.

        Provider определяется по api_url, чтобы не лгать в логах при LitServe.
        """
        url = self.api_url.lower()
        if "openrouter.ai" in url:
            provider = "openrouter"
        elif "8014" in url or "provider_litserve" in url or "provider-litserve" in url:
            provider = "provider_litserve"
        elif "api.openai.com" in url:
            provider = "openai"
        elif "bothub.chat" in url:
            provider = "bothub"
        elif "yandex" in url:
            provider = "yandex"
        else:
            provider = "custom_openai_compatible"
        snap: JsonObject = {
            "provider": provider,
            "api_url": self.api_url,
            "model_used": self.model,
            "dimension": self.get_embedding_dimension(),
            "embedding_tokens": embedding_tokens,
        }
        if self.mrl_output_dimension is not None:
            snap["mrl_output_dimension"] = self.mrl_output_dimension
        return snap


class DeterministicAIEmbeddingClient(AIEmbeddingClient):
    """Deterministic embeddings client for tests and local mock mode."""

    @override
    async def generate_embeddings(self, texts: list[str]) -> list[list[float]]:
        dim = self.get_embedding_dimension()
        embeddings: list[list[float]] = []
        for source_text in texts:
            vector = [0.0] * dim
            tokens = re.findall(r"[\w]+", source_text.lower(), flags=re.UNICODE)
            if not tokens:
                tokens = ["__empty__"]

            def add_feature(feature: str, weight: float = 1.0) -> None:
                digest = hashlib.sha256(feature.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "big") % dim
                sign = 1.0 if digest[4] % 2 == 0 else -1.0
                vector[idx] += sign * weight

            for token in tokens:
                add_feature(token)
            add_feature(f"__document__:{source_text}", weight=0.125)
            norm = math.sqrt(sum(value * value for value in vector))
            if norm == 0.0:
                raise ValueError("Mock embedding norm is zero")
            embeddings.append([value / norm for value in vector])
        return embeddings

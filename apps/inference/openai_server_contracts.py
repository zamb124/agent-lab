"""
Тела запросов и формы ответов OpenAI-совместимого HTTP для Inference ``inference``.

Вызовы через ``core.ai.inference.invoke``.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import ClassVar

from pydantic import BaseModel, ConfigDict

from apps.inference.inference_http_schemas import (
    ModelArchitectureSchema,
    ModelPricingSchema,
    TopProviderSchema,
    V1ModelItemSchema,
    V1ModelsResponseBody,
)
from core.ai.inference_contracts import CHAT_PARAMETERS
from core.ai.retrieval_contracts import EmbeddingResponseItem, OpenAIEmbeddingsResponseBody
from core.config.models import InferenceChatModelEntry, InferenceTextModelEntry


def _openrouter_like_model_object(
    *,
    model_id: str,
    name: str,
    description: str,
    created: int,
    context_length: int,
    output_modalities: list[str],
    input_modalities: list[str] | None = None,
    capabilities: list[str] | None = None,
    native_dimension: int | None = None,
    storage_dimension: int | None = None,
    supported_parameters: list[str] | None = None,
    max_completion_tokens: int | None = None,
) -> V1ModelItemSchema:
    """Один элемент ``data[]`` для команды каталога Router (форма как у OpenRouter)."""
    ins = input_modalities if input_modalities is not None else ["text"]
    slug = model_id.replace("/", "-").lower()
    return V1ModelItemSchema(
        id=model_id,
        canonical_slug=slug,
        name=name,
        created=created,
        description=description,
        context_length=context_length,
        architecture=ModelArchitectureSchema(
            input_modalities=ins,
            output_modalities=output_modalities,
        ),
        pricing=ModelPricingSchema(
            prompt="0",
            completion="0",
            request="0",
            image="0",
        ),
        top_provider=TopProviderSchema(
            name="linnex-rag-gateway",
            is_moderated=False, max_completion_tokens=max_completion_tokens,
        ),
        per_request_limits=None,
        owned_by="linnex-rag-gateway",
        capabilities=capabilities,
        native_dimension=native_dimension,
        storage_dimension=storage_dimension,
        supported_parameters=supported_parameters,
    )


def build_inference_v1_models_response(
    *,
    chat_entries: Sequence[InferenceChatModelEntry] = (),
    embedding_entries: Sequence[InferenceTextModelEntry],
    rerank_entries: Sequence[InferenceTextModelEntry],
    stt_model_ids: list[str],
    tts_model_ids: list[str],
    vad_model_ids: list[str],
    created: int,
    max_length: int,
) -> V1ModelsResponseBody:
    """
    Тело команды каталога Router для провайдера: модели чата, эмбеддингов, реранка и речи,
    те же поля верхнего уровня, что у OpenRouter ``/models``.
    """
    def _uniq(ids: Sequence[str]) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []
        for model_id in ids:
            normalized = model_id.strip()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            ordered.append(normalized)
        return ordered

    stt_ids = _uniq(stt_model_ids)
    tts_ids = _uniq(tts_model_ids)
    vad_ids = _uniq(vad_model_ids)

    data: list[V1ModelItemSchema] = []

    for chat in chat_entries:
        data.append(_openrouter_like_model_object(
            model_id=chat.api_model_id, name=chat.api_model_id,
            description=f"Local GGUF · {chat.filename}", created=created, context_length=chat.context_length,
            output_modalities=["text"], capabilities=["llm_chat", "llm_summarize", "llm_format_markdown"],
            supported_parameters=list(CHAT_PARAMETERS), max_completion_tokens=chat.max_tokens,
        ))

    seen_embedding: set[str] = set()
    for entry in embedding_entries:
        emb_id = entry.api_model_id.strip()
        if not emb_id or emb_id in seen_embedding:
            continue
        seen_embedding.add(emb_id)
        dimension_text = (
            f" Vector dimension {entry.dimension}." if entry.dimension is not None else ""
        )
        data.append(
            _openrouter_like_model_object(
                model_id=emb_id,
                name=emb_id,
                description=f"Local embedding model ({entry.hf_model_id}).{dimension_text}",
                created=created,
                context_length=min(max_length, entry.context_length or max_length),
                output_modalities=["embeddings"],
                capabilities=["embedding"],
                native_dimension=entry.dimension,
                storage_dimension=entry.dimension,
            )
        )

    seen_rerank: set[str] = set()
    for entry in rerank_entries:
        rerank_id = entry.api_model_id.strip()
        if not rerank_id or rerank_id in seen_rerank:
            continue
        seen_rerank.add(rerank_id)
        data.append(
            _openrouter_like_model_object(
                model_id=rerank_id,
                name=rerank_id,
                description=f"Local cross-encoder reranker ({entry.hf_model_id}).",
                created=created,
                context_length=min(max_length, entry.context_length or max_length),
                output_modalities=["text"],
                capabilities=["rerank"],
            )
        )

    for stt_id in stt_ids:
        data.append(
            _openrouter_like_model_object(
                model_id=stt_id,
                name=stt_id,
                description="Local speech recognition.",
                created=created,
                context_length=0,
                input_modalities=["audio"],
                output_modalities=["text"],
                capabilities=["voice_stt"],
            )
        )

    for tts_id in tts_ids:
        data.append(
            _openrouter_like_model_object(
                model_id=tts_id,
                name=tts_id,
                description="Local speech synthesis.",
                created=created,
                context_length=0,
                input_modalities=["text"],
                output_modalities=["audio"],
                capabilities=["voice_tts"],
            )
        )

    for vad_id in vad_ids:
        data.append(
            _openrouter_like_model_object(
                model_id=vad_id,
                name=vad_id,
                description="Local voice activity detection.",
                created=created,
                context_length=0,
                input_modalities=["audio"],
                output_modalities=["text"],
                capabilities=["voice_vad"],
            )
        )

    return V1ModelsResponseBody(data=data)


class OpenAIEmbeddingsRequest(BaseModel):
    """Тело POST ``/v1/embeddings`` (совместимо с OpenAI)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")

    model: str
    input: str | list[str]


class RerankQueryPassagesRequest(BaseModel):
    """Тело POST ``/v1/rerank`` (совпадает с полезной нагрузкой ``AIRerankerHTTPClient``)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    model: str | None = None
    query: str
    passages: list[str]


def normalize_embedding_inputs(inp: str | list[str]) -> list[str]:
    return [inp] if isinstance(inp, str) else list(inp)


def build_openai_embeddings_response(*, model_id: str, vectors: list[list[float]]) -> OpenAIEmbeddingsResponseBody:
    """Ответ POST ``/v1/embeddings`` (поле ``model`` — канонический id, как в ``AIEmbeddingClient``)."""
    data = [
        EmbeddingResponseItem(
            embedding=row,
            index=i,
        )
        for i, row in enumerate(vectors)
    ]
    return OpenAIEmbeddingsResponseBody(
        data=data,
        model=model_id,
    )


def placeholder_rerank_scores(query: str, passages: list[str]) -> list[float]:
    """Детерминированные скоры для ``inference.infra.backend=placeholder`` и тестов."""
    q = set(query.lower().split())
    return [float(len(q & set(p.lower().split()))) for p in passages]


def placeholder_embedding_vector(text: str, *, dimension: int) -> list[float]:
    """Детерминированный unit-vector для ``inference.infra.backend=placeholder`` и тестов.

    Хеши слов и полного текста образуют разреженный вектор с единичной нормой.
    """
    vector = [0.0] * dimension
    tokens = re.findall(r"[\w]+", text.lower(), flags=re.UNICODE)
    if not tokens:
        tokens = ["__empty__"]
    for feature in (*tokens, f"__document__:{text}"):
        weight = 0.125 if feature.startswith("__document__:") else 1.0
        digest = hashlib.sha256(feature.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dimension
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[idx] += sign * weight
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        raise ValueError("placeholder embedding norm is zero")
    return [value / norm for value in vector]

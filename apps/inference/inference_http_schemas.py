"""
HTTP-контракты ``inference`` для OpenAPI и проверок ответов.

Семантика совпадает с ``openai_server_contracts`` и с тем, что потребляют
``AIEmbeddingClient`` / ``AIRerankerHTTPClient`` (``core.ai.rerank_client``).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from core.models.voice_models import VADSegment


class VADSegmentsResponseBody(BaseModel):
    """Ответ POST ``/v1/audio/vad``."""

    segments: list[VADSegment]


class ModelArchitectureSchema(BaseModel):
    input_modalities: list[str]
    output_modalities: list[str]


class ModelPricingSchema(BaseModel):
    prompt: str
    completion: str
    request: str
    image: str


class TopProviderSchema(BaseModel):
    name: str
    max_completion_tokens: int | None = None
    is_moderated: bool


class V1ModelItemSchema(BaseModel):
    """Один объект в ``data`` для команды каталога Router (форма как у OpenRouter)."""

    id: str
    canonical_slug: str
    name: str
    created: int
    description: str
    context_length: int
    architecture: ModelArchitectureSchema
    pricing: ModelPricingSchema
    top_provider: TopProviderSchema
    per_request_limits: None = None
    object: Literal["model"] = "model"
    owned_by: str
    capabilities: list[str] | None = None
    native_dimension: int | None = None
    storage_dimension: int | None = None
    supported_parameters: list[str] | None = None


class V1ModelsResponseBody(BaseModel):
    """Ответ команды каталога Router (модели чата, эмбеддингов, реранка и речи)."""

    object: Literal["list"] = "list"
    data: list[V1ModelItemSchema]

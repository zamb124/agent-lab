"""Каталог AI-моделей."""

from __future__ import annotations

import asyncio
from datetime import datetime
from itertools import batched
from typing import ClassVar, Self, override

from oxyde import Field as DbField
from pydantic import BaseModel, Field, model_validator

from core.ai.models.contracts import (
    AIAvailabilityStatus,
    AICostOrigin,
    AIModelMetadataStatus,
    ArtificialAnalysisIndices,
)
from core.ai.providers import AICapability
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject


class _CatalogEntry(BaseModel):
    provider: str
    model_id: str
    capabilities: tuple[AICapability, ...]


class AIModelRecord(PlatformModel):
    """Модель провайдера. Глобальная таблица ``ai_models`` в ``platform_shared``."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    ai_model_id: str = DbField(default="", db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "ai_models"
        unique_together: list[tuple[str, str]] = [("provider", "model_id")]

    provider: str = DbField(db_index=True)
    model_id: str = DbField(db_index=True)
    capabilities: tuple[AICapability, ...] = DbField(default_factory=tuple, db_type="JSONB")
    input_modalities: tuple[str, ...] = DbField(default_factory=tuple, db_type="JSONB")
    output_modalities: tuple[str, ...] = DbField(default_factory=tuple, db_type="JSONB")
    supported_parameters: tuple[str, ...] = DbField(default_factory=tuple, db_type="JSONB")
    context_length: int | None = None
    created: int | None = None
    native_dimension: int | None = None
    storage_dimension: int | None = None
    mrl_output_dimension: int | None = None
    supports_tools: bool = False
    supports_structured_output: bool = False
    is_free: bool | None = None
    free_reason: str | None = None
    free_policy: str | None = None
    pricing: JsonObject | None = DbField(default=None, db_type="JSONB")
    artificial_analysis: ArtificialAnalysisIndices | None = DbField(default=None, db_type="JSONB")
    availability_status: AIAvailabilityStatus = "unknown"
    metadata_status: AIModelMetadataStatus = "discovered"
    last_seen_at: datetime | None = instant_field(default=None)
    payload: JsonObject = DbField(default_factory=dict, db_type="JSONB")

    @model_validator(mode="after")
    def bind_ai_model_id(self) -> "AIModelRecord":
        if self.provider == "" or self.model_id == "":
            raise ValueError("provider and model_id are required")
        self.ai_model_id = f"{self.provider}:{self.model_id}"
        return self

    @override
    async def pre_save(self, *, is_create: bool, update_fields: set[str] | None = None) -> None:
        _ = is_create, update_fields
        if self.provider == "" or self.model_id == "":
            raise ValueError("provider and model_id are required")
        self.ai_model_id = f"{self.provider}:{self.model_id}"

    @property
    def supports_json_schema(self) -> bool:
        return self.supports_structured_output

    @property
    def supports_vision(self) -> bool:
        return "image" in self.input_modalities

    @property
    def supports_image_output(self) -> bool:
        return "image" in self.output_modalities

    @classmethod
    async def list_unordered_by_provider(cls, provider: str) -> list[Self]:
        """Строки одного provider. Порядка и предела нет."""
        return await cls.objects.filter(provider=provider).all()

    @classmethod
    async def model_ids_by_providers_asc(
        cls, providers: list[str], capability: AICapability,
    ) -> dict[str, list[str | JsonObject]]:
        """One projection for the requested providers, excluding model payloads and pricing."""
        groups: dict[str, list[str | JsonObject]] = {provider: [] for provider in providers}
        if not providers:
            return groups
        # Keep the editor and chat in the same order even when their query plans differ.
        rows = await (
            cls.objects.filter(provider__in=providers)
            .order_by("provider", "model_id")
            .values("provider", "model_id", "capabilities")
            .all()
        )
        for row in rows:
            entry = _CatalogEntry.model_validate(row)
            if capability in entry.capabilities:
                groups[entry.provider].append(entry.model_id)
        return groups

    @classmethod
    async def list_unordered_by_provider_and_capability(
        cls,
        provider: str,
        capability: AICapability,
    ) -> list[Self]:
        """Строки одного provider с этой capability. Порядок списка провайдера не меняется. Предела нет."""
        rows = await cls.list_unordered_by_provider(provider)
        return [row for row in rows if capability in row.capabilities]

    @classmethod
    async def sync_catalog(cls, records: list[Self]) -> int:
        """Keep provider order on duplicate IDs and retain independently collected analysis."""
        stored = await cls.get_many(list(dict.fromkeys(row.ai_model_id for row in records)))
        incoming: dict[str, Self] = {}
        for row in records:
            key = row.ai_model_id
            previous = incoming.get(key) or stored.get(key)
            if previous is not None and previous.artificial_analysis is not None and row.artificial_analysis is None:
                row = row.model_copy(update={"artificial_analysis": previous.artificial_analysis})
            incoming[key] = row

        # Providers already sync concurrently. Bound writes per provider and keep
        # PlatformModel.set's insert race handling for overlapping syncs.
        changes = (row for key, row in incoming.items() if row != stored.get(key))
        for batch in batched(changes, 4):
            async with asyncio.TaskGroup() as group:
                for row in batch:
                    _ = group.create_task(cls.set(row))
        return len(incoming)

    @classmethod
    async def by_provider_and_model_id(cls, provider: str, model_id: str) -> Self | None:
        return await cls.get(f"{provider}:{model_id}")

    @classmethod
    async def delete_by_provider(cls, provider: str) -> int:
        return await cls.objects.filter(provider=provider).delete()


_REASONING_EFFORT_CHEAPEST_FIRST: tuple[str, ...] = (
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)


def compatible_reasoning_effort(payload: JsonObject, effort: str) -> str:
    """Усилие, которое каталог модели принимает.

    ``none`` при ``reasoning.mandatory`` заменяется на самое дешёвое значение из
    ``supported_efforts``: иначе эндпоинт отвечает 400.
    """
    reasoning = payload.get("reasoning")
    if not isinstance(reasoning, dict):
        return effort
    supported: set[str] = set()
    supported_raw = reasoning.get("supported_efforts")
    if isinstance(supported_raw, list):
        for item in supported_raw:
            if isinstance(item, str):
                supported.add(item)
    if effort in supported:
        return effort
    if reasoning.get("mandatory") is True and supported:
        for name in _REASONING_EFFORT_CHEAPEST_FIRST:
            if name in supported:
                return name
    return effort


class ResolvedAIModel(BaseModel):
    capability: AICapability
    provider: str | None
    model: str | None = None
    base_url: str | None = None
    endpoint_url: str | None = None
    api_key: str | None = None
    folder_id: str | None = None
    headers: JsonObject = Field(default_factory=dict)
    body: JsonObject = Field(default_factory=dict)
    dimension: int | None = None
    mrl_output_dimension: int | None = None
    cost_origin: AICostOrigin = "platform"
    fallback_models: tuple[JsonObject, ...] = Field(default_factory=tuple)
    model_record: AIModelRecord | None = None
    metadata: JsonObject = Field(default_factory=dict)

    @property
    def billing_resource_name(self) -> str:
        if self.cost_origin == "company":
            if self.capability == AICapability.EMBEDDING:
                return "embedding:byok"
            if self.capability == AICapability.RERANK:
                return "rerank:byok"
            return "llm:byok"
        if self.capability == AICapability.EMBEDDING:
            return f"embedding:{self.model or 'embedding'}"
        if self.capability == AICapability.RERANK:
            resource = self.metadata.get("billing_resource_id")
            if isinstance(resource, str) and resource.strip():
                return f"rerank:{resource.strip()}"
            return f"rerank:{self.model or 'rerank'}"
        return f"llm:{self.model or 'unknown'}"


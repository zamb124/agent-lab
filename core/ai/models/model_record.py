"""Каталог AI-моделей."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self, override

from oxyde import Field as DbField
from oxyde import atomic
from pydantic import BaseModel, Field, model_validator

from core.ai.llm_config import LLMCallConfig
from core.ai.model_limits import WINDOW_REQUIRED, positive_tokens
from core.ai.models.contracts import (
    AIAvailabilityStatus,
    AICostOrigin,
    AIModelMetadataStatus,
    ArtificialAnalysisIndices,
)
from core.ai.providers import AICapability
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, require_json_object
from core.utils.time import Instant, parse_instant, utcnow

_BLOCKED_STATUSES: tuple[AIAvailabilityStatus, ...] = ("disabled", "unavailable")


def model_is_blocked(status: AIAvailabilityStatus) -> bool:
    """Unknown health alone must not exclude a newly discovered model."""
    return status in _BLOCKED_STATUSES


class CatalogEntry(BaseModel):
    availability_status: AIAvailabilityStatus
    provider: str
    model_id: str
    capabilities: tuple[AICapability, ...]
    supports_tools: bool = False
    input_modalities: tuple[str, ...] = ()
    output_modalities: tuple[str, ...] = ()
    context_length: int | None = None
    storage_dimension: int | None = None
    native_dimension: int | None = None
    mrl_output_dimension: int | None = None
    metadata_status: AIModelMetadataStatus = "discovered"
    is_free: bool | None = None
    free_reason: str | None = None
    free_policy: str | None = None
    last_seen_at: Instant | None = None

    payload: JsonObject = Field(default_factory=dict, exclude=True)

    def supports(self, capability: str, *, storage_dimension: int | None = None) -> bool:
        if capability == AICapability.EMBEDDING and storage_dimension is not None and self.storage_dimension != storage_dimension:
            return False
        return capability in self.capabilities and (
            capability not in WINDOW_REQUIRED or positive_tokens(self.context_length) is not None
        )

    def usable_for(self, capability: str) -> bool:
        return not model_is_blocked(self.availability_status) and self.supports(capability)

    def choice(self) -> JsonObject:
        option: JsonObject = {"value": self.model_id, "label": self.model_id}
        if model_is_blocked(self.availability_status):
            option["unavailable_reason"] = self.availability_status
        return option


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
    async def catalog_entries_by_id_unordered(
        cls, ids: set[str], *, include_payload: bool = False,
    ) -> dict[str, CatalogEntry]:
        """Project only routing metadata for the requested deployment entries."""
        if not ids:
            return {}
        fields = [
            "provider", "model_id", "capabilities", "availability_status", "is_free", "free_policy", "free_reason",
            "context_length", "last_seen_at", "supports_tools", "input_modalities", "output_modalities",
        ]
        if include_payload:
            fields.append("payload")
        rows = await cls.objects.filter(ai_model_id__in=list(ids)).values(*fields).all()
        return {f"{entry.provider}:{entry.model_id}": entry for entry in map(CatalogEntry.model_validate, rows)}

    @classmethod
    async def catalog_entries_asc(
        cls, providers: list[str], *, dimensions: bool = False, include_payload: bool = False,
    ) -> list[CatalogEntry]:
        """Load provider details only for callers that need the wire contract."""
        if not providers:
            return []
        fields = ["provider", "model_id", "capabilities", "availability_status", "context_length"]
        if include_payload:
            fields.append("payload")
        if dimensions:
            fields.extend(("storage_dimension", "native_dimension", "mrl_output_dimension", "metadata_status"))
        rows = await (
            cls.objects.filter(provider__in=providers)
            .order_by("provider", "model_id")
            .values(*fields)
            .all()
        )
        return [CatalogEntry.model_validate(row) for row in rows]

    @classmethod
    async def model_ids_by_providers_asc(
        cls, providers: list[str], capability: AICapability, *, storage_dimension: int | None = None,
    ) -> dict[str, list[str | JsonObject]]:
        groups: dict[str, list[str | JsonObject]] = {provider: [] for provider in providers}
        dimensions = capability == AICapability.EMBEDDING and storage_dimension is not None
        for entry in await cls.catalog_entries_asc(providers, dimensions=dimensions):
            if entry.supports(capability, storage_dimension=storage_dimension):
                groups[entry.provider].append(
                    entry.choice() if model_is_blocked(entry.availability_status) else entry.model_id
                )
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
    async def fresh_chat_catalogs(cls, providers: frozenset[str], cutoff: datetime) -> set[str]:
        rows = await cls.objects.filter(provider__in=list(providers)).values(
            "provider", "capabilities", "last_seen_at",
        ).all()
        fresh: set[str] = set()
        stale: set[str] = set()
        now = utcnow()
        for raw in rows:
            row = require_json_object(raw, "chat catalog")
            provider, capabilities = row["provider"], row["capabilities"]
            if not isinstance(provider, str) or not isinstance(capabilities, list):
                raise ValueError("Invalid catalog capabilities")
            if AICapability.LLM_CHAT in capabilities:
                seen = parse_instant(row["last_seen_at"]) if row["last_seen_at"] is not None else None
                (fresh if seen and cutoff < seen <= now else stale).add(provider)
        return fresh - stale

    @classmethod
    async def lock_free_candidate(cls, provider: str, model_id: str) -> Self | None:
        return await cls.objects.filter(provider=provider, model_id=model_id).for_share().get_or_none()

    @classmethod
    async def expire_chat_catalog(cls, provider: str) -> None:
        rows = await cls.catalog_entries_asc([provider])
        ids = [row.model_id for row in rows if AICapability.LLM_CHAT in row.capabilities]
        if ids:
            _ = await cls.objects.filter(provider=provider, model_id__in=ids).update(last_seen_at=None)

    @classmethod
    async def quarantine_charged_model(cls, provider: str, model_id: str) -> None:
        """Keep a verified charge blocked across refreshes until operator review."""
        _ = await cls.objects.filter(provider=provider, model_id=model_id).update(
            free_policy="charge_review",
        )

    @classmethod
    async def publish_catalog(
        cls, provider: str, records: list[Self], *, authoritative: bool, chat_only: bool = False,
    ) -> int:
        """Publish a validated provider response in one transaction, including withdrawals."""
        if not records and not authoritative:
            raise RuntimeError(f"provider {provider} did not return models")
        if any(row.provider != provider for row in records):
            raise ValueError("Catalog contains another provider")
        ids = {row.model_id for row in records}
        if len(ids) != len(records):
            raise ValueError("Duplicate model ID in provider catalog")
        async with atomic(using="shared"):
            # Responses-only entries have a wire method but no company chat role.
            wire_methods = provider == "openai"
            existing = await cls.catalog_entries_asc(
                [provider], include_payload=wire_methods,
            ) if authoritative or chat_only else []
            if chat_only:
                # A pricing refresh must withdraw previous chat support when it disappears,
                # while leaving independent embedding probes and other catalog entries alone.
                existing = [row for row in existing if AICapability.LLM_CHAT in row.capabilities]
                previous = {row.model_id for row in existing}
                records = [row for row in records if AICapability.LLM_CHAT in row.capabilities or row.model_id in previous]
                ids = {row.model_id for row in records}
            if authoritative:
                missing = [
                    row.model_id for row in existing
                    if row.model_id not in ids and (row.capabilities or row.payload.get("endpoints"))
                ]
                if missing:
                    withdrawn = cls.objects.filter(provider=provider, model_id__in=missing)
                    if wire_methods:
                        _ = await withdrawn.update(capabilities=[], is_free=False, free_reason=None, payload={})
                    else:
                        _ = await withdrawn.update(capabilities=[], is_free=False, free_reason=None)
            if not records:
                return 0
            count = await cls.sync_catalog(records)
            _ = await cls.objects.filter(provider=provider, model_id__in=list(ids)).update(last_seen_at=utcnow())
            return count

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
            # Discovery cannot undo a policy block. Recovery from an outage
            # requires an explicit status, not a provider omitting this field.
            if previous is not None and (
                previous.availability_status == "disabled"
                or (previous.availability_status == "unavailable" and row.availability_status == "unknown")
            ):
                row = row.model_copy(update={"availability_status": previous.availability_status})
            incoming[key] = row

        # A transaction uses one connection. Batch inserts and only update changed metadata.
        # Oxyde omits null columns on insert, so a batch must share a column set.
        additions: dict[frozenset[str], list[Self]] = {}
        for key, row in incoming.items():
            existing = stored.get(key)
            if existing is None:
                columns = frozenset(row.model_dump(exclude_none=True))
                additions.setdefault(columns, []).append(row)
                continue
            row = row.model_copy(update={"last_seen_at": existing.last_seen_at, "free_policy": existing.free_policy})
            if row == existing:
                continue
            fields = set(cls.model_fields) - {"ai_model_id", "provider", "model_id", "last_seen_at", "free_policy"}
            if existing.availability_status == row.availability_status:
                fields.discard("availability_status")
            if existing.artificial_analysis == row.artificial_analysis:
                fields.discard("artificial_analysis")
            _ = await row.save(update_fields=fields)
        for batch in additions.values():
            _ = await cls.objects.bulk_create(batch, batch_size=100)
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
    connection_id: str | None = Field(default=None, exclude=True, repr=False)
    fallback_models: tuple[LLMCallConfig, ...] = Field(default_factory=tuple)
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
            return f"rerank:{self.model or 'rerank'}"
        return f"llm:{self.model or 'unknown'}"


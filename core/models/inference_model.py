"""Желаемое размещение, подготовка артефакта и опубликованное поколение модели."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import ClassVar, Literal, Self, TypeAlias
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Q
from oxyde.exceptions import UniqueViolationError
from pydantic import BaseModel, ConfigDict, Field

from core.config.models import (
    InferenceSTTModelEntry,
    InferenceTextModelEntry,
    InferenceTTSModelEntry,
    InferenceVADModelEntry,
)
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject
from core.utils.time import utcnow

InferenceModelKind = Literal["embedding", "rerank", "stt", "tts", "vad"]
InferenceModelStatus = Literal[
    "pending", "downloading", "warming", "ready", "failed", "deleting", "deleted"
]

INFERENCE_MODEL_KINDS: tuple[InferenceModelKind, ...] = (
    "embedding",
    "rerank",
    "stt",
    "tts",
    "vad",
)


InferenceCatalogEntry: TypeAlias = (
    InferenceTextModelEntry
    | InferenceSTTModelEntry
    | InferenceTTSModelEntry
    | InferenceVADModelEntry
)

_ENTRY_MODEL_BY_KIND: dict[InferenceModelKind, type[BaseModel]] = {
    "embedding": InferenceTextModelEntry,
    "rerank": InferenceTextModelEntry,
    "stt": InferenceSTTModelEntry,
    "tts": InferenceTTSModelEntry,
    "vad": InferenceVADModelEntry,
}


def inference_entry_params(entry: InferenceCatalogEntry) -> JsonObject:
    """JSONB ``params`` строки: поля записи сверх api_model_id/hf_model_id."""
    payload: JsonObject = entry.model_dump(mode="json", exclude={"api_model_id", "hf_model_id"})
    return {key: value for key, value in payload.items() if value is not None}


def build_inference_entry(
    *,
    kind: InferenceModelKind,
    api_model_id: str,
    hf_model_id: str,
    params: JsonObject | None = None,
) -> InferenceCatalogEntry:
    """Типизированная запись каталога для kind; ``ValueError`` при невалидных params."""
    if params and {"hf_model_id", "api_model_id"} & params.keys():
        raise ValueError("Model identity cannot be overridden by params")
    entry_type = _ENTRY_MODEL_BY_KIND[kind]
    validated = entry_type.model_validate(
        {
            "api_model_id": api_model_id,
            "hf_model_id": hf_model_id,
            **(params or {}),
        }
    )
    if not isinstance(
        validated,
        InferenceTextModelEntry
        | InferenceSTTModelEntry
        | InferenceTTSModelEntry
        | InferenceVADModelEntry,
    ):
        raise TypeError(
            f"inference entry for kind={kind} produced {type(validated).__name__}"
        )
    validate_inference_entry(kind, validated)
    return validated


def validate_inference_entry(kind: InferenceModelKind, entry: InferenceCatalogEntry) -> None:
    """Apply the same placement constraints to configuration and console commands."""
    if not isinstance(entry, _ENTRY_MODEL_BY_KIND[kind]):
        raise ValueError("Model profile does not match its capability")
    for name, value in (("api_model_id", entry.api_model_id), ("hf_model_id", entry.hf_model_id)):
        if not value.strip() or value.strip() != value:
            raise ValueError(f"inference {kind}_models: invalid {name}")
    if kind == "rerank" and isinstance(entry, InferenceTextModelEntry) and entry.dimension is not None:
        raise ValueError("inference rerank_models: dimension only applies to embeddings")
    if isinstance(entry, InferenceVADModelEntry) and entry.sample_rate not in (None, 8000, 16000):
        raise ValueError("Silero expects 8000 or 16000 Hz")


class InferenceModel(PlatformModel):
    """Строка желаемого состояния одной локальной модели inference."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    model_id: str = DbField(default="", db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "inference_models"

    kind: InferenceModelKind = DbField(db_index=True)
    api_model_id: str = DbField(db_index=True, db_unique=True)
    hf_model_id: str
    status: InferenceModelStatus = DbField(default="pending", db_index=True)
    generation: str | None = DbField(default=None)
    ready_until: datetime | None = instant_field(default=None)
    artifact_revision: str | None = DbField(default=None)
    artifact_digest: str | None = DbField(default=None)
    candidate_id: str | None = DbField(default=None)
    candidate_status: Literal["idle", "pending", "downloading", "warming", "failed"] = DbField(default="idle")
    candidate: JsonObject | None = DbField(default=None, db_type="JSONB")
    previous: JsonObject | None = DbField(default=None, db_type="JSONB")
    candidate_error: str | None = DbField(default=None)
    error: str | None = DbField(default=None)
    params: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    created_at: datetime = instant_field(default_factory=utcnow, db_index=True)
    updated_at: datetime = instant_field(default_factory=utcnow)

    @property
    def routable(self) -> bool:
        return bool(self.status == "ready" and self.generation and self.ready_until and self.ready_until > utcnow())

    @staticmethod
    def deadline() -> datetime:
        return utcnow() + timedelta(seconds=30)

    @classmethod
    async def renew(cls, generations: list[str]) -> None:
        if generations:
            _ = await cls.objects.filter(status="ready", generation__in=generations).update(ready_until=cls.deadline())

    @classmethod
    async def fail_out_of_memory(cls, api_model_id: str, generation: str) -> bool:
        """A delayed failure cannot revoke a replacement or resurrect a deleted model."""
        return await cls.objects.filter(
            api_model_id=api_model_id, generation=generation, status="ready",
        ).update(
            status="failed", ready_until=None, error="memory_exhausted", updated_at=utcnow(),
            candidate_id=None, candidate_status="idle", candidate=None, candidate_error=None,
        ) == 1

    def profile(self) -> JsonObject:
        return {
            "hf_model_id": self.hf_model_id, "params": self.params,
            "artifact_revision": self.artifact_revision, "artifact_digest": self.artifact_digest,
        }

    def candidate_view(self) -> Self:
        if not self.candidate_id or not self.candidate or self.candidate_status == "idle":
            raise ValueError("Missing replacement")
        return type(self).model_validate({
            "model_id": self.model_id, "kind": self.kind, "api_model_id": self.api_model_id,
            **self.candidate, "generation": self.candidate_id, "status": self.candidate_status,
        })

    def for_warmup(self, generation: str | None) -> Self | None:
        if not generation:
            return None
        if self.status == "ready" and self.candidate_status == "warming" and self.candidate_id == generation:
            return self.candidate_view()
        return self if self.status == "warming" and self.generation == generation else None

    async def stage(self, expected: str, entry: InferenceCatalogEntry | None) -> Self:
        if self.kind == "embedding":
            raise ValueError("Use a new model ID and reindex before switching embedding space")
        if entry is None:
            if not self.previous:
                raise ValueError("No previous generation")
            profile = self.previous
        else:
            if entry.api_model_id != self.api_model_id or not entry.hf_model_id.strip():
                raise ValueError("Invalid replacement identity")
            profile = {"hf_model_id": entry.hf_model_id.strip(), "params": inference_entry_params(entry)}
        updated = await type(self).objects.filter(
            model_id=self.model_id, generation=expected, status="ready", ready_until__gt=utcnow(), candidate_status__in=["idle", "failed"],
        ).update(candidate_id=uuid4().hex, candidate=profile, candidate_status="pending",
                 candidate_error=None, updated_at=utcnow())
        if updated != 1:
            raise ValueError("Placement changed or replacement in progress")
        return await type(self).require(self.model_id)

    @classmethod
    async def claim_replacement_by_updated_at_asc(cls) -> Self | None:
        rows = await cls.objects.filter(status="ready", candidate_status="pending").order_by("updated_at").limit(1).all()
        if not rows:
            return None
        row = rows[0]
        changed = await row.advance_replacement("pending", "downloading")
        return await cls.require(row.model_id) if changed else None

    async def advance_replacement(
        self, expected: str, status: str, *, target: Self | None = None, error: str | None = None,
    ) -> bool:
        if status == "pending" and error != "router_unavailable":
            return False
        if not self.candidate_id or (expected, status) not in {
            ("pending", "downloading"), ("downloading", "warming"), ("downloading", "failed"),
            ("warming", "failed"), ("warming", "ready"), ("warming", "pending"),
        }:
            return False
        query = type(self).objects.filter(
            model_id=self.model_id, generation=self.generation, status="ready",
            candidate_id=self.candidate_id, candidate_status=expected,
        )
        if target and target.generation != self.candidate_id:
            raise ValueError("Unexpected generation")
        if status == "ready":
            if expected != "warming" or target is None or not target.artifact_revision:
                raise ValueError("Unprepared generation")
            return await query.update(
                hf_model_id=target.hf_model_id, params=target.params,
                artifact_revision=target.artifact_revision, artifact_digest=target.artifact_digest,
                generation=self.candidate_id, previous=self.profile(), ready_until=self.deadline(),
                candidate_id=None, candidate=None, candidate_error=None, candidate_status="idle", updated_at=utcnow(),
            ) == 1
        return await query.update(
            candidate_status=status, candidate_error=error,
            candidate=target.profile() if target else self.candidate, updated_at=utcnow(),
        ) == 1

    def to_entry(self) -> InferenceCatalogEntry:
        """Типизированная запись каталога для kind (params → entry-модель)."""
        return build_inference_entry(
            kind=self.kind,
            api_model_id=self.api_model_id,
            hf_model_id=self.hf_model_id,
            params=self.params,
        )

    @classmethod
    async def require(cls, model_id: str) -> Self:
        row = await cls.get(model_id)
        if row is None:
            raise ValueError(f"inference_models: model not found: {model_id}")
        return row

    @classmethod
    async def by_api_model_id(cls, api_model_id: str) -> Self | None:
        return await cls.objects.filter(api_model_id=api_model_id).get_or_none()

    @classmethod
    async def preparing_for_background_work(cls, api_model_id: str) -> bool:
        """Warmups share the executor. A replacement can warm while its primary is ready."""
        return await cls.objects.filter(
            Q(status="warming") | Q(candidate_status="warming")
            | Q(api_model_id=api_model_id, status__in=["pending", "downloading"]),
        ).exists()

    @classmethod
    async def list_ready_by_created_at_asc(cls) -> list[Self]:
        """Все ready-строки по created_at ASC — детерминированный boot-time каталог."""
        return await cls.objects.filter(status="ready", ready_until__gt=utcnow()).order_by("created_at").all()

    @classmethod
    async def list_by_created_at_desc(cls) -> list[Self]:
        """Все строки для админ-списка, ORDER BY created_at DESC. Предела нет."""
        return await cls.objects.order_by("-created_at").all()

    @classmethod
    async def _register(cls, kind: InferenceModelKind, entry: InferenceCatalogEntry) -> Self:
        """Return the exact placement or atomically reserve a new public name."""
        validate_inference_entry(kind, entry)
        existing = await cls.by_api_model_id(entry.api_model_id)
        if existing is not None:
            return existing
        try:
            return await cls.objects.create(instance=cls(
                model_id=str(uuid4()), kind=kind, api_model_id=entry.api_model_id,
                hf_model_id=entry.hf_model_id, params=inference_entry_params(entry),
            ))
        except UniqueViolationError as exc:
            # A concurrent identical command is idempotent. A differently
            # spelled name must never resolve to the winner's placement.
            existing = await cls.by_api_model_id(entry.api_model_id)
            if existing is None:
                raise ValueError("Model ID is already in use") from exc
            return existing

    @classmethod
    async def upsert_seed(
        cls, *, kind: InferenceModelKind, entry: InferenceCatalogEntry,
    ) -> Self | None:
        """Seed missing rows only. Operator changes and tombstones are authoritative."""
        row = await cls._register(kind, entry)
        return None if row.status == "deleted" else row

    @classmethod
    async def create_or_replace(
        cls, *, kind: InferenceModelKind, entry: InferenceCatalogEntry,
    ) -> Self:
        """Only removed non-embedding placements can be reused by a create command."""
        existing = await cls._register(kind, entry)
        hf_model_id = entry.hf_model_id
        params = inference_entry_params(entry)
        if existing.status != "deleted":
            if existing.kind == kind and existing.hf_model_id == hf_model_id and existing.params == params:
                return existing
            raise ValueError("Model ID is already in use")
        if existing.kind == "embedding" or kind == "embedding":
            raise ValueError("Embedding model IDs cannot be reused")
        changed = await cls.objects.filter(model_id=existing.model_id, status="deleted").update(
            kind=kind, hf_model_id=hf_model_id, params=params, status="pending", updated_at=utcnow(),
            candidate=None, candidate_id=None, candidate_status="idle", candidate_error=None,
            previous=None, generation=None, ready_until=None, artifact_revision=None, artifact_digest=None, error=None,
        )
        if changed != 1:
            raise ValueError("Model ID is already in use")
        return await cls.require(existing.model_id)

    async def request_status(self, status: Literal["deleting", "pending"]) -> Self:
        if self.status in {"deleted", "deleting"} or (status == "pending" and self.status != "failed"):
            raise ValueError("Invalid placement transition")
        changed = await type(self).objects.filter(
            model_id=self.model_id, status=self.status, generation=self.generation, candidate_id=self.candidate_id,
        ).update(status=status, ready_until=None, error=None, updated_at=utcnow())
        if changed != 1:
            raise ValueError("Placement changed")
        return await type(self).require(self.model_id)

    async def cancel_replacement(self, candidate_id: str) -> Self:
        changed = await type(self).objects.filter(
            model_id=self.model_id, status="ready", generation=self.generation, candidate_id=candidate_id,
            candidate_status__in=["pending", "downloading", "warming", "failed"],
        ).update(candidate=None, candidate_id=None, candidate_error=None, candidate_status="idle", updated_at=utcnow())
        if changed != 1:
            raise ValueError("Replacement changed")
        return await type(self).require(self.model_id)

    async def transition(
        self, expected: InferenceModelStatus, status: InferenceModelStatus, *, error: str | None = None,
    ) -> bool:
        if status == "pending" and error != "router_unavailable":
            return False
        if (expected, status) not in {
            ("downloading", "warming"), ("downloading", "failed"), ("warming", "ready"),
            ("warming", "failed"), ("warming", "pending"), ("deleting", "deleted"),
        } or (status in {"warming", "ready"} and not (self.artifact_revision and self.generation)):
            return False
        changed = await type(self).objects.filter(
            model_id=self.model_id, status=expected, generation=self.generation,
        ).update(
            status=status, error=error, updated_at=utcnow(),
            ready_until=self.deadline() if status == "ready" else None,
            artifact_revision=self.artifact_revision, artifact_digest=self.artifact_digest,
        )
        return changed == 1

    @classmethod
    async def claim_next_pending_download_by_created_at_asc(cls) -> Self | None:
        """Самая старая ``pending`` → ``downloading``. ``None`` — очередь пуста."""
        rows = (
            await cls.objects.filter(status="pending")
            .order_by("created_at")
            .limit(1)
            .all()
        )
        if not rows:
            return None
        row = rows[0]
        affected = await cls.objects.filter(
            model_id=row.model_id, status="pending"
        ).update(status="downloading", generation=uuid4().hex, updated_at=utcnow())
        if affected == 0:
            return None
        return await cls.require(row.model_id)

    @classmethod
    async def next_deletion_by_created_at_asc(cls, busy: set[str]) -> Self | None:
        rows = await cls.objects.filter(status="deleting").order_by("created_at").limit(len(busy) + 1).all()
        return next((row for row in rows if row.api_model_id not in busy), None)

    @classmethod
    async def recover_placements(cls) -> int:
        """Crash-recovery при старте ops-цикла: недокачанные обратно в очередь."""
        _ = await cls.objects.filter(candidate_status__in=["warming", "downloading"]).update(
            candidate_status="pending", updated_at=utcnow(),
        )
        return await cls.objects.filter(status__in=["ready", "warming", "downloading"]).update(
            status="pending", generation=None, ready_until=None, updated_at=utcnow()
        )


class InferenceCatalogEntries(BaseModel):
    """Снимок ready-каталога по kind для резолверов платформы (DTO, voice_resolver)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)

    embedding: tuple[InferenceTextModelEntry, ...] = Field(default_factory=tuple)
    rerank: tuple[InferenceTextModelEntry, ...] = Field(default_factory=tuple)
    stt: tuple[InferenceSTTModelEntry, ...] = Field(default_factory=tuple)
    tts: tuple[InferenceTTSModelEntry, ...] = Field(default_factory=tuple)
    vad: tuple[InferenceVADModelEntry, ...] = Field(default_factory=tuple)


async def inference_catalog_entries() -> InferenceCatalogEntries:
    """Current published profiles. A cached profile can outlive its lease or a cutover."""
    grouped: dict[InferenceModelKind, list[InferenceCatalogEntry]] = {
        kind: [] for kind in INFERENCE_MODEL_KINDS
    }
    for row in await InferenceModel.list_ready_by_created_at_asc():
        grouped[row.kind].append(row.to_entry())

    def _pairs(kind: InferenceModelKind) -> tuple[InferenceTextModelEntry, ...]:
        return tuple(
            entry for entry in grouped[kind] if isinstance(entry, InferenceTextModelEntry)
        )

    def _stt() -> tuple[InferenceSTTModelEntry, ...]:
        return tuple(
            entry
            for entry in grouped["stt"]
            if isinstance(entry, InferenceSTTModelEntry)
        )

    def _tts() -> tuple[InferenceTTSModelEntry, ...]:
        return tuple(
            entry
            for entry in grouped["tts"]
            if isinstance(entry, InferenceTTSModelEntry)
        )

    def _vad() -> tuple[InferenceVADModelEntry, ...]:
        return tuple(
            entry
            for entry in grouped["vad"]
            if isinstance(entry, InferenceVADModelEntry)
        )

    return InferenceCatalogEntries(
        embedding=_pairs("embedding"),
        rerank=_pairs("rerank"),
        stt=_stt(),
        tts=_tts(),
        vad=_vad(),
    )

"""Желаемые модели конфигурации и типизированные снимки размещений."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, TypeAlias, overload

from apps.inference.worker_registry import resolved_enabled_workers
from core.config.models import (
    InferenceInfraConfig,
    InferenceSTTModelEntry,
    InferenceTextModelEntry,
    InferenceTTSModelEntry,
    InferenceVADModelEntry,
)
from core.models.inference_model import (
    INFERENCE_MODEL_KINDS,
    InferenceCatalogEntry,
    InferenceModel,
    InferenceModelKind,
    validate_inference_entry,
)

SeedEntry: TypeAlias = tuple[InferenceModelKind, InferenceCatalogEntry]


def build_seed_entries(cfg: InferenceInfraConfig) -> list[SeedEntry]:
    """Проверь весь каталог до первой записи. API ID уникален среди всех типов."""
    groups: dict[InferenceModelKind, Sequence[InferenceCatalogEntry]] = {
        "embedding": cfg.embedding_models,
        "rerank": cfg.rerank_models,
        "stt": cfg.stt_models,
        "tts": cfg.tts_models,
        "vad": cfg.vad_models,
        "chat": cfg.chat_models,
    }
    seen: set[str] = set()
    seeds: list[SeedEntry] = []
    for kind, entries in groups.items():
        for entry in entries:
            validate_inference_entry(kind, entry)
            api_id = entry.api_model_id.lower()
            if api_id in seen:
                raise ValueError(f"inference {kind}_models: duplicate api_model_id={api_id!r}")
            seen.add(api_id)
            seeds.append((kind, entry))
    return seeds


async def sync_seed_entries(cfg: InferenceInfraConfig) -> int:
    """Идемпотентно записать conf-seed в таблицу. Tombstone ``deleted`` не трогает."""
    written = 0
    enabled = resolved_enabled_workers(cfg)
    for kind, entry in build_seed_entries(cfg):
        if kind not in enabled:
            continue
        row = await InferenceModel.upsert_seed(kind=kind, entry=entry)
        if row is not None:
            written += 1
    return written


class ModelCatalog:
    """Снимок моделей по kind для ``/v1/models`` и движков."""

    def __init__(
        self,
        entries: Mapping[InferenceModelKind, Sequence[InferenceCatalogEntry]],
    ) -> None:
        self._entries: dict[InferenceModelKind, tuple[InferenceCatalogEntry, ...]] = {
            kind: tuple(entries.get(kind, ())) for kind in INFERENCE_MODEL_KINDS
        }

    @classmethod
    def from_seed(cls, cfg: InferenceInfraConfig) -> ModelCatalog:
        """Локальный снимок начального каталога для тестов."""
        grouped: dict[InferenceModelKind, list[InferenceCatalogEntry]] = {
            kind: [] for kind in INFERENCE_MODEL_KINDS
        }
        for kind, entry in build_seed_entries(cfg):
            grouped[kind].append(entry)
        return cls(grouped)

    @classmethod
    async def load(cls, *, enabled_kinds: frozenset[str] | None = None) -> ModelCatalog:
        """Каталог из ready-строк таблицы; ``enabled_kinds`` — воркеры пода."""
        grouped: dict[InferenceModelKind, list[InferenceCatalogEntry]] = {
            kind: [] for kind in INFERENCE_MODEL_KINDS
        }
        for row in await InferenceModel.list_ready_by_created_at_asc():
            if enabled_kinds is not None and row.kind not in enabled_kinds:
                continue
            grouped[row.kind].append(row.to_entry())
        return cls(grouped)

    def entries(self, kind: InferenceModelKind) -> tuple[InferenceCatalogEntry, ...]:
        return self._entries[kind]

    def api_model_ids(self, kind: InferenceModelKind) -> list[str]:
        return sorted(entry.api_model_id for entry in self._entries[kind])

    @overload
    def find_entry(
        self, kind: Literal["embedding", "rerank"], api_model_id: str
    ) -> InferenceTextModelEntry | None: ...

    @overload
    def find_entry(
        self, kind: Literal["stt"], api_model_id: str
    ) -> InferenceSTTModelEntry | None: ...

    @overload
    def find_entry(
        self, kind: Literal["tts"], api_model_id: str
    ) -> InferenceTTSModelEntry | None: ...

    @overload
    def find_entry(
        self, kind: Literal["vad"], api_model_id: str
    ) -> InferenceVADModelEntry | None: ...

    def find_entry(
        self, kind: InferenceModelKind, api_model_id: str
    ) -> InferenceCatalogEntry | None:
        needle = api_model_id.strip().lower()
        for entry in self._entries[kind]:
            if entry.api_model_id.lower() == needle:
                return entry
        return None

    def replace(self, kind: InferenceModelKind, entries: Sequence[InferenceCatalogEntry]) -> None:
        self._entries[kind] = tuple(entries)

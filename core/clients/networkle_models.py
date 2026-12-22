"""Pydantic input models for NETWORKLE REST client and Flows tools."""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.files.selection import FileSelection
from core.types import JsonObject, JsonValue
from core.utils.time import CalendarDayText


class NetworkleSearchEntitiesArgs(BaseModel):
    """Args for POST /networkle/api/v1/entities/query — same semantics as NETWORKLE UI search."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(
        ...,
        min_length=1,
        description="Semantic search text (vector over name/description), like the entity list search box.",
    )
    entity_type: str | None = Field(
        None,
        description="Only when the user explicitly limited entity type; otherwise null.",
    )
    entity_subtype: str | None = Field(
        None,
        description="Only when the user asked for a subtype; otherwise null.",
    )
    namespace: str | None = Field(
        None,
        description="Namespace; null — active_namespace from session. Do not invent default.",
    )
    limit: int = Field(100, ge=1, le=1000, description="Max results (UI often uses 100).")

    @field_validator("entity_type", "entity_subtype", "namespace", mode="before")
    @classmethod
    def _optional_str(cls, v: JsonValue) -> JsonValue:
        if v is None:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return v


class NetworkleCapabilityCreateNoteArgs(BaseModel):
    """Create note without Lara propose/apply (eval / code_node / NetworkleClient.create_note)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(..., min_length=1, description="Note title.")
    description: str = Field(..., min_length=1, description="Note body.")
    note_date: CalendarDayText | None = Field(None, description="YYYY-MM-DD; optional.")
    namespace: str | None = Field(None, description="Namespace; null — from context.")


class NetworkleCreateNoteArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    mode: Literal["propose", "apply"] = Field(
        "propose",
        description="propose — prepare create for confirmation; apply — execute by pending_action_id.",
    )
    name: str | None = Field(None, description="Note title (required for mode=propose).")
    description: str | None = Field(None, description="Note body (required for mode=propose).")
    note_date: CalendarDayText | None = Field(
        None,
        description="Note date YYYY-MM-DD when meaningful.",
    )
    namespace: str | None = Field(
        None,
        description="NETWORKLE namespace; null — from session context.",
    )
    pending_action_id: str | None = Field(
        None,
        description="Action id from propose. Required for mode=apply.",
    )
    idempotency_key: str | None = Field(
        None,
        description="Idempotency key; defaults to pending_action_id when omitted.",
    )

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, v: JsonValue) -> JsonValue:
        if v is None:
            return None
        if isinstance(v, str):
            return v.strip() or None
        return v

    @field_validator("description", mode="before")
    @classmethod
    def _strip_description(cls, v: JsonValue) -> JsonValue:
        if v is None:
            return None
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v

    @model_validator(mode="after")
    def _mode_requirements(self) -> NetworkleCreateNoteArgs:
        if self.mode == "apply":
            if self.pending_action_id is None or not str(self.pending_action_id).strip():
                raise ValueError("pending_action_id is required when mode='apply'")
            return self
        if self.name is None:
            raise ValueError("name is required when mode='propose'")
        if self.description is None:
            raise ValueError("description is required when mode='propose'")
        return self

    @field_validator("note_date", "namespace", "pending_action_id", mode="before")
    @classmethod
    def _optional_str_note(cls, v: JsonValue) -> JsonValue:
        if v is None:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return v


class NetworkleAnalyzeNoteTextArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    note_id: str = Field(..., min_length=1, description="entity_id of the note to analyze.")
    extract_entity_types: list[str] | None = Field(
        None,
        description="Limit extraction to these entity types; omit otherwise.",
    )
    mentioned_entity_ids: list[str] | None = Field(
        None,
        description="Known entity ids for analysis context; optional.",
    )

    @field_validator("note_id", mode="before")
    @classmethod
    def _strip_note_id(cls, v: JsonValue) -> JsonValue:
        if isinstance(v, str):
            return v.strip() or None
        return v


class NetworkleCreateNoteAndAnalyzeArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, description="Title of the new note.")
    description: str = Field(
        ...,
        min_length=1,
        description="Note body; the same text is analyzed.",
    )
    note_date: CalendarDayText | None = Field(None, description="Date YYYY-MM-DD; optional.")
    extract_entity_types: list[str] | None = Field(
        None,
        description="Entity types to extract during analysis; optional.",
    )
    mentioned_entity_ids: list[str] | None = Field(
        None,
        description="Mentioned entity ids for analysis context; optional.",
    )
    namespace: str | None = Field(None, description="Namespace; null — from context.")

    @field_validator("note_date", "namespace", mode="before")
    @classmethod
    def _optional_str_combo(cls, v: JsonValue) -> JsonValue:
        if v is None:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return v


class NetworkleGetEntityArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entity_id: str = Field(..., min_length=1, description="entity_id NETWORKLE.")


class NetworkleCreateEntityArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entity_type: str = Field(..., min_length=1, description="Entity type_id from catalog.")
    name: str = Field(..., min_length=1, description="Display name.")
    entity_subtype: str | None = Field(None, description="Optional subtype.")
    namespace: str | None = Field(None, description="Namespace; null — active_namespace.")
    description: str | None = Field(None, description="Optional description.")
    attributes: JsonObject | None = Field(None, description="Custom attributes object.")
    tags: list[str] | None = Field(None, description="Optional tags.")


class NetworkleCreateRelationshipArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_entity_id: str = Field(..., min_length=1, description="Source entity_id.")
    target_entity_id: str = Field(..., min_length=1, description="Target entity_id.")
    relationship_type: str = Field(..., min_length=1, description="relationship_type type_id.")
    namespace: str | None = Field(None, description="Namespace; null — active_namespace.")
    weight: float = Field(default=1.0, ge=0.0, description="Edge weight.")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Edge confidence 0..1.")


class NetworkleListEntityTypesArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    namespace: str | None = Field(None, description="Namespace; null — active_namespace.")


class NetworkleDailySummaryArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    date: CalendarDayText = Field(..., min_length=10, max_length=10, description="YYYY-MM-DD.")
    namespace: str | None = Field(None, description="Namespace; null — session.")
    force_rebuild: bool = Field(False, description="Force rebuild of cached summary.")


class NetworkleUpdateEntityArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entity_id: str = Field(..., min_length=1, description="entity_id from search/get. Never invent.")
    name: str | None = Field(default=None, description="New display name; omit to keep.")
    description: str | None = Field(default=None, description="New description; omit to keep.")
    status: str | None = Field(default=None, description="Entity status; omit to keep.")
    entity_type: str | None = Field(default=None, description="Change type only if user asked.")
    entity_subtype: str | None = Field(default=None, description="Change subtype only if user asked.")
    tags: list[str] | None = Field(default=None, description="Replace tags list when provided.")
    note_date: CalendarDayText | None = Field(
        default=None,
        description="For notes: YYYY-MM-DD note_date; omit to keep.",
    )


class NetworkleDeleteEntityArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entity_id: str = Field(
        ...,
        min_length=1,
        description="entity_id to cascade-delete. Confirm with the user first. Never invent.",
    )


class NetworkleListNotesArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    date_from: CalendarDayText = Field(
        ...,
        min_length=10,
        max_length=10,
        description="Inclusive note_date start YYYY-MM-DD.",
    )
    date_to: CalendarDayText | None = Field(
        default=None,
        description="Inclusive note_date end YYYY-MM-DD; omit — same as date_from.",
    )
    namespace: str | None = Field(
        default=None,
        description="Namespace; null — active_namespace from session.",
    )
    query: str | None = Field(
        default=None,
        description="Optional text/semantic query over notes; omit for pure date listing.",
    )
    limit: int = Field(default=50, ge=1, le=1000, description="Page size.")
    cursor: str | None = Field(default=None, description="Opaque next_cursor.")


class NetworkleApplyAnalysisDraftArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    note_id: str = Field(
        ...,
        min_length=1,
        description="note_id / entity_id of the note with ai_analysis_draft. Never invent.",
    )


class NetworkleDiscardAnalysisDraftArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    note_id: str = Field(
        ...,
        min_length=1,
        description="note_id whose analysis draft to discard. Never invent.",
    )


MergeSide = Literal["survivor", "source"]


class NetworkleMergeEntitiesArgs(BaseModel):
    """Merge two NETWORKLE entities with explicit choices for every conflicting value."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    survivor_entity_id: str = Field(
        ...,
        min_length=1,
        description="entity_id that remains after merge.",
    )
    source_entity_id: str = Field(
        ...,
        min_length=1,
        description="entity_id that is merged into survivor and deleted.",
    )

    scalar_choices: dict[str, MergeSide] = Field(
        default_factory=dict,
        description="For each conflicting field (name, description, status, entity_subtype, note_date), select survivor or source.",
    )
    attribute_choices: dict[str, MergeSide] = Field(
        default_factory=dict,
        description="For each conflicting attribute key, select survivor or source. Omit keys without a conflict.",
    )


class NetworklePeriodSummaryArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    date_from: CalendarDayText = Field(..., min_length=10, max_length=10, description="Period start YYYY-MM-DD.")
    date_to: CalendarDayText = Field(..., min_length=10, max_length=10, description="Period end YYYY-MM-DD.")
    namespace: str | None = Field(default=None, description="Namespace; null — session.")
    force_rebuild: bool = Field(False, description="Force rebuild of cached summary.")


class NetworkleCreateActivityTaskArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(..., min_length=1, description="Task title (NETWORKLE entity name).")
    description: str | None = Field(default=None, description="Optional task description.")
    namespace: str | None = Field(
        default=None,
        description="Namespace; null — active_namespace.",
    )
    entity_subtype: str | None = Field(default=None, description="Optional task subtype.")
    priority: str | None = Field(
        default=None,
        description="WorkItem priority (low/normal/high/urgent) when creating the pair.",
    )
    due_date: CalendarDayText | None = Field(default=None, description="Optional due_date YYYY-MM-DD.")
    assignees: list[str] | None = Field(
        default=None,
        description="user_id assignees from team_resolve_user / team_list_members. Never invent.",
    )
    tags: list[str] | None = Field(default=None, description="Optional tags.")


class NetworkleListActivityTasksArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    namespace: str | None = Field(default=None, description="Namespace filter; null — all company.")
    work_item_state: str | None = Field(
        default=None,
        description="WorkItemState filter: open/in_progress/blocked/done/cancelled/failed.",
    )
    limit: int = Field(default=50, ge=1, le=200, description="Page size.")
    offset: int = Field(default=0, ge=0, description="Offset for offset pagination.")


class NetworkleListRelationshipsArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entity_id: str | None = Field(
        default=None,
        description="Filter edges where entity is source or target. Prefer when browsing one node.",
    )
    namespace: str | None = Field(
        default=None,
        description="Namespace filter; null — active_namespace from session.",
    )
    limit: int = Field(
        default=200,
        ge=1,
        le=1000,
        description="Page size when listing company-wide.",
    )
    cursor: str | None = Field(default=None, description="Opaque next_cursor from previous page.")


class NetworkleDeleteRelationshipArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    relationship_id: str = Field(
        ...,
        min_length=1,
        description="relationship_id from networkle_list_relationships / create. Never invent.",
    )


class NetworkleListRelationshipTypesArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    limit: int = Field(default=200, ge=1, le=1000, description="Page size.")
    offset: int = Field(default=0, ge=0, description="Offset.")


class NetworkleEntityRelatedArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entity_id: str = Field(..., min_length=1, description="Center entity_id. Never invent.")
    direction: Literal["incoming", "outgoing", "both"] = Field(
        default="both",
        description="Edge direction filter.",
    )
    relationship_type: str | None = Field(
        default=None,
        description="Optional relationship_type type_id filter.",
    )
    namespace: str | None = Field(
        default=None,
        description="Namespace for traversal filter; null — active_namespace.",
    )


class NetworkleShortestPathArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    from_entity_id: str = Field(..., min_length=1, description="Start entity_id.")
    to_entity_id: str = Field(..., min_length=1, description="End entity_id.")
    max_depth: int = Field(default=10, ge=1, le=20, description="Max path depth.")
    namespace: str | None = Field(
        default=None,
        description="Namespace for traversal; null — active_namespace.",
    )


class NetworkleListSuggestsArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    namespace: str | None = Field(
        default=None,
        description="Namespace; null — active_namespace from session.",
    )
    status: str = Field(
        default="pending",
        description="Suggest status filter (default pending).",
    )
    limit: int = Field(default=50, ge=1, le=100, description="Page size.")
    offset: int = Field(default=0, ge=0, description="Offset.")


class NetworkleSuggestIdArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    suggest_id: str = Field(
        ...,
        min_length=1,
        description="suggest_id from networkle_list_suggests. Never invent.",
    )
    namespace: str | None = Field(
        default=None,
        description="Namespace; null — active_namespace.",
    )


class NetworkleKnowledgeImportStatusArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    namespace: str | None = Field(
        default=None,
        description="Namespace filter; null — active_namespace.",
    )
    limit: int = Field(default=50, ge=1, le=200, description="Page size.")
    offset: int = Field(default=0, ge=0, description="Offset.")


__all__ = [
    "NetworkleSearchEntitiesArgs",
    "NetworkleCapabilityCreateNoteArgs",
    "NetworkleCreateNoteArgs",
    "NetworkleAnalyzeNoteTextArgs",
    "NetworkleCreateNoteAndAnalyzeArgs",
    "NetworkleGetEntityArgs",
    "NetworkleCreateEntityArgs",
    "NetworkleCreateRelationshipArgs",
    "NetworkleListEntityTypesArgs",
    "NetworkleDailySummaryArgs",
    "NetworkleUpdateEntityArgs",
    "NetworkleDeleteEntityArgs",
    "NetworkleListNotesArgs",
    "NetworkleApplyAnalysisDraftArgs",
    "NetworkleDiscardAnalysisDraftArgs",
    "NetworkleMergeEntitiesArgs",
    "MergeSide",
    "NetworklePeriodSummaryArgs",
    "NetworkleCreateActivityTaskArgs",
    "NetworkleListActivityTasksArgs",
    "NetworkleListRelationshipsArgs",
    "NetworkleDeleteRelationshipArgs",
    "NetworkleListRelationshipTypesArgs",
    "NetworkleEntityRelatedArgs",
    "NetworkleShortestPathArgs",
    "NetworkleListSuggestsArgs",
    "NetworkleSuggestIdArgs",
    "NetworkleKnowledgeImportStatusArgs",
]
class MemoryPassage(BaseModel):
    """A precise, replayable interval in one Markdown page."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")
    ref: FileSelection
    start: int = Field(ge=0, description="Начало фрагмента на странице Markdown, с нуля.")
    end: int = Field(gt=0, description="Граница после последнего символа.")

    @model_validator(mode="after")
    def validate_interval(self) -> MemoryPassage:
        if not self.ref.checksum or self.ref.page_start != self.ref.page_end:
            raise ValueError("Specify a file version and a single page")
        if not 0 < self.end - self.start <= 4096:
            raise ValueError("Select between 1 and 4096 characters")
        return self


class MemoryFactSelection(MemoryPassage):
    subject: str = Field(
        min_length=1, max_length=160,
        description="Короткая тема для поиска, видимая участникам банка. Не включайте в неё текст документа.",
    )
    replaces: str | None = Field(None, min_length=1, description="ID заменяемого подтверждения из того же файла.")

    @field_validator("subject")
    @classmethod
    def normalize_subject(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("A subject is required")
        return normalized


class NetworkleMemoryImportArgs(BaseModel):
    """Preview or confirm exactly the same source selection in a private bank."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)
    namespace: str = Field(min_length=1, max_length=100, description="Пространство памяти с правом записи.")
    selections: list[MemoryFactSelection] = Field(min_length=1, max_length=100, description="Подтверждённые фрагменты страниц с точными границами текста и темами.")
    preview_digest: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{64}$",
        description="Оставьте пустым для просмотра. После подтверждения передайте отпечаток из просмотра.",
    )


class NetworkleMemoryRetainArgs(BaseModel):
    """Args for POST /networkle/api/v1/memory/retain — запись в пространство памяти NetWorkle."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    namespace: str = Field(
        ...,
        min_length=1,
        description="Namespace.name пространства памяти (шаблон agent_memory). Обязателен; без имени вызов не выполняется.",
    )
    content: str = Field(..., min_length=1, description="Текст для записи в память.")
    idempotency_key: str = Field(
        ...,
        min_length=1,
        description="Ключ идемпотентности; повтор с тем же ключом не создаёт вторую заметку.",
    )
    title: str | None = Field(None, description="Заголовок заметки; иначе первая строка content.")
    metadata: JsonObject | None = Field(None, description="Дополнительные атрибуты заметки.")


MemoryReadScope = Literal["bank", "company", "bank_and_personal"]
MemoryQueryBudget = Literal["narrow", "standard", "wide"]


class NetworkleMemoryQuery(BaseModel):
    """Shared recall and reflection inputs. User and session come from platform context."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)
    namespace: str = Field(min_length=1, description="Имя пространства памяти.")
    query: str = Field(min_length=1, description="Вопрос или поисковый текст.")
    read_scope: MemoryReadScope = Field(
        default="company",
        description="bank — только этот банк, bank_and_personal — также личная память, company — доступные пространства компании.",
    )
    budget: MemoryQueryBudget = Field(default="standard", description="Глубина поиска по графу и число кандидатов.")


class NetworkleMemoryRecallArgs(NetworkleMemoryQuery):
    max_tokens: int = Field(default=2048, ge=128, description="Бюджет токенов ответа.")
    include_source: bool = Field(default=False, description="Показать цитаты из заметок и ссылки на страницы файлов.")


class NetworkleMemoryReflectArgs(NetworkleMemoryQuery):
    max_tokens: int = Field(default=4096, ge=256, description="Бюджет доказательств для рассуждения.")

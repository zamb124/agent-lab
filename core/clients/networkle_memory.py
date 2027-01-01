"""Общие контракты банков памяти для NETWORKLE, Flows и внешних клиентов."""

from pydantic import BaseModel, Field

from core.clients.networkle_models import MemoryPassage
from core.models.base import StrictBaseModel
from core.utils.time import CalendarDay, Instant


class MemoryBankRef(StrictBaseModel):
    namespace: str = Field(min_length=1, max_length=100)


class MemoryBankPolicy(MemoryBankRef):
    read_only: bool


class MemoryPublicationRef(StrictBaseModel):
    publication_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    revision: int = Field(ge=1)


class MemoryPublication(MemoryPublicationRef):
    publisher_id: str
    title: str
    description: str


class MemoryAllowance(StrictBaseModel):
    search_limit: int
    searches_used: int
    write_limit: int
    writes_used: int
    write_unit_bytes: int
    storage_limit_bytes: int
    storage_used_bytes: int
    renews_at: Instant


class MemoryCatalog(StrictBaseModel):
    allowance: MemoryAllowance | None = None
    banks: list[MemoryBankPolicy]
    publications: list[MemoryPublication]
    can_manage: bool
    can_publish: bool


class PublicationRecallRequest(StrictBaseModel):
    publication_id: str = Field(min_length=1, max_length=100, description="Publication ID from the memory catalog.")
    revision: int | None = Field(default=None, ge=1, description="Specific publication revision to search, if selected.")
    as_of: CalendarDay | None = Field(default=None, description="Calendar date for the memory query, in YYYY-MM-DD format.")
    query: str = Field(min_length=1, max_length=16000, description="Question or search text for this publication.")
    max_tokens: int = Field(default=2048, ge=128, le=16384, description="Token limit for the returned memory context.")
    budget: str = Field(
        default="standard", pattern="^(narrow|standard|wide)$",
        description="Retrieval breadth. Use narrow for focused lookup, standard for normal queries or wide for exploration.",
    )


class MemoryFileEvidence(MemoryPassage):
    note_id: str
    replaces: str | None = None


class MemoryImportItem(BaseModel):
    subject: str
    excerpt: str
    fact_id: str
    evidence: MemoryFileEvidence
    relationship_id: str | None = None


class MemoryImportResponse(BaseModel):
    namespace: str
    preview_digest: str
    committed: bool
    items: list[MemoryImportItem]


class MemoryRetainResponse(BaseModel):
    """Результат retain: заметка в пространстве памяти и задача разбора."""

    namespace: str
    note_id: str
    task_id: str
    created: bool


class MemoryRecallItem(BaseModel):
    """Один результат recall: факт/наблюдение/модель с доказательствами и источником."""

    entity_id: str
    namespace: str
    entity_type: str
    entity_subtype: str | None = None
    name: str
    content: str
    occurred_start: Instant | None = None
    occurred_end: Instant | None = None
    score: float
    match_types: list[str] = Field(default_factory=list)
    evidence_entity_ids: list[str] = Field(default_factory=list)
    file_evidence: list[MemoryFileEvidence] = Field(default_factory=list)
    alternative_fact_ids: list[str] = Field(default_factory=list)
    source_note_id: str | None = None
    source_excerpt: str | None = None
    source_url: str | None = None


class MemoryRecallResponse(BaseModel):
    """Ответ recall: миссия пространства и элементы, уложенные в max_tokens."""

    namespace: str
    namespaces: list[str]
    recall_mission: str | None = None
    revision: int | None = None
    items: list[MemoryRecallItem] = Field(default_factory=list)

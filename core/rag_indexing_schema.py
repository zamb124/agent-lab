"""
Pydantic-схема ``rag.document_indexing`` (merged ``RAGConfig``): нарезка, лексика, дефолты поиска.

Модуль вынесен из ``core.rag``, чтобы не замкнуть импорты с ``core.config``.

Состав ``IndexProfileConfig`` (вложенность = JSON при merge):

    IndexProfileConfig
    ├── split: IndexProfileSplitConfig   (strategy: IndexProfileSplitStrategy)
    ├── lexical: IndexProfileLexicalConfig
    └── search_defaults: IndexProfileSearchDefaults | None
        ├── channels: SearchChannelsDefaults | None
        └── reranker: RerankerSearchDefaults | None

Эмбеддинг в профиле нет: только глобальный ``rag.embedding``.
Парсер индексации — ``FileReader.read`` → ``FileExtract``; отдельного parsing.engine нет.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "IndexProfileConfig",
    "IndexProfileLexicalConfig",
    "IndexProfileSearchDefaults",
    "IndexProfileSplitConfig",
    "IndexProfileSplitStrategy",
    "RerankerSearchDefaults",
    "SearchChannelsDefaults",
]


IndexProfileSplitStrategy = Literal[
    "auto",
    "fixed_tokens",
    "semantic",
    "recursive",
    "structure",
    "sentence",
    "code",
    "table",
]


class IndexProfileSplitConfig(BaseModel):
    """Параметры нарезки FileExtract на чанки (tiktoken и tree-sitter)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    strategy: IndexProfileSplitStrategy = "auto"
    chunk_size: int = Field(default=512, gt=0)
    chunk_overlap: int = Field(default=50, ge=0)
    chonkie_code_language: str = Field(
        default="auto",
        description="Язык tree-sitter для strategy=code (auto | python | javascript | ...).",
    )


class IndexProfileLexicalConfig(BaseModel):
    """Лексический слой по чанкам (FTS/BM25 и т.д.)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    enabled: bool = False
    language: str | None = Field(
        default=None,
        description="Язык для tsvector / анализатора, если применимо",
    )


class SearchChannelsDefaults(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    semantic: bool
    lexical: bool
    lexical_during_rebuild: bool = Field(default=False, exclude_if=lambda enabled: enabled is False)

    @model_validator(mode="after")
    def at_least_one_channel(self) -> SearchChannelsDefaults:
        if not self.semantic and not self.lexical:
            raise ValueError('At least one channel is required: semantic or lexical')
        if self.lexical_during_rebuild and not (self.semantic and self.lexical):
            raise ValueError("Lexical search during rebuild requires hybrid retrieval")
        return self


class RerankerSearchDefaults(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    enabled: bool = True
    max_candidates: int | None = Field(default=None, gt=0)


class IndexProfileSearchDefaults(BaseModel):
    """Дефолты поиска (запрос может переопределить)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    channels: SearchChannelsDefaults | None = None
    rrf_k: int | None = Field(default=None, gt=0)
    per_channel_top_k: int | None = Field(default=None, gt=0)
    default_mode: Literal["fast", "deep"] | None = None
    reranker: RerankerSearchDefaults | None = None


class IndexProfileConfig(BaseModel):
    """
    Полная схема индексации документов (split, lexical, search_defaults).

    Поле `embedding` здесь отсутствует — модель эмбеддинга задаётся глобальным ``rag.embedding``.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    split: IndexProfileSplitConfig = Field(default_factory=IndexProfileSplitConfig)
    lexical: IndexProfileLexicalConfig = Field(default_factory=IndexProfileLexicalConfig)
    search_defaults: IndexProfileSearchDefaults | None = None

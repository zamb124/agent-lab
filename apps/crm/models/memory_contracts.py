"""Контракт каталога, политики и неизменяемых выпусков знаний."""

from typing import Self
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from core.models import StrictBaseModel


class MemoryBankRef(StrictBaseModel):
    namespace: str = Field(min_length=1, max_length=100)


class MemoryBankPolicy(MemoryBankRef):
    read_only: bool


class MemoryPublicationRef(StrictBaseModel):
    publication_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    revision: int = Field(ge=1)


class MemoryArticle(StrictBaseModel):
    """Публичный фрагмент. Нет CRM ID, произвольных атрибутов, файлов и истории."""

    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=6000)
    source_url: str = Field(min_length=1, max_length=2048)
    related: list[int] = Field(default_factory=list, max_length=32)

    @field_validator("source_url")
    @classmethod
    def validate_source(cls, value: str) -> str:
        source = urlsplit(value)
        if (
            source.scheme not in {"http", "https"}
            or not source.hostname
            or source.username is not None
        ):
            raise ValueError("Public source URL required")
        if any(char.isspace() for char in value):
            raise ValueError("Invalid source URL")
        return value


class MemoryManifest(StrictBaseModel):
    articles: list[MemoryArticle] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_links(self) -> Self:
        for index, article in enumerate(self.articles, 1):
            if any(
                target == index or not 1 <= target <= len(self.articles)
                for target in article.related
            ):
                raise ValueError("Unknown or circular article reference")
        return self


class MemoryPublishRequest(MemoryPublicationRef):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=600)
    manifest: MemoryManifest


class MemoryPublication(MemoryPublicationRef):
    publisher_id: str
    title: str
    description: str


class MemoryCatalog(StrictBaseModel):
    banks: list[MemoryBankPolicy]
    publications: list[MemoryPublication]
    can_manage: bool
    can_publish: bool


class PublicationRecallRequest(StrictBaseModel):
    publication_id: str = Field(min_length=1, max_length=100)
    revision: int | None = Field(default=None, ge=1)
    query: str = Field(min_length=1, max_length=16000)
    max_tokens: int = Field(default=2048, ge=128, le=16384)
    budget: str = Field(default="standard", pattern="^(narrow|standard|wide)$")

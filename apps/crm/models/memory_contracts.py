"""Контракт каталога, политики и неизменяемых выпусков знаний."""

from datetime import date
from typing import Self
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from core.models import StrictBaseModel
from core.utils.time import CalendarDay


class MemoryBankRef(StrictBaseModel):
    namespace: str = Field(min_length=1, max_length=100)


class MemoryBankPolicy(MemoryBankRef):
    read_only: bool


class MemoryPublicationRef(StrictBaseModel):
    publication_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    revision: int = Field(ge=1)


class MemoryPeriod(StrictBaseModel):
    """Период действия одной редакции. Правая граница исключена."""

    key: str = Field(min_length=1, max_length=150)
    valid_from: CalendarDay
    valid_until: CalendarDay | None = None

    def includes(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_until is None or day < self.valid_until)

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.valid_until is not None and self.valid_until <= self.valid_from:
            raise ValueError("Empty validity interval")
        return self


class MemoryArticle(StrictBaseModel):
    """Публичный фрагмент. Нет CRM ID, произвольных атрибутов, файлов и истории."""

    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=6000)
    source_url: str = Field(min_length=1, max_length=2048)
    period: MemoryPeriod | None = None
    locator: str | None = Field(default=None, min_length=1, max_length=100)
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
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


class MemoryEdition(StrictBaseModel):
    base_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    as_of: CalendarDay
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class MemoryManifest(StrictBaseModel):
    index_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    edition: MemoryEdition | None = None
    articles: list[MemoryArticle] = Field(max_length=2048)

    @model_validator(mode="after")
    def validate_links(self) -> Self:
        if self.index_sha256 is not None:
            if self.articles or self.edition is not None:
                raise ValueError("An indexed release cannot contain inline articles")
        elif not self.articles:
            raise ValueError("A publication must contain articles")
        periods: dict[str, list[MemoryPeriod]] = {}
        for index, article in enumerate(self.articles, 1):
            if article.period is not None:
                periods.setdefault(article.period.key, []).append(article.period)
            if len(set(article.related)) != len(article.related):
                raise ValueError("Duplicate article reference")
            if any(
                target == index or not 1 <= target <= len(self.articles)
                for target in article.related
            ):
                raise ValueError("Unknown or circular article reference")
        for versions in periods.values():
            ordered = sorted(versions, key=lambda period: period.valid_from)
            for earlier, later in zip(ordered, ordered[1:], strict=False):
                if earlier.includes(later.valid_from):
                    raise ValueError(f"Overlapping validity intervals for {later.key}")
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
    as_of: CalendarDay | None = None
    query: str = Field(min_length=1, max_length=16000)
    max_tokens: int = Field(default=2048, ge=128, le=16384)
    budget: str = Field(default="standard", pattern="^(narrow|standard|wide)$")

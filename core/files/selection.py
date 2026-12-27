"""Окно файла для чтения и поиска без зависимости от движка обработки документов."""

from operator import is_none
from typing import ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.models.base import StrictBaseModel


class EvidenceWindow(StrictBaseModel):
    file_id: str = Field(min_length=1, max_length=256)
    checksum: str = Field(min_length=1, max_length=256, description="Exact version from a prior hit")
    page_start: int = Field(ge=0, strict=True)
    page_end: int = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.page_end < self.page_start:
            raise ValueError("Invalid evidence page range")
        return self


# Public citation fields only. Paths and provider-specific IDs stay with the owner.
class PassageSource(BaseModel):
    file_id: str
    checksum: str | None = None
    page_start: int
    page_end: int


class QuoteRange(BaseModel):
    """Zero-based Markdown offsets for a verbatim, unambiguous single-page hit."""

    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @classmethod
    def locate(cls, page: str, snippet: str) -> Self | None:
        if len(snippet) > 4096 or not snippet.strip():
            return None
        start = page.find(snippet)
        if start < 0 or page.find(snippet, start + 1) >= 0:
            return None
        return cls(start=start, end=start + len(snippet))


class FileSelection(BaseModel):
    """Ссылка на снимок и окно внутри файла. Индексы начинаются с нуля."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)
    file_id: str = Field(min_length=1)
    checksum: str | None = None
    ocr_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=is_none,
        description="Снимок распознанной страницы из results[].ocr_ref. Требует доступа к исходнику.",
    )
    path: list[str] = Field(default_factory=list, max_length=8)
    page_start: int = Field(default=0, ge=0)
    page_end: int = Field(default=-1, ge=-1)

    @model_validator(mode="after")
    def valid_window(self) -> Self:
        if self.ocr_id and (not self.checksum or self.page_end != self.page_start):
            raise ValueError("OCR requires an exact source version and one page")
        if 0 <= self.page_end < self.page_start:
            raise ValueError("page_end must be >= page_start")
        if any(not part or len(part) > 48 for part in self.path):
            raise ValueError("Invalid path")
        return self

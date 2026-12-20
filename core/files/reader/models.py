"""Единая схема результата чтения файла (FileReadResult)."""

from __future__ import annotations

import base64
from enum import StrEnum
from operator import is_none
from typing import ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.files.checksum import compute_content_checksum_sha256
from core.files.file_ref import FileRef, file_id_from_download_url
from core.files.selection import FileSelection
from core.types import (
    JsonArray,
    JsonObject,
    JsonValue,
    parse_json_value,
    require_json_array,
)

# ---------------------------------------------------------------------------
# Константы
# ---------------------------------------------------------------------------

MAX_READ_BUDGET: int = 100_000
"""Максимальный бюджет символов на один read-вызов (100K chars)."""

DEFAULT_VIRTUAL_PAGE_SIZE: int = 4_000
"""Размер виртуальной страницы для сплошных форматов (txt/csv/json/html/docx без нативных страниц)."""

MAX_NESTED_DEFAULT: int = 32
"""Максимум вложенных content на один read-вызов (Parts и раскрытие)."""

NESTED_OMITTED_STUB: str = "(omitted:budget)"
"""Заглушка якоря nested, не влезшего в budget / max_nested."""


def default_page_label(index: int) -> str:
    """Стабильный label страницы, когда reader не дал свой (VIRTUAL / unstructured без page_number)."""
    if index < 0:
        raise ValueError("page index must be >= 0")
    return f"page_{index + 1}"


def resolved_page_label(index: int, label: str | None) -> str:
    """Непустой label страницы: свой, иначе ``page_{index+1}``."""
    if label is not None:
        stripped = label.strip()
        if stripped:
            return stripped
    return default_page_label(index)


# ---------------------------------------------------------------------------
# Enums: режимы контента, layout, лейн чтения, причина остановки, сжатие
# ---------------------------------------------------------------------------


class ContentMode(StrEnum):
    """Режим отображения контента в результате чтения."""

    FULL = "full"
    OVERVIEW = "overview"
    SUMMARY = "summary"
    VISION = "vision"
    STT = "stt"
    HYBRID = "hybrid"


class PageLayoutKind(StrEnum):
    """Тип разбиения на страницы."""

    NATIVE = "native"
    VIRTUAL = "virtual"


class ReadLane(StrEnum):
    """Канал чтения: текст / vision / STT / гибрид."""

    TEXT = "text"
    VISION = "vision"
    STT = "stt"
    HYBRID = "hybrid"


class StopReason(StrEnum):
    """Причина остановки итеративного чтения."""

    COMPLETE = "complete"
    PAGE_END_REACHED = "page_end_reached"
    BUDGET_EXHAUSTED = "budget_exhausted"
    OUT_OF_RANGE = "out_of_range"
    ERROR = "error"


class CompressionMode(StrEnum):
    """Режим сжатия изображений перед отправкой в vision-модель."""

    NEVER = "never"
    BEFORE_LLM = "before_llm"
    ON_ERROR = "on_error"


class NestedMode(StrEnum):
    """Как read_file отдаёт вложенный content другого content_type."""

    REFS = "refs"
    PARTS = "parts"


# ---------------------------------------------------------------------------
# Вспомогательные модели render-слоя
# ---------------------------------------------------------------------------


class PageLayout(BaseModel):
    """Метаданные разбиения на страницы."""

    kind: PageLayoutKind
    pages_total: int | None = Field(ge=0)
    duration_ms: int | None = Field(default=None, gt=0, exclude_if=is_none)
    segment_ms: int | None = Field(default=None, gt=0, exclude_if=is_none)
    unit: Literal["page", "slide", "sheet", "image", "entry", "segment"] = "page"
    page_size: int = Field(ge=0, description="Размер виртуальной страницы; 0 для нативных.")

    @property
    def count(self) -> int:
        if self.pages_total is None:
            raise ValueError("Unknown page count outside overview")
        return self.pages_total


class ExtractBlockKind(StrEnum):
    """Логический блок страницы FileExtract."""

    HEADING = "heading"
    PARAGRAPH = "paragraph"
    TABLE = "table"
    LIST = "list"
    CODE = "code"
    FIGURE = "figure"


class ExtractBlock(BaseModel):
    """Блок страницы: текст и связанные FileRef (для figure)."""

    kind: ExtractBlockKind
    text: str = ""
    level: int | None = Field(default=None, ge=1)
    files: list[FileRef] = Field(default_factory=list)
    asset_index: int | None = Field(default=None, ge=0)


class UniversalPage(BaseModel):
    """Единая страница после нормализации (native или virtual)."""

    index: int = Field(ge=0)
    label: str = ""
    text: str = ""
    content_mode: ContentMode
    blocks: list[ExtractBlock] = Field(default_factory=list)
    files: list[FileRef] = Field(default_factory=list)
    nested: list["NestedContent"] = Field(default_factory=list)


class PageResult(BaseModel):
    """Одна страница в финальном FileResult (с учётом бюджета и суммаризации)."""

    page: int = Field(ge=0)
    label: str
    content_mode: ContentMode
    offset: int = Field(default=0, ge=0)
    ocr_ref: FileSelection | None = Field(default=None, exclude_if=is_none)
    span_chars: int = Field(ge=0)
    truncated: bool = False
    result: str


class Continuation(BaseModel):
    """Инструкция продолжения чтения для следующего вызова."""

    file_id: str | None = None
    cursor: str | None = None
    minimum_budget: int | None = Field(
        default=None, ge=1, description="Минимальный бюджет для следующей неделимой ссылки."
    )
    next_offset: int = Field(default=0, ge=0)
    next_page_start: int = Field(default=0, ge=0)
    has_more: bool = False
    next_actions: list[str] = Field(default_factory=list)


class RecognitionOptions(BaseModel):
    """Анализ изображений включается явно. В режиме refs модель не вызывается."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    image_mode: Literal["refs", "ocr", "describe"] = Field(
        default="refs", description="refs без анализа, ocr для текста, describe для описания."
    )
    vision_prompt: str = Field(
        json_schema_extra={"x-tool-setting": "vision_prompt"},
        default="",
        description="Промпт vision-линии (OCR/описание страницы); пустое — дефолтный.",
    )
    vision_model: str | None = Field(
        json_schema_extra={"x-tool-setting": "vision_model"},
        default=None,
        description="Модель для vision-линии; None — дефолт платформы.",
    )
    compression: CompressionMode = Field(
        default=CompressionMode.NEVER,
        description="Режим сжатия текста перед отдачей: never | before_llm | on_error.",
    )


class ReadFileInput(RecognitionOptions):
    """Единые аргументы канонического FileReader.read (extract + render)."""

    pin_ocr: bool = Field(
        default=False,
        description="Сохранить распознанный текст для точных цитат. При image_mode=ocr полные страницы получат ocr_ref. "
        + "Передайте эту ссылку в refs для чтения без повторного распознавания.",
    )
    allow_models: bool = Field(
        default=True,
        description="При false запрещены OCR, описание, транскрибация и сводки. Остаются текст и ссылки на вложения.",
    )
    mode: Literal["content", "overview"] = Field(default="content", description="overview возвращает сведения о страницах, content читает содержимое.")
    refs: list[FileSelection] = Field(default_factory=list, max_length=1000, description="Ссылки на файлы или диапазоны страниц. Передавайте отдельно от имён и курсоров.")
    cursors: list[str] = Field(default_factory=list, max_length=1000, description="Курсоры continuation.cursor из предыдущего ответа для продолжения чтения.")
    page_offset: int = Field(default=0, ge=0, description="Сколько символов пропустить на первой странице.")
    page_start: int = Field(default=0, ge=0, description="Индекс первой страницы (0-based).")
    page_end: int = Field(default=-1, description="-1 = до конца.")
    page_summarizations: bool = Field(
        default=False,
        description=(
            "True — вместо полного текста страницы отдавать LLM-суммаризацию: "
            "текст страницы + nested images (multimodal), если bytes доступны."
        ),
    )
    summarization_prompt: str = Field(
        json_schema_extra={"x-tool-setting": "summarization_prompt"},
        default="",
        description=(
            "Задание для каждой страницы. Включает модель и для таблиц, JSON и кода. "
            "Без задания используется стандартная инструкция. В сводку могут войти изображения."
        ),
    )
    summarization_schema: JsonObject | None = Field(
        default=None,
        description=(
            "JSON Schema object root для structured page summary. "
            "Требует page_summarizations=true. Внутри — forced tool_choice "
            "submit_page_summary; PageResult.result — JSON arguments tool. "
            "Без schema — обычная prose-суммаризация."
        ),
    )
    summarization_model: str = Field(
        json_schema_extra={"x-tool-setting": "summarization_model"},
        default="",
        description="Модель для сводки в формате provider:model. Если не указана, используется настройка компании или платформы.",
    )
    forced_lane: ReadLane | None = Field(
        default=None,
        description=(
            "Принудительная линия чтения text | vision | stt | hybrid; None — авто. "
            "vision — страница как фото: PDF force_raster (kind=page_raster) + OCR/описание, "
            "nested с bytes для crop; text — только текст, без nested."
        ),
    )
    names: list[str] = Field(
        default_factory=list,
        description=(
            "Список original_name из state.files. "
            'Передавай JSON-массив строк, например ["report.pdf"], не строку с JSON внутри.'
        ),
    )
    budget: int = Field(
        default=MAX_READ_BUDGET,
        ge=0,
        description="Общий бюджет символов на чтение всех файлов вызова.",
    )
    nested_mode: NestedMode = Field(
        default=NestedMode.REFS,
        description=(
            "refs — якоря + FileRef в state.files; parts — якоря + A2A Part(raw) в tool-result."
        ),
    )
    max_depth: int = Field(
        default=0, ge=0, le=8, description="Глубина раскрытия вложений. 0 — только ссылки."
    )
    max_nested: int = Field(
        default=MAX_NESTED_DEFAULT,
        ge=0,
        description="Лимит вложенных content на вызов (Parts и раскрытие).",
    )

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        if self.pin_ocr and (
            self.image_mode != "ocr" or self.page_summarizations or self.mode != "content"
            or self.max_depth or self.nested_mode == NestedMode.PARTS
        ):
            raise ValueError("Pin the OCR of an individual file or archive member without summaries")
        if any(ref.ocr_id for ref in self.refs) and (self.image_mode != "refs" or self.max_depth):
            raise ValueError("Read pinned text without new recognition or recursive expansion")
        if not self.allow_models and (
            self.page_summarizations or self.image_mode != "refs"
            or self.forced_lane not in (None, ReadLane.TEXT)
            or self.nested_mode == NestedMode.PARTS
        ):
            raise ValueError("Model calls and forwarding attachments require allow_models=true")
        if self.nested_mode == NestedMode.PARTS:
            self.max_depth = 0
        if any(len(ref.path) + self.max_depth > 8 for ref in self.refs):
            raise ValueError("File depth exceeds 8")
        if self.page_end < -1:
            raise ValueError("Invalid page_end")
        if self.page_end >= 0 and self.page_end < self.page_start:
            raise ValueError("page_end must be >= page_start")
        if self.refs and (self.names or self.page_start or self.page_end != -1 or self.page_offset):
            raise ValueError("Specify page bounds on each ref")
        if self.cursors and (
            self.refs or self.names or self.page_start or self.page_end != -1 or self.page_offset
        ):
            raise ValueError("Pass cursors without a new selection")
        return self

    @model_validator(mode="after")
    def summarization_schema_requires_flag(self) -> Self:
        schema = self.summarization_schema
        if schema is None:
            return self
        if not self.page_summarizations:
            raise ValueError("summarization_schema requires page_summarizations=true")
        schema_type = schema.get("type")
        if schema_type != "object":
            raise ValueError("summarization_schema.type must be 'object'")
        return self

    @field_validator(
        "summarization_prompt",
        "summarization_model",
        "vision_prompt",
        mode="before",
    )
    @classmethod
    def coerce_optional_prompt_strings(cls, value: JsonValue) -> str:
        """LLM wire часто шлёт null вместо пустой строки для optional prompt/model."""
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        raise ValueError("must be a string or null")

    @field_validator("names", mode="before")
    @classmethod
    def coerce_names_from_llm_wire(cls, value: JsonValue) -> list[str]:
        """LLM tool wire: names иногда приходит строкой '["a.jpg"]' вместо массива."""
        if value is None:
            return []
        items: JsonArray
        if isinstance(value, list):
            items = require_json_array(value, "ReadFileArgs.names")
        elif isinstance(value, str):
            text = value.strip()
            if text == "":
                return []
            if text.startswith("["):
                items = require_json_array(
                    parse_json_value(text, "ReadFileArgs.names"),
                    "ReadFileArgs.names",
                )
            else:
                return [text]
        else:
            raise ValueError("names must be a list of strings")
        names: list[str] = []
        for item in items:
            if not isinstance(item, str) or item.strip() == "":
                raise ValueError("names array items must be non-empty strings")
            names.append(item.strip())
        return names


class ReadFileArgs(ReadFileInput):
    """Внутренний контекст чтения. Компания и место хранения задаются только сервисом."""

    transcription_company_id: str | None = Field(
        default=None,
        description="company_id для транскрипции audio/video; None — компания из контекста.",
    )
    persist_assets_namespace: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "Namespace RAG: сохранить ассеты страниц как FileRecord "
            "(FileSourceKind.RAG_DOCUMENT). Без значения ассеты в extract не persist'ятся."
        ),
    )


# ---------------------------------------------------------------------------
# Основные модели extract и result
# ---------------------------------------------------------------------------


class FileExtract(BaseModel):
    """Нормализованный экстракт файла перед рендерингом в FileResult."""

    file_id: str | None = None
    file_name: str
    kind: FileReadKind
    mime_type: str = "application/octet-stream"
    read_lane: ReadLane
    page_layout: PageLayout
    pages: list[UniversalPage] = Field(default_factory=list)
    content_chars_total: int = Field(default=0, ge=0)
    warnings: list[str] = Field(default_factory=list)
    source_checksum: str | None = None


class ReadCoverage(BaseModel):
    scope_complete: bool = False
    tree_complete: bool = False
    unexpanded: int | None = None
    failed: int = 0


class FileResult(BaseModel):
    """Финальный результат чтения — то, что получает LLM."""

    file_name: str
    file_id: str | None = None
    ref: FileSelection | None = None
    status: Literal["complete", "more", "partial", "failed"] = "failed"
    coverage: ReadCoverage = Field(default_factory=ReadCoverage)
    success: bool
    error: str = ""
    warnings: list[str] = Field(default_factory=list)
    kind: FileReadKind
    mime_type: str = "application/octet-stream"
    read_lane: ReadLane
    page_layout: PageLayout
    pages_total: int | None = Field(default=None, ge=0)
    content_chars_total: int = Field(default=0, ge=0)
    mode: Literal["content", "overview"] = "content"
    page_start: int = Field(default=0, ge=0)
    pages_read: list[int] = Field(default_factory=list)
    source_checksum: str | None = None
    pages_processed: int = Field(default=0, ge=0)
    complete: bool = False
    truncated: bool = False
    stop_reason: StopReason
    page_summarizations_used: bool = False
    results: list[PageResult] = Field(default_factory=list)
    continuation: Continuation
    nested_mode: NestedMode = NestedMode.REFS
    max_depth: int = 0
    image_mode: Literal["refs", "ocr", "describe"] = "refs"
    path: list[str] = Field(default_factory=list)
    nested: list["NestedContent"] = Field(default_factory=list)


class ReadFileEnvelope(BaseModel):
    """Конверт для единого ответа read_file: несколько файлов за один вызов."""

    success: bool
    tool: str
    files_processed: int = Field(ge=0)
    names: list[str] = Field(default_factory=list)
    budget: int = Field(ge=0)
    result_chars_returned: int = Field(ge=0)
    files: list[FileResult] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Существующие модели (ниже без изменений)
# ---------------------------------------------------------------------------


class FileReadKind(StrEnum):
    TEXT = "text"
    HTML = "html"
    PDF = "pdf"
    OFFICE = "office"
    SPREADSHEET = "spreadsheet"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    UNKNOWN = "unknown"
    DATA_TABLE = "data_table"
    ARCHIVE = "archive"


class ReadAssetKind(StrEnum):
    EMBEDDED_IMAGE = "embedded_image"
    PAGE_RASTER = "page_raster"
    ATTACHMENT = "attachment"
    OFFICE_MEDIA = "office_media"


class ReadAsset(BaseModel):
    original_name: str | None = None
    content_id: str | None = Field(default=None, description="Content-ID MIME-части без угловых скобок")
    kind: ReadAssetKind
    content_type: str | None = None
    checksum: str = Field(description="SHA-256 hex сырых байт фрагмента")
    file_id: str | None = None
    width: int | None = None
    height: int | None = None
    bytes_b64: str | None = Field(
        default=None,
        description="Base64 только при ReadOptions.include_asset_bytes=True",
    )

    @classmethod
    def from_bytes(
        cls,
        data: bytes,
        *,
        content_type: str,
        kind: ReadAssetKind,
        include_bytes: bool,
    ) -> Self:
        bytes_b64 = base64.b64encode(data).decode("utf-8") if include_bytes else None
        return cls(
            kind=kind,
            content_type=content_type,
            checksum=compute_content_checksum_sha256(data),
            bytes_b64=bytes_b64,
        )


class NestedContent(BaseModel):
    """Вложенный content внутри контейнера (image/*, вложения, будущие бинари)."""

    anchor: str = Field(min_length=1)
    status: Literal["ref", "expanded", "omitted", "failed"] = "ref"
    error: str | None = None
    children: list["NestedContent"] = Field(default_factory=list)
    ref: FileSelection | None = None
    path: list[str] = Field(default_factory=list)
    original_name: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    content_id: str | None = Field(default=None, description="Content-ID MIME-части без угловых скобок")
    kind: ReadAssetKind
    checksum: str | None = Field(default=None, description="SHA-256 после раскрытия вложения")
    page_index: int = Field(ge=0)
    file_id: str | None = None
    width: int | None = None
    height: int | None = None
    bytes_b64: str | None = Field(
        default=None,
        description="Ephemeral base64; strip перед Redis extract-cache",
    )


class ReadPage(BaseModel):
    index: int = Field(ge=0)
    label: str | None = None
    text: str = ""
    assets: list[ReadAsset] = Field(default_factory=list)
    blocks: list[ExtractBlock] = Field(default_factory=list)


class FileReadResult(BaseModel):
    media_layout: PageLayout | None = None
    layout_kind: PageLayoutKind | None = None
    file_name: str
    content_type: str | None = None
    detected_kind: FileReadKind
    page_count: int = Field(ge=0)
    pages: list[ReadPage] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    source_file_id: str | None = None
    source_checksum: str | None = Field(
        default=None,
        description="SHA-256 hex всего исходного файла",
    )


class ReadOptions(BaseModel):
    page_start: int = Field(default=0, ge=0)
    page_end: int = Field(default=-1, ge=-1)
    sample_frames: bool = False
    include_asset_bytes: bool = False
    source_file_id: str | None = None
    transcription_company_id: str | None = Field(
        default=None,
        description=(
            "company_id для tier-резолва STT при чтении audio/video; "
            "если None — из активного платформенного контекста."
        ),
    )


def merge_file_ref_read_options(
    file_ref: FileRef,
    opts: ReadOptions,
) -> ReadOptions:
    if isinstance(opts.source_file_id, str) and opts.source_file_id.strip():
        return opts
    if file_ref.file_id is not None:
        return opts.model_copy(update={"source_file_id": file_ref.file_id})
    if file_ref.url is not None:
        parsed = file_id_from_download_url(file_ref.url)
        if parsed:
            return opts.model_copy(update={"source_file_id": parsed})
    return opts


class FileTypeInfo(BaseModel):
    detected_kind: FileReadKind
    content_type: str | None = None
    extension: str = ""

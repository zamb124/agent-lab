"""File operations on immutable selections, independent of the chat context."""

from __future__ import annotations

import asyncio
import fnmatch
import re
from bisect import bisect_right
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from itertools import accumulate, groupby
from operator import is_none
from pathlib import Path
from time import monotonic
from typing import ClassVar, Literal, Protocol, Self, final

import regex
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.errors.boundary import InvalidOperationArguments
from core.files.checksum import compute_content_checksum_sha256
from core.files.file_ref import FileRef
from core.files.markdown import visible_text
from core.files.reader import FileReader
from core.files.reader.archive import ArchiveBudget, read_archive, replace_zip_entry
from core.files.reader.engine import file_ref_from_source, read_resolved, resolve_selection
from core.files.reader.exceptions import FileReadError
from core.files.reader.markdown import (
    bind_nested_locations,
    image_reference,
    page_separator,
    render_markdown_page,
)
from core.files.reader.models import (
    ContentMode,
    FileReadKind,
    ReadFileArgs,
    RecognitionOptions,
)
from core.files.selection import FileSelection
from core.files.writer.models import ContentMode as WriteMode
from core.files.writer.models import DocumentLayout
from core.imports import module_sdk
from core.types import JsonObject


class DeleteFileArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_id: str = Field(..., min_length=1, description="ID файла, который нужно удалить.")


class _FileQuery(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", strict=True)

    limit: int = Field(default=50, ge=1, le=100, description="Сколько файлов вернуть.")


class ListFilesArgs(_FileQuery):
    name: str = Field(default="", description="Подстрока имени. Пустая строка не фильтрует.")


class GlobFilesArgs(_FileQuery):
    pattern: str = Field(..., min_length=1, description="Шаблон fnmatch по имени файла.")


@dataclass(frozen=True)
class MarkdownSource:
    ref: FileSelection
    name: str
    text: str
    starts: list[int]
    pages: list[int]
    warnings: list[str]
    source_checksum: str | None = None
    image_checksums: tuple[str, ...] = ()
    text_available: bool = True

    def editable_text(self) -> str:
        """Omit the source thumbnail only for assembly. Evidence offsets refer to the full Markdown."""
        if self.ref.ocr_id:
            return self.text.removeprefix(image_reference(self.ref) + "\n\n")
        return self.text

    def page(self, offset: int) -> int:
        return self.pages[max(0, bisect_right(self.starts, offset) - 1)]


async def read_selection(
    root: FileRef,
    selection: FileSelection,
    *,
    embed_images: bool = False,
    archive_depth: int = 0,
    recognition: RecognitionOptions | None = None,
) -> MarkdownSource:
    reader = FileReader()
    limits = ArchiveBudget()
    ref, raw = await resolve_selection(reader, root, selection, limits, for_read=True)
    if archive_depth and reader.recognize_file_type(file_name=ref.original_name).detected_kind == FileReadKind.ARCHIVE:
        return await _archive_source(
            reader, ref, raw, selection.model_copy(update={"checksum": root.checksum}), limits,
            ArchiveOptions(archive_depth=archive_depth, recognition=recognition),
        )
    return await _markdown_source(reader, ref, raw, selection, embed_images, recognition)


async def _markdown_source(
    reader: FileReader,
    ref: FileRef,
    raw: bytes | None,
    selection: FileSelection,
    embed_images: bool,
    recognition: RecognitionOptions | None,
    *,
    plain_text: bool = False,
) -> MarkdownSource:
    info = reader.recognize_file_type(file_name=ref.original_name)
    if info.detected_kind in (
        FileReadKind.AUDIO,
        FileReadKind.VIDEO,
        FileReadKind.UNKNOWN,
    ):
        raise FileReadError(
            "Native text unavailable. Open the file with the appropriate recognition mode."
        )
    options = recognition or RecognitionOptions()
    args = ReadFileArgs(
        page_start=selection.page_start,
        page_end=selection.page_end,
        image_mode=options.image_mode,
        vision_model=options.vision_model,
        vision_prompt=options.vision_prompt,
        compression=options.compression,
    )
    extract = await read_resolved(reader, ref, raw, args, selection)
    pinned = selection.model_copy(
        update={"checksum": selection.checksum if selection.path else extract.source_checksum}
    )
    chunks: list[str] = []
    starts: list[int] = []
    pages: list[int] = []
    size = 0
    separator = page_separator(extract)
    warnings = list(extract.warnings)
    images: list[str] = []
    text_available = False
    for page in extract.pages:
        if page.index < selection.page_start or 0 <= selection.page_end < page.index:
            continue
        if chunks:
            chunks.append(separator)
            size += len(separator)
        pages.append(page.index)
        starts.append(size)
        if embed_images:
            bind_nested_locations(page.nested, pinned)
        text = render_markdown_page(extract, page, source=pinned)
        recognized = page.content_mode in (ContentMode.VISION, ContentMode.HYBRID)
        if page.text.strip() and (extract.kind != FileReadKind.IMAGE or recognized):
            text_available = True
        if extract.kind == FileReadKind.IMAGE and extract.source_checksum:
            images.append(extract.source_checksum)
        else:
            images.extend(
                item.checksum
                for item in page.nested
                if item.checksum and item.content_type.startswith("image/")
            )
        if not embed_images and extract.kind == FileReadKind.IMAGE and not selection.ocr_id:
            text = f"[image sha256={extract.source_checksum}]"
            if recognized:
                text += "\n\n" + page.text
            else:
                warnings.append("Сопоставлены байты изображения без распознавания содержимого")
        if not embed_images and not plain_text and page.nested:
            text += "".join(
                f"\n[{item.anchor} sha256={item.checksum}]" for item in page.nested if item.checksum
            )
        if any(
            not n.content_type.startswith("image/")
            or (not recognized and not (embed_images and n.ref))
            for n in page.nested
        ):
            warnings.append(f"page {page.index}: вложения не распознаны")
        if not text.strip() and extract.kind == FileReadKind.PDF:
            warnings.append(f"page {page.index}: нет текстового слоя")
        if plain_text:
            if extract.kind == FileReadKind.IMAGE:
                text = page.text if recognized else ""
            elif extract.kind != FileReadKind.TEXT or info.content_type == "text/markdown":
                text = await asyncio.to_thread(visible_text, text)
        chunks.append(text)
        size += len(text)
    if not pages:
        raise FileReadError("Selected page is outside the file")
    return MarkdownSource(
        pinned,
        ref.original_name,
        "".join(chunks),
        starts,
        pages,
        warnings,
        source_checksum=extract.source_checksum,
        image_checksums=tuple(images),
        text_available=text_available,
    )


class SourceOptions(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")
    recognition: RecognitionOptions | None = Field(
        default=None,
        description="Распознавание изображений в исходных файлах. Выберите image_mode=ocr для текста или describe для описаний. По умолчанию без вызова модели.",
    )


SearchTarget = Literal["markdown", "text", "name"]
SearchOutput = Literal["lines", "occurrences", "count", "with_matches", "without_matches", "exists"]


class ArchiveOptions(SourceOptions):
    archive_depth: int = Field(
        default=0, ge=0, le=8,
        description="Сколько уровней архивов раскрыть. По умолчанию используется только оглавление.",
    )


class GrepFilesArgs(ArchiveOptions):
    target: SearchTarget = Field(
        default="markdown",
        description="markdown ищет с разметкой, text по видимому тексту, name по имени файла без чтения содержимого.",
    )
    pattern: str | list[str] = Field(description="Искомая строка или список шаблонов поиска.")
    refs: list[FileSelection] | None = Field(default=None, min_length=1, max_length=1000, description="Файлы или страницы для поиска по ссылкам из Документов.")
    exclude: list[str] = Field(
        default_factory=list, max_length=64, description="Маски исключаемых путей внутри архивов."
    )
    output: SearchOutput = Field(
        default="lines",
        description="Строки, вхождения, счётчики, списки файлов с совпадениями или без них, либо только факт наличия.",
    )
    max_per_file: int | None = Field(
        default=None,
        ge=1,
        description="Остановиться после указанного числа результатов в каждом файле.",
    )
    name: str = Field(default="", description="Имя файла для поиска.")
    glob: str | None = Field(default=None, min_length=1, description="Маска имён файлов, например *.md.")
    company: bool = Field(default=False, description="Искать во всех доступных документах компании.")
    catalog_id: str | None = Field(default=None, min_length=1, description="Идентификатор каталога для поиска.")
    mode: Literal["literal", "regex"] = Field(default="literal", description="literal ищет буквальный текст, regex применяет регулярное выражение.")
    ignore_case: bool = Field(default=False, description="Искать без учёта регистра.")
    whole_word: bool = Field(default=False, description="Совпадение должно занимать целое слово.")
    whole_line: bool = Field(default=False, description="Совпадение должно занимать всю строку.")
    join_lines: bool = Field(
        default=False,
        description="При буквальном поиске пробел во фразе может совпасть с переносом строки или границей абзацев внутри файла.",
    )
    invert: bool = Field(default=False, description="Выбрать строки без совпадений.")
    before: int = Field(default=0, ge=0, le=10, description="Число строк контекста до совпадения.")
    after: int = Field(default=0, ge=0, le=10, description="Число строк контекста после совпадения.")
    limit: int = Field(default=50, ge=1, le=100, description="Максимальное число результатов в ответе.")
    offset: int = Field(default=0, ge=0, description="Сколько результатов пропустить с начала выдачи.")

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        if sum([bool(self.refs), self.company, bool(self.catalog_id)]) > 1:
            raise ValueError("Choose refs, catalog_id or company")
        if not (self.refs or self.catalog_id or self.company or self.name.strip() or self.glob):
            raise ValueError("Select refs, name, glob or company=true")
        if self.join_lines and (self.mode != "literal" or self.target == "name" or self.invert or self.whole_line):
            raise ValueError("join_lines requires literal content search without invert or whole_line")
        if self.target == "name" and self.recognition:
            raise ValueError("Name search does not use image recognition")
        if self.recognition and self.recognition.image_mode != "refs" and not self.refs:
            raise ValueError("Choose explicit refs for image recognition")
        if any(len(ref.path) + self.archive_depth > 8 for ref in self.refs or []):
            raise ValueError("File depth exceeds 8")
        if any(not pattern or len(pattern) > 512 for pattern in self.exclude):
            raise ValueError("Expected nonempty exclusion patterns up to 512 characters")
        if self.output == "occurrences" and self.invert:
            raise ValueError("Inverted search has no matching occurrences")
        if self.output not in ("lines", "occurrences") and (
            self.before or self.after or self.max_per_file
        ):
            raise ValueError("Context and per-file limits apply only to lines and occurrences")
        if self.output == "exists" and self.offset:
            raise ValueError("Existence checks do not support offsets")
        values = [self.pattern] if isinstance(self.pattern, str) else self.pattern
        if not values or len(values) > 32 or any(not p or len(p) > 512 for p in values):
            raise ValueError("Expected 1..32 non-empty patterns up to 512 characters")
        return self


class GrepMatch(BaseModel):
    file_id: str
    original_name: str
    ref: FileSelection
    page: int
    line: int
    column: int
    end_page: int | None = None
    end_line: int | None = None
    end_column: int | None = None
    text: str
    before: list[str]
    after: list[str]


class GrepFileCount(BaseModel):
    ref: FileSelection
    original_name: str
    matching_lines: int
    occurrences: int
    complete: bool


class GrepResult(BaseModel):
    files: list[GrepFileCount] = Field(default_factory=list)
    limited: list[FileSelection] = Field(default_factory=list)
    exists: bool | None = None
    matches: list[GrepMatch] = Field(default_factory=list)
    skipped: dict[str, str] = Field(default_factory=dict)
    warnings: dict[str, list[str]] = Field(default_factory=dict)
    next_offset: int | None = None
    complete: bool = True
    searched: int = 0

    def spreadsheet_rows(self, output: SearchOutput) -> Iterator[list[str]]:
        if output in ("count", "with_matches", "without_matches"):
            yield ["Файл", "Строк с совпадениями", "Вхождений", "Источник (refs)"]
            for item in self.files:
                yield [
                    item.original_name, str(item.matching_lines), str(item.occurrences),
                    item.ref.model_dump_json(),
                ]
            return
        yield ["Файл", "Страница", "Строка", "Столбец", "До", "Текст", "После", "Источник (refs)"]
        for hit in self.matches:
            address = hit.ref.model_copy(update={"page_start": hit.page, "page_end": hit.end_page if hit.end_page is not None else hit.page})
            yield [
                hit.original_name, str(hit.page + 1), str(hit.line), str(hit.column),
                "\n".join(hit.before), hit.text, "\n".join(hit.after), address.model_dump_json(),
            ]


class _Match(Protocol):
    def start(self) -> int: ...
    def end(self) -> int: ...


class _Pattern(Protocol):
    def finditer(self, string: str, /, *, timeout: float) -> Iterator[_Match]: ...


class _Regex(Protocol):
    error: type[Exception]

    def compile(self, pattern: str, /) -> _Pattern: ...


async def _walk_sources(
    reader: FileReader,
    item: FileRef,
    raw: bytes | None,
    ref: FileSelection,
    depth: int,
    limits: ArchiveBudget,
    prefix: str,
    options: ArchiveOptions,
    skipped: dict[str, str],
) -> AsyncIterator[tuple[str, MarkdownSource]]:
    args = options if isinstance(options, GrepFilesArgs) else None
    exclude = args.exclude if args else []
    name = item.original_name
    path = prefix + name
    if any(fnmatch.fnmatchcase(path, pattern) for pattern in exclude):
        return
    if (
        depth
        and reader.recognize_file_type(file_name=name).detected_kind == FileReadKind.ARCHIVE
    ):
        if raw is None:
            _, raw, _ = await file_ref_from_source(reader, item)
        if item.checksum and compute_content_checksum_sha256(raw) != item.checksum:
            raise FileReadError("File version changed")
        folder = path + "/" if prefix or ref.path else ""
        entries = await asyncio.to_thread(
            read_archive,
            raw,
            limits,
            name=name,
            start=ref.page_start,
            end=ref.page_end,
            expand=limits.remaining_entries,
            exclude=exclude,
            prefix=folder,
        )
        for entry in entries:
            if entry.error and not any(
                fnmatch.fnmatchcase(folder + entry.name, mask) for mask in exclude
            ):
                location = "/".join([ref.file_id, *ref.path, f"entry-{entry.index}"])
                skipped[location] = entry.error
            if entry.content is None:
                continue
            child_ref = FileSelection(
                file_id=ref.file_id,
                checksum=ref.checksum,
                path=[*ref.path, f"entry-{entry.index}"],
            )
            try:
                child, data, _ = await file_ref_from_source(
                    reader, entry.content, file_name=entry.name
                )
                async for leaf in _walk_sources(
                    reader, child, data, child_ref, depth - 1, limits, folder, options, skipped
                ):
                    yield leaf
            except (FileReadError, ValueError, TimeoutError) as exc:
                skipped[f"{ref.file_id}/{'/'.join(child_ref.path)}"] = str(exc)
        return
    if args and args.glob and not fnmatch.fnmatchcase(path, args.glob):
        return
    if args and args.name.casefold() not in name.casefold():
        return
    if args and args.target == "name":
        source = MarkdownSource(ref, name, name, [0], [ref.page_start], [])
    else:
        source = await _markdown_source(
            reader, item, raw, ref, False, options.recognition, plain_text=bool(args and args.target == "text")
        )
    yield path, source


async def _archive_source(
    reader: FileReader,
    item: FileRef,
    raw: bytes | None,
    ref: FileSelection,
    limits: ArchiveBudget,
    options: ArchiveOptions,
) -> MarkdownSource:
    skipped: dict[str, str] = {}
    warnings: list[str] = []
    images: list[str] = []
    chunks: list[str] = []
    available = False
    remaining = 32 * 1024 * 1024
    async for path, source in _walk_sources(
        reader, item, raw, ref, options.archive_depth, limits, "", options, skipped
    ):
        address = f"{path} ({'/'.join(source.ref.path)})"
        warnings.extend(f"{address}: {warning}" for warning in source.warnings)
        images.extend(source.image_checksums)
        available |= source.text_available
        # Keep the full address even with zero lines of diff context.
        for line in source.text.splitlines(keepends=True) or [""]:
            fragment = f"{address} | {line}"
            remaining -= len(fragment.encode())
            if remaining < 0:
                raise FileReadError("Archive comparison exceeds size limit")
            chunks.append(fragment)
        chunks.append("\n" if source.text.endswith("\n") else "\n\\ No newline at end of file\n")
    warnings.extend(f"{key}: {message}" for key, message in skipped.items())
    return MarkdownSource(
        ref, item.original_name, "".join(chunks), [0], [ref.page_start], warnings,
        source_checksum=item.checksum, image_checksums=tuple(images), text_available=available,
    )


@final
class MarkdownSearch:
    def __init__(self, args: GrepFilesArgs, *, export: bool = False) -> None:
        self.args = args
        self.export = export
        self._remaining = 32 * 1024 * 1024
        self.sources: list[FileSelection] = []
        self.result = GrepResult()
        self.count = 0
        patterns = [args.pattern] if isinstance(args.pattern, str) else args.pattern
        if args.mode == "literal":
            if args.join_lines:
                separator = r"(?: |\r?\n[\r\n]*+)"
                patterns = [separator.join(re.escape(part) for part in p.split(" ")) for p in patterns]
            else:
                patterns = [re.escape(p) for p in patterns]
        elif any("(?" in p or "{" in p or re.search(r"\\[1-9]", p) for p in patterns):
            raise ValueError("Unsupported regex construct")
        expr = "(?:" + "|".join(patterns) + ")"
        if args.whole_word:
            expr = r"(?<!\w)" + expr + r"(?!\w)"
        if args.whole_line:
            expr = r"\A" + expr + r"\Z"
        if args.ignore_case:
            expr = "(?i)" + expr
        engine = module_sdk(regex, _Regex)
        try:
            self.pattern = engine.compile(expr)
        except (engine.error, RecursionError, OverflowError) as exc:
            raise ValueError("Invalid regex") from exc

    @property
    def finished(self) -> bool:
        return self.result.next_offset is not None or self.result.exists is True

    async def scan(self, root: FileRef, ref: FileSelection) -> None:
        try:
            reader = FileReader()
            limits = ArchiveBudget()
            item, raw = await resolve_selection(reader, root, ref, limits, for_read=True)
            if self.export:
                self.sources.append(ref.model_copy(update={"checksum": root.checksum}))
            async for _, source in _walk_sources(
                reader, item, raw, ref.model_copy(update={"checksum": root.checksum}),
                self.args.archive_depth, limits, "", self.args, self.result.skipped,
            ):
                try:
                    await asyncio.to_thread(self.add, source)
                except (FileReadError, ValueError, TimeoutError) as exc:
                    self.result.skipped["/".join([ref.file_id, *source.ref.path])] = str(exc)
                if self.finished:
                    break
        except (FileReadError, ValueError, TimeoutError) as exc:
            self.result.skipped[ref.file_id] = str(exc)
        if self.result.skipped:
            self.result.complete = False

    def _consume_report_bytes(self, size: int) -> None:
        self._remaining -= size
        if self._remaining < 0:
            raise FileReadError("Search report exceeds size limit")

    def _emit(self, item: GrepMatch | GrepFileCount) -> bool:
        self.count += 1
        if self.count <= self.args.offset:
            return True
        if self.export:
            self._consume_report_bytes(len(item.model_dump_json().encode()) + 1)
        elif self.count > self.args.offset + self.args.limit:
            self.result.next_offset = self.count - 1
            self.result.complete = False
            return False
        if isinstance(item, GrepMatch):
            self.result.matches.append(item)
        else:
            self.result.files.append(item)
        return True

    def _matching_lines(
        self, text: str, lines: list[str], starts: list[int]
    ) -> Iterator[tuple[int, int, Iterator[_Match]]]:
        if self.args.join_lines:
            matches = self.pattern.finditer(text, timeout=5)
            for index, group in groupby(matches, key=lambda hit: bisect_right(starts, hit.start()) - 1):
                yield index, starts[index], group
            return
        position = 0
        for index, raw in enumerate(lines):
            yield index, position, self.pattern.finditer(raw.rstrip("\r\n"), timeout=0.05)
            position += len(raw)

    def add(self, source: MarkdownSource) -> None:
        args = self.args
        deadline = monotonic() + 5
        lines = source.text.splitlines(keepends=True)
        starts = list(accumulate(map(len, lines), initial=0)) if args.join_lines else []
        hits = matching_lines = occurrences = 0
        first = len(self.result.matches)
        if source.warnings:
            self.result.warnings[source.ref.file_id] = source.warnings
            self.result.complete = False
        for index, start, found in self._matching_lines(source.text, lines, starts):
            if monotonic() > deadline:
                raise TimeoutError("File search time limit exceeded")
            match = next(found, None)
            if (match is None) != args.invert:
                continue
            matching_lines += 1
            if args.output == "exists":
                self.result.exists = True
                self.result.searched += 1
                return
            if args.output not in ("lines", "occurrences"):
                if match is not None:
                    occurrences += 1 + sum(1 for _ in found)
                continue
            while True:
                if args.max_per_file is not None and hits >= args.max_per_file:
                    self.result.limited.append(source.ref)
                    self.result.complete = False
                    self._context(lines, first)
                    return
                hits += 1
                column = match.start() if match else 0
                last = index
                end_column = None
                if starts and match is not None:
                    column -= start
                    last = bisect_right(starts, match.end() - 1) - 1
                    end_column = match.end() - starts[last]
                line = "".join(lines[index : last + 1]).rstrip("\r\n")
                item = GrepMatch(
                    file_id=source.ref.file_id,
                    original_name=source.name,
                    ref=source.ref,
                    page=source.page(start + column),
                    line=index + 1,
                    column=column + 1,
                    end_page=source.page(match.end() - 1) if starts and match else None,
                    end_line=last + 1 if starts else None,
                    end_column=end_column,
                    text=line,
                    before=[],
                    after=[],
                )
                if not self._emit(item):
                    self._context(lines, first)
                    return
                if args.output != "occurrences":
                    break
                match = next(found, None)
                if match is None:
                    break
        self.result.searched += 1
        if (
            args.output == "count"
            or (args.output == "with_matches" and matching_lines)
            or (args.output == "without_matches" and not matching_lines and not source.warnings)
        ):
            _ = self._emit(
                GrepFileCount(
                    ref=source.ref,
                    original_name=source.name,
                    matching_lines=matching_lines,
                    occurrences=occurrences,
                    complete=not source.warnings,
                )
            )
        self._context(lines, first)

    def _context(self, lines: list[str], first: int) -> None:
        # Overlapping windows share context only inside this source and response page.
        if not self.args.before and not self.args.after:
            return
        matches = self.result.matches[first:]
        consumed = 0
        for i, hit in enumerate(matches):
            original = len(hit.model_dump_json().encode()) if self.export else 0
            index = hit.line - 1
            following = matches[i + 1].line - 1 if i + 1 < len(matches) else len(lines)
            hit.before = [
                line.rstrip("\r\n")
                for line in lines[max(consumed, index - self.args.before) : index]
            ]
            last = hit.end_line or hit.line
            consumed = min(following, last + self.args.after)
            hit.after = [line.rstrip("\r\n") for line in lines[last:consumed]]
            if self.export:
                self._consume_report_bytes(len(hit.model_dump_json().encode()) - original)


class TemplateValues(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    variables: JsonObject = Field(
        ...,
        description=(
            "Данные для Jinja2 в шаблоне: строки, числа, bool, null, вложенные объекты и массивы; "
            "даты — ISO-строки."
        ),
    )
    output_original_name: str = Field(
        ...,
        min_length=1,
        description=(
            "Имя итогового файла с расширением .docx. "
            "Имя ключа аргумента должно быть строго output_original_name "
            "(snake_case, без пробелов)."
        ),
    )
    strict: bool = Field(
        False,
        description="Если true — в variables ровно набор переменных шаблона верхнего уровня, без лишних ключей.",
    )
    row_key: str | None = Field(
        default=None, min_length=1, max_length=256, pattern=r"\S",
        description="Устойчивый ключ строки в серии. Разным строкам задайте разные ключи даже при совпадении данных.",
    )


class FillTemplateRequest(TemplateValues):
    file_id: str = Field(min_length=1, description="Документ Word с полями для подстановки.")
    expected_checksum: str | None = Field(default=None, min_length=1, description="Проверенная версия шаблона.")


class EditFileArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=False)

    file_id: str = Field(..., min_length=1, description="ID текстового файла.")
    expected_checksum: str | None = Field(default=None, description="SHA-256 прочитанной версии.")
    search_text: str = Field(..., min_length=1, description="Точный фрагмент для замены.")
    replacement_text: str = Field(..., description="Новый фрагмент. Может быть пустым.")
    occurrence: int | None = Field(
        default=None,
        ge=1,
        strict=True,
        description="Номер вхождения с единицы. Передай expected_checksum.",
    )
    replace_all: bool = Field(
        strict=True,
        default=False,
        description="Заменить все вхождения. Без флага требуется ровно одно.",
    )

    @model_validator(mode="after")
    def check_target(self) -> Self:
        if self.occurrence is not None and (self.replace_all or not self.expected_checksum):
            raise ValueError("occurrence requires expected_checksum and conflicts with replace_all")
        return self

    def apply(self, text: str) -> tuple[str, int]:
        found = text.count(self.search_text)
        if not found:
            raise InvalidOperationArguments("search_text was not found in the file")
        if self.occurrence is not None:
            if self.occurrence > found:
                raise InvalidOperationArguments("occurrence exceeds the number of matches")
            offset = 0
            for _ in range(self.occurrence):
                pos = text.index(self.search_text, offset)
                offset = pos + len(self.search_text)
            return text[: offset - len(self.search_text)] + self.replacement_text + text[offset:], 1
        if found > 1 and not self.replace_all:
            raise InvalidOperationArguments(
                f"search_text matched {found} times; choose occurrence or replace_all=true"
            )
        return text.replace(self.search_text, self.replacement_text), found


class CatalogPart(BaseModel):
    """Доступные файлы одного каталога по имени, при равенстве — по file_id."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)
    catalog_id: str = Field(min_length=1)
    glob: str = Field(
        min_length=1, max_length=256, description="Шаблон имени в этом каталоге, например *.pdf"
    )


class DocumentPart(FileSelection):
    section: str | None = Field(
        default=None, min_length=1, max_length=512, exclude_if=is_none,
        description="Заголовок или #якорь раздела Markdown внутри выбранных страниц, включая подразделы.",
    )


MAX_FILE_PARTS = 256
FilePart = str | DocumentPart | CatalogPart


class ReplaceFileArgs(DocumentLayout):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    file_id: str = Field(min_length=1, description="ID существующего файла.")
    expected_checksum: str | None = Field(
        default=None, description="SHA-256 прочитанной версии. При изменении операция отменится."
    )
    content: str = Field(min_length=1, description="Новое содержимое файла.")
    content_mode: WriteMode = Field("raw", description="auto, markdown, base64 или raw.")

    @model_validator(mode="after")
    def check_content(self) -> Self:
        if not self.content.strip():
            raise ValueError("content must be non-empty string")
        return self


class CreateFileArgs(SourceOptions, DocumentLayout):
    delivery_id: str | None = Field(
        default=None, min_length=1, max_length=256, pattern=r"\S",
        description="Ключ одного результата в этой сессии. При повторе с теми же входами вернётся сохранённый файл. "
        + "Для независимой копии задайте другой ключ.",
    )
    source: FileSelection | None = Field(
        None, description="Для PDF с исходным макетом Word передай file_id и checksum всего DOCX. Для извлечения вложения добавь path. Для редактируемого текста используй parts.",
    )
    replace_with: FileSelection | None = Field(
        None, description="Заменить вложение source этим файлом в новой копии ZIP. Нужны file_id и checksum.",
    )
    search: GrepFilesArgs | None = Field(
        None,
        description="Сохранить все результаты поиска в JSON или XLSX без передачи найденного текста модели.",
    )
    parts: list[FilePart] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_FILE_PARTS,
        description="Markdown, ссылки на файлы или выборка по catalog_id и glob. Внутри каталога файлы идут по имени. Максимум 256 частей. Передай вместо content.",
    )
    content: str | None = Field(
        None,
        description="Содержимое файла в зависимости от content_mode; подробности — в описании тула create_file.",
    )
    original_name: str = Field(
        ...,
        min_length=1,
        description="Имя файла с расширением (например report.docx); расширение обязательно.",
    )
    content_mode: WriteMode = Field(
        "auto",
        description="auto — автоопределение; markdown — GFM; base64 — бинарные байты строкой; raw — UTF-8 текст.",
    )

    @model_validator(mode="after")
    def check_input(self) -> Self:
        if self.source is not None or self.replace_with is not None:
            if self.source is None:
                raise ValueError("A source is required")
            if not self.source.path and (self.replace_with or not self.original_name.lower().endswith(".pdf")):
                raise ValueError("A whole source requires PDF output and cannot replace a member")
            if any(item is not None for item in (self.search, self.parts, self.content, self.recognition)):
                raise ValueError("Nested file operations require source only")
            if self.content_mode not in ("auto", "raw"):
                raise ValueError("A nested file is copied as raw bytes")
            for item in (self.source, self.replace_with):
                if item is not None and (not item.checksum or item.ocr_id or item.page_start or item.page_end != -1):
                    raise ValueError("Use a pinned file without a page range")
            if self.replace_with is not None and not self.original_name.lower().endswith(".zip"):
                raise ValueError("The updated archive must be saved as ZIP")
            return self
        if self.search is not None:
            if self.content is not None or self.parts is not None or self.recognition is not None:
                raise ValueError("Pass only search for a search report")
            if self.search.offset or self.search.max_per_file or self.search.output == "exists":
                raise ValueError("Search report requires a complete selection")
            if not self.original_name.lower().endswith((".json", ".xlsx")) or self.content_mode not in (
                "auto",
                "raw",
            ):
                raise ValueError("Search report requires a JSON or XLSX file")
            return self
        if (self.parts is None) == (self.content is None) or (
            self.parts and self.content_mode not in ("auto", "markdown")
        ):
            raise ValueError("Pass either content or Markdown parts")
        if self.recognition is not None and not self.parts:
            raise ValueError("Recognition requires source parts")
        return self


async def materialize_member(
    root: FileRef, selection: FileSelection, output_name: str,
    replacement: tuple[FileRef, FileSelection] | None = None,
) -> bytes:
    """Use reader identities and one expansion budget for both inputs."""
    reader = FileReader()
    limits = ArchiveBudget()
    if root.file_size > limits.remaining_bytes:
        raise FileReadError("Attachment container exceeds input limit")
    if replacement is None:
        ref, content = await resolve_selection(reader, root, selection, limits)
        if content is None or Path(ref.original_name).suffix.lower() != Path(output_name).suffix.lower():
            raise FileReadError("Output extension must match the nested file")
        return content
    if not root.original_name.lower().endswith(".zip") or selection.file_id != root.file_id:
        raise FileReadError("Only ZIP archives support member replacement")
    if root.checksum != selection.checksum:
        raise FileReadError("File version changed")
    if replacement[0].file_size > limits.remaining_bytes:
        raise FileReadError("Replacement exceeds input limit")
    ref, data = await resolve_selection(reader, *replacement, limits)
    if data is None:
        limits.reserve(size=ref.file_size)
        _, data, _ = await file_ref_from_source(reader, ref)
        if compute_content_checksum_sha256(data) != replacement[1].checksum:
            raise FileReadError("File version changed")
    _, raw, name = await file_ref_from_source(reader, root)
    if selection.checksum != compute_content_checksum_sha256(raw):
        raise FileReadError("File version changed")
    return await asyncio.to_thread(
        replace_zip_entry, raw, name, selection.path, data, ref.original_name, limits,
    )

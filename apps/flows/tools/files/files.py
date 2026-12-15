"""
Тулы для работы с файлами в flow (вложения state.files).

read_file — names → file_ids → capability files.read (HTTP gateway);
create_file — capability files.create (HTTP gateway);
replace_file — capability files.replace (HTTP gateway);
edit_file — capability files.edit (HTTP gateway);
delete_file — capability files.delete (HTTP gateway);
list_files — capability files.list (HTTP gateway);
glob_files — capability files.glob (HTTP gateway);
grep_files — capability files.grep (HTTP gateway);
files_locate_image_regions — capability files.locate_image_regions (HTTP gateway);
files_materialize_image_regions — capability files.materialize_image_regions (HTTP gateway).
"""

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.flows.config import get_settings as get_flows_settings
from apps.flows.src.files.state_file_refs import upsert_state_file
from apps.flows.src.runners.capability_context import capability_execution_context
from apps.flows.src.services.flow_ui_cards import show_files
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.state_utils import find_file
from apps.flows.src.tools.decorator import tool
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS
from core.capabilities import CapabilityCallRequest
from core.clients.sandbox_client import SandboxClient
from core.files.file_ref import FileRef
from core.files.reader.models import (
    MAX_NESTED_DEFAULT,
    MAX_READ_BUDGET,
    CompressionMode,
    Continuation,
    FileReadKind,
    FileResult,
    FileSelection,
    NestedMode,
    PageLayout,
    PageLayoutKind,
    ReadFileArgs,
    ReadFileEnvelope,
    ReadLane,
    StopReason,
)
from core.files.writer.exceptions import FileWriteError
from core.models.base import StrictBaseModel
from core.types import JsonArray, JsonObject, require_json_array, require_json_object

_CREATE_FILE_TOOL_DESCRIPTION = """
Создаёт файл в хранилище платформы и возвращает ссылку на скачивание.

Ответ: file_id, url (путь для скачивания), original_name, content_type,
file_size, checksum (если есть), is_public.
Ошибки (нет компании в контексте, неверный base64, нет расширения в имени и т.д.) — исключение.

Параметры вызова:
- content (строка): всегда передаётся как текст в JSON. Содержимое зависит от content_mode.
- original_name (строка): имя файла с расширением, например report.docx или data.xlsx.
  Расширение обязательно — по нему выбирается формат результата. Без точки и расширения вызов завершится ошибкой.
- content_mode (строка, по умолчанию auto): как интерпретировать content.
  • auto — для строки платформа сама определяет: markdown, base64 или обычный текст.
    Бинарник через этот tool: закодируй в base64 в content и поставь content_mode=base64.
  • markdown — content трактуется как Markdown (GFM): заголовки, списки, **жирный**, ссылки, таблицы с |.
  • base64 — content — одна строка base64 (без переносов); декодируется в байты и кладётся в файл как есть (тип по расширению).
  • raw — content кодируется в UTF-8 и записывается в файл как есть (для .md/.txt и т.п.).

Формат результата по расширению original_name (режим markdown или auto с распознанным markdown):
- .md — текст Markdown как файл.
- .txt — обычный текст.
- .html — HTML с разметкой из Markdown; встроенные по URL изображения (синтаксис картинки в Markdown с https-ссылкой) подтягиваются и вставляются.
- .pdf — PDF-документ из Markdown (таблицы |...|, абзацы, встроенные по URL картинки).
- .docx — Word из Markdown (таблицы и картинки по URL).
- .xlsx — таблица Excel: GFM-таблицы из Markdown становятся листами/ячейками; картинки по возможности вставляются.

Картинки в Markdown: стандартный синтаксис «восклицательный знак, квадратные скобки с alt, круглые скобки с https- или http-URL».
Пример заполнения круглых скобок: публичный URL вида `https://хост/путь/к файлу.png`. По такой ссылке файл скачивается и вставляется в html/pdf/docx/xlsx. Локальные пути без URL не подставляются.

Примеры JSON-аргументов для вызова tool:
1) Отчёт в Word из Markdown:
   {"content": "# Итог\\n\\n- пункт 1\\n- пункт 2\\n\\n| Кол1 | Кол2 |\\n| --- | --- |\\n| a | b |", "original_name": "otchet.docx", "content_mode": "markdown"}
2) Простой текстовый файл:
   {"content": "Строка1\\nСтрока2", "original_name": "notes.txt", "content_mode": "raw"}
3) То же через auto (если текст не похож на base64):
   {"content": "# Заголовок\\n\\nТекст", "original_name": "page.html", "content_mode": "auto"}
4) Положить уже закодированные байты (например готовый маленький бинарник в base64):
   {"content": "UEsDBBQAAAAIA...", "original_name": "dump.bin", "content_mode": "base64"}

Когда выбирать этот tool: пользователь просит сформировать файл (отчёт, таблицу, PDF, HTML, docx) и получить ссылку.
После успеха сообщи пользователю url или file_id из ответа.
""".strip()


class CreateFileArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: str = Field(
        ...,
        description="Содержимое файла в зависимости от content_mode; подробности — в описании тула create_file.",
    )
    original_name: str = Field(
        ...,
        min_length=1,
        description="Имя файла с расширением (например report.docx); расширение обязательно.",
    )
    content_mode: Literal["auto", "markdown", "base64", "raw"] = Field(
        "auto",
        description="auto — автоопределение; markdown — GFM; base64 — бинарные байты строкой; raw — UTF-8 текст.",
    )


def _resolve_file_refs_for_read(
    state: ExecutionState,
    names: list[str],
) -> tuple[list[FileRef], list[FileResult]]:
    """Разрешает имена в FileRefs. Возвращает (найденные, ошибки для ненайденных)."""
    all_files = state.files
    file_refs: list[FileRef] = []
    errors: list[FileResult] = []
    for name in names:
        finfo = find_file(all_files, name)
        if finfo is None:
            errors.append(
                FileResult(
                    file_name=name,
                    success=False,
                    error=f"Файл '{name}' не найден. Доступные: {[file_ref.original_name for file_ref in all_files]}",
                    kind=FileReadKind.UNKNOWN,
                    read_lane=ReadLane.TEXT,
                    page_layout=PageLayout(kind=PageLayoutKind.VIRTUAL, page_size=0, pages_total=0),
                    pages_total=0,
                    stop_reason=StopReason.ERROR,
                    continuation=Continuation(),
                )
            )
        else:
            file_refs.append(finfo)
    return file_refs, errors


def _upsert_nested_refs(state: ExecutionState, files: list[FileResult]) -> None:
    for file_result in files:
        for item in file_result.nested:
            if item.file_id is None or not item.file_id.strip():
                continue
            file_size = 0
            if item.bytes_b64 is not None and item.bytes_b64.strip():
                # приблизительный размер из base64; точный — после persist в FilesService
                file_size = max((len(item.bytes_b64) * 3) // 4, 0)
            upsert_state_file(
                state,
                FileRef(
                    file_id=item.file_id,
                    original_name=item.original_name,
                    content_type=item.content_type,
                    file_size=file_size,
                    checksum=item.checksum,
                ),
            )


def _read_file_capability_kwargs(args: ReadFileArgs, file_ids: list[str]) -> JsonObject:
    dumped = require_json_object(args.model_dump(mode="json"), "ReadFileArgs")
    _ = dumped.pop("names", None)
    if not args.refs and not args.cursors:
        dumped["file_ids"] = file_ids
    return dumped


@tool(
    name="read_file",
    effects=["read"],
    description=(
        "Выбери файлы по names либо refs с file_id, checksum и диапазоном page_start..page_end с нуля. "
        "mode=overview — узнать page_layout.pages_total без OCR, content — прочитать Markdown. "
        "При обрезке передай только cursors из continuation.cursor. "
        "Результат страниц — markdown с якорями вложенного content. "
        "nested_mode=refs (default): nested → FileRef в state.files; "
        "nested_mode=parts: markdown + interleaved Image {anchor}: и Part(raw) в tool-result. "
        "page_summarizations=true: LLM-суммаризация страниц (текст + nested images multimodal). "
        "summarization_schema: JSON Schema object — structured summary через forced tool "
        "submit_page_summary (page_summarizations=true обязателен); result страницы — JSON. "
        "recursive=true (default, только refs): один уровень авто-read nested в окне; "
        "при parts recursive выключается. "
        "Vision/OCR страницы — если текст layout непригоден; nested OCR — recursive/parts. "
        "Исполнение — capability files.read через Sandbox."
    ),
    tags=["files"],
    parameters_model=ReadFileArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
async def read_file(
    refs: list[FileSelection] | None = None,
    cursors: list[str] | None = None,
    mode: Literal["content","overview"] = "content",
    page_offset: int = 0,
    names: list[str] | None = None,
    page_start: int = 0,
    page_end: int = -1,
    page_summarizations: bool = False,
    summarization_prompt: str = "",
    summarization_schema: JsonObject | None = None,
    summarization_model: str = "",
    vision_prompt: str = "",
    vision_model: str | None = None,
    compression: CompressionMode | None = None,
    transcription_company_id: str | None = None,
    forced_lane: ReadLane | None = None,
    persist_assets_namespace: str | None = None,
    budget: int = MAX_READ_BUDGET,
    nested_mode: NestedMode = NestedMode.REFS,
    recursive: bool = True,
    max_nested: int = MAX_NESTED_DEFAULT,
    *,
    state: ExecutionState,
    sandbox_client: SandboxClient,
) -> JsonObject:
    all_files = state.files
    if not all_files and not (refs or cursors):
        raise ValueError("No files to read")

    resolved_compression = compression if compression is not None else CompressionMode.NEVER
    if refs or cursors:
        if names:
            raise ValueError("Choose names, refs or cursors")
        file_refs = []
        errors = []
        resolved_names = []
    elif names:
        file_refs, errors = _resolve_file_refs_for_read(state, names)
        resolved_names = names
    else:
        file_refs = list(all_files)
        errors = []
        resolved_names = [file_ref.original_name for file_ref in file_refs]

    args = ReadFileArgs(
        names=resolved_names,
        refs=refs if refs is not None else [],
        cursors=cursors if cursors is not None else [],
        mode=mode,
        page_offset=page_offset,
        page_start=page_start,
        page_end=page_end,
        page_summarizations=page_summarizations,
        summarization_prompt=summarization_prompt,
        summarization_schema=summarization_schema,
        summarization_model=summarization_model,
        vision_prompt=vision_prompt,
        vision_model=vision_model,
        compression=resolved_compression,
        transcription_company_id=transcription_company_id,
        forced_lane=forced_lane,
        persist_assets_namespace=persist_assets_namespace,
        budget=budget,
        nested_mode=nested_mode,
        recursive=recursive,
        max_nested=max_nested,
    )

    if not file_refs and errors:
        raise ValueError(
            "; ".join(
                err.error if err.error else f"File '{err.file_name}' not found" for err in errors
            )
        )
    if not file_refs and not (refs or cursors):
        raise ValueError("No files to read")

    file_ids: list[str] = []
    for file_ref in file_refs:
        file_id = file_ref.file_id
        if file_id is None or not file_id.strip():
            raise ValueError(
                f"File {file_ref.original_name!r} has no file_id; "
                + "read_file requires persisted FileRef"
            )
        file_ids.append(file_id.strip())

    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.read"],
    )
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.read",
            kwargs=_read_file_capability_kwargs(args, file_ids),
        ),
        timeout=timeout,
    )
    if response.result is None:
        raise RuntimeError("files.read returned empty result")
    envelope = ReadFileEnvelope.model_validate(response.result)
    if errors:
        envelope = envelope.model_copy(
            update={
                "files": errors + envelope.files,
                "files_processed": envelope.files_processed + len(errors),
            }
        )

    _upsert_nested_refs(state, envelope.files)
    # bytes nested остаются в envelope для llm_runner → Part(raw); activity JSON strip'ится там.
    return require_json_object(envelope.model_dump(mode="json"), "read_file.result")


@tool(
    name="create_file",
    effects=["create"],
    confirmation_floor="preview",
    description=_CREATE_FILE_TOOL_DESCRIPTION,
    tags=["files"],
    parameters_model=CreateFileArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
async def create_file(
    content: str,
    original_name: str,
    content_mode: Literal["auto", "markdown", "base64", "raw"] = "auto",
    *,
    state: ExecutionState,
    sandbox_client: SandboxClient,
) -> JsonObject:
    """Создаёт файл в хранилище через capability files.create. Подробное описание и примеры JSON — в description tool (см. _CREATE_FILE_TOOL_DESCRIPTION)."""
    name = original_name.strip()
    if not name:
        raise FileWriteError("original_name is required (file name with an extension)")
    if not Path(name).suffix:
        raise FileWriteError(
            f"original_name must include the target file extension, got: {original_name!r}"
        )
    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.create"],
    )
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.create",
            kwargs={
                "content": content,
                "original_name": original_name,
                "content_mode": content_mode,
            },
        ),
        timeout=timeout,
    )
    file_item = FileRef.model_validate(response.result)
    payload = require_json_object(file_item.model_dump(mode="json"), "create_file.response")
    upsert_state_file(state, file_item)
    _ = show_files(state, [file_item])
    return payload


class ReplaceFileArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_id: str = Field(..., min_length=1, description="ID существующего файла.")
    content: str = Field(..., description="Новое содержимое файла.")
    content_mode: Literal["auto", "markdown", "base64", "raw"] = Field(
        "raw",
        description="auto, markdown, base64 или raw.",
    )


class DeleteFileArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_id: str = Field(..., min_length=1, description="ID файла, который нужно удалить.")


@tool(
    name="replace_file",
    effects=["update"],
    confirmation_floor="approval",
    description="Заменяет байты файла в хранилище, сохраняя file_id. Доступ проверяется у запускающего пользователя.",
    tags=["files"],
    parameters_model=ReplaceFileArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
async def replace_file(
    file_id: str,
    content: str,
    content_mode: Literal["auto", "markdown", "base64", "raw"] = "raw",
    *,
    state: ExecutionState,
    sandbox_client: SandboxClient,
) -> JsonObject:
    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.replace"],
    )
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.replace",
            kwargs={
                "file_id": file_id,
                "content": content,
                "content_mode": content_mode,
            },
        ),
        timeout=timeout,
    )
    file_item = FileRef.model_validate(response.result)
    payload = require_json_object(file_item.model_dump(mode="json"), "replace_file.response")
    upsert_state_file(state, file_item)
    return payload


class EditFileArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=False)

    file_id: str = Field(..., min_length=1, description="ID текстового файла.")
    search_text: str = Field(..., min_length=1, description="Точный фрагмент для замены.")
    replacement_text: str = Field(..., description="Новый фрагмент. Может быть пустым.")
    replace_all: bool = Field(
        default=False,
        description="Заменить все вхождения. Без флага требуется ровно одно.",
    )


@tool(
    name="edit_file",
    effects=["update"],
    confirmation_floor="preview",
    description=(
        "Заменяет точный фрагмент в UTF-8 файле и сохраняет тот же file_id. "
        "Несколько вхождений без replace_all — ошибка."
    ),
    tags=["files"],
    parameters_model=EditFileArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
async def edit_file(
    file_id: str,
    search_text: str,
    replacement_text: str,
    replace_all: bool = False,
    *,
    state: ExecutionState,
    sandbox_client: SandboxClient,
) -> JsonObject:
    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.edit"],
    )
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.edit",
            kwargs={
                "file_id": file_id,
                "search_text": search_text,
                "replacement_text": replacement_text,
                "replace_all": replace_all,
            },
        ),
        timeout=timeout,
    )
    if response.result is None:
        raise RuntimeError("files.edit returned empty result")
    return require_json_object(response.result, "edit_file.response")


class ListFilesArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str = Field(default="", description="Подстрока имени. Пустая строка не фильтрует.")
    limit: int = Field(default=50, ge=1, le=100, description="Сколько файлов вернуть.")


@tool(
    name="list_files",
    effects=["read"],
    description=(
        "Список живых файлов компании, которые пользователь может читать. Чужие компании не видны."
    ),
    tags=["files"],
    parameters_model=ListFilesArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
async def list_files(
    name: str = "",
    limit: int = 50,
    *,
    state: ExecutionState,
    sandbox_client: SandboxClient,
) -> JsonObject:
    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.list"],
    )
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.list",
            kwargs={"name": name, "limit": limit},
        ),
        timeout=timeout,
    )
    if response.result is None:
        raise RuntimeError("files.list returned empty result")
    return require_json_object(response.result, "list_files.response")


class GlobFilesArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    pattern: str = Field(..., min_length=1, description="Шаблон fnmatch по имени файла.")
    limit: int = Field(default=50, ge=1, le=100, description="Сколько файлов вернуть.")


@tool(
    name="glob_files",
    effects=["read"],
    description="Имена файлов компании по шаблону fnmatch. Доступны только файлы, которые пользователь может читать.",
    tags=["files"],
    parameters_model=GlobFilesArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
async def glob_files(
    pattern: str,
    limit: int = 50,
    *,
    state: ExecutionState,
    sandbox_client: SandboxClient,
) -> JsonObject:
    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.glob"],
    )
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.glob",
            kwargs={"pattern": pattern, "limit": limit},
        ),
        timeout=timeout,
    )
    if response.result is None:
        raise RuntimeError("files.glob returned empty result")
    return require_json_object(response.result, "glob_files.response")


class GrepFilesArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    pattern: str = Field(..., min_length=1, description="Подстрока в тексте файла.")
    name: str = Field(default="", description="Подстрока имени. Пустая строка не фильтрует.")
    glob: str | None = Field(default=None, description="fnmatch по имени. Без поля не фильтрует.")
    limit: int = Field(default=50, ge=1, le=100, description="Сколько совпадений вернуть.")


@tool(
    name="grep_files",
    effects=["read"],
    description=(
        "Ищет подстроку в UTF-8 файлах компании не больше 1 МБ. "
        "glob ограничивает имена шаблоном fnmatch. Видны только файлы, которые пользователь может читать."
    ),
    tags=["files"],
    parameters_model=GrepFilesArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
async def grep_files(
    pattern: str,
    name: str = "",
    glob: str | None = None,
    limit: int = 50,
    *,
    state: ExecutionState,
    sandbox_client: SandboxClient,
) -> JsonObject:
    if glob == "":
        raise ValueError("glob must be a non-empty string")
    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.grep"],
    )
    kwargs: JsonObject = {"pattern": pattern, "name": name, "limit": limit}
    if glob is not None:
        kwargs["glob"] = glob
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.grep",
            kwargs=kwargs,
        ),
        timeout=timeout,
    )
    if response.result is None:
        raise RuntimeError("files.grep returned empty result")
    return require_json_object(response.result, "grep_files.response")


@tool(
    name="delete_file",
    effects=["delete"],
    confirmation_floor="approval",
    description="Удаляет файл из хранилища. Чужой компании и пользователю без доступа к компании файла отказ.",
    tags=["files"],
    parameters_model=DeleteFileArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
async def delete_file(
    file_id: str, *, state: ExecutionState, sandbox_client: SandboxClient
) -> JsonObject:
    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.delete"],
    )
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.delete",
            kwargs={"file_id": file_id},
        ),
        timeout=timeout,
    )
    if response.result is None:
        raise RuntimeError("files.delete returned empty result")
    return require_json_object(response.result, "delete_file.response")


class LocateImageRegionsArgs(StrictBaseModel):
    sections: JsonArray = Field(
        ...,
        description=(
            "Секции: у item.photo={file_id,page} image edit вырежет фото с этой страницы; "
            "photo=null — пропуск. Промпт — crop_prompt_template caller'а."
        ),
    )
    crop_prompt_template: str = Field(
        ...,
        min_length=1,
        description=(
            "Шаблон промпта image edit. Плейсхолдеры: {name}, {page}, {ingredients}."
        ),
    )
    studio_prompt_template: str = Field(
        default="",
        description=(
            "Опциональный второй проход (product-studio) по результату crop; "
            "те же плейсхолдеры. Пустая строка — без studio."
        ),
    )
    include_bytes_b64: bool = Field(
        default=False,
        description="True — в photo добавить bytes_b64 + content_type для превью в JSON tree.",
    )


class MaterializeImageRegionsArgs(StrictBaseModel):
    sections: JsonArray = Field(
        description=(
            "Список секций с photo-регионами: у каждой секции photo — "
            "{file_id, page, x0, y0, x1, y1} в нормализованных долях кадра, либо null."
        ),
    )
    attachment_file_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Разрешённые file_id вложений-источников. Crop только из этого списка; "
            "пустой список — ни один регион не материализуется."
        ),
    )
    include_bytes_b64: bool = Field(
        default=False,
        description="True — в photo добавить bytes_b64 + content_type для превью в JSON tree.",
    )


@tool(
    name="files_locate_image_regions",
    description=(
        "Crop dish photos via image edit (resolved image_edit model). "
        "Each item.photo must be {file_id, page} of the source page that contains the dish; "
        "photo=null skips. Prompt text is crop_prompt_template from the caller "
        "(placeholders {name}, {page}, {ingredients}); optional studio_prompt_template "
        "is a second edit pass. Returns photo={file_id, content_type, already_cropped} "
        "and optional bytes_b64."
    ),
    tags=["files"],
    parameters_model=LocateImageRegionsArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
    effects=["create"],
)
async def files_locate_image_regions(
    *,
    state: ExecutionState,
    sections: JsonArray,
    crop_prompt_template: str,
    studio_prompt_template: str = "",
    include_bytes_b64: bool = False,
    sandbox_client: SandboxClient,
) -> JsonObject:
    _ = require_json_array(sections, "files_locate_image_regions.sections")
    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.locate_image_regions"],
    )
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.locate_image_regions",
            kwargs={
                "sections": list(sections),
                "crop_prompt_template": crop_prompt_template,
                "studio_prompt_template": studio_prompt_template,
                "include_bytes_b64": include_bytes_b64,
            },
        ),
        timeout=timeout,
    )
    return require_json_object(response.result, "files_locate_image_regions.result")


@tool(
    name="files_materialize_image_regions",
    description=(
        "Crop photo regions from attachments by normalized bbox "
        "(file_id, page, x0,y0,x1,y1 fractions) into separate ephemeral JPEG files. "
        "already_cropped photos are kept (optional bytes_b64). "
        "Returns sections with photo={file_id}; failed crops become photo=null."
    ),
    tags=["files"],
    parameters_model=MaterializeImageRegionsArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
    effects=["create"],
)
async def files_materialize_image_regions(
    *,
    state: ExecutionState,
    sections: JsonArray,
    attachment_file_ids: list[str] | None = None,
    include_bytes_b64: bool = False,
    sandbox_client: SandboxClient,
) -> JsonObject:
    _ = require_json_array(sections, "files_materialize_image_regions.sections")
    ids = attachment_file_ids if attachment_file_ids is not None else []
    timeout = float(get_flows_settings().node_execution_wall_time_cap_seconds)
    execution_context = capability_execution_context(
        state,
        allowed_capabilities=["files.materialize_image_regions"],
    )
    response = await sandbox_client.call(
        CapabilityCallRequest(
            context=execution_context,
            name="files.materialize_image_regions",
            kwargs={
                "sections": list(sections),
                "attachment_file_ids": list(ids),
                "include_bytes_b64": include_bytes_b64,
            },
        ),
        timeout=timeout,
    )
    return require_json_object(response.result, "files_materialize_image_regions.result")

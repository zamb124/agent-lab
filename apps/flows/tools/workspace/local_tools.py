"""Локальные инструменты клиента Linnex Agent (окно и IDE-агент).

Сервер никогда не исполняет их сам: каждый тул паркует ReAct-волну через
``FlowInterrupt`` с телом ``ClientToolsInterrupt``, а клиент исполняет
вызов на машине пользователя и возвращает батч результатов сообщением
``application/vnd.platform.client-tool-results+json``.

Имя, модель аргументов и ``confirmation_floor`` каждого тула — единственный источник
каталога: ``scripts.build.wire_types`` генерирует из них типы и таблицу подтверждений
клиента (``desktop/crates/linnex-core/src/contract.gen.rs``).

Одна параллельная волна ``local_*`` вызовов собирается раннером в один батч-прерывание,
поэтому смешанные волны (корпоративные + локальные тулы) не теряют результаты.
"""

from typing import TYPE_CHECKING, ClassVar, NoReturn

from pydantic import BaseModel, ConfigDict, Field

from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.tool_call_context import get_active_tool_call_context
from apps.flows.src.state.interrupt import ClientToolsInterrupt
from apps.flows.src.tools.decorator import tool
from core.a2a.client_tools import ClientToolCallSpec
from core.types import JsonObject, require_json_object

if TYPE_CHECKING:
    from apps.flows.src.state import ExecutionState

WORKSPACE_TAG = "workspace"

CLIENT_TOOLS_QUESTION = "Выполняю локальные инструменты на вашем компьютере…"


def _raise_client_tool_interrupt(
    tool_name: str,
    arguments: JsonObject,
) -> NoReturn:
    """Паркует волну: спек вызова уезжает клиентскому мосту в ``ClientToolsInterrupt``."""
    tool_context = get_active_tool_call_context()
    if tool_context is None:
        raise RuntimeError(f"{tool_name} requires active durable tool call context")
    spec = ClientToolCallSpec(
        tool_call_id=tool_context.tool_call_id,
        name=tool_name,
        arguments=require_json_object(arguments, f"{tool_name}.arguments"),
        node_id=tool_context.node_id,
    )
    raise FlowInterrupt(
        body=ClientToolsInterrupt(
            question=CLIENT_TOOLS_QUESTION,
            calls=[spec],
        )
    )


class LocalReadArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str = Field(
        ...,
        min_length=1,
        description="Путь к файлу относительно рабочей папки пользователя (или абсолютный внутри неё).",
    )
    offset: int = Field(
        default=1,
        ge=1,
        description="Номер строки, с которой читать (1-based).",
    )
    limit: int = Field(
        default=400,
        ge=1,
        le=2000,
        description="Максимум строк за одно чтение.",
    )


class LocalWriteArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str = Field(
        ...,
        min_length=1,
        description="Путь к файлу относительно рабочей папки пользователя.",
    )
    content: str = Field(
        ...,
        description="Полное новое содержимое файла (UTF-8).",
    )


class LocalEditArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    path: str = Field(
        ...,
        min_length=1,
        description="Путь к файлу относительно рабочей папки пользователя.",
    )
    search_text: str = Field(
        ...,
        min_length=1,
        description="Точный фрагмент, который нужно заменить; должен встречаться в файле ровно один раз (или replace_all=true).",
    )
    replacement_text: str = Field(
        ...,
        description="Фрагмент-замена.",
    )
    replace_all: bool = Field(
        default=False,
        description="Заменить все вхождения search_text.",
    )


class LocalGlobArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    pattern: str = Field(
        ...,
        min_length=1,
        description="Glob-шаблон, например **/*.py или docs/*.md.",
    )
    path: str = Field(
        default=".",
        min_length=1,
        description="Корень поиска относительно рабочей папки.",
    )


class LocalGrepArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    pattern: str = Field(
        ...,
        min_length=1,
        description="Регулярное выражение (синтаксис Rust regex, как у ripgrep).",
    )
    path: str = Field(
        default=".",
        min_length=1,
        description="Корень поиска относительно рабочей папки.",
    )
    glob_pattern: str | None = Field(
        default=None,
        description="Необязательный glob-фильтр файлов, например *.py.",
    )
    case_insensitive: bool = Field(
        default=False,
        description="Поиск без учёта регистра.",
    )
    context_lines: int = Field(
        default=0,
        ge=0,
        le=20,
        description="Строк контекста вокруг каждого совпадения.",
    )
    max_results: int = Field(
        default=100,
        ge=1,
        le=1000,
        description="Максимум совпадений в ответе.",
    )


class LocalShellArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    command: str = Field(
        ...,
        min_length=1,
        description="Команда для системного shell пользователя (PowerShell на Windows, bash/zsh на macOS/Linux).",
    )
    workdir: str = Field(
        default=".",
        min_length=1,
        description="Рабочая директория команды относительно рабочей папки.",
    )
    timeout_seconds: int = Field(
        default=60,
        ge=1,
        le=600,
        description="Жёсткий таймаут исполнения; по истечении дерево процессов убивается.",
    )
    read_only: bool = Field(
        default=False,
        description="true — команда только читает (усиленная изоляция ОС); false — может писать в рабочую папку.",
    )


class LocalUploadFileArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str = Field(
        ...,
        min_length=1,
        description="Путь к локальному файлу (PDF, XLSX, DOCX, изображение, аудио) относительно рабочей папки.",
    )


class LocalListDirArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str = Field(
        default=".",
        min_length=1,
        description="Директория относительно рабочей папки.",
    )
    depth: int = Field(
        default=2,
        ge=1,
        le=6,
        description="Глубина обхода дерева.",
    )
    include_hidden: bool = Field(
        default=False,
        description="Включать скрытые файлы (начинающиеся с точки).",
    )


class LocalMoveArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    from_path: str = Field(
        ...,
        min_length=1,
        alias="from",
        description="Исходный путь относительно рабочей папки.",
    )
    to_path: str = Field(
        ...,
        min_length=1,
        alias="to",
        description="Целевой путь относительно рабочей папки; не должен существовать.",
    )


class LocalDeleteArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str = Field(
        ...,
        min_length=1,
        description="Путь к файлу или директории относительно рабочей папки.",
    )
    recursive: bool = Field(
        default=False,
        description="true — удалить директорию со всем содержимым (требует подтверждения пользователя).",
    )


class LocalMkdirArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    path: str = Field(
        ...,
        min_length=1,
        description="Путь новой директории относительно рабочей папки; родители создаются автоматически.",
    )


class LocalDownloadFileArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_id: str = Field(
        ...,
        min_length=1,
        description="file_id файла платформы из сессии (state.files).",
    )
    path: str = Field(
        ...,
        min_length=1,
        description="Куда сохранить файл в рабочей папке пользователя (относительный путь).",
    )


@tool(
    name="local_read",
    description=(
        "Читает текстовый файл с компьютера пользователя из рабочей папки. "
        "Исполняется локальным клиентом пользователя, а не сервером: вызов паркует диалог "
        "до ответа клиента. Возвращает содержимое с номерами строк."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalReadArgs,
)
async def local_read(
    path: str,
    offset: int = 1,
    limit: int = 400,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_read",
        {"path": path, "offset": offset, "limit": limit},
    )


@tool(
    name="local_write",
    description=(
        "Записывает файл на компьютере пользователя в рабочей папке (создаёт или перезаписывает). "
        "Пользователь подтверждает запись по diff-превью в своём клиенте."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalWriteArgs,
    confirmation_floor="preview",
)
async def local_write(
    path: str,
    content: str,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_write",
        {"path": path, "content": content},
    )


@tool(
    name="local_edit",
    description=(
        "Точечно правит файл на компьютере пользователя: заменяет точный фрагмент search_text на replacement_text. "
        "Пользователь подтверждает правку по diff-превью в своём клиенте."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalEditArgs,
    confirmation_floor="preview",
)
async def local_edit(
    path: str,
    search_text: str,
    replacement_text: str,
    replace_all: bool = False,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_edit",
        {
            "path": path,
            "search_text": search_text,
            "replacement_text": replacement_text,
            "replace_all": replace_all,
        },
    )


@tool(
    name="local_glob",
    description=(
        "Ищет файлы по glob-шаблону на компьютере пользователя в рабочей папке "
        "(с учётом .gitignore). Возвращает отсортированный список относительных путей."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalGlobArgs,
)
async def local_glob(
    pattern: str,
    path: str = ".",
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_glob",
        {"pattern": pattern, "path": path},
    )


@tool(
    name="local_grep",
    description=(
        "Ищет совпадения по регулярному выражению в файлах рабочей папки пользователя "
        "(движок ripgrep внутри клиента, учитывает .gitignore)."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalGrepArgs,
)
async def local_grep(
    pattern: str,
    path: str = ".",
    glob_pattern: str | None = None,
    case_insensitive: bool = False,
    context_lines: int = 0,
    max_results: int = 100,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_grep",
        {
            "pattern": pattern,
            "path": path,
            "glob_pattern": glob_pattern,
            "case_insensitive": case_insensitive,
            "context_lines": context_lines,
            "max_results": max_results,
        },
    )


@tool(
    name="local_shell",
    description=(
        "Выполняет команду системного shell на компьютере пользователя в рабочей папке. "
        "Требует явного подтверждения пользователя и исполняется в OS-песочнице клиента "
        "с жёстким таймаутом. Пишите команду под ОС пользователя: PowerShell на Windows, bash/zsh на macOS/Linux."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalShellArgs,
    confirmation_floor="approval",
)
async def local_shell(
    command: str,
    workdir: str = ".",
    timeout_seconds: int = 60,
    read_only: bool = False,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_shell",
        {
            "command": command,
            "workdir": workdir,
            "timeout_seconds": timeout_seconds,
            "read_only": read_only,
        },
    )


@tool(
    name="local_upload_file",
    description=(
        "Поднимает локальный бинарный файл (PDF, XLSX, DOCX, изображение, аудио) с компьютера "
        "пользователя в файловое хранилище платформы и добавляет его в файлы сессии. "
        "После загрузки файл доступен серверным инструментам read_file, vision и таблицам."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalUploadFileArgs,
    confirmation_floor="preview",
)
async def local_upload_file(
    path: str,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_upload_file",
        {"path": path},
    )


@tool(
    name="local_list_dir",
    description=(
        "Показывает дерево директории на компьютере пользователя с размерами файлов. "
        "Шумовые каталоги (.git, node_modules, target) пропускаются."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalListDirArgs,
)
async def local_list_dir(
    path: str = ".",
    depth: int = 2,
    include_hidden: bool = False,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_list_dir",
        {"path": path, "depth": depth, "include_hidden": include_hidden},
    )


@tool(
    name="local_move",
    description=(
        "Перемещает или переименовывает файл/директорию на компьютере пользователя. "
        "Целевой путь не должен существовать."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalMoveArgs,
    confirmation_floor="preview",
)
async def local_move(
    from_path: str,
    to_path: str,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_move",
        {"from": from_path, "to": to_path},
    )


@tool(
    name="local_delete",
    description=(
        "Удаляет файл или директорию на компьютере пользователя. "
        "Всегда требует явного подтверждения пользователя в клиенте."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalDeleteArgs,
    confirmation_floor="approval",
)
async def local_delete(
    path: str,
    recursive: bool = False,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_delete",
        {"path": path, "recursive": recursive},
    )


@tool(
    name="local_mkdir",
    description="Создаёт директорию (включая родителей) на компьютере пользователя в рабочей папке.",
    tags=[WORKSPACE_TAG],
    parameters_model=LocalMkdirArgs,
    confirmation_floor="preview",
)
async def local_mkdir(
    path: str,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_mkdir",
        {"path": path},
    )


@tool(
    name="local_download_file",
    description=(
        "Скачивает файл платформы (file_id из файлов сессии) на компьютер пользователя "
        "в рабочую папку. Обратная операция к local_upload_file."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalDownloadFileArgs,
    confirmation_floor="preview",
)
async def local_download_file(
    file_id: str,
    path: str,
    *,
    state: "ExecutionState",
) -> str:
    _ = state
    _raise_client_tool_interrupt(
        "local_download_file",
        {"file_id": file_id, "path": path},
    )

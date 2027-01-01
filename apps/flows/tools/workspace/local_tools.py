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

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from apps.flows.src.tools.sandbox_tool import sandbox_tool

WORKSPACE_TAG = "workspace"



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
        description="Команда для системного shell пользователя (PowerShell на Windows, /bin/sh на macOS и Linux).",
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
        description="true запрещает запись в проект на macOS и Linux. Windows отклоняет этот режим.",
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
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True, serialize_by_alias=True)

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


local_read = sandbox_tool(
    name="local_read",
    description=(
        "Читает текстовый файл с компьютера пользователя из рабочей папки. "
        "Исполняется локальным клиентом пользователя, а не сервером: вызов паркует диалог "
        "до ответа клиента. Возвращает содержимое с номерами строк."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalReadArgs,
    effects=["read"],
)


local_write = sandbox_tool(
    name="local_write",
    description=(
        "Записывает файл на компьютере пользователя в рабочей папке (создаёт или перезаписывает). "
        "Пользователь подтверждает запись по diff-превью в своём клиенте."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalWriteArgs,
    confirmation_floor="preview",
    effects=["create", "update"],
)


local_edit = sandbox_tool(
    name="local_edit",
    description=(
        "Точечно правит файл на компьютере пользователя: заменяет точный фрагмент search_text на replacement_text. "
        "Пользователь подтверждает правку по diff-превью в своём клиенте."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalEditArgs,
    confirmation_floor="preview",
    effects=["update"],
)


local_glob = sandbox_tool(
    name="local_glob",
    description=(
        "Ищет файлы по glob-шаблону на компьютере пользователя в рабочей папке "
        "(с учётом .gitignore). Возвращает отсортированный список относительных путей."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalGlobArgs,
    effects=["read"],
)


local_grep = sandbox_tool(
    name="local_grep",
    description=(
        "Ищет совпадения по регулярному выражению в файлах рабочей папки пользователя "
        "(движок ripgrep внутри клиента, учитывает .gitignore)."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalGrepArgs,
    effects=["read"],
)


local_shell = sandbox_tool(
    name="local_shell",
    description=(
        "Выполняет команду системного shell на компьютере пользователя в рабочей папке. "
        "На macOS и Linux используется /bin/sh с отдельной временной папкой. "
        "На Windows PowerShell требует разового согласия и не изолирует файлы. "
        "Чтение и сеть могут выходить за пределы проекта. Вывод команды передаётся на платформу."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalShellArgs,
    confirmation_floor="approval",
    effects=["code_execute"],
)


local_upload_file = sandbox_tool(
    name="local_upload_file",
    description=(
        "Поднимает локальный бинарный файл (PDF, XLSX, DOCX, изображение, аудио) с компьютера "
        "пользователя в файловое хранилище платформы и добавляет его в файлы сессии. "
        "После загрузки файл доступен серверным инструментам read_file, vision и таблицам."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalUploadFileArgs,
    confirmation_floor="preview",
    effects=["create"],
)


local_list_dir = sandbox_tool(
    name="local_list_dir",
    description=(
        "Показывает дерево директории на компьютере пользователя с размерами файлов. "
        "Шумовые каталоги (.git, node_modules, target) пропускаются."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalListDirArgs,
    effects=["read"],
)


local_move = sandbox_tool(
    name="local_move",
    description=(
        "Перемещает или переименовывает файл/директорию на компьютере пользователя. "
        "Целевой путь не должен существовать."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalMoveArgs,
    confirmation_floor="preview",
    effects=["update"],
)


local_delete = sandbox_tool(
    name="local_delete",
    description=(
        "Перемещает файл или папку в системную корзину. Если корзина недоступна, операция завершается ошибкой. "
        "Всегда требует явного подтверждения пользователя в клиенте."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalDeleteArgs,
    confirmation_floor="approval",
    effects=["delete"],
)


local_mkdir = sandbox_tool(
    name="local_mkdir",
    description="Создаёт директорию (включая родителей) на компьютере пользователя в рабочей папке.",
    tags=[WORKSPACE_TAG],
    parameters_model=LocalMkdirArgs,
    confirmation_floor="preview",
    effects=["create"],
)


local_download_file = sandbox_tool(
    name="local_download_file",
    description=(
        "Скачивает файл платформы (file_id из файлов сессии) на компьютер пользователя "
        "в рабочую папку. Обратная операция к local_upload_file."
    ),
    tags=[WORKSPACE_TAG],
    parameters_model=LocalDownloadFileArgs,
    confirmation_floor="preview",
    effects=["create"],
)

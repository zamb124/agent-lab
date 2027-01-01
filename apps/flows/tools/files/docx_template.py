"""
Tool: заполнение DOCX-шаблона (поиск file_info как у read_file).
Исполнение — capability files.fill_docx_template в sandbox.
"""

from __future__ import annotations

from typing import ClassVar

from pydantic import ConfigDict, Field

from apps.flows.src.state.state_utils import find_file, normalize_file_lookup_name
from apps.flows.src.tools.sandbox_tool import sandbox_tool
from core.files.file_ref import FileRef
from core.files.operations import TemplateValues
from core.files.writer.exceptions import FileWriteError
from core.types import JsonObject

_FILL_DOCX_DESCRIPTION = """
Заполняет шаблон Word (.docx) с плейсхолдерами Jinja2 (docxtpl: {{ var }}, вложенные {{ a.b }}, {% if %}…{% else %}…{% endif %}, {% for x in items %}…{% endfor %}, фильтры {{ name|upper }} и т.д.).

Образец шаблона со всеми конструкциями в открытом виде (скачайте, откройте в Word — в тексте видны все теги):
- Относительный путь от корня сервиса flows (с тем же origin, что у пользователя): `/static/examples/docx_templater_reference.docx`
- Полный `https?://...` — только если известен публичный origin (конфиг `server.flows_service_url` / прокси); в ответах пользователю отдавай результат инструмента: поле `url` (путь вида `/{segment}/api/v1/files/download/{file_id}`) без выдуманного `localhost`.
- В репозитории платформы: apps/flows/static/examples/docx_templater_reference.docx
Внутри файла есть готовая строка JSON для variables (раздел «Пример variables») и пояснение про strict.

Рабочий шаблон для вызова tool — одна запись из state.files (как у read_file): загрузите свой .docx во вложение или прикрепите к ноде.

Параметры:
- row_key — стабильный ключ строки. Для серии используй один вызов на строку и тот же ключ при повторе этой строки.
- variables (объект): данные для подстановки. Строки, числа, bool, null, вложенные объекты и массивы;
  даты как строки в ISO.
- output_original_name: имя результата с расширением .docx (обязательно).
  Ключ должен быть СТРОГО `output_original_name` (snake_case, через `_`, без пробелов).
- file_name: имя шаблона как в state.files[].original_name (как у read_file); если не указано — последний файл .docx в state.files.
- strict: если true — в variables должны быть ровно все переменные верхнего уровня из шаблона, без лишних ключей.

Ожидается JSON-объект аргументов только с ключами:
`variables`, `output_original_name`, `file_name`, `strict`.
Передача любых других ключей недопустима.

Успех: success=true, file_id, url, original_name, content_type, file_size, checksum (если есть), is_public.
Ошибка: success=false, error (текст), при сбое шаблона также code из платформы.
""".strip()


class FillDocxTemplateArgs(TemplateValues):
    model_config: ClassVar[ConfigDict] = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "variables": {"full_name": "Иванов Иван Иванович"},
                    "output_original_name": "Договор_стажировки.docx",
                    "file_name": "internship_contract_ru.docx",
                    "strict": False,
                }
            ]
        },
    )

    file_name: str | None = Field(
        None,
        description="Имя шаблона в state.files; не указано — последний .docx из вложений.",
    )


def _bind_template(arguments: JsonObject, files: list[FileRef]) -> JsonObject:
    args = FillDocxTemplateArgs.model_validate(arguments)
    file_name = args.file_name
    output_original_name = args.output_original_name

    if not output_original_name.lower().endswith(".docx"):
        raise FileWriteError(
            f"output_original_name must end with .docx, got: {output_original_name!r}"
        )

    if not files:
        if file_name:
            raise ValueError(
                f"state.files is empty: attachment {file_name!r} is unavailable. "
                + "The user must first attach a .docx to the channel message."
            )
        raise ValueError(
            "state.files is empty: attach a .docx template to the message, then call fill_docx_template."
        )

    normalized_file_name = normalize_file_lookup_name(file_name)
    if normalized_file_name:
        finfo = find_file(files, normalized_file_name)
    else:
        finfo = next((ref for ref in reversed(files) if ref.original_name.lower().endswith(".docx")), None)

    if finfo is None:
        raise ValueError(
            f"File not found. Available: {[file_ref.original_name for file_ref in files]}"
        )

    if not finfo.original_name.lower().endswith(".docx"):
        raise ValueError(f"Template must be .docx, got: {finfo.original_name!r}")

    file_id = finfo.file_id
    if file_id is None or not file_id.strip():
        raise ValueError(
            f"File {finfo.original_name!r} has no file_id; "
            + "fill_docx_template requires persisted FileRef"
        )

    _ = arguments.pop("file_name")
    arguments["file_id"] = file_id.strip()
    arguments["expected_checksum"] = finfo.checksum
    return arguments


fill_docx_template = sandbox_tool(
    bind_files=_bind_template,
    timeout_seconds=None,
    name="fill_docx_template",
    description=_FILL_DOCX_DESCRIPTION,
    tags=["files"],
    parameters_model=FillDocxTemplateArgs,
    effects=["create"],
    confirmation_floor="preview",
)


__all__ = ["fill_docx_template"]

"""Контракты визуализаций для редактора и SDK."""

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from apps.flows.src.state.state_utils import find_file
from apps.flows.src.tools.sandbox_tool import sandbox_tool
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS
from core.files.file_ref import FileRef
from core.types import JsonObject
from core.viz.models import VizEngine, VizKind, resolve_viz_engine


class CreateVizArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: VizKind = Field(..., description="chart|flowchart|gantt|sequence|timeline")
    title: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Заголовок визуализации; показывается в viewer и используется для имени файла.",
    )
    engine: VizEngine | None = Field(
        None,
        description="echarts|mermaid; если не задан — выбирается по kind",
    )
    source: str | None = Field(
        None,
        min_length=1, description="Mermaid DSL (flowchart/sequence/gantt). Для engine=mermaid.",
    )
    option: JsonObject | None = Field(
        None,
        description="ECharts option object. Для engine=echarts.",
    )
    spec: JsonObject | None = Field(
        None,
        description="Полный spec: mermaid {source} или echarts {option}. Альтернатива source/option.",
    )
    original_name: str | None = Field(
        None,
        description="Имя файла с .viz; если не задано — из title.",
    )

    @model_validator(mode="after")
    def _require_payload(self) -> "CreateVizArgs":
        if self.spec is None and self.source is None and self.option is None:
            raise ValueError("spec, source or option is required")
        self.engine = resolve_viz_engine(self.kind, self.engine)
        return self


class UpdateVizArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_id: str = Field(
        ..., min_length=1, description="file_id существующего .viz файла из state.files"
    )
    title: str | None = Field(
        None,
        min_length=1,
        max_length=500,
        description="Новый заголовок; если не задан — сохраняется текущий",
    )
    source: str | None = Field(None, min_length=1, description="Новый Mermaid DSL; перезаписывает spec.source")
    option: JsonObject | None = Field(
        None, description="Новый ECharts option object; перезаписывает spec.option"
    )
    spec: JsonObject | None = Field(
        None,
        description="Полная замена spec документа; приоритет над source/option",
    )

    @model_validator(mode="after")
    def _require_patch(self) -> "UpdateVizArgs":
        if self.title is None and self.source is None and self.option is None and self.spec is None:
            raise ValueError("at least one patch is required: title/source/option/spec")
        return self


class ExportVizArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_id: str = Field(..., min_length=1, description="file_id .viz файла для экспорта")
    format: Literal["svg", "json"] = Field(
        "svg",
        description="svg — экспорт с заголовком/содержимым; json — копия .viz JSON",
    )


class VizOpenFileArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_id: str | None = Field(
        None,
        description="file_id .viz файла из state.files; приоритет над file_name",
    )
    file_name: str | None = Field(
        None,
        description="original_name .viz файла; используется, если file_id неизвестен",
    )

    @model_validator(mode="after")
    def _require_ref(self) -> "VizOpenFileArgs":
        if not self.file_id and not self.file_name:
            raise ValueError("file_id or file_name is required")
        return self


def _bind_viz(arguments: JsonObject, files: list[FileRef]) -> JsonObject:
    file_id = arguments.get("file_id")
    name = arguments.get("file_name")
    if isinstance(file_id, str) and file_id:
        item = next((ref for ref in files if ref.file_id == file_id), None)
    elif isinstance(name, str) and name:
        item = find_file(files, name)
    else:
        raise ValueError("A file reference is required")
    if item is None or not item.file_id:
        raise ValueError(f"File not found. Available: {[ref.original_name for ref in files]}")
    return {**arguments, "file_id": item.file_id}


create_viz = sandbox_tool(
    name="create_viz",
    description=(
        "Создаёт visualization файл .viz (FileRecord) и возвращает files[] + blocks[type=viz] "
        "для inline preview в чате и открытия через Documents viewer (handler=viz). "
        "flowchart/sequence/gantt → Mermaid source; chart/timeline → ECharts option."
    ),
    tags=["viz"],
    parameters_model=CreateVizArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
    timeout_seconds=None,
    present_files=True,
    effects=["create"],
    confirmation_floor="preview",
)


update_viz = sandbox_tool(
    name="update_viz",
    description=(
        "Обновляет .viz: читает существующий file_id, патчит title/spec, создаёт новую версию FileRecord "
        "и обновляет state.files[]. Возвращает files[] + blocks[type=viz]."
    ),
    tags=["viz"],
    parameters_model=UpdateVizArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
    timeout_seconds=None,
    bind_files=_bind_viz,
    present_files=True,
    effects=["update"],
    confirmation_floor="preview",
)


export_viz = sandbox_tool(
    name="export_viz",
    description=(
        "Экспортирует .viz в SVG (с заголовком и содержимым) или JSON-копию. "
        "PNG интерактивного графика — через Export в Documents viewer (ECharts canvas)."
    ),
    tags=["viz"],
    parameters_model=ExportVizArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
    timeout_seconds=None,
    present_files=True,
    effects=["create"],
    confirmation_floor="preview",
)


viz_open_file = sandbox_tool(
    name="viz_open_file",
    description=(
        "Подтверждает, что .viz файл из state.files готов к открытию в Documents viewer "
        "(openFile → handler=viz). Возвращает file + blocks[type=viz] для chat panel."
    ),
    tags=["viz"],
    parameters_model=VizOpenFileArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
    timeout_seconds=None,
    bind_files=_bind_viz,
    effects=["read"],
)

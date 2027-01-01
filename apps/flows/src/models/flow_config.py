"""
Модель FlowConfig - конфигурация flow.

Flow = граф:
- nodes: ноды (llm_node, function, flow)
- edges: связи между нодами с условиями
- entry: точка входа

Zero-Guess Architecture:
- Использует StrictBaseModel (extra='forbid')
- Использует MergeMode Enum вместо класса
- Явные типы для всех полей
"""

from __future__ import annotations

from asyncio import CancelledError
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from enum import Enum
from typing import Annotated, ClassVar, Literal, Self, override
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index, Query, atomic, execute_raw
from pydantic import ConfigDict, Field, field_validator, model_validator

from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.models.assistant_publication import AssistantPublication
from apps.flows.src.models.execution_limits import get_flow_execution_wall_time_cap_seconds
from apps.flows.src.models.node_config import GraphNodeConfig
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.models.urn import extract_resource_id
from core.capabilities.models import CapabilityLanguage, ProgramSource
from core.context.context import get_context, require_active_company
from core.errors.boundary import PlatformConflictError
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.flow_speech_settings import FlowSpeechSettings
from core.models.platform_model import CompanyScopedModel, instant_field
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object
from core.ui_document.document import FlowUIDocument
from core.utils.time import utcnow
from core.variables.models import VariableEntry, normalize_variables_map_as

from .enums import MergeMode
from .resource import ResourceReference
from .trigger_config import TriggerConfig

logger = get_logger(__name__)

_PAGE = 1000

# Поля-бухгалтерия версии: не являются содержимым flow и не делают запись новой версией
_VERSION_BOOKKEEPING_FIELDS: set[str] = {
    "version",
    "flow_row_id",
    "is_current",
    "company_id",
    "created_at",
    "updated_at",
}

class FlowType(str, Enum):
    """Тип flow"""
    LOCAL = "local"
    EXTERNAL = "external"


class ExternalAgentStatus(str, Enum):
    """Статус внешнего агента"""
    ACTIVE = "active"
    INACTIVE = "inactive"
    UNHEALTHY = "unhealthy"


class FlowVariableConfig(VariableEntry):
    """
    Конфигурация переменной flow с метаданными.

    Контракт значения {value, secret} симметричен company-уровню
    (`core.variables.models.PlatformVariable`). При выполнении flow
    переменная по тому же ключу перекрывает company-переменную.
    """

    public: bool = Field(
        default=False,
        description="Expose this variable metadata/value reference in the A2A agent card",
    )


def normalize_flow_variables_map(
    raw: Mapping[str, JsonValue | FlowVariableConfig],
) -> dict[str, FlowVariableConfig]:
    """Нормализует scalar/wrapped JSON в dict[str, FlowVariableConfig]."""
    return normalize_variables_map_as(raw, FlowVariableConfig)


def normalize_flow_variables_payload(
    data: JsonValue,
) -> JsonValue | dict[str, JsonValue | dict[str, FlowVariableConfig]]:
    """Нормализует scalar JSON variables в строгий FlowVariableConfig payload."""
    if not isinstance(data, dict):
        return data
    variables = data.get("variables")
    if not isinstance(variables, dict):
        return data
    payload: dict[str, JsonValue | dict[str, FlowVariableConfig]] = dict(data)
    payload["variables"] = normalize_flow_variables_map(variables)
    return payload


EdgeConditionOperator = Literal["==", "!=", ">", "<", ">=", "<=", "in"]


class SimpleEdgeCondition(StrictBaseModel):
    """Типизированное условие перехода по значению из ExecutionState."""

    type: Literal["simple"] = "simple"
    variable: str = Field(..., min_length=1, description="Путь в ExecutionState")
    operator: EdgeConditionOperator = Field(..., description="Оператор сравнения")
    value: JsonValue = Field(..., description="JSON-значение для сравнения")


class CodeEdgeCondition(StrictBaseModel):
    """Типизированное условие перехода через durable code activity."""

    type: Literal["code"] = "code"
    program_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    language: CapabilityLanguage = Field(..., description="Язык code-condition")
    code: ProgramSource = Field(..., min_length=1, pattern=r"\S", description="Исходный код condition activity")
    entrypoint: str | None = Field(default=None, min_length=1, description="Entry point функции")


EdgeCondition = Annotated[SimpleEdgeCondition | CodeEdgeCondition, Field(discriminator="type")]


class Edge(StrictBaseModel):
    """
    Связь между нодами.

    condition - типизированный объект для проверки (опционально).
    Если condition не указан - безусловный переход.

    Допустимые форматы condition:
      - `{"type": "simple", "variable": str, "operator": str, "value": Any}`;
      - `{"type": "code", "language": "python|javascript|typescript|go|csharp", "code": str}`.

    from_port — именованный out-порт исходной ноды (UI + валидация).
    Для reflection порт совпадает с validation.exit_id, condition проверяется дополнительно.
    """

    from_node: str = Field(..., description="ID исходной ноды")
    to_node: str | None = Field(..., description="ID целевой ноды (null = конец)")
    condition: EdgeCondition | None = Field(
        default=None,
        description="Условие перехода: simple ({type, variable, operator, value}) или code ({type, language, code}).",
    )
    from_port: str | None = Field(
        default=None,
        min_length=1,
        description="Именованный out-порт исходной ноды (reflection: approved|blocked)",
    )
    contributes_to_join: bool = Field(
        default=True,
        description=(
            "При incoming_policy=all у целевой ноды: ребро участвует в AND; false = переход без ожидания остальных входов"
        ),
    )

    model_config: ClassVar[ConfigDict] = ConfigDict(populate_by_name=True)


class BranchConfig(StrictBaseModel):
    """
    Конфигурация ветки графа (варианта flow) внутри одного flow_id.

    Ветка имеет ту же структуру, что и базовый граф: entry, nodes, edges, variables.
    Для каждого поля можно указать режим применения через *_mode.
    Если branches не указаны в FlowConfig, автоматически создаётся default-ветка.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(use_enum_values=False, str_strip_whitespace=False)

    name: str = Field(..., description="Название ветки")
    description: str = Field(default="", description="Описание ветки")
    tags: list[str] = Field(default_factory=list, description="Теги ветки")
    permission: list[str] = Field(
        default_factory=list,
        description=(
            "Группы с доступом к ветке. Пустой список = наследование viewer от flow"
        ),
    )

    # Точка входа (всегда replace если указана)
    entry: str | None = Field(default=None, description="Точка входа")

    # Ноды
    nodes: dict[str, JsonObject] | None = Field(default=None, description="Ноды ветки")
    nodes_mode: MergeMode = Field(
        default=MergeMode.REPLACE, description="Режим применения nodes: 'merge' или 'replace'"
    )

    # Связи между нодами
    edges: list[Edge] | None = Field(default=None, description="Связи между нодами")
    edges_mode: MergeMode = Field(
        default=MergeMode.REPLACE, description="Режим применения edges: 'merge' или 'replace'"
    )

    # Переменные
    variables: dict[str, FlowVariableConfig] = Field(
        default_factory=dict, description="Переменные ветки с метаданными"
    )
    variables_mode: MergeMode = Field(
        default=MergeMode.MERGE, description="Режим применения variables: 'merge' или 'replace'"
    )

    # Ресурсы skill
    resources: dict[str, ResourceReference] = Field(
        default_factory=dict,
        description="Ресурсы ветки (мержатся с flow-level)",
    )
    resources_mode: MergeMode = Field(
        default=MergeMode.MERGE,
        description="Режим применения resources: 'merge' или 'replace'"
    )

    speech: FlowSpeechSettings | None = Field(
        default=None,
        description="Переопределение профиля речи для ветки (мержится поверх flow.speech)",
    )

    interface: FlowUIDocument | None = Field(
        default=None,
        description="Интерфейс ветки; None — интерфейс flow",
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_variables(
        cls, data: JsonValue
    ) -> JsonValue | dict[str, JsonValue | dict[str, FlowVariableConfig]]:
        """Нормализует variables: простые значения -> FlowVariableConfig."""
        return normalize_flow_variables_payload(data)


class FlowEmployeeConfig(StrictBaseModel):
    """Конфигурация flow как сотрудника платформы (runtime-identity).

    Включённый режим делает flow полноценным ``User`` компании: он действует от
    собственного имени во всех сервисах (RBAC, ACL, sync, worktracker, биллинг),
    и платформа диспатчит ему работу так же, как человеку. У каждого сотрудника
    обязателен куратор-человек (``curator_user_ids``) — нет AI-сотрудника без
    ответственного.
    """

    enabled: bool = Field(
        default=False,
        description="Активировать runtime-identity: flow становится сотрудником компании",
    )
    roles: list[str] = Field(
        default_factory=list,
        description="Роли сотрудника в компании (RBAC). Задаются явно, без дефолта-угадывания",
    )
    curator_user_ids: list[str] = Field(
        default_factory=list,
        description="user_id кураторов-людей. Обязателен минимум один при enabled=True",
    )
    display_name: str | None = Field(
        default=None,
        description="Отображаемое имя сотрудника. None = FlowConfig.name",
    )
    avatar_url: str | None = Field(
        default=None,
        description="URL аватара сотрудника для team UI и user-chip",
    )

    @model_validator(mode="after")
    def _validate_enabled_invariants(self) -> "FlowEmployeeConfig":
        if not self.enabled:
            return self
        clean_roles = [role.strip() for role in self.roles if role.strip()]
        if not clean_roles:
            raise ValueError("FlowEmployeeConfig: enabled requires a non-empty roles")
        clean_curators = [uid.strip() for uid in self.curator_user_ids if uid.strip()]
        if not clean_curators:
            raise ValueError(
                "FlowEmployeeConfig: enabled requires at least one curator_user_ids"
            )
        return self


class FlowToolPickerItem(StrictBaseModel):
    """
    Lightweight projection для tool picker: только поля списка без валидации
    полного FlowConfig / Flow UI document.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")

    flow_id: str
    name: str
    description: str = ""
    tags: list[str] = Field(default_factory=list)


class FlowListIndexItem(StrictBaseModel):
    """Проекция списка flows: id и type без полного FlowConfig / Flow UI."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")

    flow_id: str
    flow_type: FlowType


def _require_canonical_graph_nodes(
    nodes: Mapping[str, JsonValue] | None,
    label: str,
    *,
    fragments: bool = False,
) -> None:
    """Граница персистенции графа: каждая нода обязана соответствовать GraphNodeConfig.

    Хранилище нод — JSONB, поэтому строгая схема проверяется здесь, в единственной
    точке записи версий flow: неканоничная нода не может быть сохранена ни через
    какой путь записи. Ошибка валидации включает id ноды.

    Ветки хранят ноды-фрагменты — частичные переопределения над базовым графом;
    для них обязателен канон ключей (ни одного неизвестного поля), а нода,
    несущая node_type, валидируется как полная. Слитый граф ветки валидирует
    операция записи после merge.
    """
    if nodes is None:
        return
    schema_keys = frozenset(GraphNodeConfig.model_fields.keys())
    for node_id, node in nodes.items():
        if not isinstance(node, dict):
            raise ValueError(f"{label}.{node_id}: node must be an object")
        if fragments and "node_type" not in node:
            unknown = sorted(key for key in node.keys() if key not in schema_keys)
            if unknown:
                raise ValueError(
                    f"{label}.{node_id}: unknown node keys {unknown}; use canonical GraphNodeConfig field names"
                )
            continue
        try:
            _ = GraphNodeConfig.model_validate(node)
        except ValueError as exc:
            raise ValueError(f"{label}.{node_id}: node must match GraphNodeConfig schema: {exc}") from exc


class FlowConfig(CompanyScopedModel):
    """Конфигурация flow. Текущая версия и история — строки таблицы ``flows``."""

    __database_alias__: ClassVar[str | None] = "flows"

    class Meta:
        is_table: bool = True
        table_name: str = "flows"
        indexes: list[Index] = [
            Index(["company_id", "flow_id"], unique=True, where="is_current = true"),
        ]

    flow_id: str = DbField(description="Уникальный идентификатор flow")
    name: str = DbField(description="Название flow")
    company_id: str = DbField(default="", db_index=True)
    flow_row_id: str = DbField(default="", db_pk=True, db_type="TEXT")
    is_current: bool = DbField(default=False, db_index=True)
    flow_type: FlowType = Field(default=FlowType.LOCAL, description="Тип flow (local/external)")

    @field_validator("flow_id", mode="before")
    @classmethod
    def validate_flow_id(cls, v: str) -> str:
        """Принимает URN или plain ID, извлекает ID."""
        return extract_resource_id(v)

    description: str = DbField(default="", db_type="TEXT", description="Описание flow")

    @field_validator("description", mode="before")
    @classmethod
    def validate_description(cls, v: str | None) -> str:
        """Конвертирует None в пустую строку."""
        return v if v is not None else ""

    # LOCAL FLOW ПОЛЯ - обязательны для LOCAL, опциональны для EXTERNAL
    entry: str | None = Field(default=None, description="ID стартовой ноды - ОБЯЗАТЕЛЬНО для LOCAL")
    nodes: dict[str, JsonObject] | None = Field(
        default=None,
        description="Ноды графа - ОБЯЗАТЕЛЬНО для LOCAL"
    )
    edges: list[Edge] = DbField(
        default_factory=list,
        db_type="JSONB",
        description="Связи между нодами",
    )

    # EXTERNAL FLOW ПОЛЯ - обязательны для EXTERNAL, опциональны для LOCAL
    url: str | None = Field(default=None, description="Base URL внешнего flow (A2A) - ОБЯЗАТЕЛЬНО для EXTERNAL")
    headers: dict[str, str] = Field(default_factory=dict, description="HTTP-заголовки к внешнему агенту (A2A)")
    status: ExternalAgentStatus = Field(
        default=ExternalAgentStatus.INACTIVE, description="Статус внешнего flow (A2A)"
    )
    last_health_check: datetime | None = instant_field(
        default=None, description="Время последней проверки здоровья"
    )
    agent_card: JsonObject | None = Field(default=None, description="Кэш agent-card.json")
    permission: list[str] = Field(
        default_factory=list,
        description="Группы с доступом. Пустой список = company-visible (member компании)",
    )

    @field_validator("timeout")
    @classmethod
    def validate_flow_timeout_seconds(cls, v: int | None) -> int | None:
        if v is None:
            return None
        cap = get_flow_execution_wall_time_cap_seconds()
        if v > cap:
            raise ValueError(f"timeout: maximum {cap}s (flow_execution_wall_time_cap_seconds), got {v}")
        return v

    # Опциональные/технические поля
    version: str = Field(default="", description="Версия flow (timestamp)")
    tags: list[str] = Field(default_factory=list, description="Теги для группировки")

    variables: dict[str, FlowVariableConfig] = Field(
        default_factory=dict,
        description="Переменные flow с метаданными. @var:key резолвятся из БД",
    )

    metadata: JsonObject = Field(
        default_factory=dict,
        description=(
            "UI-метаданные flow editor (sticky_notes, layout-подсказки и пр.). "
            "Не влияет на исполнение; обновляется через PATCH /flows/{flow_id}/metadata. "
            "viewBox preference и заметки на канвасе."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_variables(
        cls, data: JsonValue
    ) -> JsonValue | dict[str, JsonValue | dict[str, FlowVariableConfig]]:
        """Нормализует variables: простые значения -> FlowVariableConfig."""
        return normalize_flow_variables_payload(data)

    branches: dict[str, BranchConfig] = Field(
        default_factory=dict,
        description="Ветки flow (варианты графа). Если пусто — автоматически default-ветка",
    )
    channels: dict[str, JsonObject] = Field(
        default_factory=lambda: {"a2a": {}}, description="Каналы"
    )
    store: JsonObject = Field(default_factory=dict, description="Начальные данные")
    timeout: int | None = Field(
        default=None, strict=True, ge=1,
        description="Wall-clock лимит одного run flow (сек), верх снимается с flow_execution_wall_time_cap_seconds; None = default_flow_timeout_seconds",
    )
    max_retries: int = Field(default=0, description="Максимум повторов")
    source: str = Field(default="manual", description="Источник создания")
    created_at: datetime | None = instant_field(default=None)
    updated_at: datetime | None = instant_field(default=None)
    hidden: bool = Field(default=False, description="Скрытый flow (не отображается в UI)")

    depends_on_flow_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Bundle-only (flow.json): flow_id агентов-зависимостей. "
            "При reload-from-bundle и company init ставятся до этого flow."
        ),
    )

    store_card_image_url: str | None = Field(
        default=None,
        description=(
            "URL обложки агента (витрина, публичные embed/лендинг). "
            "В UI задаётся загрузкой файла; при установке из bundle поле материализуется из store_card_image."
        ),
    )

    # Ресурсы flow
    resources: dict[str, ResourceReference] = Field(
        default_factory=dict,
        description="Ресурсы flow, доступные всем нодам"
    )

    speech: FlowSpeechSettings | None = DbField(
        default=None,
        db_type="JSONB",
        description="Профиль речи (STT/TTS/VAD) без секретов; tier ниже explicit SpeechOverride, выше company",
    )

    interface: FlowUIDocument = DbField(
        default_factory=default_chat_document,
        db_type="JSONB",
        description="Design-time интерфейс flow; чат — документ по умолчанию",
    )

    # Триггеры flow — точки входа (telegram, cron, webhook, email)
    triggers: dict[str, TriggerConfig] = Field(
        default_factory=dict,
        description="Триггеры flow {trigger_id: TriggerConfig}"
    )

    employee: FlowEmployeeConfig = DbField(
        default_factory=FlowEmployeeConfig,
        db_type="JSONB",
        description="Конфигурация flow как сотрудника компании (runtime-identity)",
    )

    # Контроль доступа для UI
    public_fields: list[str] | None = Field(
        default=None,
        description="Поля доступные для редактирования в UI. None = все поля доступны"
    )

    @classmethod
    def row_id_for_active_company_and_version(cls, flow_id: str, version: str) -> str:
        """Ключ строки из активной компании, flow_id и version. Нет компании — ValueError. Пустые flow_id или version, либо двоеточие в компании, flow_id или version — ValueError."""
        ctx = get_context()
        if ctx is None or ctx.active_company is None or ctx.active_company.company_id == "":
            raise ValueError("flow_id requires an active company")
        company_id = ctx.active_company.company_id
        if (
            flow_id == ""
            or version == ""
            or ":" in company_id
            or ":" in flow_id
            or ":" in version
        ):
            raise ValueError("flow_id and version are required and must not contain ':'")
        return f"{len(company_id)}:{company_id}:{flow_id}:{version}"

    @model_validator(mode="after")
    def bind_company(self) -> Self:
        ctx = get_context()
        if ctx is None or ctx.active_company is None:
            return self
        company_id = ctx.active_company.company_id
        if company_id == "":
            raise ValueError("company_id is required")
        if self.company_id == "":
            self.company_id = company_id
        elif self.company_id != company_id:
            raise ValueError("company_id does not match the active company")
        if self.version == "":
            return self
        expected = type(self).row_id_for_active_company_and_version(self.flow_id, self.version)
        if self.flow_row_id == "":
            self.flow_row_id = expected
        elif self.flow_row_id != expected:
            raise ValueError("flow_row_id does not match company_id, flow_id and version")
        return self

    @override
    async def pre_save(self, *, is_create: bool, update_fields: set[str] | None = None) -> None:
        expected = type(self).row_id_for_active_company_and_version(self.flow_id, self.version)
        if self.company_id == "" or self.flow_row_id != expected:
            raise ValueError("flow_row_id does not match the active company")
        _ = is_create, update_fields

    @model_validator(mode="after")
    def validate_branch_speech(self) -> Self:
        if self.speech:
            for branch in self.branches.values():
                if branch.speech:
                    _ = self.speech.overlay(branch.speech)
        return self

    def execution_branch(self, branch_id: str) -> BranchConfig | None:
        """Только default может исполняться без переопределений."""
        branch = self.branches.get(branch_id)
        if branch is None and branch_id != "default":
            raise ValueError(f"Unknown branch {branch_id!r} for flow {self.flow_id!r}")
        return branch

    def interface_for_branch(self, branch_id: str) -> FlowUIDocument:
        """Интерфейс ветки, если ветка задала свой; иначе интерфейс flow."""
        branch = self.execution_branch(branch_id)
        if branch is not None and branch.interface is not None:
            return branch.interface
        return self.interface

    @model_validator(mode="after")
    def validate_flow_type_fields(self) -> "FlowConfig":
        """Валидация полей в зависимости от типа flow."""
        if self.flow_type == FlowType.LOCAL:
            if not self.entry:
                raise ValueError("LOCAL flow must have 'entry' field")
            if not self.nodes:
                raise ValueError("LOCAL flow must have 'nodes' field")
        elif self.flow_type == FlowType.EXTERNAL:
            if not self.url:
                raise ValueError("EXTERNAL flow must have 'url' field")
        return self

    @classmethod
    async def current_for_flow(cls, flow_id: str) -> Self | None:
        if flow_id == "":
            raise ValueError("flow_id is required")
        return await cls.objects.filter(flow_id=flow_id, is_current=True).get_or_none()

    @classmethod
    async def current_unscoped(
        cls, flow_id: str
    ) -> tuple[Self, str] | None:
        if flow_id.strip() == "":
            raise ValueError("flow_id is required")
        rows = await execute_raw(
            """
            SELECT row_to_json(flows) AS flow
            FROM flows
            WHERE flow_id = $1 AND is_current = true
            LIMIT 2
            """,
            [flow_id],
            using="flows",
        )
        if len(rows) > 1:
            raise RuntimeError(f"flow_id {flow_id} is current in more than one company")
        if len(rows) == 0:
            return None
        envelope = require_json_object(rows[0], "flow")
        raw_flow = envelope["flow"]
        if isinstance(raw_flow, str):
            payload = parse_json_object(raw_flow, "flow")
        else:
            payload = require_json_object(raw_flow, "flow")
        config = cls.model_validate(payload)
        return (config, config.company_id)

    @classmethod
    async def current_for_company(cls, company_id: str, flow_id: str) -> Self | None:
        if company_id.strip() == "" or flow_id.strip() == "":
            raise ValueError("company_id and flow_id are required")
        rows = await execute_raw(
            """
            SELECT row_to_json(flows) AS flow
            FROM flows
            WHERE company_id = $1 AND flow_id = $2 AND is_current = true
            LIMIT 2
            """,
            [company_id, flow_id],
            using="flows",
        )
        if len(rows) > 1:
            raise RuntimeError(
                f"flow_id {flow_id} is current more than once in company {company_id}"
            )
        if len(rows) == 0:
            return None
        envelope = require_json_object(rows[0], "flow")
        raw_flow = envelope["flow"]
        if isinstance(raw_flow, str):
            payload = parse_json_object(raw_flow, "flow")
        else:
            payload = require_json_object(raw_flow, "flow")
        return cls.model_validate(payload)

    @classmethod
    async def session_interfaces(
        cls, *, company_id: str, flow_id: str, branch_id: str, pinned_version: str | None,
    ) -> list[FlowUIDocument]:
        """Интерфейсы текущей и закреплённой версий для проверки ссылки до входа в компанию."""
        rows = await execute_raw(
            """
            SELECT is_current, version,
                   COALESCE(NULLIF(branches -> $3::text -> 'interface', 'null'::jsonb), interface)::text AS document
              FROM flows
             WHERE company_id = $1 AND flow_id = $2
               AND ($3::text = 'default' OR branches ? $3::text)
               AND (is_current OR version = $4)
            """,
            [company_id, flow_id, branch_id, pinned_version],
            using="flows",
        )
        versions = [require_json_object(row, "session interface") for row in rows]
        if sum(row["is_current"] is True for row in versions) != 1:
            return []
        if pinned_version is not None and not any(row["version"] == pinned_version for row in versions):
            return []
        documents: list[FlowUIDocument] = []
        for row in versions:
            document = row["document"]
            if not isinstance(document, str):
                return []
            documents.append(FlowUIDocument.model_validate_json(document))
        return documents

    @classmethod
    async def list_distinct_current_company_ids_by_company_id_asc(
        cls,
        *,
        limit: int = 10_000,
        offset: int = 0,
    ) -> list[str]:
        """Различные company_id текущих flow, ORDER BY company_id ASC. limit по умолчанию 10000, offset по умолчанию 0."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        rows = await execute_raw(
            """
            SELECT DISTINCT company_id
            FROM flows
            WHERE is_current = true
            ORDER BY company_id
            LIMIT $1 OFFSET $2
            """,
            [limit, offset],
            using="flows",
        )
        identifiers: list[str] = []
        for row in rows:
            payload = require_json_object(row, "company_id")
            company_id = payload["company_id"]
            if not isinstance(company_id, str) or company_id == "":
                raise TypeError("flows.company_id must be a non-empty string")
            identifiers.append(company_id)
        return identifiers

    @classmethod
    async def by_flow_id_and_version(cls, flow_id: str, version: str) -> Self | None:
        if flow_id == "" or version == "":
            raise ValueError("flow_id and version are required")
        return await cls.objects.filter(flow_id=flow_id, version=version).get_or_none()

    @classmethod
    async def list_version_strings_by_version_desc(cls, flow_id: str) -> list[str]:
        """Версии flow, ORDER BY version DESC. Предела нет. Пустой flow_id — ValueError."""
        if flow_id == "":
            raise ValueError("flow_id is required")
        rows = await cls.objects.filter(flow_id=flow_id).order_by("-version").all()
        return [row.version for row in rows]

    def content_signature(self) -> JsonObject:
        """Содержимое flow без полей-бухгалтерии версии — сравнение для дедупликации."""
        return self.model_dump(mode="json", exclude=_VERSION_BOOKKEEPING_FIELDS)


    @classmethod
    @asynccontextmanager
    async def _version_transaction(cls, flow_id: str) -> AsyncGenerator[Self | None]:
        company_id = require_active_company().company_id
        async with atomic(using="flows"):
            _ = await execute_raw(
                "SELECT pg_advisory_xact_lock(hashtextextended($1, 0)) IS NULL AS locked",
                [f"flows:{len(company_id)}:{company_id}:{flow_id}"],
                using="flows",
            )
            yield await cls.current_for_flow(flow_id)

    @classmethod
    async def change_assistant_audience(
        cls, flow_id: str, version: str, *, group_name: str | None,
        expected_id: str | None, issuer_user_id: str,
    ) -> str | None:
        """Serialize consent changes with edits, deletions and rollbacks."""
        async with cls._version_transaction(flow_id) as current:
            if current is None or current.version != version:
                raise PlatformConflictError("Assistant version changed")
            previous = await AssistantPublication.for_flow(flow_id)
            if (previous.publication_id if previous else None) != expected_id:
                raise PlatformConflictError("Assistant audience changed")
            if previous is not None:
                await AssistantPublication.revoke(flow_id)
            if group_name is None:
                return None
            grant = AssistantPublication(
                publication_id=uuid4().hex, company_id=current.company_id, flow_id=flow_id,
                version=version, group_name=group_name, issuer_user_id=issuer_user_id,
                created_at=utcnow(),
            )
            _ = await AssistantPublication.objects.create(instance=grant)
            return grant.publication_id

    @classmethod
    async def create_version(
        cls, entity: Self, *, base_version: str | None = None, allow_audience_revocation: bool = True,
    ) -> bool:
        # Also covers graph writes from imports and API clients outside the editor.
        roots: list[JsonValue] = list((entity.nodes or {}).values())
        for branch in entity.branches.values():
            if branch.nodes:
                roots.extend(branch.nodes.values())
        _ = await ToolReference.embed_selections(roots)
        _require_canonical_graph_nodes(entity.nodes, "nodes")
        for branch_key, branch in entity.branches.items():
            _require_canonical_graph_nodes(branch.nodes, f"branches.{branch_key}.nodes", fragments=True)
        async with cls._version_transaction(entity.flow_id) as previous:
            current = previous.version if previous is not None else ""
            if base_version is not None and base_version != current:
                raise PlatformConflictError(
                    "flow version conflict",
                    error_code="flow_version_conflict",
                    error_params={"base_version": base_version, "current_version": current},
                )
            if previous is not None and previous.content_signature() == entity.content_signature():
                entity.version = previous.version
                entity.is_current = True
                entity.company_id = previous.company_id
                entity.flow_row_id = previous.flow_row_id
                logger.info("flows.repo.unchanged", flow_id=entity.flow_id, version=previous.version)
                return True
            version = utcnow().strftime("%Y%m%d%H%M%S%f")
            now = utcnow()
            entity.version = version
            entity.is_current = True
            entity.company_id = require_active_company().company_id
            entity.flow_row_id = cls.row_id_for_active_company_and_version(entity.flow_id, version)
            if entity.created_at is None:
                entity.created_at = now
            entity.updated_at = now
            if previous is not None:
                if not allow_audience_revocation and await AssistantPublication.for_flow(entity.flow_id) is not None:
                    raise PlatformConflictError("Refresh would revoke an active assistant publication")
                await AssistantPublication.revoke(entity.flow_id)
                previous.is_current = False
                _ = await previous.save(update_fields={"is_current"})
            _ = await cls.objects.create(instance=entity)
            logger.info("flows.repo.saved", flow_id=entity.flow_id, version=version)
            return True

    @classmethod
    def _current_flows(cls) -> Query[Self]:
        return cls.objects.filter(is_current=True).order_by("-created_at", "flow_id")

    @classmethod
    async def found_current_by_flow_ids(cls, flow_ids: list[str]) -> dict[str, Self]:
        """Найденные текущие flow компании по flow_id. Пустой список — {}. Пустой flow_id — ValueError с текстом flow_id is required. Отсутствующие id не входят. Несколько текущих строк одного flow_id: какая осталась, не задано. Порядка нет."""
        if len(flow_ids) == 0:
            return {}
        for flow_id in flow_ids:
            if flow_id == "":
                raise ValueError("flow_id is required")
        rows = await cls.objects.filter(flow_id__in=flow_ids, is_current=True).all()
        return {row.flow_id: row for row in rows}

    @classmethod
    async def list_current_by_created_at_desc(cls, *, limit: int, offset: int = 0) -> list[Self]:
        """Текущие flow, ORDER BY created_at DESC, flow_id. Окно limit и offset. limit < 1 и offset < 0 — ValueError."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        return await cls._current_flows().limit(limit).offset(offset).all()

    @classmethod
    async def list_current_flow_index_by_created_at_desc(cls) -> list[FlowListIndexItem]:
        """Все текущие flow, ORDER BY created_at DESC, flow_id. Читается страницами до конца. Предела у вызывающего нет. Элемент — flow_id и type."""
        items: list[FlowListIndexItem] = []
        offset = 0
        while True:
            rows = await cls._current_flows().limit(_PAGE).offset(offset).all()
            items.extend(
                FlowListIndexItem(flow_id=row.flow_id, flow_type=row.flow_type) for row in rows
            )
            if len(rows) < _PAGE:
                return items
            offset += _PAGE

    @classmethod
    async def list_tool_picker_by_created_at_desc(cls, *, limit: int, offset: int = 0) -> list[FlowToolPickerItem]:
        """Окно элементов picker, ORDER BY created_at DESC, flow_id. Элемент — flow_id, name, description, tags. limit < 1 и offset < 0 — ValueError."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        rows = await cls._current_flows().limit(limit).offset(offset).all()
        return [
            FlowToolPickerItem(
                flow_id=row.flow_id,
                name=row.name,
                description=row.description,
                tags=row.tags,
            )
            for row in rows
        ]

    @classmethod
    async def list_tool_picker_index_by_created_at_desc(cls) -> list[FlowToolPickerItem]:
        """Все элементы picker, ORDER BY created_at DESC, flow_id. Читается страницами до конца. Предела у вызывающего нет. Элемент — flow_id, name, description, tags."""
        items: list[FlowToolPickerItem] = []
        offset = 0
        while True:
            page = await cls.list_tool_picker_by_created_at_desc(limit=_PAGE, offset=offset)
            items.extend(page)
            if len(page) < _PAGE:
                return items
            offset += _PAGE

    @classmethod
    async def delete_by_flow_id(cls, flow_id: str) -> bool:
        if flow_id == "":
            raise ValueError("flow_id is required")
        async with cls._version_transaction(flow_id):
            await AssistantPublication.revoke(flow_id)
            deleted = await cls.objects.filter(flow_id=flow_id).delete()
        if deleted == 0:
            logger.info("flows.repo.delete_missing", flow_id=flow_id)
            return False
        logger.info("flows.repo.deleted", flow_id=flow_id, version_count=deleted)
        return True

    @classmethod
    async def rollback_to_version(cls, flow_id: str, version: str) -> bool:
        async with cls._version_transaction(flow_id) as current:
            snapshot = await cls.by_flow_id_and_version(flow_id, version)
            if snapshot is None:
                return False
            if current is not None:
                if current.version == version:
                    return True
                await AssistantPublication.revoke(flow_id)
                current.is_current = False
                _ = await current.save(update_fields={"is_current"})
            snapshot.is_current = True
            _ = await snapshot.save(update_fields={"is_current"})
        logger.info("flows.repo.rolled_back", flow_id=flow_id, version=version)
        return True

    @classmethod
    @asynccontextmanager
    async def publication(cls, entity: Self, *, previous: Self | None) -> AsyncGenerator[None]:
        """После коммита внешняя синхронизация может отменить только собственную запись."""
        if previous is not None and previous.flow_id != entity.flow_id:
            raise ValueError("flow identity differs from publication base")
        base = previous.version if previous is not None else ""
        _ = await cls.create_version(entity, base_version=base)
        version = entity.version
        try:
            yield
        except (Exception, CancelledError):
            if version != base:
                async with cls._version_transaction(entity.flow_id) as current:
                    if current is not None and current.version == version:
                        await AssistantPublication.revoke(entity.flow_id)
                        _ = await cls.delete_by_id(current.flow_row_id)
                        if previous is not None:
                            previous.is_current = True
                            _ = await previous.save(update_fields={"is_current"})
            raise

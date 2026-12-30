"""Типизированное состояние выполнения агента."""

from __future__ import annotations

from copy import deepcopy
from typing import (
    Annotated,
    ClassVar,
    Literal,
    TypeVar,
    cast,
    get_args,
    overload,
    override,
)

from a2a.types import Message
from pydantic import (
    AfterValidator,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

from apps.flows.src.agent_plan.models import AgentPlan
from apps.flows.src.reflection import ReflectionRecord
from apps.flows.src.state.interrupt import InterruptData
from apps.flows.src.state.mutation_policy import (
    FROZEN_STATE_SNAPSHOT_FIELDS,
    guard_setattr_if_user_code,
    should_skip_field_on_user_returned_state_copy,
)
from apps.flows.src.state.trigger_runtime import TriggerRuntimeSnapshot
from core.a2a.client_tools import ClientToolResultItem
from core.a2a.codec import A2AMessage
from core.ai.requirements import LLMSelection
from core.clients.llm.messages import LLMToolCall
from core.errors import FrozenStateFieldError
from core.files.file_ref import FileRef
from core.models import FlexibleBaseModel, StrictBaseModel
from core.types import JsonObject, JsonValue
from core.ui_document.document import FlowUIBlock
from core.ui_document.protocol import FlowUIAction, FlowUIEvent

ExecutionTaskState = Literal[
    "completed",
    "input-required",
    "canceled",
    "failed",
    "rejected",
    "auth-required",
    "handback",
    "unknown",
]
TERMINAL_TASK_STATES: frozenset[str] = frozenset(get_args(ExecutionTaskState))
ChildWorkflowStatus = Literal["running", "suspended", "completed", "failed"]


class InterruptPathItem(FlexibleBaseModel):
    """Элемент пути прерывания."""

    node_type: str = Field(..., description="Тип: tool, llm_node, flow")
    node_id: str = Field(..., description="ID ноды/tool")
    tool_call: LLMToolCall | None = Field(default=None, description="Данные tool_call")
    child_session_id: str | None = Field(
        default=None,
        description="Durable session_id child workflow для resume FlowNode",
    )
    child_flow_id: str | None = Field(default=None, description="ID child flow")
    child_flow_branch_id: str | None = Field(default=None, description="Branch child flow")
    child_execution_branch_id: str | None = Field(
        default=None,
        description="Durable execution branch id child workflow для resume FlowNode",
    )


class ExecutionExceptionRecord(FlexibleBaseModel):
    """Запись об исключении, обработанном как ответ (режим exception_as_response)."""

    node_id: str = Field(..., description="Нода, в контексте которой произошло исключение")
    source: Literal["node_run", "tool"] = Field(
        ...,
        description="node_run — падение _run_impl; tool — ошибка вызова инструмента в llm_node",
    )
    exception_type: str = Field(..., description="Имя класса исключения (type(exc).__name__)")
    message: str = Field(..., description="Текст исключения")
    tool_name: str | None = Field(default=None, description="Имя tool при source=tool")
    tool_call_id: str | None = Field(default=None, description="ID tool_call при source=tool")


class ChildWorkflowLink(StrictBaseModel):
    """Durable связь родительской ноды с отдельной child workflow-сессией."""

    node_id: str = Field(..., min_length=1)
    child_session_id: str = Field(..., min_length=3)
    child_flow_id: str = Field(..., min_length=1)
    child_flow_branch_id: str = Field(..., min_length=1)
    child_execution_branch_id: str = Field(..., min_length=1)
    parent_session_id: str = Field(..., min_length=3)
    parent_execution_branch_id: str = Field(..., min_length=1)
    parent_node_schedule_sequence: int = Field(..., ge=1)
    status: ChildWorkflowStatus
    handoff: bool = Field(default=False, description="Handoff или обычный child workflow")


class PromptHistoryItem(FlexibleBaseModel):
    """Запись истории изменений системного промпта."""

    prompt_hash: str = Field(..., description="MD5 хеш промпта для сравнения")
    prompt: str = Field(..., description="Рендеренный промпт")
    template: str = Field(..., description="Исходный шаблон")
    variables_used: JsonObject = Field(default_factory=dict, description="Использованные переменные")
    node_id: str = Field(..., description="ID ноды которая сгенерировала промпт")
    timestamp: str = Field(..., description="Время создания ISO")


def _unique_skill_ids(value: list[str]) -> list[str]:
    if len(set(value)) != len(value):
        raise ValueError("duplicate agent_skill_id")
    return value


StateKey = Annotated[str, Field(min_length=1)]
LoadedSkillIds = dict[StateKey, Annotated[list[StateKey], Field(strict=True), AfterValidator(_unique_skill_ids)]]


class NestedStateData(FlexibleBaseModel):
    """Данные вложенного состояния для субагентов."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        validate_assignment=True,
        arbitrary_types_allowed=True,
    )

    messages: list[A2AMessage] = Field(default_factory=list, description="История сообщений субагента")
    loaded_agent_skill_ids: LoadedSkillIds = Field(
        default_factory=dict,
        description="agent_skill_id, загруженные нодами этого вложенного state, в порядке load",
    )

    interrupt_path: list[InterruptPathItem] = Field(
        default_factory=list,
        description="Путь прерывания внутри субагента"
    )
    nested_states: dict[str, NestedStateData] = Field(
        default_factory=dict,
        description="Вложенные состояния суб-субагентов"
    )


ExecutionStateValue = (
    JsonValue
    | ExecutionTaskState
    | list[Message]
    | list[FileRef]
    | list[InterruptPathItem]
    | list[ExecutionExceptionRecord]
    | list[ReflectionRecord]
    | list[PromptHistoryItem]
    | dict[str, TriggerRuntimeSnapshot]
    | dict[str, NestedStateData]
    | dict[str, ChildWorkflowLink]
    | dict[str, bool]
    | dict[str, list[str]]
    | dict[str, list[FlowUIBlock]]
    | dict[str, int]
    | InterruptData
    | AgentPlan
    | FlowUIAction
    | LLMToolCall
    | LLMSelection
)

_GetDefault = TypeVar("_GetDefault", bound=ExecutionStateValue)


class ExecutionState(FlexibleBaseModel):
    """Состояние выполнения агента, общее для планировщика, нод и журнала workflow."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        validate_assignment=True,
        arbitrary_types_allowed=True,
    )

    # ========================================================================
    # Системные поля - обязательные
    # ========================================================================

    task_id: str = Field(..., description="ID задачи A2A")
    context_id: str = Field(..., description="ID контекста A2A")
    user_id: str = Field(..., description="ID актора выполнения (сотрудник-агент или инициатор)")
    initiator_user_id: str | None = Field(
        default=None,
        description=(
            "Кто инициировал запуск: человек/собеседник. Для flow-сотрудника отличается от "
            "user_id (актор). Используется для уведомлений, эскалаций и prompt-переменных собеседника."
        ),
    )
    session_id: str = Field(..., description="ID сессии в формате flow_id:context_id")

    # ========================================================================
    # Снимок конфигурации flow в БД (полный граф не хранится в state)
    # ========================================================================

    flow_config_version: str | None = Field(
        default=None,
        description="Версия FlowConfig в flows_versions; None = при выполнении брать последнюю из flows",
    )
    terminal_task_state: ExecutionTaskState | None = Field(
        default=None,
        description="Финальный A2A TaskState, сохранённый в БД только на terminal boundary.",
    )
    terminal_task_error: str | None = Field(
        default=None,
        description="Текст ошибки для terminal_task_state='failed'/'rejected'/'unknown'.",
    )

    # ========================================================================
    # Системные поля - опциональные
    # ========================================================================

    current_nodes: list[str] = Field(default_factory=list, description="Текущие ноды для выполнения")
    branch_id: str = Field(default="default", description="ID branch")

    _durable_execution_branch_id: str | None = PrivateAttr(default=None)
    _durable_node_schedule_sequence: int | None = PrivateAttr(default=None)
    _durable_superstep_sequence: int | None = PrivateAttr(default=None)
    _durable_edge_execution_branch_id: str | None = PrivateAttr(default=None)
    _durable_edge_evaluation_sequence: int | None = PrivateAttr(default=None)
    _structured_output_result: JsonValue = PrivateAttr(default=None)
    _pending_ui_events: list[FlowUIEvent] = PrivateAttr(default_factory=list)

    @property
    def durable_execution_branch_id(self) -> str | None:
        return self._durable_execution_branch_id

    @property
    def durable_node_schedule_sequence(self) -> int | None:
        return self._durable_node_schedule_sequence

    @property
    def durable_superstep_sequence(self) -> int | None:
        return self._durable_superstep_sequence

    @property
    def durable_edge_execution_branch_id(self) -> str | None:
        return self._durable_edge_execution_branch_id

    @property
    def durable_edge_evaluation_sequence(self) -> int | None:
        return self._durable_edge_evaluation_sequence

    @property
    def structured_output_result(self) -> JsonValue:
        return self._structured_output_result

    def set_structured_output_result(self, value: JsonValue) -> None:
        self._structured_output_result = value

    def clear_structured_output_result(self) -> None:
        self._structured_output_result = None

    def queue_ui_events(self, events: list[FlowUIEvent]) -> None:
        """Render/navigate события ждут ближайшей точки публикации runtime."""
        self._pending_ui_events.extend(events)

    def pending_ui_events(self) -> list[FlowUIEvent]:
        """Копия очереди ui-событий, ещё не опубликованных runtime."""
        return list(self._pending_ui_events)

    def drain_ui_events(self) -> list[FlowUIEvent]:
        drained = list(self._pending_ui_events)
        self._pending_ui_events.clear()
        return drained

    def fork(self, *, child_session: bool = False) -> ExecutionState:
        """Рабочая ветка публикует только собственные события. Новая сессия получает свой курсор."""
        branch = self.model_copy(deep=True)
        branch._pending_ui_events.clear()
        if child_session:
            branch._durable_execution_branch_id = None
            branch._durable_node_schedule_sequence = None
            branch._durable_superstep_sequence = None
            branch._durable_edge_execution_branch_id = None
            branch._durable_edge_evaluation_sequence = None
            branch._structured_output_result = None
        return branch

    def merge_from(self, source: ExecutionState, *, full_trust: bool) -> None:
        """Перенести поля и ожидающие UI-события, сохранив локальный контекст исполнения."""
        if source is self:
            return
        for key in type(self).model_fields:
            if full_trust or not should_skip_field_on_user_returned_state_copy(key):
                self[key] = source[key]
        for key, value in source.json_extra().items():
            if full_trust or not should_skip_field_on_user_returned_state_copy(key):
                self[key] = value
        self.queue_ui_events(source.drain_ui_events())

    def attach_durable_node_context(
        self,
        *,
        execution_branch_id: str | None,
        node_schedule_sequence: int | None,
        superstep_sequence: int | None,
    ) -> None:
        if execution_branch_id is not None:
            self._durable_execution_branch_id = execution_branch_id
        if node_schedule_sequence is not None:
            self._durable_node_schedule_sequence = node_schedule_sequence
        if superstep_sequence is not None:
            self._durable_superstep_sequence = superstep_sequence

    def attach_durable_edge_context(
        self,
        *,
        execution_branch_id: str | None,
        edge_evaluation_sequence: int | None,
    ) -> None:
        if execution_branch_id is not None:
            self._durable_edge_execution_branch_id = execution_branch_id
        if edge_evaluation_sequence is not None:
            self._durable_edge_evaluation_sequence = edge_evaluation_sequence

    @field_validator("session_id")
    @classmethod
    def validate_session_id_format(cls, v: str) -> str:
        """Валидирует что session_id в формате flow_id:context_id."""
        if not v:
            raise ValueError("session_id is required")
        if ":" not in v:
            raise ValueError(
                f"session_id must be in format 'flow_id:context_id', got: '{v}'. "
                + "Session ID must contain ':' to extract flow_id."
            )
        flow_id, context_id = v.split(":", 1)
        if not flow_id:
            raise ValueError(f"flow_id part of session_id is empty: '{v}'")
        if not context_id:
            raise ValueError(f"context_id part of session_id is empty: '{v}'")
        return v

    @property
    def session_flow_id(self) -> str:
        """flow_id из session_id (формат flow_id:context_id)."""
        return self.session_id.split(":", 1)[0]

    @model_validator(mode="after")
    def reject_flow_id_field(self) -> ExecutionState:
        """flow_id не хранится: это префикс session_id. Проекция sandbox его возвращает."""
        extra = self.model_extra
        if extra is None or "flow_id" not in extra:
            return self
        expected = self.session_flow_id
        if not isinstance(extra["flow_id"], str) or extra["flow_id"] != expected:
            raise ValueError(
                f"flow_id {extra['flow_id']!r} does not match session_id prefix {expected!r}"
            )
        del extra["flow_id"]
        return self


    # ========================================================================
    # Данные пользователя
    # ========================================================================

    content: str | None = Field(default=None, description="Входное сообщение")
    response: str | None = Field(default=None, description="Ответ агента")
    document_processing: JsonObject | None = Field(default=None, description="Результат разбиения документа в текущей задаче")
    result: JsonValue = Field(
        default=None,
        description="Произвольный результат ноды или tool (CodeNode, inline execute)",
    )
    validation: JsonObject | None = Field(
        default=None,
        description="Данные валидации ноды (условия рёбер вида validation.valid == true)",
    )
    messages: list[A2AMessage] = Field(default_factory=list, description="История сообщений")
    user_groups: list[str] = Field(default_factory=list, description="Группы пользователя")

    # ========================================================================
    # Переменные и данные
    # ========================================================================

    variables: JsonObject = Field(default_factory=dict, description="Резолвнутые переменные")
    triggers: dict[StateKey, TriggerRuntimeSnapshot] = Field(
        default_factory=dict,
        description="Снимок по trigger_id: { payload, context } — не смешивать с variables",
    )
    files: list[FileRef] = Field(default_factory=list, description="Прикреплённые файлы")

    # ========================================================================
    # Прерывание (ask_user)
    # ========================================================================

    interrupt: InterruptData | None = Field(default=None, description="Данные прерывания")
    remote_wait: JsonObject | None = Field(
        default=None,
        description=(
            "Flow припаркован на A2A remote-вызове "
            "({node_id, activity_id, a2a_task_id, base_url}): durable activity "
            "`started`, run завершён без терминала; continuation возобновляет."
        ),
    )
    interrupt_path: list[InterruptPathItem] = Field(
        default_factory=list,
        description="Путь к месту прерывания"
    )
    hitl_handoff_correlation_id: str | None = Field(
        default=None,
        description=(
            "При resume после operator handoff: correlation_id задачи до сброса interrupt, "
            "чтобы hitl_node один раз завершилась и граф пошёл дальше по рёбрам"
        ),
    )
    hitl_streamed_closing_text: str | None = Field(
        default=None,
        description=(
            "Текст closing operator reply, уже отправленный в Redis как operator_reply. "
            "Если final_response совпадает — emit_complete не дублирует его в UI completed."
        ),
    )

    @override
    def __setattr__(self, name: str, value: ExecutionStateValue) -> None:
        guard_setattr_if_user_code(name)
        super().__setattr__(name, value)

    # ========================================================================
    # История выполнения
    # ========================================================================

    node_history: dict[str, JsonObject] = Field(
        default_factory=dict,
        description=(
            "История вызовов нод за последний проход Flow.run: {node_id: {type, calls: [...]}}. "
            "Сбрасывается в начале каждого Flow.run; лимит повторных заходов в code-ноду считается только в этом проходе."
        ),
    )
    tool_results: JsonObject = Field(
        default_factory=dict,
        description="Результаты выполнения tools {tool_id: result}"
    )
    execution_exceptions: list[ExecutionExceptionRecord] = Field(
        default_factory=list,
        description="Реестр исключений, обработанных как ответ (exception_as_response на ноде)",
    )
    nested_states: dict[str, NestedStateData] = Field(
        default_factory=dict,
        description="Состояния вложенных субагентов"
    )
    child_workflows: dict[StateKey, ChildWorkflowLink] = Field(
        default_factory=dict,
        description=(
            "Durable child workflow links по node_id; хранит session_id child flow "
            "для resume без snapshot-копии child state в родителе."
        ),
    )
    handoff_parent_session_id: str | None = Field(
        default=None,
        description="ID родительской сессии у дочернего flow при handoff — чтобы знать куда handback'ить",
    )
    handoff_depth: int = Field(
        default=0,
        ge=0,
        description="Глубина цепочки handoff (для отладки и лимитов)",
    )
    handoff_trace_id: str | None = Field(
        default=None,
        min_length=1,
        description="OTEL trace_id цепочки handoff parent↔child для observability",
    )
    handback_return_variables: JsonObject = Field(
        default_factory=dict,
        description="Переменные, явно возвращаемые родителю через handback_to_parent",
    )
    # ========================================================================
    # Reasoning (рассуждение tool)
    # ========================================================================

    reasoning_history: list[JsonObject] = Field(
        default_factory=list,
        description="История рассуждений агента"
    )
    reflection_history: list[ReflectionRecord] = Field(
        default_factory=list,
        description="Typed reflection/test-time compute gate history",
    )
    pending_reasoning: JsonObject | None = Field(
        default=None,
        description="Текущее pending рассуждение"
    )
    agent_plan: AgentPlan | None = Field(
        default=None,
        description="Активный AgentPlan (flat checklist); перетирается agent_plan_write",
    )
    loaded_agent_skill_ids: LoadedSkillIds = Field(
        default_factory=dict,
        description="agent_skill_id, загруженные каждой llm_node этой сессии, в порядке load",
    )

    # ========================================================================
    # Точки перелома (отладка)
    # ========================================================================

    breakpoints: dict[str, bool] = Field(
        default_factory=dict,
        description="Активные breakpoints для нод (node_id -> enabled)"
    )
    breakpoint_hit: str | None = Field(
        default=None,
        description="ID ноды, на которой сработал breakpoint"
    )
    breakpoint_state: JsonObject | None = Field(
        default=None,
        description="Projection snapshot на момент срабатывания breakpoint"
    )

    # ========================================================================
    # Запланированные задачи
    # ========================================================================

    scheduled_tasks: list[JsonObject] = Field(
        default_factory=list,
        description="Scheduled tasks созданные в текущей сессии"
    )

    join_arrived_preds: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "AND-join (incoming_policy=all): target_node_id -> предки, уже пришедшие в текущем цикле ожидания"
        ),
    )

    flow_deadline_monotonic: float | None = Field(
        default=None,
        description=(
            "Дедлайн одного вызова run flow: time.monotonic() <= flow_deadline_monotonic; "
            "None — wall-clock лимит не задан для этой сессии"
        ),
    )
    flow_timeout_effective_seconds: int | None = Field(
        default=None,
        description="Секунд wall-clock, заданных на этот run (для ошибок и отладки)",
    )

    # ========================================================================
    # История системных промптов
    # ========================================================================

    prompt_history: list[PromptHistoryItem] = Field(
        default_factory=list,
        description="История изменений системного промпта"
    )
    ui_action: FlowUIAction | None = Field(
        default=None,
        description="Событие текущего хода от интерактивного блока интерфейса",
    )
    client_tool_results: list[ClientToolResultItem] | None = Field(
        default=None,
        description="Результаты локальных инструментов текущего хода от клиентского моста (transient input)",
    )
    turn_input_message_id: str | None = Field(
        default=None,
        description=(
            "message_id входящего Message хода (ingress): runtime-копия user-сообщения "
            "в state.messages несёт тот же id, публичную историю Task пишет только канал"
        ),
    )
    client_tools_close_reason: str | None = Field(
        default=None,
        description=(
            "Причина синтетического закрытия волны client tools хода "
            "(None — результаты клиента или текстовый перехват; 'deadline' — sweeper дедлайна)"
        ),
    )
    llm_selection: LLMSelection | None = Field(
        default=None,
        description="Модель, выбранная пользователем в чате на этот ход (metadata.llm_selection)",
    )
    device_name: str | None = Field(
        default=None,
        min_length=1,
        description="Клиент сессии, который сам исполняет local_* этого хода (metadata.device_name)",
    )
    workspace_revision: str | None = Field(default=None, min_length=1, max_length=36)
    client_tool_names: list[str] = Field(
        default_factory=list,
        description="Имена client tools, которые клиент этого хода исполняет сам (metadata.client_tools); пусто — поверхность не заявлена",
    )
    ui_slots: dict[str, list[FlowUIBlock]] = Field(
        default_factory=dict,
        description="Блоки, отрендеренные агентом, по целям рендера (slot_id)",
    )
    memory_publication_revisions: dict[str, int] = Field(default_factory=dict)
    llm_context_memory_cursor: dict[str, int] = Field(
        default_factory=dict,
        description="Закрытый offset сообщений для episodic memory context layer",
    )

    @property
    def current_system_prompt(self) -> str | None:
        """Текущий системный промпт (последний из истории)."""
        if not self.prompt_history:
            return None
        return self.prompt_history[-1].prompt

    def __contains__(self, key: str) -> bool:
        """Поддержка оператора 'in' для доступа к полям как к dict."""
        if key in type(self).model_fields:
            return True
        if self.__pydantic_extra__:
            return key in self.__pydantic_extra__
        return False

    def __getitem__(self, key: str) -> ExecutionStateValue:
        """Поддержка доступа через квадратные скобки."""
        if key in type(self).model_fields:
            return cast(ExecutionStateValue, self.__dict__[key])
        if self.__pydantic_extra__ and key in self.__pydantic_extra__:
            return cast(ExecutionStateValue, self.__pydantic_extra__[key])
        raise KeyError(key)

    def __setitem__(self, key: str, value: ExecutionStateValue) -> None:
        """Поддержка присваивания через квадратные скобки."""
        self.__setattr__(key, value)

    @overload
    def get(self, key: Literal["messages"], default: list[Message]) -> list[Message]: ...

    @overload
    def get(self, key: Literal["files"], default: list[FileRef]) -> list[FileRef]: ...

    @overload
    def get(self, key: Literal["tool_results"], default: JsonObject) -> JsonObject: ...

    @overload
    def get(self, key: str, default: _GetDefault) -> ExecutionStateValue | _GetDefault: ...

    @overload
    def get(self, key: str) -> ExecutionStateValue | None: ...

    def get(self, key: str, default: ExecutionStateValue | None = None) -> ExecutionStateValue | None:
        """Поддержка метода get как у dict."""
        try:
            return self[key]
        except KeyError:
            return default


def snapshot_frozen_fields(state: ExecutionState) -> dict[str, ExecutionStateValue]:
    """Глубокий снимок frozen-полей до исполнения user/eval-кода.

    Живёт в слое модели (не в mutation_policy): снимок хранит
    ``ExecutionStateValue`` — политика состояния типом не оперирует.
    """
    out: dict[str, ExecutionStateValue] = {}
    for key in FROZEN_STATE_SNAPSHOT_FIELDS:
        out[key] = deepcopy(state[key])
    return out


def assert_frozen_fields_unchanged(
    state: ExecutionState,
    snapshot: dict[str, ExecutionStateValue],
) -> None:
    """Проверяет, что user/eval-код не поменял frozen-поля in-place."""
    for key, snapshot_value in snapshot.items():
        if snapshot_value != state[key]:
            raise FrozenStateFieldError(
                field=key,
                reason="in_place_mutation",
            )


# Короткий алиас для удобства
State = ExecutionState

__all__ = [
    "ExecutionState",
    "ExecutionTaskState",
    "State",
    "TERMINAL_TASK_STATES",
    "InterruptData",
    "InterruptPathItem",
    "NestedStateData",
    "ChildWorkflowLink",
    "ChildWorkflowStatus",
    "PromptHistoryItem",
    "ExecutionExceptionRecord",
    "ReflectionRecord",
    "snapshot_frozen_fields",
    "assert_frozen_fields_unchanged",
]

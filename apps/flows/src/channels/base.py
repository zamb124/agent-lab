"""
BaseChannel - абстрактный базовый класс для каналов коммуникации.

Каждый канал (A2A, Telegram и др.) реализует этот интерфейс.
Содержит основную логику выполнения задач и стриминга событий.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from contextlib import suppress
from uuid import UUID

from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    CancelTaskRequest,
    DeleteTaskPushNotificationConfigRequest,
    GetTaskPushNotificationConfigRequest,
    GetTaskRequest,
    ListTaskPushNotificationConfigsRequest,
    ListTaskPushNotificationConfigsResponse,
    ListTasksRequest,
    ListTasksResponse,
    Message,
    Part,
    Role,
    SendMessageRequest,
    SubscribeToTaskRequest,
    Task,
    TaskArtifactUpdateEvent,
    TaskPushNotificationConfig,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)
from google.protobuf.json_format import MessageToDict

from apps.flows.config import get_settings
from apps.flows.src.a2a.ensure_submitted_task import ensure_submitted_a2a_task
from apps.flows.src.a2a.task_projection_service import A2ATaskProjectionService
from apps.flows.src.channels.request_context_variables import (
    flow_employee_variables_from_user,
    flow_user_identity_overrides,
    flow_variables_from_request_context,
)
from apps.flows.src.channels.types import ChannelRequestContext, FlowTaskResult, PreparedTaskParams
from apps.flows.src.contracts import (
    ChannelRegistryProtocol,
    FlowFactoryProtocol,
    ToolRegistryProtocol,
)
from apps.flows.src.durable_execution import (
    DurableWorkflowRuntime,
    RunStartedPayload,
    UserInputAppliedPayload,
    VariablesResolvedPayload,
    WorkflowEventPayload,
    WorkflowEventType,
    create_initial_state,
)
from apps.flows.src.durable_execution.models import WorkflowConcurrencyError
from apps.flows.src.files.state_file_refs import upsert_state_file
from apps.flows.src.flow_ui.action import apply_flow_ui_action, validate_flow_ui_action
from apps.flows.src.mapping import MappingResolver
from apps.flows.src.models.client_tool_dispatch import ClientToolPendingRecord
from apps.flows.src.models.enums import ChannelType
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.observability.flow_timing import (
    maybe_record_flow_terminal,
    record_flow_task_enqueued,
)
from apps.flows.src.observability.handoff_timing import record_handoff_initiated
from apps.flows.src.services.client_tool_dispatch import ClientToolDispatchStore
from apps.flows.src.services.execution_identity import resolve_execution_context
from apps.flows.src.services.flow_speech_resolve import attach_flow_speech_layers_to_context
from apps.flows.src.services.flow_ui_cards import card_block_id, show_activity
from apps.flows.src.services.handoff_orchestrator_service import HandoffOrchestratorService
from apps.flows.src.services.handoff_tracing import (
    HANDOFF_OP_INITIATED,
    HANDOFF_OP_ROUTE_REPLY,
    continue_handoff_trace_context,
    handoff_span_attributes,
    resolve_active_trace_context,
    trace_context_to_kiq_payload,
)
from apps.flows.src.state import (
    ChildWorkflowLink,
    ExecutionState,
    ExecutionTaskState,
    collect_flow_node_files,
)
from apps.flows.src.state.cancellation import (
    CANCEL_KEY_TTL,
    CancellationToken,
    FlowCancelled,
    set_cancellation_token,
)
from apps.flows.src.state.flow_deadline import apply_flow_wall_clock_deadline
from apps.flows.src.state.interrupt import (
    ClientToolsInterrupt,
    HandoffInterrupt,
    HandoffMode,
    OperatorTaskInterrupt,
)
from apps.flows.src.state.interrupt_manager import InterruptManager
from apps.flows.src.state.trigger_runtime import TriggerRuntimeSnapshot
from apps.flows.src.streaming import Emitter
from apps.flows.src.tasks.task_names import TASK_PROCESS_FLOW
from apps.flows.src.triggers.output_actions import OutputActionExecutor
from apps.flows.src.triggers.trigger_type_contract import effective_output_actions_for_trigger
from apps.idle.tasks.task_names import TASK_SEND_TASK_UPDATE
from core.a2a import (
    CLIENT_TOOL_RESULTS_MEDIA_TYPE,
    A2AApplicationError,
    A2AErrorCode,
    ClientToolResultItem,
    message_to_json_dict,
    set_task_status_state,
)
from core.ai.requirements import LLMSelection
from core.auth.errors import PermissionDeniedA2AError
from core.authz.errors import AuthzDenied
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.billing.exceptions import BillingBalanceBlockedError
from core.clients.llm.mock_control import (
    parse_mock_control_metadata,
    setup_mock_control,
)
from core.clients.redis_client import RedisClient
from core.context import clear_context, get_context, set_context
from core.files.file_ref import FileRef
from core.logging import bind_session_agent, get_logger
from core.mail.service import MailService
from core.models.context_models import Context
from core.models.flow_ui_share import FlowUIShareGrant
from core.models.identity_models import User
from core.tasks import enqueue
from core.test_scope import sync_session_test_scope
from core.tracing import get_tracer
from core.tracing.context import TraceContext
from core.tracing.operation_span import traced_operation
from core.tracing.provider import is_tracing_enabled
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_response_or_none,
    require_json_array,
    require_json_object,
)
from core.ui_document.protocol import (
    FLOW_UI_ACTION_MEDIA_TYPE,
    FLOW_UI_OUTPUT_MEDIA_TYPES,
    FlowUIActionMessage,
)
from core.utils.background import run_with_log_context
from core.utils.time import utcnow
from core.variables.service import VariablesService
from core.worktracker.models import TERMINAL_WORK_ITEM_STATES, WorkItem

logger = get_logger(__name__)


# Вверх агент принимает текст и один data Part ui-action; файлы — Part.url.
_INPUT_MEDIA_TYPES: tuple[str, ...] = (
    "text/plain",
    FLOW_UI_ACTION_MEDIA_TYPE,
    CLIENT_TOOL_RESULTS_MEDIA_TYPE,
)


def effective_stream_task_id_for_session(
    params_task_id: str | None,
    saved_state: ExecutionState | None,
) -> str:
    """
    Task id для Pub/Sub `stream:{id}` хода (текст и ui-action одинаково).

    При активном interrupt предпочитает `interrupt.system.task_id`, чтобы resume
    оставался на том же Task (см. test_resume_preserves_task_id); иначе — task_id
    из запроса, затем task_id сохранённого state.
    """
    if saved_state is not None and saved_state.interrupt is not None:
        sid = saved_state.interrupt.system.task_id
        if sid:
            return sid
    requested_task_id = (params_task_id or "").strip()
    if requested_task_id:
        return requested_task_id
    if saved_state is not None and saved_state.task_id:
        return saved_state.task_id
    return ""



def _requested_branch_id(metadata: JsonObject | None) -> str | None:
    """Graph branch the caller asked for, or None when it did not name one."""
    if not metadata:
        return None
    raw = metadata.get("branch")
    if raw is None:
        return None
    branch_id = str(raw).strip()
    return branch_id or None


def _requested_llm_selection(metadata: JsonObject | None) -> LLMSelection | None:
    """Модель, выбранная пользователем в чате на этот ход; None — ход выбора не несёт."""
    if not metadata:
        return None
    raw = metadata.get("llm_selection")
    if raw is None:
        return None
    return LLMSelection.model_validate(require_json_object(raw, "metadata.llm_selection"))


def _requested_device_name(metadata: JsonObject | None) -> str | None:
    """Клиент сессии, который сам исполняет local_* этого хода; None — исполнитель любой."""
    if not metadata:
        return None
    raw = metadata.get("device_name")
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("metadata.device_name must be a non-empty string")
    return raw.strip()


def _requested_client_tool_names(metadata: JsonObject | None) -> list[str]:
    """Имена client tools, которые клиент хода исполняет сам; пустой список — поверхность не заявлена."""
    if not metadata:
        return []
    raw = metadata.get("client_tools")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("metadata.client_tools must be a list of tool names")
    names: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("metadata.client_tools entries must be non-empty strings")
        names.append(item.strip())
    return names


class PermissionDenied(Exception):
    """
    Исключение для отсутствия прав доступа.

    Содержит PermissionDeniedA2AError для формирования JSON-RPC ответа.
    """

    error: PermissionDeniedA2AError

    def __init__(self, error: PermissionDeniedA2AError) -> None:
        self.error = error
        super().__init__(error.message)


class BaseChannel(ABC):
    """
    Абстрактный базовый класс канала коммуникации.

    Определяет интерфейс для всех каналов: A2A, Telegram и др.
    Содержит основную логику выполнения задач.
    """

    name: str  # Имя канала: "a2a", "telegram", …

    def __init__(
        self,
        flow_id: str,
        context: Context | None = None,
        flow_config: FlowConfig | None = None,
        *,
        variables_service: VariablesService,
        authz_service: AuthzService,
        workflow_runtime: DurableWorkflowRuntime,
        redis_client: RedisClient,
        handoff_orchestrator_service: HandoffOrchestratorService,
        flow_factory: FlowFactoryProtocol,
        tool_registry: ToolRegistryProtocol,
        projection_service: A2ATaskProjectionService,
        channel_registry: ChannelRegistryProtocol,
        mail_service: MailService,
    ) -> None:
        self.flow_id: str = flow_id
        self.context: Context | None = context or get_context()
        self._flow_config: FlowConfig | None = flow_config
        self._variables_service: VariablesService = variables_service
        self._authz_service: AuthzService = authz_service
        self._workflow_runtime: DurableWorkflowRuntime = workflow_runtime
        self._redis_client: RedisClient = redis_client
        self._handoff_orchestrator_service: HandoffOrchestratorService = handoff_orchestrator_service
        self._flow_factory: FlowFactoryProtocol = flow_factory
        self._tool_registry: ToolRegistryProtocol = tool_registry
        self._projection_service: A2ATaskProjectionService = projection_service
        self._channel_registry: ChannelRegistryProtocol = channel_registry
        self._mail_service: MailService = mail_service
        # Redis-scoped helper по прецеденту CancellationToken: stateless логика + схема ключей,
        # собирается в точке использования из уже инжектированного redis_client.
        self._client_tool_dispatch: ClientToolDispatchStore = ClientToolDispatchStore(redis_client)

    # === Универсальный метод отправки сообщения ===

    @abstractmethod
    async def send_to_user(
        self,
        content: str,
        buttons: list[str] | None = None,
        attachments: list[JsonObject] | None = None,
    ) -> None:
        """
        Отправляет сообщение пользователю через канал.

        Аргументы:
            content: Текст сообщения
            buttons: Кнопки быстрого ответа (опционально)
            attachments: Вложения (опционально)
        """
        pass

    # === Общие утилитарные методы ===

    def _generate_session_id(self, context_id: str) -> str:
        """Генерирует session_id из flow_id и context_id."""
        return f"{self.flow_id}:{context_id}"

    def _generate_ids(self, message: Message | None = None) -> tuple[str, str]:
        """
        Генерирует task_id и context_id.

        Возвращает:
            Tuple (task_id, context_id)
        """
        if message:
            task_id = message.task_id or str(uuid.uuid4())
            context_id = message.context_id or str(uuid.uuid4())
        else:
            task_id = str(uuid.uuid4())
            context_id = str(uuid.uuid4())
        return task_id, context_id

    def _get_user_groups_from_context(self, context: ChannelRequestContext) -> list[str]:
        """
        Извлекает группы пользователя из контекста.

        Аргументы:
            context: контекст запроса (dict с user_groups или Context)

        Возвращает:
            Список групп пользователя
        """
        raw_groups: JsonValue | None = None
        if context is None:
            if self.context is not None:
                raw_groups = self.context.metadata.get("grps") or self.context.metadata.get(
                    "user_groups"
                )
        elif isinstance(context, Context):
            raw_groups = context.metadata.get("grps") or context.metadata.get("user_groups")
        else:
            raw_groups = context.get("user_groups") or context.get("grps")

        if raw_groups is None:
            return []
        raw_group_list = require_json_array(raw_groups, "context.user_groups")
        groups: list[str] = []
        for group in raw_group_list:
            if not isinstance(group, str):
                raise ValueError("context user groups must be a string array")
            groups.append(group)
        return groups

    async def _normalize_request_variables(self, request_variables: JsonObject) -> JsonObject:
        """
        Нормализует metadata.variables от клиента перед merge в runtime_flow.variables.

        Контракт:
        - резолвим только верхнеуровневые строковые ссылки "@var:*";
        - вложенные структуры считаем данными UI-контекста и не интерпретируем как переменные.
        """
        normalized: JsonObject = dict(request_variables)
        if "target_branch_id" not in normalized and "branch_id" in normalized:
            normalized["target_branch_id"] = normalized["branch_id"]

        resolved: JsonObject = {}
        for key, value in normalized.items():
            raw_value = value["value"] if isinstance(value, dict) and "value" in value else value
            if isinstance(raw_value, str) and raw_value.startswith("@var:"):
                resolved[key] = await self._variables_service.resolve(raw_value)
            else:
                resolved[key] = raw_value
        return resolved

    async def check_permissions(
        self,
        user_id: str,
        branch_id: str = "default",
    ) -> None:
        """
        Проверяет permissions на flow и ветку через OpenFGA.

        Аргументы:
            user_id: идентификатор пользователя
            branch_id: ID ветки

        Исключения:
            PermissionDenied: если нет доступа к агенту или ветке
        """
        authz = self._authz_service
        try:
            ctx = self.context
            if ctx is None or ctx.active_company is None:
                raise ValueError("active company required for flow authz check")
            company_id = ctx.active_company.company_id
            await authz.require_can_view(
                AuthzObject.flow(self.flow_id, company_id=company_id),
                user_id=user_id,
            )
            flow_config = await FlowConfig.current_for_flow(self.flow_id)
            if (
                flow_config is not None
                and flow_config.branches
                and branch_id in flow_config.branches
            ):
                await authz.require_can_view(
                    AuthzObject.flow_branch(
                        self.flow_id, branch_id, company_id=company_id
                    ),
                    user_id=user_id,
                )
        except AuthzDenied as exc:
            flow_config = await FlowConfig.current_for_flow(self.flow_id)
            required = list(flow_config.permission) if flow_config is not None else []
            if (
                flow_config is not None
                and branch_id in flow_config.branches
                and flow_config.branches[branch_id].permission
            ):
                raise PermissionDenied(
                    PermissionDeniedA2AError.denied_for_branch(
                        branch_id,
                        self.flow_id,
                        list(flow_config.branches[branch_id].permission),
                    )
                ) from exc
            raise PermissionDenied(
                PermissionDeniedA2AError.denied_for_flow(self.flow_id, required)
            ) from exc

    async def _get_state(self, session_id: str) -> ExecutionState | None:
        """Получает projection state из durable workflow runtime."""
        return await self._workflow_runtime.get_state(session_id)

    async def _save_state(
        self,
        session_id: str,
        state: ExecutionState,
        *,
        event_type: WorkflowEventType = WorkflowEventType.state_projection_committed,
        payload: WorkflowEventPayload | None = None,
        snapshot: bool = False,
    ) -> None:
        """Коммитит промежуточную projection delta в durable workflow ledger."""
        _ = await self._workflow_runtime.save_state(
            session_id,
            state,
            event_type=event_type,
            payload=payload,
            snapshot=snapshot,
        )

    async def _reconcile_client_tool_dispatch(self, state: ExecutionState) -> None:
        """Проецирует финальный interrupt state в dispatch-индекс устройств.

        Инвариант: kind=client_tools → запись pending для подхвата устройством владельца;
        любой другой исход (completed/canceled/HITL/breakpoint/handback) → очистка.
        """
        interrupt = state.interrupt
        body = interrupt.body if interrupt is not None else None
        # Отмена и ошибка оставляют interrupt в state: волна ждёт клиента только
        # при terminal input-required.
        # Подхват устройством (desktop loop) — только для волн desktop-каталога local_*.
        # Волна с browser-surface вызовами (flows_editor_*) исполняется вкладкой браузера,
        # открывшей ход, и в индекс устройств не попадает: desktop не умеет её выполнять.
        wave_is_desktop_only = isinstance(body, ClientToolsInterrupt) and all(
            call.name.startswith("local_") for call in body.calls
        )
        if (
            state.terminal_task_state != "input-required"
            or not isinstance(body, ClientToolsInterrupt)
            or not wave_is_desktop_only
        ):
            await self._client_tool_dispatch.clear_pending(state.task_id)
            return
        ctx = self.context
        if ctx is None or ctx.active_company is None:
            raise ValueError("client tools dispatch requires active_company in the channel context")
        await self._client_tool_dispatch.mark_pending(
            ClientToolPendingRecord(
                task_id=state.task_id,
                context_id=state.context_id,
                session_id=state.session_id,
                flow_id=self.flow_id,
                user_id=state.user_id,
                company_id=ctx.active_company.company_id,
                question=body.question,
                calls=list(body.calls),
                device_name=state.device_name,
                created_at=utcnow().isoformat(),
            )
        )

    async def _save_terminal_state(
        self,
        session_id: str,
        state: ExecutionState,
        terminal_task_state: ExecutionTaskState,
        *,
        error: str | None = None,
    ) -> None:
        """Коммитит terminal boundary в durable workflow ledger."""
        _ = await self._workflow_runtime.save_terminal_state(
            session_id,
            state,
            terminal_task_state,
            error=error,
        )
        await maybe_record_flow_terminal(
            self._redis_client,
            task_id=state.task_id,
            flow_id=self.flow_id,
            terminal_state=terminal_task_state,
        )
        await self._reconcile_client_tool_dispatch(state)

    async def _resolve_session_id_for_a2a_lookup(self, lookup_id: str) -> str | None:
        """A2A GetTask / CancelTask передают ``id`` (= task_id из стрима или context_id).

        Хранение state — по ``flow_id:context_id``; ``task_id`` может отличаться от ``context_id``,
        поэтому сначала прямой ключ, затем поиск по полям state.
        """
        direct = self._generate_session_id(lookup_id)
        st = await self._get_state(direct)
        if st is not None and (st.context_id == lookup_id or st.task_id == lookup_id):
            return direct

        return await self._workflow_runtime.resolve_session_id_by_flow_and_identifier(
            self.flow_id, lookup_id
        )

    async def _resolve_active_takeover_task(self, correlation_id: "UUID") -> str | None:
        """Проверяет, есть ли активная (не терминальная) задача оператора по correlation_id.

        Возвращает work_item_id или None (задача уже завершена / не найдена).
        """
        ctx = get_context()
        if ctx is None or ctx.active_company is None:
            return None
        company_id = ctx.active_company.company_id
        work_item = await WorkItem.any_by_correlation_id(
            company_id, str(correlation_id)
        )
        if work_item is None:
            return None
        if work_item.state in TERMINAL_WORK_ITEM_STATES:
            return None
        return work_item.work_item_id

    async def _prepare_task_params(
        self,
        content: str,
        context_id: str | None = None,
        task_id: str | None = None,
        message: Message | None = None,
        metadata: JsonObject | None = None,
        files_data: list[FileRef] | None = None,
        user_id: str | None = None,
        ui_action: FlowUIActionMessage | None = None,
        share_grant: FlowUIShareGrant | None = None,
        client_tool_results: list[ClientToolResultItem] | None = None,
    ) -> PreparedTaskParams:
        """
        Подготовка общих параметров для process_task.

        Общая логика для всех каналов.
        Берет данные пользователя из Context, если он установлен.
        """
        if task_id is None or context_id is None:
            task_id, context_id = self._generate_ids(message)

        # Получаем данные пользователя из Context канала
        # ВАЖНО: session_id агента НЕ берется из Context.session_id (это авторизационная сессия)
        # Сессия агента генерируется на основе context_id из сообщения
        if self.context and self.context.user:
            if user_id is None:
                user_id = self.context.user.user_id

        # Сессия агента всегда генерируется на основе context_id
        session_id = self._generate_session_id(context_id)

        # Scope сессии восстанавливается для внешних клиентов без заголовка
        # (desktop core, коммит client_tool_results) — резюме наследует scope создателя.
        await sync_session_test_scope(self._redis_client, session_id)

        state = await self._get_state(session_id)

        is_takeover_user_reply = False
        takeover_work_item_id: str | None = None
        is_handoff_user_reply = False
        handoff_child_session_id: str | None = None
        handoff_child_flow_id: str | None = None
        handoff_child_branch_id: str | None = None

        requested_branch_id = _requested_branch_id(metadata)
        # Невалидный выбор модели или устройства отклоняется ответом на запрос
        # (invalid params), а не падением Task в worker.
        _ = _requested_llm_selection(metadata)
        _ = _requested_device_name(metadata)
        if state is None:
            branch_id = requested_branch_id or "default"
            is_resume = False
        else:
            # A session owns the branch it was created with: the branch selects the
            # graph and the interface, so it cannot change under a live context.
            # `default` is what a caller sends when it has no branch information
            # (session deep links), and it must not override the session.
            branch_id = state.branch_id
            if (
                requested_branch_id is not None
                and requested_branch_id != "default"
                and requested_branch_id != branch_id
            ):
                branch_conflict = (
                    f"Session {session_id} runs branch {branch_id!r}."
                    f" Branch {requested_branch_id!r} requires a new context."
                )
                raise ValueError(branch_conflict)
            # Resume, если есть interrupt ИЛИ breakpoint_hit
            is_resume = bool(state.interrupt) or bool(state.breakpoint_hit)
            task_id = effective_stream_task_id_for_session(task_id, state)

            # A2A input-required, продолжение диалога: при активном operator takeover
            # реплика пользователя маршрутизируется в dialog_log,
            # flow НЕ возобновляется до complete_handoff оператором.
            if state.interrupt is not None:
                if (
                    isinstance(state.interrupt.body, OperatorTaskInterrupt)
                    and state.interrupt.body.handoff_mode == HandoffMode.TAKEOVER
                    and state.interrupt.correlation_id is not None
                ):
                    op_task = await self._resolve_active_takeover_task(
                        state.interrupt.correlation_id
                    )
                    if op_task is not None:
                        is_takeover_user_reply = True
                        takeover_work_item_id = op_task
                elif (
                    isinstance(state.interrupt.body, OperatorTaskInterrupt)
                    and state.interrupt.body.handoff_mode == HandoffMode.SINGLE_REPLY
                    and state.interrupt.correlation_id is not None
                ):
                    raise ValueError(
                        "Operator reply is expected: the user cannot resume HITL single_reply"
                    )
                elif isinstance(state.interrupt.body, HandoffInterrupt):
                    routing = self._handoff_orchestrator_service.resolve_active_handoff_child(
                        state
                    )
                    if routing is not None:
                        is_handoff_user_reply = True
                        handoff_child_session_id = routing.child_session_id
                        handoff_child_flow_id = routing.child_flow_id
                        handoff_child_branch_id = routing.child_branch_id
                        is_resume = False
                        # Parent interrupt.system.task_id / client taskId keep the
                        # parent stream open, but A2A projection is scoped to the
                        # child session — each handoff Submit needs a new task_id.
                        task_id = str(uuid.uuid4())

        # Объединяем metadata из Context канала с переданным metadata
        final_metadata: JsonObject = metadata or {}
        if self.context and self.context.metadata:
            final_metadata = {**self.context.metadata, **final_metadata}

        if ui_action is not None:
            # Невалидный ход отклоняется ответом на запрос, а не падением Task в фоне;
            # текстом хода становится Markdown-проекция полей.
            pinned_version = state.flow_config_version if state is not None else None
            flow_config = await self._flow_factory.get_flow_config_snapshot(
                self.flow_id, pinned_version
            )
            if flow_config is None:
                raise ValueError(f"Flow not found: {self.flow_id}")
            content = validate_flow_ui_action(
                ui_action,
                flow_config.interface_for_branch(branch_id),
                state.ui_slots if state is not None else {},
            ).content

        if client_tool_results is not None:
            # Fail-closed на границе запроса: результаты принимаются только под активное
            # client_tools-прерывание этой сессии и только для ожидаемых tool_call_id.
            interrupt_body = state.interrupt.body if state is not None and state.interrupt else None
            if not isinstance(interrupt_body, ClientToolsInterrupt):
                raise ValueError(
                    "Unexpected client-tool-results: session has no active client_tools interrupt"
                )
            expected_ids = {spec.tool_call_id for spec in interrupt_body.calls}
            unknown_ids = [item.tool_call_id for item in client_tool_results if item.tool_call_id not in expected_ids]
            if unknown_ids:
                raise ValueError(
                    f"client-tool-results: unknown tool_call_id(s) {sorted(set(unknown_ids))!r} "
                    + "for the active client_tools interrupt"
                )

        return PreparedTaskParams(
            task_id=task_id,
            context_id=context_id,
            session_id=session_id,
            content=content,
            branch_id=branch_id,
            is_resume=is_resume,
            files_data=files_data or [],
            message=message,
            metadata=final_metadata,
            user_id=user_id or context_id,
            ui_action=ui_action,
            share_grant=share_grant,
            client_tool_results=client_tool_results,
            is_takeover_user_reply=is_takeover_user_reply,
            takeover_work_item_id=takeover_work_item_id,
            is_handoff_user_reply=is_handoff_user_reply,
            handoff_child_session_id=handoff_child_session_id,
            handoff_child_flow_id=handoff_child_flow_id,
            handoff_child_branch_id=handoff_child_branch_id,
        )

    async def start_task(
        self,
        *,
        content: str,
        context_id: str | None = None,
        task_id: str | None = None,
        message: Message | None = None,
        metadata: JsonObject | None = None,
        files_data: list[FileRef] | None = None,
        user_id: str | None = None,
    ) -> PreparedTaskParams:
        """Canonical async ingress: prepare routing/resume/identity, then enqueue execution."""
        params = await self._prepare_task_params(
            content=content,
            context_id=context_id,
            task_id=task_id,
            message=message,
            metadata=metadata,
            files_data=files_data,
            user_id=user_id,
        )
        await self.create_task(params)
        return params

    async def create_task(self, params: PreparedTaskParams) -> None:
        """
        Создаёт задачу в TaskIQ worker.

        Кикает process_flow_task в очередь Redis.
        События публикуются в Redis Pub/Sub и доступны через EventSubscriber.
        """
        if self.context is None:
            raise ValueError("Context is not set. Context must be created in middleware.")

        target = await self._handoff_orchestrator_service.resolve_execution_target(
            parent_flow_id=self.flow_id,
            params=params,
        )

        # Единая точка подмены identity: flow-сотрудник исполняется от собственного имени.
        # Инициатор (собеседник/человек) сохраняется для аудита, эскалаций и prompt-переменных.
        target_flow_config = await FlowConfig.current_for_flow(target.flow_id)
        if target_flow_config is None:
            raise ValueError(f"create_task: flow {target.flow_id} not found")
        execution_identity = await resolve_execution_context(
            flow_config=target_flow_config,
            initiator_context=self.context,
            share_grant=params.share_grant,
        )
        context_data = execution_identity.context.to_dict()
        effective_user_id = execution_identity.context.user.user_id
        initiator_user_id = execution_identity.initiator_user_id

        active_company = execution_identity.context.active_company
        if active_company is None:
            raise ValueError("create_task requires active_company for durable A2A projection")
        target_state = await self._workflow_runtime.get_state(target.session_id)
        if target_state is None:
            projection_state = create_initial_state(
                task_id=params.task_id,
                context_id=target.context_id,
                user_id=effective_user_id,
                session_id=target.session_id,
                content=params.content,
                branch_id=target.branch_id,
                initiator_user_id=initiator_user_id,
            )
        else:
            projection_state = target_state.runtime_copy()
            projection_state.task_id = params.task_id
            projection_state.context_id = target.context_id
            projection_state.session_id = target.session_id
            projection_state.user_id = effective_user_id
            projection_state.initiator_user_id = initiator_user_id
        await self._ensure_a2a_task_projection(
            params=params,
            state=projection_state,
            company_id=active_company.company_id,
        )

        # Создаем trace context для propagation в worker
        trace_context_data: JsonObject | None = None
        route_reply_span_ctx: TraceContext | None = None
        route_reply_span_attrs = None
        if is_tracing_enabled():
            tracer = get_tracer()
            parent_state = await self._get_state(params.session_id)
            handoff_trace_id: str | None = None
            if params.is_handoff_user_reply and parent_state is not None:
                handoff_trace_id = parent_state.handoff_trace_id
            if params.is_handoff_user_reply and handoff_trace_id is not None:
                trace_ctx = continue_handoff_trace_context(
                    handoff_trace_id,
                    user_id=self.context.user.user_id if self.context.user else params.user_id,
                    user_name=self.context.user.name if self.context.user else None,
                    user_groups=self._get_user_groups_from_context(self.context),
                    session_auth=self.context.session_id,
                    session_agent=target.session_id,
                    task_id=params.task_id,
                    context_id=target.context_id,
                    flow_id=target.flow_id,
                    branch_id=target.branch_id,
                    channel=self.name,
                    is_resume=target.is_resume,
                )
                route_reply_span_ctx = trace_ctx
                route_reply_span_attrs = handoff_span_attributes(
                    phase="route_reply",
                    parent_session_id=params.session_id,
                    child_session_id=target.session_id,
                    target_flow_id=target.flow_id,
                    depth=parent_state.handoff_depth if parent_state is not None else None,
                    trace_id=handoff_trace_id,
                )
            else:
                trace_ctx = tracer.create_trace_context(
                    user_id=self.context.user.user_id if self.context.user else params.user_id,
                    user_name=self.context.user.name if self.context.user else None,
                    user_groups=self._get_user_groups_from_context(self.context),
                    session_auth=self.context.session_id,
                    session_agent=target.session_id,
                    task_id=params.task_id,
                    context_id=target.context_id,
                    flow_id=target.flow_id,
                    branch_id=target.branch_id,
                    channel=self.name,
                    is_resume=target.is_resume,
                )
            trace_context_data = trace_context_to_kiq_payload(trace_ctx)

        broker_url = get_settings().tasks.broker_url
        logger.info("flow.create_task.broker", broker_url=broker_url)
        logger.debug(
            "flow.create_task.kick",
            task_id=params.task_id,
            flow_id=target.flow_id,
            session_id=target.session_id,
        )

        async def _kick_flow_task() -> None:
            _ = await enqueue(
                TASK_PROCESS_FLOW,
                flow_id=target.flow_id,
                session_id=target.session_id,
                user_id=effective_user_id,
                initiator_user_id=initiator_user_id,
                content=params.content,
                branch_id=target.branch_id,
                channel=self.name,
                task_id=params.task_id,
                context_id=target.context_id,
                metadata=params.metadata or {},
                message=(
                    message_to_json_dict(params.message)
                    if params.message is not None
                    else None
                ),
                is_resume=target.is_resume,
                files=[file_ref.to_json_object() for file_ref in params.files_data],
                context_data=context_data,
                trace_context=trace_context_data,
                background_kind="flow_task",
            )

        if route_reply_span_ctx is not None and route_reply_span_attrs is not None:
            async with traced_operation(
                HANDOFF_OP_ROUTE_REPLY,
                trace_ctx=route_reply_span_ctx,
                extra_attributes=route_reply_span_attrs,
            ):
                await _kick_flow_task()
        else:
            await _kick_flow_task()
        await record_flow_task_enqueued(
            self._redis_client,
            task_id=params.task_id,
            flow_id=target.flow_id,
        )
        logger.debug("flows.channel.task_enqueued", task_id=params.task_id)

    # === Основной метод выполнения задачи ===

    async def _ensure_a2a_task_projection(
        self,
        *,
        params: PreparedTaskParams,
        state: ExecutionState,
        company_id: str,
    ) -> None:
        await ensure_submitted_a2a_task(
            company_id=company_id,
            state=state,
            input_message=params.message,
            content=params.content,
        )

    async def _run_trigger_output_actions_if_applicable(
        self,
        params: PreparedTaskParams,
        state: ExecutionState,
        flow_config: FlowConfig | None,
    ) -> None:
        if not params.metadata:
            return
        trigger_id = params.metadata.get("trigger_id")
        if not trigger_id or not isinstance(trigger_id, str):
            return
        cfg = flow_config
        if cfg is None:
            cfg = await FlowConfig.current_for_flow(self.flow_id)
        if cfg is None:
            return
        trigger = cfg.triggers.get(trigger_id)
        if trigger is None:
            return
        actions = effective_output_actions_for_trigger(trigger)
        if not actions:
            return
        triggers_meta_raw = params.metadata.get("triggers")
        triggers_meta: JsonObject = {}
        original_payload: JsonObject = {}
        if triggers_meta_raw is not None:
            triggers_meta = require_json_object(triggers_meta_raw, "metadata.triggers")
            raw = triggers_meta.get(trigger_id)
            if isinstance(raw, dict):
                pl = raw.get("payload")
                if isinstance(pl, dict):
                    original_payload = require_json_object(pl, "metadata.triggers.payload")
                else:
                    msg = "metadata.triggers[trigger_id] must contain 'payload' as dict"
                    raise ValueError(msg)
        state_dict = require_json_object(state.model_dump(mode="json"), "execution_state")
        if triggers_meta:
            state_dict["triggers"] = triggers_meta
        executor = OutputActionExecutor(
            channel_registry=self._channel_registry,
            mail_service=self._mail_service,
        )
        _ = await executor.execute(
            output_actions=actions,
            state=state_dict,
            trigger_config=trigger.config,
            original_payload=original_payload,
        )

    async def process_task(self, params: PreparedTaskParams) -> FlowTaskResult:
        """
        Обрабатывает запрос через агента.

        STREAM-FIRST: Все события публикуются в Redis Pub/Sub через Emitter.
        API подписывается на канал и стримит события клиенту.

        Возвращает:
            Результат выполнения
        """
        if self.context is None:
            raise ValueError("BaseChannel.process_task requires Context")
        ctx = self.context


        # Context должен быть установлен в middleware и передан через context_data
        # Обновляем только специфичные для задачи поля
        ctx.session_id = params.session_id
        ctx.channel = self.name
        ctx.flow_id = self.flow_id
        if params.metadata:
            ctx.metadata = {**ctx.metadata, **params.metadata}

        # Устанавливаем в ContextVar для доступа из других компонентов
        _ = set_context(ctx)
        bind_session_agent(params.session_id)

        # Загружаем state для определения task_id, resume и закреплённой версии flow
        saved_state = await self._workflow_runtime.get_state(params.session_id)

        effective_task_id = effective_stream_task_id_for_session(params.task_id, saved_state)
        if not effective_task_id:
            effective_task_id = params.context_id or params.session_id or str(uuid.uuid4())
        params.task_id = effective_task_id
        if not params.context_id:
            params.context_id = params.session_id or effective_task_id

        logger.debug(
            "flow.process_task.start",
            task_id=effective_task_id,
            params_task_id=params.task_id,
        )

        # Получаем breakpoints из metadata
        breakpoints: dict[str, bool] = {}
        breakpoints_raw = params.metadata.get("breakpoints") if params.metadata else None
        if breakpoints_raw is not None:
            breakpoints_obj = require_json_object(breakpoints_raw, "metadata.breakpoints")
            for key, value in breakpoints_obj.items():
                if not isinstance(value, bool):
                    raise ValueError(f"metadata.breakpoints[{key!r}] must be bool")
                breakpoints[key] = value

        llm_selection = _requested_llm_selection(params.metadata)
        device_name = _requested_device_name(params.metadata)
        client_tool_names = _requested_client_tool_names(params.metadata)

        # Mock Control System: deterministic ответы для tool/node/flow/llm из metadata.__mock__.
        # Очереди ответов и манифест пишутся в Redis со scope по session_id, поэтому
        # runtime (в т.ч. в worker при async) подставляет mock вместо реальных вызовов.
        mock_config = parse_mock_control_metadata(params.metadata) if params.metadata else None
        if mock_config is not None:
            await setup_mock_control(
                self._redis_client,
                params.session_id,
                mock_config,
                authz=self._authz_service,
                user_id=ctx.user.user_id,
            )

        user_id = ctx.user.user_id
        user_groups = self._get_user_groups_from_context(ctx)
        initiator_user_id = params.initiator_user_id or user_id
        state = saved_state
        state_is_new = state is None

        if state_is_new:
            state = create_initial_state(
                task_id=effective_task_id,
                context_id=params.context_id,
                user_id=user_id,
                session_id=params.session_id,
                content=params.content,
                branch_id=params.branch_id,
                initiator_user_id=initiator_user_id,
            )
            logger.info("flows.channel.workflow_projection_created", session_id=params.session_id)
        else:
            messages_count = len(state.messages)
            logger.info(
                "flows.state.loaded.state.session.messages",
                session_id=params.session_id,
                messages=messages_count,
                current_nodes=state.current_nodes,
                interrupt=bool(state.interrupt),
                breakpoint_hit=state.breakpoint_hit,
                terminal_task_state=state.terminal_task_state,
            )
            # Breakpoint и продолжение remote-park читают content хода, который
            # уже лёг в input припаркованной activity. Пустой content continuation
            # иначе меняет хеш и ломает idempotency.
            if not state.breakpoint_hit and not (
                params.is_resume and state.remote_wait is not None
            ):
                state.content = params.content
            state.task_id = effective_task_id
            state.context_id = params.context_id
            state.session_id = params.session_id

        state.terminal_task_state = None
        state.terminal_task_error = None
        state.user_id = user_id
        state.initiator_user_id = initiator_user_id
        state.user_groups = user_groups
        state.ui_action = None
        state.client_tool_results = None
        # Выбор модели, клиент-исполнитель и заявленные client tools относятся
        # к ходу, а не к сессии: ход без ключа не наследует значение прошлого хода.
        state.llm_selection = llm_selection
        state.device_name = device_name
        state.client_tool_names = client_tool_names

        pinned_version = saved_state.flow_config_version if saved_state else None

        active_company = ctx.active_company
        if active_company is None:
            raise ValueError("Flow execution requires active_company for durable A2A projection")
        company_id = active_company.company_id
        await self._ensure_a2a_task_projection(
            params=params,
            state=state,
            company_id=company_id,
        )
        emitter = Emitter(
            self._projection_service,
            state,
            company_id=company_id,
        )

        logger.debug("flows.channel.emitter_created", task_id=effective_task_id)
        heartbeat_task = run_with_log_context(
            self._run_stream_heartbeat(emitter),
            name=f"flows.stream_heartbeat.{effective_task_id}",
            background_kind="flow_stream",
        )

        try:
            runtime_flow = await self._flow_factory.get_flow(
                self.flow_id,
                params.branch_id,
                config_version=pinned_version,
                tool_registry=self._tool_registry,
            )
            if runtime_flow is None:
                raise ValueError(f"Flow not found: {self.flow_id}")
            # Значения input-блоков становятся полями state до durable commit хода:
            # ledger хранит ввод пользователя целиком, а не только текст.
            ui_action_files: list[FileRef] = []
            if params.ui_action is not None:
                ui_action_files = apply_flow_ui_action(state, params.ui_action, runtime_flow.interface)

            await self._save_state(
                params.session_id,
                state,
                event_type=WorkflowEventType.user_input_applied,
                payload=UserInputAppliedPayload(
                    task_id=effective_task_id,
                    context_id=params.context_id,
                    is_resume=params.is_resume,
                ),
                snapshot=state_is_new,
            )

            # Переопределяем variables из metadata если переданы (request-scoped)
            override_vars: JsonObject = {}
            request_variables_raw = params.metadata.get("variables") if params.metadata else None
            if request_variables_raw is not None:
                request_variables = require_json_object(
                    request_variables_raw,
                    "metadata.variables",
                )
                resolved_override_vars = await self._normalize_request_variables(request_variables)
                # Извлекаем значения если они были в FlowVariableConfig формате
                final_override_vars: JsonObject = {}
                for key, value in resolved_override_vars.items():
                    if (
                        isinstance(value, dict)
                        and "value" in value
                        and ("public" in value or "title" in value or "description" in value)
                    ):
                        final_override_vars[key] = value["value"]
                    else:
                        final_override_vars[key] = value
                override_vars = final_override_vars

            identity_vars = flow_variables_from_request_context(ctx)
            # Flow-сотрудник: user_* = собеседник (инициатор), employee_* = сам сотрудник (актор).
            if initiator_user_id != user_id:
                identity_vars.update(flow_employee_variables_from_user(ctx.user))
                initiator_user = await User.get(initiator_user_id)
                if initiator_user is not None:
                    identity_vars.update(flow_user_identity_overrides(initiator_user))

            if state_is_new:
                cfg_nodes_value = runtime_flow.config.get("nodes")
                if cfg_nodes_value is None:
                    cfg_nodes_value = {}
                if not isinstance(cfg_nodes_value, dict):
                    raise ValueError("runtime flow config nodes must be an object")
                cfg_nodes = {
                    node_id: require_json_object(
                        node_config,
                        f"runtime_flow.config.nodes.{node_id}",
                    )
                    for node_id, node_config in cfg_nodes_value.items()
                }
                state.files = collect_flow_node_files(cfg_nodes)

            if params.files_data:
                for file_ref in params.files_data:
                    upsert_state_file(state, file_ref)

            # Файлы file_upload — после node-pinned файлов, чтобы новая сессия не стирала вложения хода.
            for file_ref in ui_action_files:
                upsert_state_file(state, file_ref)

            # Детерминизм: переменные компании/flow материализуются один раз на старте.
            # На resume/replay значения берутся из durable ledger (persisted state.variables),
            # secrets-сервис повторно не опрашивается. Request-scoped override и identity
            # переменные обновляются каждый запуск (отражают текущего исполнителя).
            if state_is_new:
                resolved_run_variables: JsonObject = dict(runtime_flow.variables)
                resolved_run_variables.update(override_vars)
                resolved_run_variables.update(identity_vars)
                state.variables = {**state.variables, **resolved_run_variables}
            else:
                request_scoped_variables: JsonObject = dict(override_vars)
                request_scoped_variables.update(identity_vars)
                if request_scoped_variables:
                    state.variables = {**state.variables, **request_scoped_variables}

            if state_is_new:
                company_secret_keys = await self._variables_service.secret_variable_keys()
                secret_keys = sorted(set(company_secret_keys) & set(state.variables.keys()))
                await self._save_state(
                    params.session_id,
                    state,
                    event_type=WorkflowEventType.variables_resolved,
                    payload=VariablesResolvedPayload(
                        variable_keys=sorted(state.variables.keys()),
                        secret_keys=secret_keys,
                    ),
                    snapshot=False,
                )

            request_triggers_raw = params.metadata.get("triggers") if params.metadata else None
            if request_triggers_raw is not None:
                request_triggers = require_json_object(
                    request_triggers_raw,
                    "metadata.triggers",
                )
                merged: dict[str, TriggerRuntimeSnapshot] = dict(state.triggers)
                for tid, snap in request_triggers.items():
                    if isinstance(snap, TriggerRuntimeSnapshot):
                        merged[tid] = snap
                    elif isinstance(snap, dict):
                        merged[tid] = TriggerRuntimeSnapshot.model_validate(snap)
                    else:
                        msg = f"metadata.triggers[{tid!r}] must be dict or TriggerRuntimeSnapshot"
                        raise TypeError(msg)
                state.triggers = merged

            cfg_ver = (runtime_flow.config or {}).get("version")
            if cfg_ver and not state.flow_config_version:
                state.flow_config_version = str(cfg_ver)

            # Обновляем breakpoints из metadata (для отладки)
            if breakpoints:
                state.breakpoints = breakpoints

            flow_config_payload = dict(runtime_flow.config)
            _ = flow_config_payload.pop("resolved_variables", None)
            flow_config = FlowConfig.model_validate(flow_config_payload)

            attach_flow_speech_layers_to_context(ctx, flow_config, params.branch_id)

            final_response = ""

            if params.is_resume and state.interrupt:
                state.content = params.content
                if params.client_tool_results is not None and isinstance(
                    state.interrupt.body, ClientToolsInterrupt
                ):
                    # Transient input хода: раннер закроет батч результатами/отменами и очистит поле.
                    state.client_tool_results = list(params.client_tool_results)

            if flow_config.timeout is not None:
                _flow_t = int(flow_config.timeout)
            else:
                _flow_t = int(get_settings().default_flow_timeout_seconds)
            apply_flow_wall_clock_deadline(state, _flow_t)

            logger.info(
                "flow.process_task.state_checkpoint_before_run",
                session_id=params.session_id,
                messages_count=len(state.messages),
            )
            await self._save_state(
                params.session_id,
                state,
                event_type=WorkflowEventType.run_started,
                payload=RunStartedPayload(
                    flow_id=self.flow_id,
                    branch_id=params.branch_id,
                    task_id=effective_task_id,
                    flow_config_version=state.flow_config_version,
                ),
                snapshot=True,
            )

            cancellation_token = CancellationToken(effective_task_id, self._redis_client)
            set_cancellation_token(cancellation_token)

            try:
                state = await runtime_flow.run(state)
            except FlowCancelled:
                logger.info("flows.channel.flow_cancelled", task_id=effective_task_id)
                await self._save_terminal_state(params.session_id, state, "canceled")
                await emitter.emit_cancelled()
                await self._send_push_notification(
                    params.task_id, params.context_id, "canceled", ""
                )
                return FlowTaskResult(response="", task_state="canceled")
            finally:
                await cancellation_token.cleanup()
                set_cancellation_token(None)

            if state.remote_wait is not None:
                logger.info(
                    "flows.channel.remote_parked",
                    session_id=params.session_id,
                    node_id=state.remote_wait.get("node_id"),
                    a2a_task_id=state.remote_wait.get("a2a_task_id"),
                )
                await self._save_state(params.session_id, state, snapshot=True)
                await self._client_tool_dispatch.clear_pending(state.task_id)
                await self._save_state(params.session_id, state, snapshot=True)
                return FlowTaskResult(response="", task_state=None)

            final_response = state.response or ""

            if state.breakpoint_hit:
                node_id = state.breakpoint_hit
                logger.info("flows.channel.breakpoint_hit", node_id=node_id)

                nodes_value = runtime_flow.config.get("nodes")
                raw_node: JsonValue | None = None
                if isinstance(nodes_value, dict):
                    raw_node = nodes_value.get(node_id)
                node_config = (
                    require_json_object(raw_node, f"runtime_flow.config.nodes.{node_id}")
                    if isinstance(raw_node, dict)
                    else {}
                )
                raw_node_type = node_config.get("node_type", "unknown")
                node_type = raw_node_type if isinstance(raw_node_type, str) else "unknown"
                await self._save_terminal_state(params.session_id, state, "input-required")
                await emitter.emit_breakpoint(node_id, node_type, state.breakpoint_state or {})
                return FlowTaskResult(
                    response="",
                    breakpoint_hit=node_id,
                    breakpoint_state=state.breakpoint_state,
                    task_state="input-required",
                )
            if state.interrupt:
                InterruptManager.enrich_system_from_channel(
                    state,
                    context_id=params.context_id,
                    task_id=effective_task_id,
                )
                ir = state.interrupt
                handoff_kickoff: tuple[
                    HandoffInterrupt, str, str, int, TraceContext | None
                ] | None = None
                if isinstance(ir.body, HandoffInterrupt):
                    handoff_kickoff = await self._handle_handoff(
                        ir.body,
                        emitter,
                        state,
                        params,
                    )
                # Парк parent в леджере обязан предшествовать kickoff child:
                # иначе мгновенный child-каскад успевает handback'нуть в ещё
                # незакоммиченный state — resume приезжает в parent без interrupt,
                # гонка CAS-записей и retry-шторм обоих задач взаимно блокирует
                # сессии цепочки.
                await self._save_terminal_state(params.session_id, state, "input-required")
                await emitter.emit_interrupt(state.interrupt)
                await self._send_push_notification(
                    params.task_id,
                    params.context_id,
                    "input-required",
                    state.interrupt.question,
                )
                if handoff_kickoff is not None:
                    (
                        kickoff_body,
                        kickoff_session_id,
                        kickoff_context_id,
                        kickoff_depth,
                        kickoff_trace,
                    ) = handoff_kickoff
                    await self._handoff_orchestrator_service.kickoff_child_flow(
                        parent_params=params,
                        parent_state=state,
                        body=kickoff_body,
                        child_session_id=kickoff_session_id,
                        child_context_id=kickoff_context_id,
                        child_depth=kickoff_depth,
                        channel_name=self.name,
                        context_data=self.context.to_dict(),
                        trace_context=kickoff_trace,
                    )
            elif state.terminal_task_state == "handback":
                await self._handoff_orchestrator_service.complete_handback(
                    child_state=state,
                    channel_name=self.name,
                    context_data=self.context.to_dict(),
                    trace_context=resolve_active_trace_context(),
                )
                await self._save_terminal_state(params.session_id, state, "completed")
                handback_text = state.response or ""
                await emitter.emit_complete(handback_text, has_artifact=False)
                await self._send_push_notification(
                    params.task_id, params.context_id, "completed", handback_text
                )
            else:
                json_data = parse_json_response_or_none(final_response)
                has_artifact = json_data is not None
                if has_artifact:
                    await emitter.emit_artifact(json.dumps(json_data, ensure_ascii=False))
                await self._run_trigger_output_actions_if_applicable(params, state, flow_config)
                if state.handoff_parent_session_id is not None:
                    # Handoff child, закончивший ход без handback_to_parent, паркуется idle:
                    # диалог в handoff продолжается (user reply routing → child), а завершение
                    # child — только явным handback. Иначе мгновенное completed делало бы
                    # child неканселябельным и мертвым для продолжения разговора.
                    await self._save_terminal_state(params.session_id, state, "input-required")
                    await emitter.emit_input_required(final_response, handoff_continue=True)
                    await self._send_push_notification(
                        params.task_id, params.context_id, "input-required", final_response
                    )
                    messages_count = len(state.messages)
                    logger.info(
                        "flows.state.terminal.state.saved.session",
                        session_id=params.session_id,
                        messages=messages_count,
                        current_nodes=state.current_nodes,
                        interrupt=bool(state.interrupt),
                    )
                    return FlowTaskResult(
                        response=final_response,
                        interrupt=state.interrupt,
                        task_state="input-required",
                    )
                await self._save_terminal_state(params.session_id, state, "completed")
                # HITL closing уже ушёл как operator_reply — не дублировать тот же текст в completed.
                streamed_closing = state.hitl_streamed_closing_text
                complete_text = final_response
                if (
                    isinstance(streamed_closing, str)
                    and streamed_closing.strip() != ""
                    and final_response == streamed_closing
                ):
                    complete_text = ""
                await emitter.emit_complete(complete_text, has_artifact=has_artifact)
                await self._send_push_notification(
                    params.task_id, params.context_id, "completed", final_response
                )

            messages_count = len(state.messages)

            logger.info(
                "flows.state.terminal.state.saved.session",
                session_id=params.session_id,
                messages=messages_count,
                current_nodes=state.current_nodes,
                interrupt=bool(state.interrupt),
            )
            task_state: ExecutionTaskState = "input-required" if state.interrupt else "completed"
            if state.terminal_task_state == "handback":
                task_state = "completed"

            return FlowTaskResult(
                response=final_response,
                interrupt=state.interrupt,
                task_state=task_state,
            )

        except BillingBalanceBlockedError as e:
            logger.error("flows.channel.billing_blocked", error=str(e))
            await self._save_terminal_state(
                params.session_id,
                state,
                "failed",
                error=str(e),
            )
            await emitter.emit_error(str(e))
            await self._send_push_notification(params.task_id, params.context_id, "failed", str(e))
            raise

        except Exception as e:
            logger.error("flows.channel.process_task_failed", error=str(e))
            await self._save_terminal_state(
                params.session_id,
                state,
                "failed",
                error=str(e),
            )
            await emitter.emit_error(str(e))
            await self._send_push_notification(params.task_id, params.context_id, "failed", str(e))
            raise
        finally:
            _ = heartbeat_task.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat_task
            clear_context()

    async def _run_stream_heartbeat(self, emitter: Emitter) -> None:
        """Пока задача работает, публикует A2A heartbeat через тот же emitter."""
        try:
            interval = float(get_settings().stream_heartbeat_interval_seconds)
            sequence = 0
            while True:
                await asyncio.sleep(interval)
                sequence += 1
                try:
                    await emitter.emit_ping(sequence=sequence)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning("flow.stream_heartbeat.emit_failed", task_id=emitter.state.task_id, error=exc)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("flow.stream_heartbeat.stopped", task_id=emitter.state.task_id, error=exc)

    async def _send_push_notification(
        self,
        task_id: str,
        context_id: str,
        task_state: ExecutionTaskState,
        message: str,
    ) -> None:
        """Отправляет push notification через TaskIQ."""
        _ = await enqueue(
            TASK_SEND_TASK_UPDATE,
            task_id,
            context_id,
            task_state,
            message,
            True,
            background_kind="a2a_task",
        )

    async def _handle_handoff(
        self,
        body: HandoffInterrupt,
        emitter: Emitter,
        parent_state: ExecutionState,
        params: PreparedTaskParams,
    ) -> tuple[HandoffInterrupt, str, str, int, TraceContext | None]:
        """
        Синхронизирует handoff-interrupt и готовит kickoff child flow.

        Сам kickoff вызывающий исполняет только после коммита парка parent
        в леджер — возвращает (validated_body, child_session_id,
        child_context_id, child_depth, active_trace).
        """
        orchestrator = self._handoff_orchestrator_service
        validated_body = await orchestrator.validate_handoff_target(body)
        child_depth = orchestrator.assert_handoff_depth_allowed(parent_state)
        parent_state.handoff_depth = child_depth

        child_context_id, child_session_id = orchestrator.build_child_session_ids(
            params.context_id,
            validated_body.target_flow_id,
        )

        active_trace = resolve_active_trace_context()
        initiated_span_id: str | None = None
        if active_trace is not None:
            parent_state.handoff_trace_id = active_trace.trace_id
            initiated_span_id = active_trace.span_id

        InterruptManager.apply_handoff_interrupt(
            parent_state,
            validated_body,
            child_session_id,
        )
        parent_state.child_workflows[child_session_id] = ChildWorkflowLink(
            node_id=validated_body.target_flow_id,
            child_session_id=child_session_id,
            child_flow_id=validated_body.target_flow_id,
            child_flow_branch_id=validated_body.target_branch_id,
            child_execution_branch_id="initial",
            parent_session_id=params.session_id,
            parent_execution_branch_id="initial",
            parent_node_schedule_sequence=1,
            status="running",
            handoff=True,
        )

        span_attrs = handoff_span_attributes(
            phase="initiated",
            parent_session_id=params.session_id,
            child_session_id=child_session_id,
            target_flow_id=validated_body.target_flow_id,
            depth=child_depth,
            trace_id=parent_state.handoff_trace_id,
        )

        async with traced_operation(
            HANDOFF_OP_INITIATED,
            trace_ctx=active_trace,
            operation_category="handoff",
            extra_attributes=span_attrs,
        ):
            _ = show_activity(
                parent_state,
                card_id=card_block_id("handoff", child_session_id),
                title=f"Передача: {validated_body.target_name}",
                status="running",
                detail=validated_body.reason or "",
            )

            await orchestrator.record_handoff_initiated(
                parent_session_id=params.session_id,
                parent_state=parent_state,
                body=validated_body,
                child_session_id=child_session_id,
                child_depth=child_depth,
                trace_id=parent_state.handoff_trace_id,
                span_id=initiated_span_id,
            )
            await emitter.emit_ui_events(parent_state.drain_ui_events())
            await record_handoff_initiated(
                self._redis_client,
                child_session_id=child_session_id,
            )

        if parent_state.interrupt is not None:
            body_with_depth = validated_body.model_copy(update={"depth": child_depth})
            parent_state.interrupt = parent_state.interrupt.model_copy(
                update={"body": body_with_depth}
            )
        return (
            validated_body,
            child_session_id,
            child_context_id,
            child_depth,
            active_trace,
        )

    async def _cancel_handoff_children(
        self,
        state: ExecutionState,
        *,
        visited: set[str] | None = None,
    ) -> None:
        seen = visited if visited is not None else set[str]()
        for key, link in list(state.child_workflows.items()):
            if not link.handoff:
                continue
            if link.status in ("completed", "failed"):
                continue
            child_session_id = link.child_session_id
            if child_session_id in seen:
                continue
            seen.add(child_session_id)
            child_state = await self._get_state(child_session_id)
            if child_state is not None:
                # Кооперативная отмена in-flight child: без ключа runner child
                # добегает до completed поверх canceled и терминальный аппенды сталкиваются.
                _ = await self._redis_client.set(
                    f"cancel:{child_state.task_id}", "1", ttl=CANCEL_KEY_TTL
                )
                await self._cancel_handoff_children(child_state, visited=seen)
                # OCC повторяется с актуальной проекцией, как в _cancel_task_in_state:
                # живой child конкурентно дописывает свой ledger, single-shot append
                # гарантированно проигрывает CAS-гонку.
                for attempt_index in range(5):
                    if child_state.terminal_task_state in (
                        "completed",
                        "failed",
                        "canceled",
                        "rejected",
                    ):
                        break
                    try:
                        await self._save_terminal_state(child_session_id, child_state, "canceled")
                        break
                    except WorkflowConcurrencyError:
                        if attempt_index == 4:
                            raise
                        child_state = await self._get_state(child_session_id)
                        if child_state is None:
                            break
            state.child_workflows[key] = link.model_copy(update={"status": "failed"})

    def _canceled_task_from_state(self, state: ExecutionState) -> Task:
        canceled_status = TaskStatus(
            message=Message(
                message_id=f"status:{state.task_id}:canceled",
                role=Role.ROLE_AGENT,
                parts=[Part(text="Task cancelled")],
            )
        )
        set_task_status_state(canceled_status, TaskState.TASK_STATE_CANCELED)
        return Task(
            id=state.task_id,
            context_id=state.context_id,
            status=canceled_status,
        )

    def _raise_if_not_cancelable(self, state: ExecutionState) -> None:
        """Non-cancelable A2A finals → TaskNotCancelableError.

        ``terminal_task_state`` также хранит parked interrupts (`input-required`,
        `auth-required`, `handback`) — их отменять можно. Нельзя: completed /
        failed / rejected / unknown (canceled — idempotent выше по стеку).
        """
        terminal = state.terminal_task_state
        if terminal is None:
            return
        if terminal in {"input-required", "auth-required", "handback", "canceled"}:
            return
        raise A2AApplicationError(
            A2AErrorCode.TASK_NOT_CANCELABLE,
            f"Task {state.task_id!r} is already in terminal state {terminal!r}",
        )

    async def _cancel_task_in_state(self, lookup_id: str) -> Task | None:
        """Отменяет Task в state (``id`` из CancelTask = task_id или context_id).

        Гонка с worker (OCC / уже completed): Redis cancel flag уже выставлен;
        если ledger уже terminal completed/failed — ``TASK_NOT_CANCELABLE`` (-32002).
        Пока run ещё живой — OCC повторяется с актуальной проекцией (как другие
        durable append'ы), а не утекает наружу как JSON-RPC -32000.
        """
        session_id = await self._resolve_session_id_for_a2a_lookup(lookup_id)

        if session_id is None:
            return None

        children_canceled = False
        for attempt_index in range(5):
            state = await self._get_state(session_id)
            if state is None:
                return None
            if state.terminal_task_state == "canceled":
                return self._canceled_task_from_state(state)
            self._raise_if_not_cancelable(state)
            if not children_canceled:
                await self._cancel_handoff_children(state)
                children_canceled = True
            try:
                await self._save_terminal_state(session_id, state, "canceled")
            except WorkflowConcurrencyError:
                if attempt_index == 4:
                    raise
                continue
            return self._canceled_task_from_state(state)
        raise WorkflowConcurrencyError(
            f"Failed to cancel workflow {session_id!r}"
        )

    # === Обязательные методы (abstract) ===

    @abstractmethod
    async def on_message_send(
        self, params: SendMessageRequest, context: ChannelRequestContext = None
    ) -> Task | Message:
        """
        Отправка сообщения (синхронно).

        Возвращает Task или Message в зависимости от типа запроса.
        """
        pass

    @abstractmethod
    def on_message_stream(
        self, params: SendMessageRequest, context: ChannelRequestContext = None
    ) -> AsyncGenerator[Message | Task | TaskStatusUpdateEvent | TaskArtifactUpdateEvent, None]:
        """
        Отправка сообщения (streaming).

        Yield'ит события по мере генерации.
        """
        raise NotImplementedError

    @abstractmethod
    async def on_get_task(
        self, params: GetTaskRequest, context: ChannelRequestContext = None
    ) -> Task | None:
        """Получение задачи по ID."""
        pass

    @abstractmethod
    async def on_cancel_task(
        self, params: CancelTaskRequest, context: ChannelRequestContext = None
    ) -> Task | None:
        """Отмена задачи."""
        pass

    @abstractmethod
    def on_subscribe_to_task(
        self,
        params: SubscribeToTaskRequest,
        context: ChannelRequestContext = None,
    ) -> AsyncGenerator[Message | Task | TaskStatusUpdateEvent | TaskArtifactUpdateEvent, None]:
        """Подписка на события задачи (SubscribeToTask)."""
        raise NotImplementedError

    async def on_list_tasks(
        self, params: ListTasksRequest, context: ChannelRequestContext = None
    ) -> ListTasksResponse:
        """Список задач flow (по умолчанию не поддерживается)."""
        _ = params, context
        raise NotImplementedError(f"Channel '{self.name}' does not support ListTasks")

    # === Опциональные методы (push notifications) ===

    async def on_create_task_push_notification_config(
        self, params: TaskPushNotificationConfig, context: ChannelRequestContext = None
    ) -> TaskPushNotificationConfig:
        """CreateTaskPushNotificationConfig."""
        _ = params, context
        raise NotImplementedError(f"Channel '{self.name}' does not support push notifications")

    async def on_get_task_push_notification_config(
        self,
        params: GetTaskPushNotificationConfigRequest,
        context: ChannelRequestContext = None,
    ) -> TaskPushNotificationConfig | None:
        """GetTaskPushNotificationConfig."""
        _ = params, context
        raise NotImplementedError(f"Channel '{self.name}' does not support push notifications")

    async def on_list_task_push_notification_configs(
        self,
        params: ListTaskPushNotificationConfigsRequest,
        context: ChannelRequestContext = None,
    ) -> ListTaskPushNotificationConfigsResponse:
        """ListTaskPushNotificationConfigs."""
        _ = params, context
        raise NotImplementedError(f"Channel '{self.name}' does not support push notifications")

    async def on_delete_task_push_notification_config(
        self,
        params: DeleteTaskPushNotificationConfigRequest,
        context: ChannelRequestContext = None,
    ) -> None:
        """DeleteTaskPushNotificationConfig."""
        _ = params, context
        raise NotImplementedError(f"Channel '{self.name}' does not support push notifications")

    # === Опциональные методы (A2A agent-card) ===

    async def on_get_authenticated_extended_card(
        self,
        params: JsonObject,
        context: ChannelRequestContext = None,
    ) -> AgentCard | None:
        """Получение расширенной карточки агента."""
        _ = params, context
        raise NotImplementedError(f"Channel '{self.name}' does not support extended card")

    # === A2A AgentCard (спека) ===

    async def get_agent_card(self, base_url: str) -> JsonObject:
        """Собрать AgentCard (A2A) для этого flow_id."""
        config = self._flow_config or await FlowConfig.current_for_flow(self.flow_id)
        if config is None:
            raise ValueError(f"Flow '{self.flow_id}' not found")

        branches_map = await self._flow_factory.get_branches(self.flow_id)

        card_branch_entries: list[AgentSkill] = []
        for branch_id, branch_cfg in branches_map.items():
            card_branch_entries.append(
                AgentSkill(
                    id=branch_id,
                    name=branch_cfg.name,
                    description=branch_cfg.description,
                    tags=branch_cfg.tags or [],
                    input_modes=list(_INPUT_MEDIA_TYPES),
                    output_modes=list(FLOW_UI_OUTPUT_MEDIA_TYPES),
                )
            )

        if not card_branch_entries:
            card_branch_entries.append(
                AgentSkill(
                    id="default",
                    name=config.name,
                    description=config.description,
                    tags=config.tags or [],
                    input_modes=list(_INPUT_MEDIA_TYPES),
                    output_modes=list(FLOW_UI_OUTPUT_MEDIA_TYPES),
                )
            )

        svc = get_settings().server.name
        agent_url = f"{base_url}/{svc}/api/v1/{config.flow_id}"
        card = AgentCard(
            name=config.name,
            description=config.description,
            version="1.0.0",
            supported_interfaces=[
                AgentInterface(
                    url=agent_url,
                    protocol_binding="JSONRPC",
                    protocol_version="1.0",
                )
            ],
            capabilities=AgentCapabilities(
                streaming=True,
                push_notifications=True,
                extended_agent_card=False,
            ),
            skills=card_branch_entries,
            default_input_modes=list(_INPUT_MEDIA_TYPES),
            default_output_modes=list(FLOW_UI_OUTPUT_MEDIA_TYPES),
        )

        card_dict = require_json_object(MessageToDict(card), "agent.card")
        # A2A 1.0: skills — required. branches — platform extension (тот же список).
        skills_payload = card_dict.get("skills")
        if skills_payload is not None:
            card_dict["branches"] = skills_payload

        # Публичные variables — platform extension (не входит в стандарт A2A)
        public_vars: JsonObject = {}
        flow_variables = config.variables or {}
        for var_name, var_config in flow_variables.items():
            # Объект FlowVariableConfig
            if var_config.public:
                var_value = var_config.value
                var_info: JsonObject = {}

                # Добавляем метаданные если есть
                if var_config.title:
                    var_info["title"] = var_config.title
                if var_config.description:
                    var_info["description"] = var_config.description

                # Обрабатываем значение
                if isinstance(var_value, str) and var_value.startswith("@var:"):
                    var_info["type"] = "reference"
                    var_info["key"] = var_value[5:]
                else:
                    var_info["value"] = var_value

                public_vars[var_name] = var_info

        if public_vars:
            card_dict["variables"] = public_vars

        return card_dict


# =============================================================================
# BaseChannelHandler — для отправки сообщений в каналы (Telegram, Email, Webhook)
# =============================================================================


class BaseChannelHandler(ABC):
    """
    Базовый класс для отправки сообщений в каналы.

    Отличие от BaseChannel:
    - BaseChannel - получение и обработка сообщений ОТ агента
    - BaseChannelHandler - отправка сообщений В канал (Telegram, Email, Webhook)

    Каждый handler реализует методы send_message, send_photo, send_document.
    Метод execute_action - универсальный диспетчер действий.
    """

    channel_type: ChannelType

    @abstractmethod
    async def send_message(
        self,
        recipient: str,
        text: str,
        config: JsonObject,
        variables: JsonObject,
        **kwargs: JsonValue,
    ) -> JsonObject:
        """
        Отправляет текстовое сообщение.

        Аргументы:
            recipient: Получатель (chat_id для Telegram, email для Email)
            text: Текст сообщения
            config: Конфигурация канала (bot_token, parse_mode, etc)
            variables: Переменные для резолвинга @var:
            **kwargs: Дополнительные параметры (reply_to_message_id, etc)

        Возвращает:
            Ответ от API канала
        """
        pass

    @abstractmethod
    async def send_photo(
        self,
        recipient: str,
        photo: str | bytes,
        config: JsonObject,
        variables: JsonObject,
        caption: str | None = None,
        **kwargs: JsonValue,
    ) -> JsonObject:
        """
        Отправляет фото.

        Аргументы:
            recipient: Получатель
            photo: URL или bytes фото
            config: Конфигурация канала
            variables: Переменные
            caption: Подпись к фото
        """
        pass

    @abstractmethod
    async def send_document(
        self,
        recipient: str,
        document: str | bytes,
        config: JsonObject,
        variables: JsonObject,
        caption: str | None = None,
        filename: str | None = None,
        **kwargs: JsonValue,
    ) -> JsonObject:
        """
        Отправляет документ/файл.

        Аргументы:
            recipient: Получатель
            document: URL или bytes документа
            config: Конфигурация канала
            variables: Переменные
            caption: Подпись
            filename: Имя файла
        """
        pass

    async def execute_action(
        self,
        action: str,
        params: JsonObject,
        config: JsonObject,
        variables: JsonObject,
        state: ExecutionState | JsonObject | None = None,
    ) -> JsonObject:
        """
        Универсальный диспетчер действий.

        Вызывает соответствующий метод (send_message, send_photo, etc).

        Аргументы:
            action: Название действия (send_message, send_photo, send_document)
            params: Параметры действия (recipient, text, photo, etc)
            config: Конфигурация канала
            variables: Переменные для резолвинга
            state: ExecutionState (или mapping) — нужен SMS для @state: в body_template

        Возвращает:
            Результат выполнения действия
        """
        _ = state
        recipient = self._require_str_param(params, "recipient")
        if action == "send_message":
            text = self._require_str_param(params, "text")
            kwargs = self._extra_params(params, {"recipient", "text"})
            result = await self.send_message(
                recipient=recipient,
                text=text,
                config=config,
                variables=variables,
                **kwargs,
            )
        elif action == "send_photo":
            photo = self._require_file_param(params, "photo")
            caption = self._optional_str_param(params, "caption")
            kwargs = self._extra_params(params, {"recipient", "photo", "caption"})
            result = await self.send_photo(
                recipient=recipient,
                photo=photo,
                config=config,
                variables=variables,
                caption=caption,
                **kwargs,
            )
        elif action == "send_document":
            document = self._require_file_param(params, "document")
            caption = self._optional_str_param(params, "caption")
            filename = self._optional_str_param(params, "filename")
            kwargs = self._extra_params(
                params,
                {"recipient", "document", "caption", "filename"},
            )
            result = await self.send_document(
                recipient=recipient,
                document=document,
                config=config,
                variables=variables,
                caption=caption,
                filename=filename,
                **kwargs,
            )
        else:
            raise ValueError(
                f"Unknown action '{action}' for channel {self.channel_type.value}. Available: send_message, send_photo, send_document"
            )

        logger.info(
            "flow.channel.output_execute",
            channel=self.channel_type.value,
            action=action,
            recipient=params.get("recipient"),
        )

        return result

    @staticmethod
    def _require_str_param(params: JsonObject, name: str) -> str:
        value = params.get(name)
        if not isinstance(value, str) or not value:
            raise ValueError(f"Channel action parameter {name!r} must be a non-empty string")
        return value

    @staticmethod
    def _require_str_or_int_param(params: JsonObject, name: str) -> str | int:
        value = params.get(name)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        raise ValueError(
            f"Channel action parameter {name!r} must be a non-empty string or integer"
        )

    @staticmethod
    def _optional_str_param(params: JsonObject, name: str) -> str | None:
        value = params.get(name)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError(f"Channel action parameter {name!r} must be a string")
        return value

    @staticmethod
    def _optional_int_param(params: JsonObject, name: str) -> int | None:
        value = params.get(name)
        if value is None:
            return None
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        raise ValueError(f"Channel action parameter {name!r} must be an integer")

    @staticmethod
    def _require_file_param(params: JsonObject, name: str) -> str | bytes:
        value = params.get(name)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, bytes) and value:
            return value
        raise ValueError(f"Channel action parameter {name!r} must be a non-empty string or bytes")

    @staticmethod
    def _extra_params(params: JsonObject, known: set[str]) -> JsonObject:
        return {key: value for key, value in params.items() if key not in known}

    def _resolve_value(self, value: JsonValue, variables: JsonObject) -> JsonValue:
        """Резолвит @var: значения."""
        if not isinstance(value, str):
            return value

        return MappingResolver.resolve_vars_in_string(value, variables)

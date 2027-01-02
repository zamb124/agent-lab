"""
A2AChannel — реализация A2A Protocol 1.0 (protobuf / a2a-sdk 1.x).
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncGenerator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import override

from a2a.helpers.proto_helpers import get_message_text
from a2a.types import (
    CancelTaskRequest,
    DeleteTaskPushNotificationConfigRequest,
    GetTaskPushNotificationConfigRequest,
    GetTaskRequest,
    ListTaskPushNotificationConfigsRequest,
    ListTaskPushNotificationConfigsResponse,
    ListTasksRequest,
    ListTasksResponse,
    Message,
    SendMessageConfiguration,
    SendMessageRequest,
    SubscribeToTaskRequest,
    Task,
    TaskArtifactUpdateEvent,
    TaskPushNotificationConfig,
    TaskState,
    TaskStatusUpdateEvent,
)

from apps.flows.config import get_settings as get_flows_settings
from apps.flows.src.a2a.ingress_message import canceled_event
from apps.flows.src.a2a.share_task_redaction import (
    artifact_event_for_share_viewer,
    task_for_share_viewer,
)
from apps.flows.src.a2a.task_projection_service import A2ATaskProjectionService
from apps.flows.src.channels.base import BaseChannel, requested_branch_id
from apps.flows.src.channels.types import PreparedTaskParams
from apps.flows.src.contracts import (
    ChannelRegistryProtocol,
    FlowFactoryProtocol,
    ToolRegistryProtocol,
)
from apps.flows.src.durable_execution import DurableWorkflowRuntime
from apps.flows.src.files import (
    extract_incoming_a2a_files,
    format_a2a_files_content,
    transcribe_incoming_audio_files,
)
from apps.flows.src.files.audio_input import is_audio_item
from apps.flows.src.files.ssrf_fetch import fetch_public_url_bytes
from apps.flows.src.flow_ui.action import ui_action_from_message
from apps.flows.src.flow_ui.errors import FlowUIShareDenied
from apps.flows.src.flow_ui.projection import assert_fields_outside_redacted
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.flow_dispatch import TurnCheck
from apps.flows.src.services.flow_ui_share_service import FlowUIShareService
from apps.flows.src.services.handoff_orchestrator_service import HandoffOrchestratorService
from apps.flows.src.services.hitl_conversation_service import HitlConversationService
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import OperatorTaskInterrupt
from apps.flows.src.streaming import Emitter
from apps.flows.src.streaming.base import StreamEvent
from apps.flows.src.streaming.subscriber import EventSubscriber
from apps.idle.tasks.task_names import TASK_SEND_TASK_UPDATE
from core.a2a import (
    A2AApplicationError,
    A2AErrorCode,
    is_terminal_a2a_task_state,
    mapping_from_struct,
)
from core.a2a.client_tools import client_tool_results_from_message
from core.a2a.pending_call import PlatformA2APendingCall
from core.a2a.remote_headers import open_remote_headers
from core.authz.service import AuthzService
from core.capabilities.cancellation import TaskCancellation
from core.clients.a2a_client import A2AClient, A2AClientError
from core.clients.redis_client import RedisClient
from core.context import require_context
from core.files.create_spec import FileCreateSpec, FilePostCreate, FileSourceKind, FileSourceRef
from core.files.file_ref import FileRef, file_id_from_download_url, stored_file_ref
from core.files.object_store.policy import authorize_file
from core.files.object_store.principals import SessionPrincipal
from core.files.registry import default_retention_for_source
from core.files.service import FilesService
from core.logging import get_logger
from core.mail.service import MailService
from core.models.context_models import Context
from core.models.flow_ui_share import FlowUIShareGrant
from core.tasks import enqueue
from core.tasks.push_notifications import (
    delete_push_config,
    get_push_config,
    list_push_configs,
    set_push_config,
)
from core.types import JsonObject
from core.variables.service import VariablesService
from core.worktracker.models import WorkItem, build_conversation_ref

logger = get_logger(__name__)


type TurnAdmission = Callable[[], Awaitable[TurnCheck | None]]


def _task_needs_live_subscribe_tail(task: Task) -> bool:
    """True — после snapshot нужен live Redis tail (задача ещё не terminal)."""
    if not task.HasField("status"):
        return True
    return not is_terminal_a2a_task_state(task.status.state)


def _status_timestamp_after(params: ListTasksRequest) -> datetime | None:
    if not params.HasField("status_timestamp_after"):
        return None
    timestamp = params.status_timestamp_after
    instant = timestamp.ToDatetime(tzinfo=UTC)
    # В PostgreSQL точность до микросекунд. Для нижней границы округляем вверх.
    if timestamp.nanos % 1_000:
        try:
            instant += timedelta(microseconds=1)
        except OverflowError as exc:
            raise ValueError("statusTimestampAfter exceeds database precision") from exc
    return instant


def _history_limit(params: SendMessageConfiguration | GetTaskRequest | ListTasksRequest) -> int | None:
    if not params.HasField("history_length"):
        return None
    if params.history_length < 0:
        raise ValueError("historyLength must be non-negative")
    return params.history_length


def _limit_history(task: Task, limit: int | None) -> Task:
    if limit is not None and len(task.history) > limit:
        del task.history[:len(task.history) - limit]
    return task


def _message_metadata(params: SendMessageRequest) -> JsonObject | None:
    if not params.HasField("metadata"):
        return None
    return mapping_from_struct(params.metadata)


def _stream_event_for_share_viewer(
    event: StreamEvent, grant: FlowUIShareGrant | None
) -> StreamEvent:
    if isinstance(event, TaskArtifactUpdateEvent):
        return artifact_event_for_share_viewer(event, grant)
    return event


class A2AChannel(BaseChannel):
    """A2A канал коммуникации (Protocol 1.0)."""

    name: str = "a2a"

    def __init__(
        self,
        flow_id: str,
        context: Context | None = None,
        flow_config: FlowConfig | None = None,
        *,
        a2a_client: A2AClient,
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
        flow_ui_share_service: FlowUIShareService,
        hitl_conversation_service: HitlConversationService,
        files_service: FilesService,
    ) -> None:
        super().__init__(
            flow_id,
            context=context,
            flow_config=flow_config,
            variables_service=variables_service,
            authz_service=authz_service,
            workflow_runtime=workflow_runtime,
            redis_client=redis_client,
            handoff_orchestrator_service=handoff_orchestrator_service,
            flow_factory=flow_factory,
            tool_registry=tool_registry,
            projection_service=projection_service,
            channel_registry=channel_registry,
            mail_service=mail_service,
        )
        self._a2a_client: A2AClient = a2a_client
        self._flow_ui_share_service: FlowUIShareService = flow_ui_share_service
        self._hitl_conversation_service: HitlConversationService = hitl_conversation_service
        self._files_service: FilesService = files_service

    def _share_grant_id(self) -> str | None:
        raw = self.context.metadata.get("flow_ui_share_grant_id") if self.context else None
        return raw if isinstance(raw, str) and raw else None

    async def _authorize_share(
        self,
        *,
        context_id: str,
        require_editor: bool,
    ) -> FlowUIShareGrant | None:
        grant_id = self._share_grant_id()
        if grant_id is None:
            return None
        if self.context is None or self.context.active_company is None:
            raise FlowUIShareDenied("Flow UI share requires an active company")
        return await self._flow_ui_share_service.authorize(
            grant_id=grant_id,
            company_id=self.context.active_company.company_id,
            flow_id=self.flow_id,
            context_id=context_id,
            require_editor=require_editor,
        )

    async def _authorize_message_or_permissions(
        self,
        params: SendMessageRequest,
        metadata: JsonObject | None,
    ) -> FlowUIShareGrant | None:
        grant_id = self._share_grant_id()
        if grant_id is None:
            await self.check_permissions(
                require_context().user.user_id,
                requested_branch_id(metadata) or "default",
            )
            return None
        # Любое сообщение продолжает чужую сессию — нужен editor grant на её context_id.
        context_id = params.message.context_id.strip()
        if not context_id:
            raise FlowUIShareDenied("Shared sessions require message.context_id")
        return await self._authorize_share(context_id=context_id, require_editor=True)

    def _task_access_scope(self) -> tuple[str, str]:
        context = require_context()
        if context.active_company is None:
            raise ValueError("A2A task access requires active_company")
        user_id = context.user.user_id
        if user_id.strip() == "":
            raise ValueError("A2A task access requires authenticated user")
        return context.active_company.company_id, user_id

    async def _operator_task_interrupt_state(
        self, *, company_id: str, context_id: str
    ) -> ExecutionState | None:
        state = await self._workflow_runtime.get_state(
            self._generate_session_id(context_id),
            company_id=company_id,
        )
        if state is None:
            return None
        if state.interrupt is None or not isinstance(
            state.interrupt.body, OperatorTaskInterrupt
        ):
            return None
        return state

    async def _load_hitl_parked_task(self, *, company_id: str, task_id: str) -> Task | None:
        """Company-scoped Task when the session is parked on OperatorTaskInterrupt.

        Owner filter would hide the customer's parked task from a queue member
        opening the WorkItem card. Share grants keep their own context path.
        """
        task = await A2ATaskProjection.any_task_in_company(
            company_id=company_id,
            task_id=task_id,
        )
        if task is None:
            return None
        scoped = await A2ATaskProjection.any_task_for_context(
            company_id=company_id,
            flow_id=self.flow_id,
            context_id=task.context_id,
            task_id=task_id,
        )
        if scoped is None:
            return None
        parked = await self._operator_task_interrupt_state(
            company_id=company_id,
            context_id=scoped.context_id,
        )
        if parked is None:
            return None
        return scoped

    async def _load_projected_task(self, task_id: str) -> Task | None:
        company_id, owner_user_id = self._task_access_scope()
        share_context = (
            self.context.metadata.get("flow_ui_share_context_id")
            if self.context is not None
            else None
        )
        if self._share_grant_id() is not None:
            if not isinstance(share_context, str) or not share_context:
                raise FlowUIShareDenied("Flow UI share token has no context scope")
            grant = await self._authorize_share(
                context_id=share_context,
                require_editor=False,
            )
            task = await A2ATaskProjection.any_task_for_context(
                company_id=company_id,
                flow_id=self.flow_id,
                context_id=share_context,
                task_id=task_id,
            )
        else:
            grant = None
            task = await A2ATaskProjection.any_task_for_owner(
                company_id=company_id,
                owner_user_id=owner_user_id,
                task_id=task_id,
            )
            if task is None:
                task = await self._load_hitl_parked_task(
                    company_id=company_id,
                    task_id=task_id,
                )
        if task is None:
            return None
        return task_for_share_viewer(task, grant)

    async def _projected_task(self, task_id: str) -> Task:
        task = await self._load_projected_task(task_id)
        if task is None:
            raise RuntimeError(f"Durable A2A Task {task_id!r} was not materialized")
        return task

    async def _share_grant_for_context(self, context_id: str) -> FlowUIShareGrant | None:
        if self._share_grant_id() is None:
            return None
        return await self._authorize_share(context_id=context_id, require_editor=False)

    async def _task_updates(
        self, task_id: str, *, after_sequence: int, grant: FlowUIShareGrant | None,
        honor_client_tools_wait: bool = False,
    ) -> AsyncGenerator[StreamEvent, None]:
        company_id, _ = self._task_access_scope()
        updates = EventSubscriber(self._redis_client).updates(
            company_id=company_id,
            task_id=task_id,
            after_sequence=after_sequence,
            timeout=float(get_flows_settings().default_flow_timeout_seconds),
            honor_client_tools_wait=honor_client_tools_wait,
        )
        async with contextlib.aclosing(updates):
            async for event in updates:
                yield _stream_event_for_share_viewer(event, grant)

    @override
    async def send_to_user(
        self,
        content: str,
        buttons: list[str] | None = None,
        attachments: list[JsonObject] | None = None,
    ) -> None:
        _ = buttons, attachments
        if not self.context:
            logger.warning("flows.cannot.send_to_user.context.available")
            return

        task_id = self.context.metadata.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("A2AChannel.send_to_user requires context.metadata.task_id")
        context_id = self.context.metadata.get("context_id")
        if not isinstance(context_id, str) or not context_id:
            raise ValueError("A2AChannel.send_to_user requires context.metadata.context_id")
        session_id = self._generate_session_id(context_id)

        exec_state = ExecutionState.model_validate(
            {
                "task_id": task_id,
                "context_id": context_id,
                "session_id": session_id,
                "user_id": self.context.user.user_id,
                "user_groups": self._get_user_groups_from_context(self.context),
            }
        )
        emitter = Emitter.open(self._projection_service, exec_state)
        await emitter.emit_text(content, append=False, last_chunk=True)

    async def _handle_takeover_user_reply(
        self,
        prepared: PreparedTaskParams,
    ) -> Task:
        if self.context is None or self.context.active_company is None:
            raise ValueError("A2A takeover reply requires active_company in context")
        company_id = self.context.active_company.company_id

        work_item_id = prepared.takeover_work_item_id
        if work_item_id is None:
            raise ValueError("takeover_work_item_id is required for takeover user reply")

        item = await WorkItem.require_in_company(company_id, work_item_id)
        ref = build_conversation_ref(item)
        if ref is None:
            raise ValueError(f"WorkItem {work_item_id!r} without a session conversation reference")
        parked_task_id = ref.a2a_task_id
        if not isinstance(parked_task_id, str) or parked_task_id.strip() == "":
            raise ValueError(f"WorkItem {work_item_id!r} without a2a_task_id for takeover reply")
        parked_state = await self._operator_task_interrupt_state(
            company_id=company_id,
            context_id=ref.context_id,
        )
        if parked_state is None:
            raise ValueError("takeover user reply requires parked OperatorTaskInterrupt")
        interrupt = parked_state.interrupt
        if interrupt is None:
            raise ValueError("takeover user reply requires parked OperatorTaskInterrupt")
        if parked_state.task_id != parked_task_id:
            parked_state = parked_state.model_copy(update={"task_id": parked_task_id})
        _ = await self._hitl_conversation_service.append_user_message(
            company_id=company_id,
            work_item_id=work_item_id,
            ref=ref,
            user_id=self.context.user.user_id,
            text=prepared.content,
            source_message_id=prepared.message.message_id,
        )
        logger.info("flows.on_message_stream.takeover.user.reply.appended", task_id=prepared.task_id, work_item=work_item_id)
        # The operator ledger and A2A history have distinct consumers. A retry
        # repairs a missing acknowledgement without duplicating either message.
        incoming = Message()
        incoming.CopyFrom(prepared.message)
        incoming.task_id = parked_task_id
        incoming.context_id = ref.context_id
        _ = await A2ATaskProjection.append_ingress_user_message(
            company_id=company_id, task_id=parked_task_id, message=incoming,
        )
        emitter = await Emitter.create_ensured(self._projection_service, parked_state)
        await emitter.emit_interrupt(interrupt)
        parked_task = await self._projected_task(parked_task_id)
        if not parked_task.HasField("status"):
            raise ValueError("takeover user reply requires parked task status")
        return parked_task

    async def _persist_incoming_a2a_files(self, message: Message) -> tuple[list[FileRef], str]:
        """Part.raw → S3; Part.url platform download → file_id; external url → SSRF-safe fetch."""
        incoming = extract_incoming_a2a_files(message)
        if not incoming:
            return [], ""

        if not self.context or not self.context.active_company:
            raise ValueError(
                "A2A attachment upload requires active_company in the request context"
            )

        company_id = self.context.active_company.company_id
        files_data: list[FileRef] = []

        context_id = message.context_id.strip()
        if not context_id:
            raise ValueError("A2A Part.raw/url requires message.context_id for FLOW_SESSION")
        session_id = f"{self.flow_id}:{context_id}"

        actor = SessionPrincipal.from_context(self.context, company_id)
        for part_index, inc in enumerate(incoming):
            data = inc.data
            content_type = inc.content_type
            linked_file_id = file_id_from_download_url(inc.uri) if inc.uri and data is None else None
            if linked_file_id:
                record = await self._files_service.get_optional(linked_file_id)
                if record is None or record.deleted_at is not None or record.company_id != company_id:
                    raise ValueError("Part.url file is unavailable")
                await authorize_file(record, actor, self._authz_service)
                files_data.append(stored_file_ref(record))
                continue
            if actor.public_embed_session_id is not None:
                # Reject before fetching or persisting bytes without an upload grant.
                raise ValueError("Public attachments require a session upload")
            if data is None:
                if not inc.uri:
                    raise ValueError("Part.url has no uri")
                # External URL: SSRF-safe fetch in channel persist path.
                data, fetched_ct = await fetch_public_url_bytes(inc.uri)
                if content_type is None or not content_type.strip():
                    content_type = fetched_ct

            if not content_type or not content_type.strip():
                raise ValueError("Part.raw/url content_type (media_type) is required for state.files")
            spec = FileCreateSpec(
                source_kind=FileSourceKind.FLOW_SESSION,
                source_ref=FileSourceRef(
                    session_id=session_id,
                    flow_id=self.flow_id,
                    message_id=message.message_id or None,
                    delivery_id=f"a2a:{part_index}" if message.message_id else None,
                ),
                retention=default_retention_for_source(FileSourceKind.FLOW_SESSION),
                post_create=FilePostCreate(is_public=False),
            )
            record = await self._files_service.create(
                spec=spec,
                data=data,
                original_name=inc.original_name,
                content_type=content_type.strip(),
            )
            await authorize_file(record, actor, self._authz_service)
            files_data.append(stored_file_ref(record))

        return files_data, format_a2a_files_content(files_data)

    async def _transcribe_incoming_audio(self, files_data: list[FileRef]) -> str:
        if not self.context or not self.context.active_company:
            raise ValueError(
                "Auto-STT of incoming audio attachments requires active_company in the request context"
            )
        return await transcribe_incoming_audio_files(
            files_service=self._files_service,
            files_data=files_data,
            company_id=self.context.active_company.company_id,
        )

    async def _prepare_a2a_params(
        self,
        params: SendMessageRequest,
        metadata: JsonObject | None,
        share_grant: FlowUIShareGrant | None,
        files: list[FileRef] | None,
        admit: TurnAdmission | None,
    ) -> PreparedTaskParams:
        message = params.message
        content = get_message_text(message)
        ui_action = ui_action_from_message(message)
        client_tool_results_msg = client_tool_results_from_message(message)
        if ui_action is not None and share_grant is not None:
            assert_fields_outside_redacted(ui_action.fields, share_grant.redacted_paths)

        # Public sessions can only reference existing uploads. Validate their
        # ownership before charging. Other callers can initiate an external fetch.
        visitor = self.context is not None and self.context.visitor_scope is not None
        before_accept = await admit() if admit is not None and not visitor else None
        files_data, files_content_suffix = await self._persist_incoming_a2a_files(message)
        if admit is not None and visitor:
            before_accept = await admit()
        if before_accept is not None and any(is_audio_item(file) for file in files_data):
            # Audio starts metered work before the text task exists.
            await before_accept()
            before_accept = None
        if files_data:
            audio_transcript_suffix = await self._transcribe_incoming_audio(files_data)
            if audio_transcript_suffix:
                content += audio_transcript_suffix
        if files_content_suffix:
            content += files_content_suffix

        prepared = await self._prepare_task_params(
            content=content,
            message=message,
            metadata=metadata,
            files_data=files_data if files is None else [*files_data, *files],
            ui_action=ui_action,
            share_grant=share_grant,
            client_tool_results=client_tool_results_msg,
        )
        prepared.before_accept = before_accept
        return prepared

    async def _register_push_from_send_configuration(
        self,
        params: SendMessageRequest,
        *,
        task_id: str,
    ) -> None:
        """A2A 1.0: configuration.task_push_notification_config до старта task."""
        if self._share_grant_id() is not None:
            if params.HasField("configuration") and params.configuration.HasField(
                "task_push_notification_config"
            ):
                raise FlowUIShareDenied("Shared sessions cannot register push endpoints")
            return
        if not params.HasField("configuration"):
            return
        configuration = params.configuration
        if not configuration.HasField("task_push_notification_config"):
            return
        push_cfg = TaskPushNotificationConfig()
        push_cfg.CopyFrom(configuration.task_push_notification_config)
        push_cfg.task_id = task_id
        if not push_cfg.url.strip():
            raise ValueError("SendMessageConfiguration.task_push_notification_config.url is required")
        _ = await set_push_config(push_cfg)

    async def submit_event(
        self, params: SendMessageRequest, *, files: list[FileRef] | None, schedule_task_id: str | None,
    ) -> Task:
        """События платформы поступают с уже привязанными файлами и инициатором."""
        if not params.configuration.return_immediately:
            raise ValueError("Platform events require returnImmediately")
        task, _ = await self._start_message(
            params, _message_metadata(params), None, files=files, schedule_task_id=schedule_task_id,
        )
        return task

    async def _start_message(
        self, params: SendMessageRequest, metadata: JsonObject | None, grant: FlowUIShareGrant | None,
        *, files: list[FileRef] | None = None, schedule_task_id: str | None = None,
        trial_version: str | None = None, admit: TurnAdmission | None = None,
    ) -> tuple[Task, int | None]:
        """Кадр хода и позиция, с которой читать его обновления."""
        limit = _history_limit(params.configuration)
        prepared = await self._prepare_a2a_params(params, metadata, grant, files, admit)
        if trial_version is not None and (
            prepared.flow_id != self.flow_id or prepared.context_id != params.message.context_id
            or prepared.task_id != params.message.task_id or prepared.branch_id != "default"
            or grant is not None or prepared.is_resume or prepared.takeover_work_item_id is not None
        ):
            raise ValueError("Assistant trial requires its own task and context")
        task_id = prepared.task_id
        await self._register_push_from_send_configuration(params, task_id=task_id)
        if prepared.takeover_work_item_id is not None:
            if schedule_task_id is not None:
                raise ValueError("Scheduled message cannot reply to an operator takeover")
            if prepared.before_accept is not None:
                await prepared.before_accept()
            parked = await self._handle_takeover_user_reply(prepared)
            return _limit_history(parked, limit), None

        snapshot, sequence = await self._enqueue_task(
            prepared, schedule_task_id=schedule_task_id, trial_version=trial_version,
        )
        return _limit_history(task_for_share_viewer(snapshot, grant), limit), sequence

    async def on_message_send(
        self, params: SendMessageRequest, *, trial_version: str | None = None,
        admit: TurnAdmission | None = None,
    ) -> Task:
        metadata = _message_metadata(params)
        grant = await self._authorize_message_or_permissions(params, metadata)
        task, sequence = await self._start_message(params, metadata, grant, trial_version=trial_version, admit=admit)
        if sequence is None or params.configuration.return_immediately:
            return task
        async for _ in self._task_updates(task.id, after_sequence=sequence, grant=grant):
            pass
        return _limit_history(await self._projected_task(task.id), _history_limit(params.configuration))

    async def on_message_stream(
        self, params: SendMessageRequest, *, admit: TurnAdmission | None = None,
    ) -> AsyncGenerator[Message | Task | TaskStatusUpdateEvent | TaskArtifactUpdateEvent, None]:
        metadata = _message_metadata(params)
        grant = await self._authorize_message_or_permissions(params, metadata)
        task, sequence = await self._start_message(params, metadata, grant, admit=admit)
        yield task
        if sequence is None:
            return
        async with contextlib.aclosing(
            self._task_updates(task.id, after_sequence=sequence, grant=grant)
        ) as updates:
            async for event in updates:
                yield event

    async def on_get_task(
        self, params: GetTaskRequest
    ) -> Task | None:
        limit = _history_limit(params)
        task = await self._load_projected_task(params.id)
        return _limit_history(task, limit) if task is not None else None

    async def on_cancel_task(
        self, params: CancelTaskRequest
    ) -> Task | None:
        logger.info("flows.a2a.task_cancel", task_id=params.id)

        accessible = await self.on_get_task(GetTaskRequest(id=params.id))
        if accessible is None:
            return None
        if self._share_grant_id() is not None:
            _ = await self._authorize_share(
                context_id=accessible.context_id,
                require_editor=True,
            )

        if accessible.status.state == TaskState.TASK_STATE_CANCELED:
            return accessible
        if is_terminal_a2a_task_state(accessible.status.state):
            raise A2AApplicationError(A2AErrorCode.TASK_NOT_CANCELABLE)
        company_id, _ = self._task_access_scope()
        cancel_task_id = accessible.id
        session_id = await A2ATaskProjection.require_session_id(
            company_id=company_id, task_id=cancel_task_id,
        )
        await TaskCancellation(company_id, cancel_task_id, self._redis_client).cancel()
        await self._cancel_task_in_state(session_id=session_id, task_id=cancel_task_id)

        # Propagate cancel к припаркованным remote A2A-детям (RemoteFlowNode,
        # CodeAgentNode): consume pending-строки + best-effort CancelTask на
        # удалённую сторону. Continuation не ставится — родитель уже терминален.
        canceled_children = await PlatformA2APendingCall.cancel_for_parent(
            service="flows", parent_task_id=cancel_task_id
        )
        for child in canceled_children:
            headers = open_remote_headers(child.continuation_kwargs.get("remote_headers_encrypted"))
            with contextlib.suppress(A2AClientError):
                _ = await self._a2a_client.cancel_task(
                    child.base_url, child.a2a_task_id, headers=headers, external=headers is not None,
                )

        _ = await self._projection_service.publish(
            company_id=company_id,
            event=canceled_event(cancel_task_id, accessible.context_id),
        )
        _ = await enqueue(
            TASK_SEND_TASK_UPDATE,
            accessible.id,
            accessible.context_id,
            "canceled",
            "Task cancelled",
            True,
            background_kind="a2a_task",
        )

        return await self._projected_task(accessible.id)

    async def on_subscribe_to_task(
        self,
        params: SubscribeToTaskRequest,
    ) -> AsyncGenerator[Message | Task | TaskStatusUpdateEvent | TaskArtifactUpdateEvent, None]:
        """Первый кадр и курсор читаются вместе, хвост начинается строго после него."""
        task = await self.on_get_task(GetTaskRequest(id=params.id))
        if task is None:
            raise A2AApplicationError(A2AErrorCode.TASK_NOT_FOUND)
        if not _task_needs_live_subscribe_tail(task):
            yield task
            return
        grant = await self._share_grant_for_context(task.context_id)
        company_id, _ = self._task_access_scope()
        snapshot, sequence = await A2ATaskProjection.require_any_task_with_sequence(
            company_id=company_id, task_id=task.id,
        )
        yield task_for_share_viewer(snapshot, grant)
        if not _task_needs_live_subscribe_tail(snapshot):
            return
        async with contextlib.aclosing(self._task_updates(
            task.id, after_sequence=sequence, grant=grant, honor_client_tools_wait=True,
        )) as updates:
            async for event in updates:
                yield event

    async def on_list_tasks(
        self, params: ListTasksRequest
    ) -> ListTasksResponse:
        """ListTasks from the durable lossless query projection."""
        ctx = require_context()
        user_id = ctx.user.user_id
        if not user_id:
            raise ValueError("ListTasks requires authenticated user")

        offset = 0
        if params.page_token.strip():
            try:
                offset = int(params.page_token.strip())
            except ValueError as exc:
                raise ValueError("Invalid ListTasks page_token") from exc
            if offset < 0:
                raise ValueError("page_token must be >= 0")

        history_limit = _history_limit(params)
        status_after = _status_timestamp_after(params)
        page_size = params.page_size if params.HasField("page_size") else 50
        if not 1 <= page_size <= 100:
            raise ValueError("pageSize must be between 1 and 100")

        if ctx.active_company is None:
            raise ValueError("ListTasks requires active_company")
        share_context = ctx.metadata.get("flow_ui_share_context_id")
        share_grant: FlowUIShareGrant | None = None
        if self._share_grant_id() is not None:
            if not isinstance(share_context, str) or not share_context:
                raise FlowUIShareDenied("Flow UI share token has no context scope")
            if params.context_id and params.context_id != share_context:
                raise FlowUIShareDenied("ListTasks context is outside the share grant")
            share_grant = await self._authorize_share(
                context_id=share_context,
                require_editor=False,
            )
            page = await A2ATaskProjection.tasks_for_context_and_total_by_created_at_asc(
                company_id=ctx.active_company.company_id,
                flow_id=self.flow_id,
                context_id=share_context,
                task_state=int(params.status) if params.status else None,
                status_timestamp_after=status_after,
                limit=page_size,
                offset=offset,
            )
        else:
            if params.context_id:
                page = await A2ATaskProjection.tasks_for_owner_context_and_total_by_created_at_asc(
                    company_id=ctx.active_company.company_id,
                    owner_user_id=user_id,
                    flow_id=self.flow_id,
                    context_id=params.context_id,
                    task_state=int(params.status) if params.status else None,
                    status_timestamp_after=status_after,
                    limit=page_size,
                    offset=offset,
                )
            else:
                page = await A2ATaskProjection.tasks_for_owner_and_total_by_updated_at_desc(
                    company_id=ctx.active_company.company_id,
                    owner_user_id=user_id,
                    flow_id=self.flow_id,
                    task_state=int(params.status) if params.status else None,
                    status_timestamp_after=status_after,
                    limit=page_size,
                    offset=offset,
                )
            context_id = params.context_id.strip() if params.context_id else ""
            if page.total == 0 and context_id:
                parked = await self._operator_task_interrupt_state(
                    company_id=ctx.active_company.company_id,
                    context_id=context_id,
                )
                if parked is not None:
                    page = await A2ATaskProjection.tasks_for_context_and_total_by_created_at_asc(
                        company_id=ctx.active_company.company_id,
                        flow_id=self.flow_id,
                        context_id=context_id,
                        task_state=int(params.status) if params.status else None,
                        status_timestamp_after=status_after,
                        limit=page_size,
                        offset=offset,
                    )
        tasks = [task for task, _ in await A2ATaskProjection.snapshots_with_artifacts_by_ordinal_asc(page.items)]
        total = page.total

        # next_page_token REQUIRED в A2A 1.0 (пустая строка = конец списка)
        response = ListTasksResponse(
            page_size=page_size,
            total_size=total,
            next_page_token="",
        )
        for task in tasks:
            if not params.include_artifacts and task.artifacts:
                del task.artifacts[:]
            response.tasks.append(_limit_history(task_for_share_viewer(task, share_grant), history_limit))

        next_offset = offset + len(tasks)
        if next_offset < total:
            response.next_page_token = str(next_offset)
        return response

    async def on_create_task_push_notification_config(
        self, params: TaskPushNotificationConfig
    ) -> TaskPushNotificationConfig:
        if self._share_grant_id() is not None:
            raise FlowUIShareDenied("Shared sessions cannot manage push endpoints")
        config = await set_push_config(params)
        logger.info("flows.a2a.push_config_set", task_id=params.task_id)
        return config

    async def on_get_task_push_notification_config(
        self,
        params: GetTaskPushNotificationConfigRequest,
    ) -> TaskPushNotificationConfig | None:
        if self._share_grant_id() is not None:
            raise FlowUIShareDenied("Shared sessions cannot manage push endpoints")
        config = await get_push_config(params)
        logger.info("flows.a2a.push_config_get", task_id=params.task_id)
        return config

    async def on_list_task_push_notification_configs(
        self,
        params: ListTaskPushNotificationConfigsRequest,
    ) -> ListTaskPushNotificationConfigsResponse:
        if self._share_grant_id() is not None:
            raise FlowUIShareDenied("Shared sessions cannot manage push endpoints")
        result = await list_push_configs(params)
        logger.info("flows.list.push.notification.configs.task", task_id=params.task_id, configs_count=len(result.configs))
        return result

    async def on_delete_task_push_notification_config(
        self,
        params: DeleteTaskPushNotificationConfigRequest,
    ) -> None:
        if self._share_grant_id() is not None:
            raise FlowUIShareDenied("Shared sessions cannot manage push endpoints")
        await delete_push_config(params)
        logger.info(
            "flows.a2a.push_config_deleted",
            config_id=params.id,
            task_id=params.task_id,
        )

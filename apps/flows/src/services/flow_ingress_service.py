"""Создание каналов A2A и отправка событий платформы."""

from __future__ import annotations

import uuid
from typing import final

from a2a.types import Message, Part, SendMessageConfiguration, SendMessageRequest, Task
from a2a.types.a2a_pb2 import ROLE_USER

from apps.flows.src.a2a.task_projection_service import A2ATaskProjectionService
from apps.flows.src.channels.a2a import A2AChannel
from apps.flows.src.channels.trigger_telegram_channel import TelegramInboundChannel
from apps.flows.src.contracts import ChannelRegistryProtocol
from apps.flows.src.durable_execution import DurableWorkflowRuntime
from apps.flows.src.message_identity import turn_message_id
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.services.flow_factory import FlowFactory
from apps.flows.src.services.flow_ui_share_service import FlowUIShareService
from apps.flows.src.services.handoff_orchestrator_service import HandoffOrchestratorService
from apps.flows.src.services.hitl_conversation_service import HitlConversationService
from apps.flows.src.tools.registry import ToolRegistry
from core.a2a import struct_from_mapping
from core.authz.service import AuthzService
from core.clients.a2a_client import A2AClient
from core.clients.redis_client import RedisClient
from core.context import reset_context, set_context
from core.files.file_ref import FileRef
from core.files.service import FilesService
from core.mail.service import MailService
from core.models.context_models import Context
from core.types import JsonObject
from core.variables.service import VariablesService


@final
class FlowIngressService:
    """Собирает канал на время одного вызова."""

    def __init__(
        self,
        *,
        a2a_client: A2AClient,
        variables_service: VariablesService,
        authz_service: AuthzService,
        workflow_runtime: DurableWorkflowRuntime,
        redis_client: RedisClient,
        handoff_orchestrator_service: HandoffOrchestratorService,
        flow_factory: FlowFactory,
        tool_registry: ToolRegistry,
        a2a_task_projection_service: A2ATaskProjectionService,
        channel_registry: ChannelRegistryProtocol,
        mail_service: MailService,
        flow_ui_share_service: FlowUIShareService,
        hitl_conversation_service: HitlConversationService,
        files_service: FilesService,
    ) -> None:
        self._a2a_client = a2a_client
        self._variables_service = variables_service
        self._authz_service = authz_service
        self._workflow_runtime = workflow_runtime
        self._redis_client = redis_client
        self._handoff_orchestrator_service = handoff_orchestrator_service
        self._flow_factory = flow_factory
        self._tool_registry = tool_registry
        self._projection_service = a2a_task_projection_service
        self._channel_registry = channel_registry
        self._mail_service = mail_service
        self._flow_ui_share_service = flow_ui_share_service
        self._hitl_conversation_service = hitl_conversation_service
        self._files_service = files_service

    def channel(
        self,
        flow_id: str,
        *,
        context: Context | None = None,
        channel_name: str = "a2a",
        flow_config: FlowConfig | None = None,
    ) -> A2AChannel:
        if channel_name == "a2a":
            channel_type = A2AChannel
        elif channel_name == "telegram":
            channel_type = TelegramInboundChannel
        else:
            raise ValueError(f"Unknown channel: {channel_name}")
        return channel_type(
            flow_id,
            context=context,
            flow_config=flow_config,
            a2a_client=self._a2a_client,
            variables_service=self._variables_service,
            authz_service=self._authz_service,
            workflow_runtime=self._workflow_runtime,
            redis_client=self._redis_client,
            handoff_orchestrator_service=self._handoff_orchestrator_service,
            flow_factory=self._flow_factory,
            tool_registry=self._tool_registry,
            projection_service=self._projection_service,
            channel_registry=self._channel_registry,
            mail_service=self._mail_service,
            flow_ui_share_service=self._flow_ui_share_service,
            hitl_conversation_service=self._hitl_conversation_service,
            files_service=self._files_service,
        )

    async def start_text(
        self,
        *,
        flow_id: str,
        context: Context,
        content: str,
        context_id: str | None = None,
        task_id: str | None = None,
        branch_id: str = "default",
        metadata: JsonObject | None = None,
        message_metadata: JsonObject | None = None,
        files_data: list[FileRef] | None = None,
        channel_name: str = "a2a",
        schedule_task_id: str | None = None,
        scheduled_title: str | None = None,
    ) -> Task:
        """У триггера и входящих сотрудника есть собственный источник полномочий."""
        request_metadata = dict(metadata) if metadata is not None else {}
        request_metadata["branch"] = branch_id
        identity = task_id if task_id is not None else str(uuid.uuid4())
        message = Message(
            role=ROLE_USER,
            message_id=turn_message_id(None, content, identity),
            task_id=identity,
            context_id=context_id if context_id is not None else str(uuid.uuid4()),
            parts=[Part(text=content)],
        )
        # Only explicit, public turn provenance belongs in Task.history.
        # Runtime metadata can include private context and must not be copied wholesale.
        public_metadata = dict(message_metadata or {})
        if scheduled_title is not None:
            public_metadata["scheduled_title"] = scheduled_title
        if public_metadata:
            message.metadata.CopyFrom(struct_from_mapping(public_metadata))
        params = SendMessageRequest(
            message=message,
            metadata=struct_from_mapping(request_metadata),
            configuration=SendMessageConfiguration(return_immediately=True),
        )
        token = set_context(context)
        try:
            channel = self.channel(flow_id, context=context, channel_name=channel_name)
            return await channel.submit_event(
                params,
                files=files_data,
                schedule_task_id=schedule_task_id,
            )
        finally:
            reset_context(token)


__all__ = ["FlowIngressService"]

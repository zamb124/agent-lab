"""Canonical ingress для programmных входов в flow поверх A2AChannel."""

from __future__ import annotations

import uuid
from typing import final

from a2a.types import Message, Part, SendMessageConfiguration, SendMessageRequest, Task
from a2a.types.a2a_pb2 import ROLE_USER

from apps.flows.src.a2a.task_projection_service import A2ATaskProjectionService
from apps.flows.src.channels.factory import get_channel
from apps.flows.src.channels.types import PreparedTaskParams
from apps.flows.src.contracts import ChannelRegistryProtocol
from apps.flows.src.durable_execution import DurableWorkflowRuntime
from apps.flows.src.services.flow_factory import FlowFactory
from apps.flows.src.services.flow_ui_share_service import FlowUIShareService
from apps.flows.src.services.handoff_orchestrator_service import HandoffOrchestratorService
from apps.flows.src.services.hitl_conversation_service import HitlConversationService
from apps.flows.src.tools.registry import ToolRegistry
from core.a2a import struct_from_mapping
from core.authz.service import AuthzService
from core.clients.redis_client import RedisClient
from core.context import clear_context, get_context, set_context
from core.files.file_ref import FileRef
from core.files.service import FilesService
from core.mail.service import MailService
from core.models.context_models import Context
from core.types import JsonObject
from core.variables.service import VariablesService


@final
class FlowIngressService:
    """Единый internal adapter к каноническому A2A ingress без копирования routing logic."""

    def __init__(
        self,
        *,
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

    def _channel(self, flow_id: str, context: Context, channel_name: str):
        return get_channel(
            channel_name,
            flow_id,
            context=context,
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
        files_data: list[FileRef] | None = None,
        channel_name: str = "a2a",
    ) -> PreparedTaskParams:
        """Async canonical ingress через ``BaseChannel.start_task`` без ожидания terminal state."""
        request_metadata = dict(metadata or {})
        if branch_id != "default":
            request_metadata["branch"] = branch_id
        channel = self._channel(flow_id, context, channel_name)
        previous_context = get_context()
        _ = set_context(context)
        try:
            return await channel.start_task(
                content=content,
                context_id=context_id,
                task_id=task_id,
                metadata=request_metadata,
                files_data=files_data,
            )
        finally:
            if previous_context is None:
                clear_context()
            else:
                _ = set_context(previous_context)

    async def submit_text(
        self,
        *,
        flow_id: str,
        context: Context,
        content: str,
        context_id: str | None = None,
        task_id: str | None = None,
        branch_id: str = "default",
        metadata: JsonObject | None = None,
        return_immediately: bool = False,
    ) -> Task:
        """Отправляет user text через canonical ``A2AChannel.on_message_send``."""
        channel = self._channel(flow_id, context, "a2a")
        request_metadata = dict(metadata or {})
        if branch_id != "default":
            request_metadata["branch"] = branch_id
        message = Message(
            role=ROLE_USER,
            message_id=str(uuid.uuid4()),
            context_id=context_id or "",
            task_id=task_id or "",
            parts=[Part(text=content)],
        )
        previous_context = get_context()
        _ = set_context(context)
        try:
            result = await channel.on_message_send(
                SendMessageRequest(
                    message=message,
                    configuration=SendMessageConfiguration(return_immediately=return_immediately),
                    metadata=struct_from_mapping(request_metadata),
                ),
            )
        finally:
            if previous_context is None:
                clear_context()
            else:
                _ = set_context(previous_context)
        if not isinstance(result, Task):
            raise TypeError("canonical A2A ingress returned Message instead of Task")
        return result


__all__ = ["FlowIngressService"]

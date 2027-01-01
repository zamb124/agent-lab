"""
Оркестрация agent-to-agent handoff/handback на channel layer.

Запуск child flow, маршрутизация пользовательских сообщений и auto-resume parent после handback.
"""

from __future__ import annotations

import uuid

from apps.flows.config import get_settings
from apps.flows.src.a2a import A2ATaskProjectionService
from apps.flows.src.durable_execution import (
    DurableWorkflowRuntime,
    FlowHandbackCompletedPayload,
    FlowHandoffInitiatedPayload,
    WorkflowEventType,
)
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.flow_dispatch import FlowRun
from apps.flows.src.observability.handoff_timing import maybe_record_handoff_wall_time
from apps.flows.src.runtime.a2a_messages import build_tool_result_message
from apps.flows.src.services.execution_identity import resolve_handback_identity
from apps.flows.src.services.flow_access_service import require_visible_flow
from apps.flows.src.services.flow_ui_cards import card_block_id, show_activity
from apps.flows.src.services.handoff_context_service import (
    HandoffContextService,
    handoff_context_resource_key_from_body,
)
from apps.flows.src.services.handoff_tracing import (
    HANDBACK_OP_COMPLETED,
    handoff_span_attributes,
)
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import HandoffInterrupt
from apps.flows.src.state.interrupt_manager import InterruptManager
from apps.flows.src.streaming.emitter import Emitter
from apps.flows.src.tasks.dispatch import enqueue_continuation
from apps.flows.src.tools.json_schema_parameters import validate_tool_args_against_parameters_schema
from core.authz.service import AuthzService
from core.clients.redis_client import RedisClient
from core.context import require_context
from core.logging import get_logger
from core.models.context_models import Context
from core.tracing.context import TraceContext
from core.tracing.operation_span import traced_operation
from core.tracing.tracer import get_tracer
from core.types import JsonObject

logger = get_logger(__name__)


class HandoffOrchestratorService:
    _workflow_runtime: DurableWorkflowRuntime
    _redis: RedisClient
    _handoff_context_service: HandoffContextService
    _a2a_projection: A2ATaskProjectionService

    def __init__(
        self,
        *,
        authz_service: AuthzService,
        workflow_runtime: DurableWorkflowRuntime,
        redis_client: RedisClient,
        handoff_context_service: HandoffContextService,
        a2a_task_projection_service: A2ATaskProjectionService,
    ) -> None:
        self._authz: AuthzService = authz_service
        self._workflow_runtime = workflow_runtime
        self._redis = redis_client
        self._handoff_context_service = handoff_context_service
        self._a2a_projection = a2a_task_projection_service

    @staticmethod
    def build_child_session_ids(
        parent_context_id: str,
        target_flow_id: str,
    ) -> tuple[str, str]:
        child_context_id = f"{parent_context_id}:handoff:{target_flow_id}"
        child_session_id = f"{target_flow_id}:{child_context_id}"
        return child_context_id, child_session_id

    async def validate_handoff_target(self, body: HandoffInterrupt) -> HandoffInterrupt:
        flow_id = body.target_flow_id
        if body.target_kind == "external":
            if body.remote_flow_id is None:
                raise ValueError("external handoff requires remote_flow_id")
            flow_id = body.remote_flow_id
        flow_config = await require_visible_flow(
            self._authz, flow_id=flow_id, branch_id=body.target_branch_id,
            user_id=require_context().user.user_id,
        )
        if flow_config is None:
            raise ValueError(
                f"target flow not found: {flow_id} "
                + "(dependency flow is not installed in the company; for bundle agents — "
                + "reload-from-bundle of the parent with depends_on_flow_ids)"
            )
        question = body.question.replace(f"«{body.target_flow_id}»", f"«{flow_config.name}»", 1)
        return body.model_copy(update={"target_name": flow_config.name, "question": question})

    def assert_handoff_depth_allowed(self, parent_state: ExecutionState) -> int:
        child_depth = parent_state.handoff_depth + 1
        max_depth = get_settings().handoff_max_depth
        if child_depth > max_depth:
            raise ValueError(
                f"handoff_max_depth exceeded: {child_depth} > {max_depth}"
            )
        return child_depth

    async def require_handoff_child(self, parent: ExecutionState) -> ExecutionState:
        """Маршрут ответа определяет активная связь с дочерней сессией."""
        if parent.interrupt is None or not isinstance(parent.interrupt.body, HandoffInterrupt):
            raise ValueError("Handoff reply requires an active handoff interrupt")
        body = parent.interrupt.body
        context_id, session_id = self.build_child_session_ids(parent.context_id, body.target_flow_id)
        link = parent.child_workflows.get(session_id)
        if (
            link is None or not link.handoff or link.status not in ("running", "suspended")
            or link.parent_session_id != parent.session_id or link.child_session_id != session_id
            or link.child_flow_id != body.target_flow_id or link.child_flow_branch_id != body.target_branch_id
        ):
            raise ValueError("Handoff reply requires an active child workflow link")
        child = await self._workflow_runtime.get_state(session_id)
        if (
            child is None or child.handoff_parent_session_id != parent.session_id
            or child.session_id != session_id or child.context_id != context_id
            or child.branch_id != link.child_flow_branch_id
        ):
            raise ValueError("Handoff child state does not match the active workflow link")
        return child

    async def ensure_child_state(
        self,
        *,
        parent_state: ExecutionState,
        body: HandoffInterrupt,
        child_session_id: str,
        child_context_id: str,
        child_depth: int,
    ) -> ExecutionState:
        existing = await self._workflow_runtime.get_state(child_session_id)
        if existing is not None:
            return existing

        child_task_id = str(uuid.uuid4())
        initial_content = parent_state.content
        if not initial_content:
            initial_content = body.reason or body.question

        child_state = ExecutionState(
            task_id=child_task_id,
            context_id=child_context_id,
            user_id=parent_state.user_id,
            session_id=child_session_id,
            content=initial_content,
            branch_id=body.target_branch_id,
            initiator_user_id=parent_state.initiator_user_id,
        )
        child_state.user_groups = list(parent_state.user_groups)
        child_state.variables = dict(body.variables)
        child_state.handoff_parent_session_id = parent_state.session_id
        child_state.handoff_depth = child_depth
        if parent_state.handoff_trace_id is not None:
            child_state.handoff_trace_id = parent_state.handoff_trace_id

        child_state = await self._apply_handoff_context_resource(
            parent_state=parent_state,
            child_state=child_state,
            body=body,
        )

        _ = await self._workflow_runtime.record_state_event(
            child_session_id,
            child_state,
            event_type=WorkflowEventType.state_projection_committed,
            payload=None,
            snapshot=True,
        )
        return child_state

    async def record_handoff_initiated(
        self,
        *,
        parent_session_id: str,
        parent_state: ExecutionState,
        body: HandoffInterrupt,
        child_session_id: str,
        child_depth: int,
        trace_id: str | None = None,
        span_id: str | None = None,
    ) -> None:
        _ = await self._workflow_runtime.record_state_event(
            parent_session_id,
            parent_state,
            event_type=WorkflowEventType.handoff_initiated,
            payload=FlowHandoffInitiatedPayload(
                parent_session_id=parent_session_id,
                child_session_id=child_session_id,
                target_flow_id=body.target_flow_id,
                target_branch_id=body.target_branch_id,
                variables=dict(body.variables),
                handoff_depth=child_depth,
                trace_id=trace_id,
                span_id=span_id,
            ),
        )

    async def show_child_prompt(self, child: ExecutionState, prompt: str) -> None:
        """The initial child task has no browser subscriber. Keep replies routed through the parent."""
        if not child.handoff_parent_session_id or not prompt.strip():
            return
        parent = await self._workflow_runtime.get_state(child.handoff_parent_session_id)
        if not parent or not parent.interrupt or not isinstance(parent.interrupt.body, HandoffInterrupt):
            return
        current = await self.require_handoff_child(parent)
        if current.session_id != child.session_id or current.task_id != child.task_id:
            return
        company = require_context().active_company
        if company is None:
            raise ValueError("Handoff requires an active company")
        # Only the public prompt crosses the session boundary. Never relay child metadata or variables.
        body = parent.interrupt.body.model_copy(update={"question": prompt})
        emitter = Emitter(self._a2a_projection, parent, company_id=company.company_id)
        await emitter.emit_interrupt(parent.interrupt.model_copy(update={"body": body}))

    async def kickoff_child_flow(
        self,
        *,
        parent_state: ExecutionState,
        body: HandoffInterrupt,
        child_session_id: str,
        child_context_id: str,
        child_depth: int,
        channel_name: str,
        context: Context,
        trace_context: TraceContext | None = None,
    ) -> None:
        child_state = await self.ensure_child_state(
            parent_state=parent_state,
            body=body,
            child_session_id=child_session_id,
            child_context_id=child_context_id,
            child_depth=child_depth,
        )
        if child_state.content is None:
            raise ValueError(f"Missing handoff input for {child_session_id}")

        child_trace_payload: JsonObject | None = None
        if trace_context is not None:
            child_trace = get_tracer().fork_trace_context(
                trace_context,
                session_agent=child_session_id,
                flow_id=body.target_flow_id,
                branch_id=body.target_branch_id,
                task_id=child_state.task_id,
                context_id=child_context_id,
                channel=channel_name,
                is_resume=False,
            )
            child_trace_payload = child_trace.to_dict()

        _ = await enqueue_continuation(FlowRun(
            flow_id=body.target_flow_id,
            session_id=child_session_id,
            content=child_state.content,
            branch_id=body.target_branch_id,
            channel=channel_name,
            task_id=child_state.task_id,
            context_id=child_context_id,
            metadata={},
            context=context,
            initiator_user_id=child_state.initiator_user_id,
            trace_context=child_trace_payload,
            background_kind="flow_handoff_child",
        ))
        logger.info(
            "handoff.child.kicked",
            parent_session_id=parent_state.session_id,
            child_session_id=child_session_id,
            target_flow_id=body.target_flow_id,
            trace_id=parent_state.handoff_trace_id,
        )

    @staticmethod
    def _handoff_tool_node_id(parent_state: ExecutionState) -> str:
        for item in parent_state.interrupt_path:
            if item.node_type == NodeType.LLM_NODE.value:
                return item.node_id
        if parent_state.current_nodes:
            return parent_state.current_nodes[0]
        return "main"

    async def complete_handback(
        self,
        *,
        child_state: ExecutionState,
        channel_name: str,
        context: Context,
        trace_context: TraceContext | None = None,
    ) -> None:
        parent_session_id = child_state.handoff_parent_session_id
        if parent_session_id is None:
            raise ValueError("handback requires handoff_parent_session_id on child state")

        handoff_trace_id = child_state.handoff_trace_id
        span_attrs = handoff_span_attributes(
            phase="completed",
            parent_session_id=parent_session_id,
            child_session_id=child_state.session_id,
            target_flow_id=child_state.session_flow_id,
            depth=child_state.handoff_depth,
            trace_id=handoff_trace_id,
        )
        async with traced_operation(
            HANDBACK_OP_COMPLETED,
            operation_category="handoff",
            extra_attributes=span_attrs,
        ):
            await self._complete_handback_impl(
                child_state=child_state,
                channel_name=channel_name,
                context=context,
                trace_context=trace_context,
                parent_session_id=parent_session_id,
            )
        await maybe_record_handoff_wall_time(
            self._redis,
            child_session_id=child_state.session_id,
            target_flow_id=child_state.session_flow_id,
            depth=child_state.handoff_depth,
        )

    async def _complete_handback_impl(
        self,
        *,
        child_state: ExecutionState,
        channel_name: str,
        context: Context,
        trace_context: TraceContext | None,
        parent_session_id: str,
    ) -> None:
        if context.active_company is None:
            raise ValueError("handback requires active_company for durable A2A projection")
        company_id = context.active_company.company_id
        parent_state = await self._workflow_runtime.get_state(parent_session_id)
        if parent_state is None:
            raise ValueError(f"parent state not found for handback: {parent_session_id}")

        handback_response = child_state.response
        if not handback_response:
            raise ValueError("handback requires non-empty response on child state")

        handback_variables = await self._validate_handback_variables(
            child_state,
            dict(child_state.handback_return_variables),
        )

        parent_flow_id = parent_state.session_flow_id
        parent_flow_config = await require_visible_flow(
            self._authz, flow_id=parent_flow_id, branch_id=parent_state.branch_id,
            user_id=parent_state.user_id,
        )
        if parent_flow_config is None:
            raise ValueError("Parent flow is unavailable")
        parent_identity = await resolve_handback_identity(
            flow_config=parent_flow_config,
            child_context=context,
            initiator_user_id=parent_state.initiator_user_id or parent_state.user_id,
            executor_user_id=parent_state.user_id,
            session_id=parent_session_id,
        )
        tool_call = (
            parent_state.interrupt.system.tool_call
            if parent_state.interrupt is not None
            else None
        )
        source_node_id = self._handoff_tool_node_id(parent_state)
        if tool_call is not None:
            parent_state.messages.append(
                build_tool_result_message(
                    tool_call.id,
                    handback_response,
                    source_node_id,
                    context_id=parent_state.context_id,
                    task_id=parent_state.task_id,
                )
            )

        for link in parent_state.child_workflows.values():
            if link.child_session_id == child_state.session_id:
                link.status = "completed"
                break

        if parent_state.handoff_depth > 0:
            parent_state.handoff_depth -= 1

        InterruptManager.prepare_handback_resume(
            parent_state,
            handback_response,
            handback_variables,
        )
        parent_state.interrupt_path = []

        handoff_trace_id = child_state.handoff_trace_id or parent_state.handoff_trace_id

        parent_flow_name = parent_flow_config.name

        child_flow_config = await FlowConfig.current_for_flow(child_state.session_flow_id)
        child_flow_name = child_state.session_flow_id
        if child_flow_config is not None:
            child_flow_name = child_flow_config.name

        _ = show_activity(
            parent_state,
            card_id=card_block_id(
                "handback",
                f"{child_state.session_flow_id}-{child_state.handoff_depth}",
            ),
            title=f"{child_flow_name} вернул управление {parent_flow_name}",
            status="completed",
            detail=handback_response,
        )

        _ = await self._workflow_runtime.record_state_event(
            parent_session_id,
            parent_state,
            event_type=WorkflowEventType.handback_completed,
            payload=FlowHandbackCompletedPayload(
                parent_session_id=parent_session_id,
                child_session_id=child_state.session_id,
                child_flow_id=child_state.session_flow_id,
                response=handback_response,
                variables=handback_variables,
                handoff_depth=child_state.handoff_depth,
                trace_id=handoff_trace_id,
            ),
        )

        parent_emitter = Emitter(
            self._a2a_projection,
            parent_state,
            company_id=company_id,
        )
        await parent_emitter.emit_ui_events(parent_state.drain_ui_events())

        parent_trace_payload: JsonObject | None = None
        if trace_context is not None:
            parent_trace = get_tracer().fork_trace_context(
                trace_context,
                session_agent=parent_session_id,
                flow_id=parent_flow_id,
                branch_id=parent_state.branch_id,
                task_id=parent_state.task_id,
                context_id=parent_state.context_id,
                channel=channel_name,
                is_resume=True,
            )
            parent_trace_payload = parent_trace.to_dict()
        elif handoff_trace_id is not None:
            parent_trace = get_tracer().create_trace_context(
                trace_id=handoff_trace_id,
                user_id=parent_state.user_id,
                session_agent=parent_session_id,
                flow_id=parent_flow_id,
                branch_id=parent_state.branch_id,
                task_id=parent_state.task_id,
                context_id=parent_state.context_id,
                channel=channel_name,
                is_resume=True,
            )
            parent_trace_payload = parent_trace.to_dict()

        _ = await enqueue_continuation(FlowRun(
            flow_id=parent_flow_id,
            session_id=parent_session_id,
            content=handback_response,
            branch_id=parent_state.branch_id,
            channel=channel_name,
            task_id=parent_state.task_id,
            context_id=parent_state.context_id,
            metadata={},
            context=parent_identity.context,
            initiator_user_id=parent_identity.initiator_user_id,
            trace_context=parent_trace_payload,
            background_kind="flow_handback_parent",
        ))
        logger.info(
            "handoff.parent.resume_kicked",
            parent_session_id=parent_session_id,
            child_session_id=child_state.session_id,
            trace_id=handoff_trace_id,
        )

    async def _apply_handoff_context_resource(
        self,
        *,
        parent_state: ExecutionState,
        child_state: ExecutionState,
        body: HandoffInterrupt,
    ) -> ExecutionState:
        resource_key = handoff_context_resource_key_from_body(body)
        return await self._handoff_context_service.apply_to_child_state(
            parent_state=parent_state,
            child_state=child_state,
            _body=body,
            resource_key=resource_key,
        )

    async def _validate_handback_variables(
        self,
        child_state: ExecutionState,
        variables: JsonObject,
    ) -> JsonObject:
        if not variables:
            return variables
        flow_config = await FlowConfig.current_for_flow(child_state.session_flow_id)
        if flow_config is None:
            raise ValueError(
                "child flow config not found for handback validation: "
                + f"{child_state.session_flow_id}"
            )
        entry_node_id = flow_config.entry
        if entry_node_id is None:
            raise ValueError(
                f"child flow {child_state.session_flow_id!r} has no entry for handback schema"
            )
        if flow_config.nodes is None:
            raise ValueError(
                f"child flow {child_state.session_flow_id!r} has no nodes for handback schema"
            )
        entry_node = flow_config.nodes.get(entry_node_id)
        if entry_node is None:
            raise ValueError(
                f"entry node {entry_node_id!r} not found in flow {child_state.session_flow_id!r}"
            )
        raw_schema = entry_node.get("output_schema")
        if raw_schema is None:
            return variables
        if not isinstance(raw_schema, dict):
            raise ValueError(
                f"entry node output_schema must be object in flow {child_state.session_flow_id!r}"
            )
        validate_tool_args_against_parameters_schema(
            schema=raw_schema,
            arguments=variables,
        )
        return variables

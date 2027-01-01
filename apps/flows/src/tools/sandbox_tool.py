"""Декларация инструмента графа с исполнителем в Sandbox."""

import asyncio
import time
from collections.abc import Callable
from typing import override
from uuid import UUID

from pydantic import BaseModel

from apps.flows.config import get_settings as get_flows_settings
from apps.flows.src.files.state_file_refs import upsert_state_file
from apps.flows.src.flow_ui.effects import apply_ui_effect
from apps.flows.src.models.enums import ReactToolRole
from apps.flows.src.runners.capability_context import (
    capability_execution_context,
    check_execution_identity,
)
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.flow_interface_context import current_flow_interface
from apps.flows.src.services.flow_ui_cards import show_files
from apps.flows.src.services.review_targets import review_targets
from apps.flows.src.state import ExecutionState, parse_interrupt_body_from_external_dict
from apps.flows.src.tools.base import Permission
from apps.flows.src.tools.decorator import FunctionTool
from core.capabilities import CapabilityCallRequest
from core.clients.sandbox_client import FlowCommand, SandboxClient
from core.context import get_context
from core.files.file_ref import FileRef
from core.search.attachments import can_use_search_attachments
from core.types import JsonObject, JsonValue
from core.ui_document.protocol import FlowUIEvent, FlowUINavigate, FlowUIRender


def _request(
    name: str, state: ExecutionState, arguments: JsonObject, *, lifetime_seconds: int | None = None,
) -> CapabilityCallRequest:
    capability = f"tools.{name}"
    context = capability_execution_context(state, allowed_capabilities=[capability], lifetime_seconds=lifetime_seconds)
    check_execution_identity(state, context)
    return CapabilityCallRequest(name=capability, context=context, kwargs=arguments)


type UIEffect = type[FlowUIRender] | type[FlowUINavigate]
BindFiles = Callable[[JsonObject, list[FileRef]], JsonObject]


class SandboxTool(FunctionTool):
    """A graph declaration whose only executor is Sandbox."""

    @override
    async def review_targets(self, state: ExecutionState, args: JsonObject) -> JsonObject:
        return await review_targets(self, state, args)

    bind_files: BindFiles | None = None
    file_ids_argument: str | None = None
    present_files: bool = False
    timeout_seconds: int | None = None

    ui_effect: UIEffect | None = None

    @property
    def has_flow_operation(self) -> bool:
        return self._func is not None or self.ui_effect is not None

    async def apply_operation(
        self, arguments: JsonObject, state: ExecutionState, emit_ui: Callable[[FlowUIEvent], None],
    ) -> JsonValue:
        """Apply the signed command to the graph that owns the state."""
        if self.ui_effect is not None:
            effect = self.ui_effect.model_validate(arguments)
            emit_ui(effect)
            if isinstance(effect, FlowUIRender):
                return {"slot_id": effect.slot_id, "block_ids": [block.block_id for block in effect.blocks]}
            return {"page_id": effect.page_id}
        return await self._invoke_validated(arguments, state)

    def bind_arguments(self, arguments: JsonObject, files: list[FileRef]) -> JsonObject:
        return self.bind_files(arguments, files) if self.bind_files is not None else arguments

    @override
    async def _check_permission(self, state: ExecutionState) -> str | None:
        context = get_context()
        scope = context.visitor_scope if context is not None else None
        if scope is not None and self.codegen_capability == "files.read" and not self.permission:
            if (state.user_id == scope.visitor_id and state.session_flow_id == scope.flow_id
                    and state.branch_id == scope.branch_id and await can_use_search_attachments(scope)):
                # The file store checks the signed session and owner for each requested file.
                return None
            return "Вложение недоступно в этой сессии."
        return await super()._check_permission(state)

    @override
    async def _run_impl(self, args: JsonObject, state: ExecutionState) -> JsonValue:
        validated = self.validated_arguments(args)
        client = next((c for c in self._clients if isinstance(c, SandboxClient)), None)
        if client is None:
            raise RuntimeError(f"Tool '{self.name}' requires SandboxClient")
        arguments = self.bind_arguments(validated, state.files)
        timeout = self.timeout_seconds
        if timeout is None:
            timeout = get_flows_settings().node_execution_wall_time_cap_seconds
        request = _request(self.name, state, arguments, lifetime_seconds=timeout)
        if self.name.startswith("flows_editor_"):
            request.state["client_tool_names"] = list(state.client_tool_names)
        if self.file_ids_argument:
            selected = arguments.get(self.file_ids_argument)
            if isinstance(selected, str):
                selected = [selected]
            if isinstance(selected, list) and selected:
                request.state["files"] = [
                    item.model_dump(mode="json") for item in state.files if item.file_id in selected
                ]
        result = await client.run_tool(request, timeout=timeout)
        if isinstance(result, FlowCommand) != self.has_flow_operation:
            raise PermissionError(f"Unexpected Sandbox response for {self.name}")
        if isinstance(result, FlowCommand):
            remaining = result.deadline - time.time()
            if remaining <= 0:
                raise TimeoutError("Flow command expired")
            async with asyncio.timeout(remaining):
                return await self.apply_operation(
                    arguments, state, lambda effect: apply_ui_effect(state, current_flow_interface(), effect)
                )
        if result.status == "interrupt":
            interrupt = result.interrupt
            if interrupt is None:
                raise RuntimeError("Missing Sandbox tool interrupt")
            raise FlowInterrupt(
                body=parse_interrupt_body_from_external_dict(interrupt.body),
                correlation_id=UUID(interrupt.correlation_id) if interrupt.correlation_id else None,
            )
        if result.state is not None and result.state.get("files") != request.state.get("files"):
            files = result.state.get("files")
            if not isinstance(files, list):
                raise ValueError("Invalid Sandbox file references")
            refs = [FileRef.model_validate(item) for item in files]
            for ref in refs:
                upsert_state_file(state, ref)
            if refs and self.present_files:
                _ = show_files(state, refs)
        return result.result


def sandbox_tool(
    *, name: str, description: str, tags: list[str], parameters_model: type[BaseModel],
    output_schema: JsonObject | None = None,
    react_role: ReactToolRole = ReactToolRole.STANDARD,
    permission: Permission = None, effects: list[str] | None = None,
    confirmation_floor: str = "none", codegen_capability: str | None = None,
    file_ids_argument: str | None = None, timeout_seconds: int | None = 120,
    bind_files: BindFiles | None = None, present_files: bool = False, ui_effect: UIEffect | None = None,
) -> SandboxTool:
    tool = SandboxTool(
        func=None, name=name, description=description, tags=tags, parameters_model=parameters_model,
        output_schema=output_schema, react_role=react_role, permission=permission,
        effects=effects, confirmation_floor=confirmation_floor,
        codegen_capability=codegen_capability,
    )
    tool.ui_effect = ui_effect
    tool.bind_files = bind_files
    tool.file_ids_argument = file_ids_argument
    tool.present_files = present_files
    tool.timeout_seconds = timeout_seconds
    return tool

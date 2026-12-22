"""Структурные контракты runtime flows."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol, TypeAlias, TypedDict

from core.mail.service import MailService
from core.types import JsonObject
from core.ui_document.document import FlowUIDocument

if TYPE_CHECKING:
    from apps.flows.src.models import (
        BranchConfig,
        FlowConfig,
        FlowToolReference,
        NodeConfig,
        ResourceMapInput,
        ToolReference,
    )
    from apps.flows.src.models.enums import ChannelType
    from apps.flows.src.models.flow_config import Edge
    from apps.flows.src.state import ExecutionState
    from apps.flows.src.tools.base import BaseTool


class EffectiveFlowConfig(TypedDict):
    entry: str | None
    nodes: dict[str, "FlowNodeRuntimeConfig"]
    edges: list[Edge]
    variables: JsonObject


FlowNodeRuntimeConfig: TypeAlias = JsonObject


class RuntimeFlowProtocol(Protocol):
    flow_id: str
    entry: str
    variables: JsonObject
    bound_variable_keys: tuple[str, ...]
    config: JsonObject
    interface: FlowUIDocument

    async def run(self, state: ExecutionState) -> ExecutionState: ...


class ToolRegistryProtocol(Protocol):
    def get(self, name: str) -> BaseTool | None: ...

    def require_builtin(self, tool_id: str) -> BaseTool: ...

    def register_builtin_tools(self) -> None: ...

    async def materialize(
        self,
        tool_ref: JsonObject | FlowToolReference | ToolReference | NodeConfig,
    ) -> BaseTool: ...

    async def materialize_many(
        self,
        tool_refs: Sequence[str | JsonObject | FlowToolReference | ToolReference | NodeConfig],
    ) -> list[BaseTool]: ...


class ChannelActionHandlerProtocol(Protocol):
    async def execute_action(
        self,
        action: str,
        params: JsonObject,
        config: JsonObject,
        variables: JsonObject,
        state: ExecutionState | JsonObject | None = None,
    ) -> JsonObject: ...


class ChannelRegistryProtocol(Protocol):
    def get(
        self,
        channel_type: ChannelType | str,
        *,
        mail_service: MailService | None = None,
    ) -> ChannelActionHandlerProtocol: ...


class FlowFactoryProtocol(Protocol):
    async def get_flow_config_snapshot(
        self,
        flow_id: str,
        config_version: str | None = None,
        *,
        allow_bundle_upgrade: bool = False,
    ) -> FlowConfig | None: ...

    async def get_flow(
        self,
        flow_id: str,
        branch_id: str = "default",
        config_version: str | None = None,
        *,
        tool_registry: ToolRegistryProtocol,
        assistant_trial: bool = False,
        allow_bundle_upgrade: bool = False,
    ) -> RuntimeFlowProtocol | None: ...

    async def get_resource_maps(
        self,
        flow_id: str,
        branch_id: str,
        config_version: str | None = None,
    ) -> tuple[ResourceMapInput, ResourceMapInput | None]: ...

    async def get_effective_nodes_map(
        self,
        flow_id: str,
        branch_id: str,
        config_version: str | None = None,
    ) -> dict[str, FlowNodeRuntimeConfig]: ...

    async def get_resolved_variables_map(
        self,
        flow_id: str,
        branch_id: str = "default",
        *,
        config_version: str | None = None,
    ) -> JsonObject: ...

    async def create_validation_flow(
        self,
        config: JsonObject,
        *,
        tool_registry: ToolRegistryProtocol,
    ) -> RuntimeFlowProtocol: ...

    def apply_branch(self, config: FlowConfig, branch_id: str) -> EffectiveFlowConfig: ...

    async def get_branches(self, flow_id: str) -> dict[str, BranchConfig]: ...

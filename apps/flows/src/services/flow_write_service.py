"""Запись текущей версии flow: optimistic concurrency и persist."""

from __future__ import annotations

from apps.flows.config import get_settings
from apps.flows.src.events import FLOWS_FLOW_UPDATED
from apps.flows.src.flow_ui.problems import assert_flow_ui_publishable
from apps.flows.src.models.flow_api import FlowCreateRequest, FlowProgramRefresh
from apps.flows.src.models.flow_config import (
    BranchConfig,
    CodeEdgeCondition,
    Edge,
    FlowConfig,
    FlowType,
    FlowVariableConfig,
)
from apps.flows.src.resources.merge import branch_nodes
from apps.flows.src.runners.remote import PublicationRefresh, RemoteSandboxRunner
from apps.flows.src.runners.tool_manifest import program_bindings
from apps.flows.src.services.agent_memory_provisioner import AgentMemoryNamespaceProvisioner
from apps.flows.src.services.flow_access_service import FlowAccessService
from apps.flows.src.services.flow_employee_provisioning import sync_flow_employee
from apps.flows.src.tools.base import sanitize_tool_name
from apps.flows.src.tools.programs import direct_operation, snapshot_tool
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.capabilities import CodeExecutionKind, match_capability_language
from core.errors.boundary import PlatformConflictError, PlatformNotFoundError
from core.events.readers import publish_to_readers
from core.mail.service import MailService
from core.request_scope import require_company
from core.types import JsonObject, JsonValue
from core.ui_document.document import FlowUIDocument


def _check_base_version(current_version: str, base_version: str | None) -> None:
    if base_version is None or base_version == "":
        return
    if base_version != current_version:
        raise PlatformConflictError(
            "flow version conflict",
            error_code="flow_version_conflict",
            error_params={
                "base_version": base_version,
                "current_version": current_version,
            },
        )


class FlowWriteService:
    """Сценарий замены текущей версии flow."""

    def __init__(
        self,
        flow_access_service: FlowAccessService,
        authz_service: AuthzService,
        mail_service: MailService,
        agent_memory_provisioner: AgentMemoryNamespaceProvisioner,
        sandbox_runner: RemoteSandboxRunner,
    ) -> None:
        self._runner: RemoteSandboxRunner = sandbox_runner
        self._flow_access_service: FlowAccessService = flow_access_service
        self._authz_service: AuthzService = authz_service
        self._mail_service: MailService = mail_service
        self._agent_memory_provisioner: AgentMemoryNamespaceProvisioner = agent_memory_provisioner

    async def pin_programs(
        self, flow: FlowConfig, *, refresh: PublicationRefresh | None = None,
    ) -> tuple[int, int]:
        """Сервер закрепляет снимок SDK до открытия транзакции версии."""
        checked = changed = 0

        def dependencies(owner: JsonObject, snapshot: JsonObject) -> dict[str, JsonObject]:
            """Private functions belong to the caller's SDK. Preserve omitted branch overrides."""
            bindings = program_bindings(snapshot.get("tools"))
            if "tools" in owner:
                owner["tools"] = list(bindings.values())
            return bindings

        async def publish(
            source: str, language: str, entrypoint: str | None, branch: str,
            previous: JsonValue, *, kind: CodeExecutionKind = "node", bindings: dict[str, JsonObject] | None = None,
        ) -> str:
            nonlocal checked, changed
            known = match_capability_language(language)
            if known is None:
                raise ValueError(f"Unsupported code language: {language}")
            result = await self._runner.validate(
                language=known, code=source, entrypoint=entrypoint, kind=kind,
                flow_id=flow.flow_id, branch_id=branch, refresh=refresh, bindings=bindings,
            )
            if result.program_id is None:
                raise ValueError(result.error.message if result.error else "SDK publication failed")
            checked += 1
            changed += int(previous != result.program_id)
            return result.program_id

        async def pin_tools(parent: JsonObject, branch: str, path: str) -> None:
            tools = parent.get("tools")
            if not isinstance(tools, list):
                return
            names: set[str] = set()
            for index, item in enumerate(tools):
                key = f"{path}.tools[{index}]"
                if not isinstance(item, dict):
                    raise ValueError(f"{key}: tool object required")
                tool_id = item.get("tool_id")
                if isinstance(tool_id, str):
                    name = sanitize_tool_name(tool_id)
                    if name in names:
                        raise ValueError(f"{key}: duplicate tool name {name!r}")
                    names.add(name)
                if item.get("prompt") or item.get("node_type") == "llm_node":
                    await pin_tools(item, branch, key)
                    continue
                if item.get("node_type") not in (None, "code") or item.get("code_mode") == "mcp_tool":
                    continue
                try:
                    tool = await snapshot_tool(item)
                except ValueError as exc:
                    raise ValueError(f"{key}: {exc}") from exc
                tools[index] = tool
                code = tool.get("code")
                if code is None:  # Graph-only actions have no public SDK entry.
                    continue
                language = tool.get("language", "python")
                entrypoint = tool.get("entrypoint")
                if not isinstance(code, str) or not isinstance(language, str) or (
                    entrypoint is not None and not isinstance(entrypoint, str)
                ):
                    raise ValueError(f"{key}: invalid program")
                bindings = dependencies(tool, tool)
                previous = item.get("program_id")
                if direct_operation(code, language, entrypoint) is None:
                    tool["program_id"] = await publish(
                        code, language, entrypoint, branch, previous, kind="tool", bindings=bindings,
                    )

        async def pin(
            branch: str, nodes: dict[str, JsonObject] | None, edges: list[Edge] | None,
            config: BranchConfig | None,
        ) -> None:
            if nodes:
                effective = branch_nodes(flow.nodes, config) if config is not None else nodes
                for node_id, node in nodes.items():
                    snapshot = effective[node_id]
                    if snapshot.get("node_type") not in ("code", "map"):
                        await pin_tools(node, branch, f"{branch}.{node_id}")
                        continue
                    code = snapshot.get("code")
                    language = snapshot.get("language", "python")
                    entrypoint = snapshot.get("entrypoint")
                    if not isinstance(code, str) or not code.strip():
                        raise ValueError(f"Node '{node_id}': code is required for publication")
                    if not isinstance(language, str) or (entrypoint is not None and not isinstance(entrypoint, str)):
                        raise ValueError(f"Node '{node_id}': invalid function declaration")
                    node["program_id"] = await publish(
                        code, language, entrypoint, branch, node.get("program_id"),
                        bindings=dependencies(node, snapshot),
                    )
            if edges:
                for edge in edges:
                    condition = edge.condition
                    if isinstance(condition, CodeEdgeCondition):
                        condition.program_id = await publish(
                            condition.code, condition.language, condition.entrypoint, branch, condition.program_id,
                        )

        await flow.embed_tool_selections()
        await pin("default", flow.nodes, flow.edges, None)
        for branch_id, branch in flow.branches.items():
            await pin(branch_id, branch.nodes, branch.edges, branch)
        return checked, changed

    async def refresh_programs(self, flow_id: str, version: str) -> FlowProgramRefresh:
        """Rebind only saved SDK sources. Never run user code or rewrite old revisions."""
        candidate = await self.load_base(flow_id, version)
        if candidate.flow_type != FlowType.LOCAL:
            raise ValueError("Only local flows can publish functions")
        checked, changed = await self.pin_programs(candidate, refresh=PublicationRefresh())
        # Recheck the version inside the publication lock even on a cache hit.
        # A program-only revision cannot change ownership, sharing or user settings.
        _ = await FlowConfig.create_version(candidate, base_version=version, allow_audience_revocation=False)
        if candidate.version != version:
            await self.notify_revision(candidate)
        return FlowProgramRefresh(
            flow_id=flow_id, previous_version=version, version=candidate.version, checked=checked, changed=changed,
        )

    async def replace_current(
        self,
        payload: FlowCreateRequest,
        *,
        nodes: dict[str, JsonObject],
        variables: dict[str, FlowVariableConfig],
        branches: dict[str, BranchConfig],
    ) -> FlowConfig:
        existing = await self.load_base(payload.flow_id, payload.base_version)
        speech_merged = payload.speech if "speech" in payload.model_fields_set else existing.speech
        interface_merged = payload.interface if payload.interface is not None else existing.interface
        self._assert_publishable(interface_merged, branches)
        description = payload.description if payload.description is not None else ""
        flow_config = FlowConfig(
            flow_id=payload.flow_id,
            name=payload.name,
            description=description,
            entry=payload.entry,
            nodes=nodes,
            edges=payload.edges,
            variables=variables,
            tags=payload.tags,
            branches=branches,
            source=existing.source,
            triggers=payload.triggers,
            resources=payload.resources,
            metadata=existing.metadata,
            store_card_image_url=payload.store_card_image_url,
            speech=speech_merged,
            interface=interface_merged,
            employee=payload.employee,
        )
        return await self.publish_revision(flow_config, existing)

    async def load_base(self, flow_id: str, version: str | None) -> FlowConfig:
        existing = await FlowConfig.current_for_flow(flow_id)
        if existing is None:
            raise PlatformNotFoundError("Flow not found")
        _check_base_version(existing.version, version)
        return existing

    async def publish_revision(self, flow_config: FlowConfig, existing: FlowConfig) -> FlowConfig:
        await self.persist(flow_config, previous=existing)
        await sync_flow_employee(self._authz_service, self._mail_service, flow_config)
        await self.notify_revision(flow_config)
        return flow_config

    async def notify_revision(self, flow_config: FlowConfig) -> None:
        scope = require_company()
        await publish_to_readers(
            scope, self._authz_service, AuthzObject.flow(flow_config.flow_id, company_id=scope.company_id),
            FLOWS_FLOW_UPDATED, {"flow_id": flow_config.flow_id, "version": flow_config.version},
        )

    def _assert_publishable(
        self,
        interface: FlowUIDocument,
        branches: dict[str, BranchConfig],
    ) -> None:
        limits = get_settings().flow_ui
        assert_flow_ui_publishable(interface, limits)
        for branch_cfg in branches.values():
            if branch_cfg.interface is not None:
                assert_flow_ui_publishable(branch_cfg.interface, limits)

    async def persist(self, flow_config: FlowConfig, *, previous: FlowConfig | None) -> None:
        _ = await self.pin_programs(flow_config)
        await self._agent_memory_provisioner.ensure_flow_shape(
            resources=flow_config.resources,
            branches=flow_config.branches,
            nodes=flow_config.nodes,
        )
        async with FlowConfig.publication(flow_config, previous=previous):
            await self.sync_access(flow_config)

    async def sync_access(self, flow_config: FlowConfig) -> None:
        scope = require_company()
        await self._flow_access_service.sync_flow_saved(
            flow_config,
            company_id=scope.company_id,
            owner_user_id=scope.user_id,
        )

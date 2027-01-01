"""Бизнес-функции каталога Flows: один `op_*` на verb для REST и WS RPC."""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from a2a.types import Message, Part, SendMessageConfiguration, SendMessageRequest
from a2a.types.a2a_pb2 import ROLE_USER
from pydantic import Field, TypeAdapter, field_validator

from apps.flows.config import get_settings
from apps.flows.di import Di
from apps.flows.src.contracts import RuntimeFlowProtocol
from apps.flows.src.flow_ui.problems import assert_flow_ui_publishable
from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.models import (
    BranchConfig,
    BranchCreateRequest,
    BranchMutationResponse,
    BranchUpdateRequest,
    DataflowInspectResult,
    Edge,
    FlowConfig,
    FlowToolReference,
    FlowType,
    FlowVariableConfig,
    GraphNodeConfig,
    NodeConfig,
    ToolReference,
    TriggerConfig,
    branch_payload_to_config,
)
from apps.flows.src.models.assistant_publication import AssistantPublication
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.exception_absorb_allow import list_exception_absorb_allow_values
from apps.flows.src.models.execution_limits import get_graph_max_iterations
from apps.flows.src.models.flow_api import (
    FLOW_NODE_TYPE_CARDS,
    FLOW_RESOURCE_TYPE_CARDS,
    AssistantCreateRequest,
    BulkDeleteNodesRequest,
    BulkDeleteNodesResponse,
    FlowCreateRequest,
    FlowDeletedResponse,
    FlowExecutionLimits,
    FlowMetadataRequest,
    FlowMetadataResponse,
    FlowNodeTypeCard,
    FlowPreviewShareRequest,
    FlowPreviewShareResponse,
    FlowProgramRefresh,
    FlowReloadFromBundleRequest,
    FlowResourceTypeCard,
    FlowResponse,
    FlowStoreBundleResponse,
    FlowValidateRequest,
    FlowValidateResponse,
    FlowVersionRollbackResponse,
    FlowVoiceSessionQueryRequest,
    FlowVoiceSessionQueryResponse,
    ReloadFlowFromBundleResponse,
    ValidationErrorResponse,
)
from apps.flows.src.services.assistant_template import build_assistant_flow
from apps.flows.src.services.flow_dataflow_inspector import inspect_flow_dataflow
from apps.flows.src.services.flow_employee_provisioning import (
    remove_flow_employee,
    sync_flow_employee,
)
from apps.flows.src.services.flow_speech_resolve import (
    effective_flow_speech_settings,
)
from apps.flows.src.services.flow_validator import FlowValidator, ValidationSeverity
from apps.flows.src.services.flows_loader import (
    FlowsLoader,
    find_bundle_flow_config,
    load_tools_to_db,
    read_bundle_flow_config,
)
from apps.flows.src.services.platform_assistant_skills import seed_platform_assistant_skills
from apps.flows.src.tools.sandbox_tool import SandboxTool
from core.ai.runtime import resolve_voice_tts_ws_voice
from core.authz.errors import AuthzDenied
from core.authz.ids import PLATFORM_ADMIN_GROUP, parse_namespace_key
from core.authz.models import AuthzCheckItem, AuthzObject, AuthzSubject
from core.authz.types import AuthzConsistency, AuthzObjectType, AuthzRelation
from core.capabilities import match_capability_language
from core.clients.flows_models import (
    ASSISTANT_LIMIT,
    AssistantAudience,
    AssistantBinding,
    AssistantChoice,
    AssistantChoices,
    AssistantRevisionRequest,
    AssistantRevisionResult,
    AssistantTask,
    AssistantTrialPreview,
    AssistantTrialRequest,
    AssistantVersion,
)
from core.clients.speech_override import VoiceSessionQuery
from core.context import require_context
from core.datasources.models import DatasourceConnectorSpec
from core.errors.boundary import PlatformBoundaryError, PlatformConflictError, PlatformNotFoundError
from core.events import publish_event_to_user
from core.identity.embed_guest_turns import EMBED_SESSION_ID_METADATA_KEY
from core.identity.flow_preview_handoff import store_flow_preview_handoff
from core.identity.runtime_users import ensure_persisted_runtime_user
from core.logging import get_logger
from core.models.base import StrictBaseModel
from core.models.embed_models import EmbedConfig, EmbedStatus
from core.models.flow_speech_settings import FlowSpeechSettings
from core.models.identity_models import User
from core.pagination import ListResponse, OffsetPage
from core.request_scope import (
    CompanyScope,
    command_idempotency_key,
    require_company,
    require_company_admin,
)
from core.short_links.service import require_platform_public_base_url
from core.types import (
    JsonArray,
    JsonObject,
    JsonValue,
    parse_yaml_value,
    require_json_array,
    require_json_object,
    require_json_value,
)
from core.ui_document.document import FlowUIDocument
from core.utils.time import format_instant, utcnow
from core.utils.tokens import get_token_service
from core.websocket import (
    EmptyPayload,
    raise_conflict,
    raise_forbidden,
    raise_internal,
    raise_invalid,
    raise_not_found,
)
from core.websocket.command_router import WsCommandError

_FLOW_PREVIEW_SHARE_TTL_SECONDS = 86400

logger = get_logger(__name__)


class AssistantChoicesPayload(StrictBaseModel):
    manage: bool = False
    offset: int = Field(default=0, ge=0)


class FlowsListPayload(StrictBaseModel):
    flow_type: FlowType | None = None
    limit: int = Field(default=500, ge=1, le=2000)
    offset: int = Field(default=0, ge=0)


class FlowsFlowIdPayload(StrictBaseModel):
    flow_id: str = Field(min_length=1)


class FlowsFlowVersionPayload(StrictBaseModel):
    flow_id: str = Field(min_length=1)
    version: str = Field(min_length=1)


class FlowsBranchIdPayload(StrictBaseModel):
    flow_id: str = Field(min_length=1)
    branch_id: str = Field(min_length=1)


class FlowDataflowInspectRequest(StrictBaseModel):
    flow_id: str | None = None
    branch_id: str = Field(default="default", min_length=1)
    entry: str | None = None
    nodes: dict[str, GraphNodeConfig] = Field(default_factory=dict)
    edges: list[Edge] = Field(default_factory=list)
    variables: dict[str, FlowVariableConfig] = Field(default_factory=dict)
    triggers: dict[str, TriggerConfig] = Field(default_factory=dict)
    interface: FlowUIDocument | None = None
    sample_state: JsonObject | None = None
    observed_runs: JsonObject = Field(default_factory=dict)

    @field_validator("variables", mode="before")
    @classmethod
    def _normalize_variables(
        cls,
        value: JsonValue | Mapping[str, FlowVariableConfig] | None,
    ) -> dict[str, FlowVariableConfig]:
        return flow_variable_models(value, "variables")

    @field_validator("triggers", mode="before")
    @classmethod
    def _normalize_triggers(
        cls,
        value: JsonValue | Mapping[str, TriggerConfig] | None,
    ) -> dict[str, TriggerConfig]:
        if value is None:
            raise ValueError("triggers must be an object")
        if not isinstance(value, dict):
            raise ValueError("triggers must be an object")
        out: dict[str, TriggerConfig] = {}
        for trigger_id, trigger in value.items():
            if not trigger_id:
                raise ValueError("triggers keys must be non-empty strings")
            if isinstance(trigger, TriggerConfig):
                out[trigger_id] = trigger
            else:
                out[trigger_id] = TriggerConfig.model_validate(trigger)
        return out


_GRAPH_NODE_MAP_ADAPTER: TypeAdapter[dict[str, GraphNodeConfig]] = TypeAdapter(
    dict[str, GraphNodeConfig]
)









def company_scope() -> CompanyScope:
    return require_company()


def _flow_obj(flow_id: str, company_id: str) -> AuthzObject:
    return AuthzObject.flow(flow_id, company_id=company_id)


async def require_company_member(di: Di) -> CompanyScope:
    scope = company_scope()
    try:
        await di.authz_service.require_can_view(
            AuthzObject.company(scope.company_id),
            user_id=scope.user_id,
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    return scope


async def require_view_flow(di: Di, flow_id: str) -> CompanyScope:
    scope = company_scope()
    try:
        await di.authz_service.require_can_view(
            _flow_obj(flow_id, scope.company_id),
            user_id=scope.user_id,
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    return scope


async def require_edit_flow(di: Di, flow_id: str) -> CompanyScope:
    scope = company_scope()
    try:
        await di.authz_service.require_can_edit(
            _flow_obj(flow_id, scope.company_id),
            user_id=scope.user_id,
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    return scope


async def require_view_tool(di: Di, tool_id: str) -> CompanyScope:
    scope = company_scope()
    try:
        await di.authz_service.require_can_view(
            AuthzObject.tool(tool_id, company_id=scope.company_id),
            user_id=scope.user_id,
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    return scope


async def require_view_tool_or_flow(di: Di, object_id: str) -> CompanyScope:
    scope = company_scope()
    allowed = await di.authz_service.batch_check(
        [
            AuthzCheckItem(
                subject=AuthzSubject.user(scope.user_id),
                relation=AuthzRelation.CAN_VIEW,
                obj=AuthzObject.tool(object_id, company_id=scope.company_id),
                correlation_id="tool",
            ),
            AuthzCheckItem(
                subject=AuthzSubject.user(scope.user_id),
                relation=AuthzRelation.CAN_VIEW,
                obj=AuthzObject.flow(object_id, company_id=scope.company_id),
                correlation_id="flow",
            ),
        ]
    )
    if not any(allowed):
        raise_forbidden(AuthzDenied(f"denied user:{scope.user_id} can_view tool|flow:{object_id}"))
    return scope


async def require_share_flow(di: Di, flow_id: str) -> CompanyScope:
    scope = company_scope()
    try:
        await di.authz_service.require_relation(
            AuthzRelation.CAN_SHARE,
            _flow_obj(flow_id, scope.company_id),
            user_id=scope.user_id,
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    return scope


async def authorize_reload_from_bundle(di: Di, flow_id: str) -> bool:
    """
    Перезапись существующего flow — ``can_edit``.

    Установка каталожного bundle без FGA tuples — член компании (как POST /flows).
    Если tuples уже есть, а ``can_edit`` нет — 403, без overwrite чужого объекта.
    """
    scope = company_scope()
    flow_obj = _flow_obj(flow_id, scope.company_id)
    if await di.authz_service.can_edit(flow_obj, user_id=scope.user_id):
        return False
    existing_tuples = await di.authz_service.list_tuples(flow_obj)
    if existing_tuples:
        try:
            await di.authz_service.require_can_edit(flow_obj, user_id=scope.user_id)
        except AuthzDenied as exc:
            raise_forbidden(exc)
    _ = await require_company_member(di)
    return True


async def persist_flow_with_authz(
    di: Di, flow_config: FlowConfig, *, previous: FlowConfig | None,
) -> None:
    try:
        await di.flow_write_service.persist(flow_config, previous=previous)
    except ValueError as exc:
        raise_invalid(exc)


def assert_interface_publishable(interface: FlowUIDocument) -> None:
    try:
        assert_flow_ui_publishable(interface, get_settings().flow_ui)
    except ValueError as exc:
        raise_invalid(exc)


def assert_branch_interfaces_publishable(branches: Mapping[str, BranchConfig]) -> None:
    for branch_cfg in branches.values():
        if branch_cfg.interface is not None:
            assert_interface_publishable(branch_cfg.interface)


def speech_to_json(settings: FlowSpeechSettings | None) -> JsonObject | None:
    if settings is None:
        return None
    dumped = settings.model_dump(mode="json", exclude_none=True)
    return dumped or None


def generate_flow_url(
    flow_id: str, flow_kind: FlowType | None = None, external_url: str | None = None
) -> str:
    if flow_kind == FlowType.EXTERNAL and external_url:
        return external_url
    settings = get_settings()
    return f"https://{settings.server.host}:{settings.server.port}/flows/{flow_id}"


def flow_variable_models(
    raw_variables: JsonValue | Mapping[str, FlowVariableConfig] | None,
    field_name: str,
) -> dict[str, FlowVariableConfig]:
    if raw_variables is None:
        return {}
    if not isinstance(raw_variables, Mapping):
        raise ValueError(f"{field_name} must be an object")
    out: dict[str, FlowVariableConfig] = {}
    for key, raw_value in raw_variables.items():
        if not key:
            raise ValueError(f"{field_name} keys must be non-empty strings")
        if isinstance(raw_value, FlowVariableConfig):
            out[key] = raw_value
        elif isinstance(raw_value, Mapping):
            out[key] = FlowVariableConfig.model_validate(
                require_json_object(raw_value, f"{field_name}.{key}")
            )
        else:
            out[key] = FlowVariableConfig(
                value=require_json_value(raw_value, f"{field_name}.{key}"),
            )
    return out


def graph_nodes_payload(nodes: Mapping[str, GraphNodeConfig]) -> dict[str, JsonObject]:
    return {
        node_id: node.model_dump(mode="json", by_alias=True, exclude_none=True, exclude_unset=True)
        for node_id, node in nodes.items()
    }


def _drop_files_fields(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        out: JsonObject = {}
        for key, item in value.items():
            if key != "files":
                out[key] = _drop_files_fields(item)
        return out
    if isinstance(value, list):
        out_array: JsonArray = []
        for item in value:
            out_array.append(_drop_files_fields(item))
        return out_array
    return value


def _flow_semantic_payload(flow_cfg: FlowConfig) -> JsonObject:
    payload: JsonObject = flow_cfg.model_dump(
        mode="json",
        exclude={
            "version",
            "flow_row_id",
            "is_current",
            "created_at",
            "updated_at",
            "source",
            "public_fields",
            "store_card_image_url",
            "metadata",
            "speech",
            "resources",
            "channels",
            "store",
            "permission",
            "timeout",
            "max_retries",
            "hidden",
        },
    )
    return require_json_object(_drop_files_fields(payload), "flow.semantic_payload")


def _flows_root() -> Path:
    return Path(__file__).resolve().parents[1]


def build_bundle_index(flows_root: Path) -> dict[str, str]:
    registry_path = flows_root / "registry.yaml"
    bundles_dir = flows_root / "bundles"
    if not registry_path.exists():
        raise_internal(RuntimeError(f"Registry not found: {registry_path}"))

    loaded_raw = parse_yaml_value(registry_path.read_text(encoding="utf-8"), "registry.yaml")
    if loaded_raw is None:
        raise_internal(RuntimeError("registry.yaml is empty"))
    registry_data = require_json_object(loaded_raw, "registry.yaml")
    registry_flows = require_json_array(registry_data.get("flows"), "registry.flows")

    flow_to_bundle: dict[str, str] = {}
    for entry in registry_flows:
        if isinstance(entry, str):
            bundle_id = entry
        elif isinstance(entry, dict):
            raw_id = entry.get("id")
            if not isinstance(raw_id, str) or not raw_id:
                raise_internal(RuntimeError("Registry flow entry must include non-empty string 'id'"))
            bundle_id = raw_id
        else:
            raise_internal(RuntimeError("Registry flow entry must be string or object"))

        flow_path = find_bundle_flow_config(bundles_dir / bundle_id)
        if flow_path is None:
            raise_internal(RuntimeError(f"Bundle flow config not found for '{bundle_id}'"))

        raw_flow = read_bundle_flow_config(flow_path)

        flow_id = raw_flow.get("flow_id")
        if not isinstance(flow_id, str) or not flow_id:
            raise_internal(RuntimeError(f"Bundle '{bundle_id}' must define non-empty flow_id"))
        flow_to_bundle[flow_id] = bundle_id
    return flow_to_bundle


async def get_bundle_update_flags(
    flows: list[FlowConfig],
    di: Di,
    flows_root: Path,
) -> dict[str, bool]:
    flags: dict[str, bool] = {flow_cfg.flow_id: False for flow_cfg in flows}
    file_flows = [flow_cfg for flow_cfg in flows if flow_cfg.source == "file"]
    if not file_flows:
        return flags

    flow_to_bundle = build_bundle_index(flows_root)
    loader = FlowsLoader(
        bundles_dir=flows_root / "bundles",
        registry_path=flows_root / "registry.yaml",
        flow_access_service=di.flow_access_service,
        files_service=di.files_service,
        agent_memory_provisioner=di.agent_memory_provisioner,
    )
    loader.load_registry_yaml()
    for flow_cfg in file_flows:
        bundle_id = flow_to_bundle.get(flow_cfg.flow_id)
        if bundle_id is None:
            # source=file без каталожного id (копия / рассинхрон) — индикатора обновления нет.
            continue
        bundle_cfg = await loader.build_flow_bundle_config(bundle_id)
        if bundle_cfg is None:
            raise_internal(RuntimeError(f"bundle_config_none for bundle_id={bundle_id}"))
        flags[flow_cfg.flow_id] = _flow_semantic_payload(flow_cfg) != _flow_semantic_payload(
            bundle_cfg
        )
    return flags


async def inline_tools_list(
    tools: Sequence[JsonValue], di: Di
) -> list[JsonValue]:
    inlined: list[JsonValue] = []
    for tool in tools:
        inlined.append(await _inline_single_tool(tool, di))
    return inlined


async def _inline_single_tool(tool: JsonValue, di: Di) -> JsonObject:
    if isinstance(tool, str):
        tool_ref = await ToolReference.get(ToolReference.row_id_for_active_company(tool))
        if tool_ref is not None:
            return tool_ref.model_dump(mode="json")
        node = await NodeConfig.get(NodeConfig.node_row_id_for_active_company(tool))
        if node is not None:
            try:
                inline = node.inline_tool()
            except ValueError as exc:
                raise_invalid(exc)
            nested_tools = inline.get("tools")
            if isinstance(nested_tools, list):
                inline["tools"] = await inline_tools_list(nested_tools, di)
            return inline
        flow_cfg = await FlowConfig.current_for_flow(tool)
        if flow_cfg is not None:
            return _flow_config_to_inline_tool(flow_cfg)
        raise_invalid(ValueError(f"Tool '{tool}' not found in library"))

    if not isinstance(tool, dict):
        raise_invalid(ValueError("Tool entry must be a string or object"))

    tool_obj = require_json_object(tool, "tool")
    tool_id = tool_obj.get("tool_id")

    if tool_obj.get("node_type") == "flow":
        try:
            flow_ref = FlowToolReference.model_validate(tool_obj)
        except ValueError as exc:
            raise_invalid(exc)
        flow_cfg = await FlowConfig.current_for_flow(flow_ref.flow_id)
        if flow_cfg is None:
            raise_invalid(ValueError(f"Flow tool target '{flow_ref.flow_id}' not found"))
        if flow_ref.branch_id != "default" and flow_ref.branch_id not in flow_cfg.branches:
            raise_invalid(
                ValueError(
                    f"Flow tool target '{flow_ref.flow_id}' has no branch "
                    + repr(flow_ref.branch_id)
                )
            )
        return flow_ref.model_dump(mode="json", exclude_none=True)

    if tool_obj.get("node_type") == "llm_node" or tool_obj.get("prompt"):
        nested_tools = tool_obj.get("tools")
        if isinstance(nested_tools, list):
            tool_obj["tools"] = await inline_tools_list(nested_tools, di)
        return tool_obj

    if isinstance(tool_id, str) and tool_id and "code" not in tool_obj:
        tool_ref = await ToolReference.get(ToolReference.row_id_for_active_company(tool_id))
        if tool_ref is not None and tool_ref.code:
            merged = tool_ref.model_dump(mode="json")
            merged.update(tool_obj)
            return merged
    return tool_obj


def _flow_config_to_inline_tool(flow_cfg: FlowConfig) -> JsonObject:
    flow_ref = FlowToolReference(
        tool_id=flow_cfg.flow_id,
        flow_id=flow_cfg.flow_id,
        name=flow_cfg.name,
        description=flow_cfg.description,
    )
    return flow_ref.model_dump(mode="json", exclude_none=True)


def listed_sandbox_tool(di: Di, tool_id: str) -> SandboxTool | None:
    registry = di.tool_registry
    registry.register_builtin_tools()
    tool = registry.get(tool_id)
    return tool if isinstance(tool, SandboxTool) and tool.listed_in_platform_tool_docs else None


async def inline_tools_in_nodes(
    nodes: dict[str, JsonObject], di: Di
) -> dict[str, JsonObject]:
    for node_id, node_config in nodes.items():
        tools = node_config.get("tools", [])
        if isinstance(tools, list) and tools:
            node_config["tools"] = await inline_tools_list(tools, di)
        if (
            node_config.get("node_type") == "code"
            and node_config.get("tool_id")
            and "code" not in node_config
        ):
            tool_id = node_config["tool_id"]
            if not isinstance(tool_id, str):
                raise_invalid(ValueError(f"nodes.{node_id}.tool_id must be a string"))
            tool_ref = await ToolReference.get(ToolReference.row_id_for_active_company(tool_id))
            if tool_ref is not None:
                source = tool_ref.code
                if not source and listed_sandbox_tool(di, tool_id) is not None:
                    # Builtins store metadata only. Publish the same SDK source as the editor.
                    language = node_config.get("language", "python")
                    known = match_capability_language(language) if isinstance(language, str) else None
                    if known is None:
                        raise_invalid(ValueError(f"Unsupported language: {language}"))
                    [source] = await di.sandbox_client.tool_sources(known, [tool_id])
                if not source:
                    continue
                node_config["code"] = source
                if tool_ref.parameters_schema:
                    node_config["parameters_schema"] = tool_ref.parameters_schema
                if tool_ref.description and "description" not in node_config:
                    node_config["description"] = tool_ref.description
        nodes[node_id] = node_config
    return nodes


async def _build_validation_flow(
    di: Di,
    config: JsonObject,
) -> RuntimeFlowProtocol:
    return await di.flow_factory.create_validation_flow(
        config,
        tool_registry=di.tool_registry,
    )


async def validate_tool_nodes(nodes: dict[str, JsonObject]) -> None:
    for node_config in nodes.values():
        if node_config.get("node_type") != "code":
            continue
        tool_id = node_config.get("tool_id")
        has_code = "code" in node_config and node_config.get("code")
        if isinstance(tool_id, str) and tool_id and not has_code:
            tool = await ToolReference.get(ToolReference.row_id_for_active_company(tool_id))
            if tool is not None:
                continue
            node = await NodeConfig.get(NodeConfig.node_row_id_for_active_company(tool_id))
            if node is not None:
                continue
            flow_cfg = await FlowConfig.current_for_flow(tool_id)
            if flow_cfg is None:
                raise_invalid(ValueError(f"Tool '{tool_id}' not found in library"))


def _flow_item_response(
    flow_cfg: FlowConfig,
    *,
    has_bundle_update: bool,
) -> FlowResponse:
    return FlowResponse(
        flow_id=flow_cfg.flow_id,
        version=flow_cfg.version,
        name=flow_cfg.name,
        description=flow_cfg.description,
        flow_type=flow_cfg.flow_type,
        entry=flow_cfg.entry,
        nodes=flow_cfg.nodes,
        edges=flow_cfg.edges,
        variables=flow_cfg.variables,
        tags=flow_cfg.tags,
        branches=flow_cfg.branches,
        hidden=flow_cfg.hidden,
        url=generate_flow_url(flow_cfg.flow_id, flow_cfg.flow_type, flow_cfg.url),
        triggers=flow_cfg.triggers,
        resources=flow_cfg.resources,
        metadata=flow_cfg.metadata,
        source=flow_cfg.source,
        has_bundle_update=has_bundle_update,
        store_card_image_url=flow_cfg.store_card_image_url,
        speech=speech_to_json(flow_cfg.speech),
        interface=flow_cfg.interface,
        employee=flow_cfg.employee,
        headers=flow_cfg.headers,
        status=flow_cfg.status,
        last_health_check=(
            format_instant(flow_cfg.last_health_check) if flow_cfg.last_health_check else None
        ),
        agent_card=flow_cfg.agent_card,
    )


async def op_flows_list(
    payload: FlowsListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[FlowResponse]:
    _ = user
    scope = company_scope()
    index = await FlowConfig.list_current_flow_index_by_created_at_desc()
    if payload.flow_type is not None:
        index = [row for row in index if row.flow_type == payload.flow_type]
    catalog_ids = [row.flow_id for row in index]
    page_ids = await di.flow_access_service.page_viewable_flow_ids(
        catalog_ids,
        user_id=scope.user_id,
        company_id=scope.company_id,
        offset=payload.offset,
        limit=payload.limit,
    )
    total = len(catalog_ids)
    by_id = await FlowConfig.found_current_by_flow_ids(page_ids)
    flows = [by_id[flow_id] for flow_id in page_ids if flow_id in by_id]
    bundle_update_flags = await get_bundle_update_flags(flows, di, _flows_root())
    result: list[FlowResponse] = []
    for flow_cfg in flows:
        result.append(
            _flow_item_response(
                flow_cfg,
                has_bundle_update=bundle_update_flags[flow_cfg.flow_id],
            )
        )
    return OffsetPage[FlowResponse](
        items=result, total=total, limit=payload.limit, offset=payload.offset
    )


async def op_flows_item(
    payload: FlowsFlowIdPayload,
    *,
    user: User,
    di: Di,
) -> FlowResponse:
    _ = user
    _ = await require_view_flow(di, payload.flow_id)
    flow_cfg = await FlowConfig.current_for_flow(payload.flow_id)
    if flow_cfg is None:
        raise_not_found(PlatformNotFoundError("Flow not found"))
    bundle_flags = await get_bundle_update_flags([flow_cfg], di, _flows_root())
    has_bundle_update = bundle_flags[flow_cfg.flow_id]
    return _flow_item_response(
        flow_cfg,
        has_bundle_update=has_bundle_update,
    )


async def op_flows_create_assistant(
    payload: AssistantCreateRequest,
    *,
    user: User,
    di: Di,
) -> FlowResponse:
    _ = user
    scope = await require_company_member(di)
    key = command_idempotency_key(str(payload.request_id) if payload.request_id else None)
    instance = uuid.uuid5(
        uuid.NAMESPACE_URL, json.dumps(["flows.assistant", scope.company_id, scope.user_id, key])
    )
    graph = build_assistant_flow(payload, _flows_root() / "bundles", instance_id=instance.hex)
    existing = await FlowConfig.current_for_flow(graph.flow_id)
    if existing is not None:
        _ = await require_view_flow(di, graph.flow_id)
        identity = existing.variables.get("assistant_identity")
        if (
            existing.name != payload.name
            or identity is None
            or identity.value != graph.variables["assistant_identity"]
        ):
            raise_conflict(PlatformConflictError("Assistant request already used"))
        return _flow_item_response(existing, has_bundle_update=False)
    _ = await seed_platform_assistant_skills(di.files_service, scope.company_id, missing_only=True)
    return await _create_flow(graph, di)


@contextmanager
def _flow_write_errors() -> Generator[None]:
    try:
        yield
    except PlatformNotFoundError as exc:
        raise_not_found(exc)
    except PlatformConflictError as exc:
        raise_conflict(exc, error_code=exc.error_code, error_params=exc.error_params)
    except ValueError as exc:
        raise_invalid(exc)


async def _verified_assistant(
    payload: AssistantVersion, di: Di,
) -> tuple[FlowConfig, FlowConfig, AssistantCreateRequest]:
    current = await di.flow_write_service.load_base(payload.flow_id, payload.version)
    identity = current.variables.get("assistant_identity")
    if identity is None or identity.secret or not isinstance(identity.value, str):
        raise ValueError("Expected a template assistant")
    before = AssistantCreateRequest(
        name=current.name, instructions=identity.value.partition("\n")[2]
    )
    # Reproduce the whole trusted template. Any custom tool, trigger, employee,
    # prompt or resource requires an independent review in the editor.
    candidate = await _validated_flow(
        build_assistant_flow(
            before, _flows_root() / "bundles", instance_id=payload.flow_id.removeprefix("agent_")
        ),
        di,
    )
    if candidate.content_signature() != current.content_signature():
        raise ValueError("Assistant differs from the platform template")
    return current, candidate, before


async def _audiences(di: Di, company_id: str) -> list[str]:
    rows = await di.authz_service.list_tuples(
        object_type=AuthzObjectType.GROUP, relation=AuthzRelation.COMPANY,
        subject=AuthzSubject.object_ref(AuthzObject.company(company_id)),
        consistency=AuthzConsistency.HIGHER_CONSISTENCY,
    )
    names: set[str] = set()
    for row in rows:
        if "/" not in row.obj.object_key:
            continue
        tenant, name = parse_namespace_key(row.obj.object_key)
        if tenant == company_id and name != PLATFORM_ADMIN_GROUP:
            names.add(name)
    return sorted(names)


async def op_flows_assistant_audience(
    payload: AssistantAudience, *, user: User, di: Di
) -> AssistantAudience:
    _ = user
    scope = await require_company_admin(di.authz_service)
    _ = await require_edit_flow(di, payload.flow_id)
    with _flow_write_errors():
        if payload.group_name is not None:
            _ = await require_share_flow(di, payload.flow_id)
            if payload.group_name not in await _audiences(di, scope.company_id):
                raise ValueError("Select a company group")
            _ = await _verified_assistant(payload, di)
        elif payload.publication_id is None:
            raise ValueError("Select a publication to revoke")
        publication_id = await FlowConfig.change_assistant_audience(
            payload.flow_id, payload.version, group_name=payload.group_name,
            expected_id=payload.publication_id, issuer_user_id=scope.user_id,
        )
        return payload.model_copy(update={"publication_id": publication_id})


async def _require_trial(di: Di, binding: AssistantBinding) -> CompanyScope:
    if binding.publication_id is None:
        return await require_edit_flow(di, binding.flow_id)
    scope = await require_view_flow(di, binding.flow_id)
    record = await AssistantPublication.for_flow(binding.flow_id)
    if (
        record is None or record.version != binding.version
        or record.publication_id != binding.publication_id
        or not await di.authz_service.check(
            AuthzSubject.user(scope.user_id), AuthzRelation.MEMBER,
            AuthzObject.group(record.group_name, company_id=scope.company_id),
            consistency=AuthzConsistency.HIGHER_CONSISTENCY,
        )
    ):
        raise_forbidden(AuthzDenied("Assistant publication unavailable"))
    return scope


async def company_assistant_name(payload: AssistantBinding, di: Di) -> str | None:
    """Both the consent picker and connected catalog omit ineligible or stale templates."""
    try:
        _ = await _require_trial(di, payload)
        current, _, _ = await _verified_assistant(payload, di)
    except ValueError, PermissionError, WsCommandError, PlatformBoundaryError:
        return None
    return current.name


async def op_flows_assistant_choices(
    payload: AssistantChoicesPayload, *, user: User, di: Di
) -> AssistantChoices:
    _ = user
    offset = payload.offset
    scope = await require_company_admin(di.authz_service) if payload.manage else company_scope()
    groups = await _audiences(di, scope.company_id) if payload.manage else None
    index = await FlowConfig.list_current_flow_index_by_created_at_desc()
    page = await di.flow_access_service.page_viewable_flow_ids(
        [row.flow_id for row in index if row.flow_id.startswith("agent_")],
        user_id=scope.user_id, company_id=scope.company_id,
        offset=offset, limit=ASSISTANT_LIMIT + 1,
    )
    ids = page[:ASSISTANT_LIMIT]
    versions = await FlowConfig.found_current_by_flow_ids(ids)
    items: list[AssistantChoice] = []
    for flow_id in ids:
        config = versions.get(flow_id)
        if config is None:
            continue
        try:
            binding = AssistantBinding(flow_id=flow_id, version=config.version)
        except ValueError:
            continue
        publication = await AssistantPublication.for_flow(flow_id)
        name = None
        published_id = None
        group = None
        if publication is not None and publication.version == binding.version:
            if payload.manage:
                group = publication.group_name
                published_id = publication.publication_id
            else:
                shared = binding.model_copy(update={"publication_id": publication.publication_id})
                name = await company_assistant_name(shared, di)
                if name is not None:
                    published_id = publication.publication_id
        if name is None:
            name = await company_assistant_name(binding, di)
        if name is not None:
            items.append(AssistantChoice(
                flow_id=flow_id, name=name, version=binding.version,
                publication_id=published_id, group_name=group,
            ))
    return AssistantChoices(
        items=items, groups=groups, next_offset=offset + ASSISTANT_LIMIT if len(page) > ASSISTANT_LIMIT else None
    )


async def op_flows_run_assistant(
    payload: AssistantTrialRequest, *, user: User, di: Di,
) -> AssistantTrialPreview | AssistantTask:
    scope = await _require_trial(di, payload)
    with _flow_write_errors():
        current, _, role = await _verified_assistant(payload, di)
        if payload.request_id is None:
            return AssistantTrialPreview(name=current.name, instructions=role.instructions)
        key = json.dumps(["assistant.trial", scope.company_id, user.user_id, payload.flow_id, str(payload.request_id)])
        task_id = uuid.uuid5(uuid.NAMESPACE_URL, key)
        context_id = str(uuid.uuid5(task_id, "context"))
        request = SendMessageRequest(
            message=Message(
                role=ROLE_USER, context_id=context_id, task_id=str(task_id),
                message_id=str(uuid.uuid5(task_id, "input")), parts=[Part(text=payload.message)],
            ),
            configuration=SendMessageConfiguration(return_immediately=True),
        )
        channel = di.flow_ingress_service.channel(payload.flow_id, context=require_context())
        task = await channel.on_message_send(request, trial_version=current.version)
        if task.id != str(task_id) or task.context_id != context_id:
            raise ValueError("Unexpected trial destination")
        return AssistantTask(
            flow_id=current.flow_id, version=current.version, task_id=task.id, context_id=context_id,
        )


async def op_flows_revise_assistant(
    payload: AssistantRevisionRequest, *, user: User, di: Di,
) -> AssistantRevisionResult:
    _ = user
    _ = await require_edit_flow(di, payload.flow_id)
    with _flow_write_errors():
        service = di.flow_write_service
        current, candidate, before = await _verified_assistant(payload, di)
        if before.instructions == payload.instructions:
            raise ValueError("Assistant instructions are unchanged")
        version = current.version
        if not payload.preview:
            role = AssistantCreateRequest(name=current.name, instructions=payload.instructions)
            candidate.variables["assistant_identity"].value = role.identity()
            candidate.description = role.description()
            version = (await service.publish_revision(candidate, current)).version
        return AssistantRevisionResult(
            name=current.name, version=version, previous_instructions=before.instructions
        )


async def op_flows_create(
    payload: FlowCreateRequest,
    *,
    user: User,
    di: Di,
) -> FlowResponse:
    _ = user
    _ = await require_company_member(di)
    return await _create_flow(payload, di)


async def _validated_flow(payload: FlowCreateRequest, di: Di) -> FlowConfig:
    try:
        variables = flow_variable_models(payload.variables, "variables")
    except ValueError as exc:
        raise_invalid(exc)
    request_nodes = graph_nodes_payload(payload.nodes)
    await validate_tool_nodes(request_nodes)
    nodes = await inline_tools_in_nodes(request_nodes, di)
    validator = FlowValidator(
        resolve_node_refs=True,
        flow_builder=lambda config: _build_validation_flow(di, config),
    )
    validation_result = await validator.validate(
        nodes=nodes,
        edges=[edge.model_dump(mode="json", by_alias=True) for edge in payload.edges],
        entry=payload.entry,
        variables=payload.variables,
    )
    if not validation_result.valid:
        errors = [error.message for error in validation_result.errors]
        raise_invalid(ValueError("; ".join(errors)))

    branches_payload = {
        branch_id: branch_payload_to_config(branch_req)
        for branch_id, branch_req in payload.branches.items()
    }
    interface = payload.interface if payload.interface is not None else default_chat_document()
    assert_interface_publishable(interface)
    assert_branch_interfaces_publishable(branches_payload)
    description = payload.description if payload.description is not None else ""
    return FlowConfig(
        flow_id=payload.flow_id,
        name=payload.name,
        description=description,
        entry=payload.entry,
        nodes=nodes,
        edges=payload.edges,
        variables=variables,
        tags=payload.tags,
        branches=branches_payload,
        resources=payload.resources,
        source="api",
        store_card_image_url=payload.store_card_image_url,
        speech=payload.speech,
        interface=interface,
        employee=payload.employee,
    )


async def _create_flow(payload: FlowCreateRequest, di: Di) -> FlowResponse:
    flow_config = await _validated_flow(payload, di)
    try:
        await persist_flow_with_authz(di, flow_config, previous=None)
    except PlatformConflictError:
        # Creation must not disclose an existing private flow's current version.
        raise_conflict(PlatformConflictError("Flow already exists"))
    await sync_flow_employee(di.authz_service, di.mail_service, flow_config)
    return _flow_item_response(
        flow_config,
        has_bundle_update=False,
    )


async def op_flows_update(
    payload: FlowCreateRequest,
    *,
    user: User,
    di: Di,
) -> FlowResponse:
    _ = user
    _ = await require_edit_flow(di, payload.flow_id)
    try:
        variables = flow_variable_models(payload.variables, "variables")
    except ValueError as exc:
        raise_invalid(exc)
    branches = {
        branch_id: branch_payload_to_config(branch_req)
        for branch_id, branch_req in payload.branches.items()
    }
    nodes = await inline_tools_in_nodes(graph_nodes_payload(payload.nodes), di)
    with _flow_write_errors():
        flow_config = await di.flow_write_service.replace_current(
            payload,
            nodes=nodes,
            variables=variables,
            branches=branches,
        )

    return _flow_item_response(
        flow_config,
        has_bundle_update=False,
    )


async def op_flows_remove(
    payload: FlowsFlowIdPayload,
    *,
    user: User,
    di: Di,
) -> FlowDeletedResponse:
    _ = user
    scope = await require_edit_flow(di, payload.flow_id)
    existing = await FlowConfig.current_for_flow(payload.flow_id)
    deleted = await FlowConfig.delete_by_flow_id(payload.flow_id)
    if not deleted:
        raise_not_found(PlatformNotFoundError("Flow not found"))
    branch_ids = list(existing.branches.keys()) if existing is not None else []
    await di.flow_access_service.sync_flow_deleted(
        payload.flow_id, company_id=scope.company_id, branch_ids=branch_ids
    )
    await remove_flow_employee(di.authz_service, di.mail_service, payload.flow_id)
    await publish_event_to_user(
        user_id=scope.user_id,
        type="flows/flow/deleted",
        payload={"flow_id": payload.flow_id},
    )
    return FlowDeletedResponse(status="deleted", flow_id=payload.flow_id)


def _store_bundle_tags(raw_tags: JsonValue | None, bundle_id: str) -> list[str]:
    if raw_tags is None:
        return []
    if not isinstance(raw_tags, list):
        raise_internal(RuntimeError(f"Bundle '{bundle_id}' field 'tags' must be list[str]"))
    tags: list[str] = []
    for tag in raw_tags:
        if not isinstance(tag, str):
            raise_internal(RuntimeError(f"Bundle '{bundle_id}' field 'tags' must be list[str]"))
        tags.append(tag)
    return tags


async def op_flows_store_bundles(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[FlowStoreBundleResponse]:
    _ = payload
    _ = user
    _ = await require_company_member(di)
    flows_root = _flows_root()
    registry_path = flows_root / "registry.yaml"
    bundles_dir = flows_root / "bundles"
    if not registry_path.exists():
        raise_internal(RuntimeError(f"Registry not found: {registry_path}"))
    loaded_raw = parse_yaml_value(registry_path.read_text(encoding="utf-8"), "registry.yaml")
    if loaded_raw is None:
        raise_internal(RuntimeError("registry.yaml is empty"))
    registry_data = require_json_object(loaded_raw, "registry.yaml")
    registry_flows = require_json_array(registry_data.get("flows"), "registry.flows")
    result: list[FlowStoreBundleResponse] = []
    for entry in registry_flows:
        if isinstance(entry, str):
            bundle_id = entry
            is_public = True
        elif isinstance(entry, dict):
            raw_id = entry.get("id")
            if not isinstance(raw_id, str) or not raw_id:
                raise_internal(RuntimeError("Registry flow entry must include non-empty string 'id'"))
            bundle_id = raw_id
            raw_public = entry.get("public")
            if raw_public is None:
                is_public = False
            elif isinstance(raw_public, bool):
                is_public = raw_public
            else:
                raise_internal(RuntimeError("Registry flow entry field 'public' must be boolean"))
        else:
            raise_internal(RuntimeError("Registry flow entry must be string or object"))
        if not is_public:
            continue
        flow_path = find_bundle_flow_config(bundles_dir / bundle_id)
        if flow_path is None:
            raise_internal(RuntimeError(f"Bundle flow config not found for '{bundle_id}'"))
        raw_flow = read_bundle_flow_config(flow_path)
        hidden_value = raw_flow.get("hidden")
        if hidden_value is None:
            hidden_value = False
        if not isinstance(hidden_value, bool):
            raise_internal(RuntimeError(f"Field 'hidden' must be boolean in bundle '{bundle_id}'"))
        if hidden_value:
            continue
        flow_id = raw_flow.get("flow_id")
        if not isinstance(flow_id, str) or not flow_id:
            raise_internal(RuntimeError(f"Bundle '{bundle_id}' must define non-empty flow_id"))
        name = raw_flow.get("name")
        if not isinstance(name, str) or not name:
            raise_internal(RuntimeError(f"Bundle '{bundle_id}' must define non-empty name"))
        description = raw_flow.get("description")
        if description is not None and not isinstance(description, str):
            raise_internal(RuntimeError(f"Bundle '{bundle_id}' field 'description' must be string"))
        installed = await FlowConfig.current_for_flow(flow_id) is not None
        result.append(
            FlowStoreBundleResponse(
                bundle_id=bundle_id,
                flow_id=flow_id,
                name=name,
                description=description if isinstance(description, str) else None,
                tags=_store_bundle_tags(raw_flow.get("tags"), bundle_id),
                installed=installed,
            )
        )
    return ListResponse[FlowStoreBundleResponse](items=result)


async def op_flows_validate(
    payload: FlowValidateRequest,
    *,
    user: User,
    di: Di,
) -> FlowValidateResponse:
    _ = user
    if payload.flow_id is not None:
        _ = await require_view_flow(di, payload.flow_id)
    else:
        _ = await require_company_member(di)
    validator = FlowValidator(
        resolve_node_refs=True,
        flow_builder=lambda config: _build_validation_flow(di, config),
    )
    result = await validator.validate(
        nodes=graph_nodes_payload(payload.nodes),
        edges=[edge.model_dump(mode="json", by_alias=True) for edge in payload.edges],
        entry=payload.entry,
        variables=payload.variables,
        flow_id=payload.flow_id,
    )
    return FlowValidateResponse(
        valid=result.valid,
        errors=[
            ValidationErrorResponse(
                code=error.code,
                message=error.message,
                severity=error.severity.value,
                node_id=error.node_id,
                details=error.details,
            )
            for error in result.errors
        ],
        state_keys_used=list(result.state_keys_used),
        var_keys_used=list(result.var_keys_used),
    )


async def op_flows_reload_from_bundle(
    payload: FlowReloadFromBundleRequest,
    *,
    user: User,
    di: Di,
) -> ReloadFlowFromBundleResponse:
    _ = user
    if not payload.flow_id.strip():
        raise_invalid(ValueError("flow_id is required"))
    bundle_id = payload.bundle_id if payload.bundle_id is not None else payload.flow_id
    catalog_install = await authorize_reload_from_bundle(di, payload.flow_id)
    _ = await load_tools_to_db(
        flow_access_service=di.flow_access_service,
        company_id=company_scope().company_id,
    )
    flows_root = _flows_root()
    loader = FlowsLoader(
        bundles_dir=flows_root / "bundles",
        registry_path=flows_root / "registry.yaml",
        flow_access_service=di.flow_access_service,
        files_service=di.files_service,
        agent_memory_provisioner=di.agent_memory_provisioner,
    )
    try:
        loaded_id = await loader.reload_flow_bundle(
            bundle_id,
            target_flow_id=payload.flow_id,
            name=payload.name,
            description=payload.description,
        )
    except PlatformConflictError as exc:
        raise_conflict(exc, error_code=exc.error_code, error_params=exc.error_params)
    except ValueError as exc:
        msg = str(exc).lower()
        if "не найден" in msg or "not found" in msg:
            if catalog_install:
                raise_forbidden(exc)
            raise_not_found(exc)
        raise_invalid(exc)
    reloaded_cfg = await FlowConfig.current_for_flow(loaded_id)
    if reloaded_cfg is None:
        raise_internal(RuntimeError(f"Flow '{loaded_id}' missing after reload-from-bundle"))
    await publish_event_to_user(
        user_id=company_scope().user_id,
        type="flows/flow/updated",
        payload={"flow_id": loaded_id, "version": reloaded_cfg.version},
    )
    return ReloadFlowFromBundleResponse(
        flow_id=loaded_id,
        message=f"Flow '{loaded_id}' перезагружен из bundle",
    )


async def op_flows_versions_list(
    payload: FlowsFlowIdPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[str]:
    _ = user
    _ = await require_view_flow(di, payload.flow_id)
    versions = await FlowConfig.list_version_strings_by_version_desc(payload.flow_id)
    return ListResponse[str](items=versions)


async def op_flows_version_item(
    payload: FlowsFlowVersionPayload,
    *,
    user: User,
    di: Di,
) -> FlowResponse:
    _ = user
    _ = await require_view_flow(di, payload.flow_id)
    version_cfg = await FlowConfig.by_flow_id_and_version(payload.flow_id, payload.version)
    if version_cfg is None:
        raise_not_found(PlatformNotFoundError("Version not found"))
    return _flow_item_response(
        version_cfg,
        has_bundle_update=False,
    )


async def op_flows_refresh_programs(
    payload: FlowsFlowVersionPayload, *, user: User, di: Di,
) -> FlowProgramRefresh:
    _ = user
    _ = await require_edit_flow(di, payload.flow_id)
    with _flow_write_errors():
        return await di.flow_write_service.refresh_programs(payload.flow_id, payload.version)


async def op_flows_version_rollback(
    payload: FlowsFlowVersionPayload,
    *,
    user: User,
    di: Di,
) -> FlowVersionRollbackResponse:
    _ = user
    _ = await require_edit_flow(di, payload.flow_id)
    success = await FlowConfig.rollback_to_version(payload.flow_id, payload.version)
    if not success:
        raise_not_found(PlatformNotFoundError("Version not found"))
    return FlowVersionRollbackResponse(
        status="success",
        message=f"Flow '{payload.flow_id}' rolled back to version {payload.version}",
        flow_id=payload.flow_id,
        version=payload.version,
    )


def _require_path_id(value: str, field_name: str) -> str:
    if value == "":
        raise_invalid(ValueError(f"{field_name} is required"))
    return value


async def _validate_merged_branch(
    di: Di,
    flow_config: FlowConfig,
    branch_id: str,
) -> None:
    assert_branch_interfaces_publishable(flow_config.branches)
    effective = di.flow_factory.apply_branch(flow_config, branch_id)
    entry = effective["entry"]
    if entry is None:
        raise_invalid(ValueError(f"Flow '{flow_config.flow_id}' has no entry"))
    validator = FlowValidator(
        resolve_node_refs=True,
        flow_builder=lambda config: _build_validation_flow(di, config),
    )
    validation_result = await validator.validate(
        nodes=effective["nodes"],
        edges=[
            edge.model_dump(mode="json", by_alias=True)
            for edge in effective["edges"]
        ],
        entry=entry,
        variables=effective["variables"],
        flow_id=flow_config.flow_id,
    )
    if not validation_result.valid:
        errors = [
            error.message
            for error in validation_result.errors
            if error.severity == ValidationSeverity.ERROR
        ]
        raise_invalid(ValueError(f"branch validation failed: {'; '.join(errors)}"))


async def op_flows_branch_create(
    payload: BranchCreateRequest,
    *,
    user: User,
    di: Di,
) -> BranchMutationResponse:
    _ = user
    flow_id = _require_path_id(payload.flow_id, "flow_id")
    _ = await require_edit_flow(di, flow_id)
    flow_config = await FlowConfig.current_for_flow(flow_id)
    if flow_config is None:
        raise_not_found(PlatformNotFoundError(f"Flow '{flow_id}' not found"))
    if payload.branch_id in flow_config.branches:
        raise_conflict(PlatformConflictError(f"branch {payload.branch_id!r} already exists"))
    candidate = flow_config.model_copy(deep=True)
    candidate.branches[payload.branch_id] = branch_payload_to_config(payload)
    await _validate_merged_branch(di, candidate, payload.branch_id)
    await persist_flow_with_authz(di, candidate, previous=flow_config)
    await publish_event_to_user(
        user_id=company_scope().user_id,
        type="flows/branch/created",
        payload={"flow_id": flow_id, "branch_id": payload.branch_id},
    )
    return BranchMutationResponse(
        status="success",
        message=f"Ветка '{payload.branch_id}' создана",
        branch_id=payload.branch_id,
    )


async def op_flows_branch_update(
    payload: BranchUpdateRequest,
    *,
    user: User,
    di: Di,
) -> BranchMutationResponse:
    _ = user
    flow_id = _require_path_id(payload.flow_id, "flow_id")
    branch_id = _require_path_id(payload.branch_id, "branch_id")
    _ = await require_edit_flow(di, flow_id)
    flow_config = await FlowConfig.current_for_flow(flow_id)
    if flow_config is None:
        raise_not_found(PlatformNotFoundError(f"Flow '{flow_id}' not found"))
    if branch_id not in flow_config.branches:
        raise_not_found(PlatformNotFoundError(f"Branch '{branch_id}' not found. Use POST to create."))
    candidate = flow_config.model_copy(deep=True)
    candidate.branches[branch_id] = branch_payload_to_config(payload)
    await _validate_merged_branch(di, candidate, branch_id)
    await persist_flow_with_authz(di, candidate, previous=flow_config)
    await publish_event_to_user(
        user_id=company_scope().user_id,
        type="flows/branch/updated",
        payload={"flow_id": flow_id, "branch_id": branch_id},
    )
    return BranchMutationResponse(
        status="success",
        message=f"Ветка '{branch_id}' обновлена",
        branch_id=branch_id,
    )


async def op_flows_branch_remove(
    payload: FlowsBranchIdPayload,
    *,
    user: User,
    di: Di,
) -> BranchMutationResponse:
    _ = user
    scope = await require_edit_flow(di, payload.flow_id)
    flow_config = await FlowConfig.current_for_flow(payload.flow_id)
    if flow_config is None:
        raise_not_found(PlatformNotFoundError(f"Flow '{payload.flow_id}' not found"))
    if payload.branch_id not in flow_config.branches:
        raise_not_found(PlatformNotFoundError(f"branch {payload.branch_id!r} not found"))
    candidate = flow_config.model_copy(deep=True)
    del candidate.branches[payload.branch_id]
    async with FlowConfig.publication(candidate, previous=flow_config):
        await di.flow_access_service.sync_branch_deleted(
            payload.flow_id, payload.branch_id, company_id=scope.company_id
        )
        await di.flow_write_service.sync_access(candidate)
    await publish_event_to_user(
        user_id=scope.user_id,
        type="flows/branch/deleted",
        payload={"flow_id": payload.flow_id, "branch_id": payload.branch_id},
    )
    return BranchMutationResponse(
        status="success",
        message=f"Ветка '{payload.branch_id}' удалена",
        branch_id=payload.branch_id,
    )


def _preview_share_base_urls() -> tuple[str, str]:
    base = require_platform_public_base_url().rstrip("/")
    return f"{base}/flows", base


async def op_flows_voice_session_query(
    payload: FlowVoiceSessionQueryRequest,
    *,
    user: User,
    di: Di,
) -> FlowVoiceSessionQueryResponse:
    _ = user
    scope = await require_view_flow(di, payload.flow_id)
    cfg = await FlowConfig.current_for_flow(payload.flow_id)
    if cfg is None:
        raise_not_found(PlatformNotFoundError(f"Flow '{payload.flow_id}' not found"))
    branch_id = _require_path_id(payload.branch_id, "branch_id")
    try:
        eff = effective_flow_speech_settings(cfg, branch_id)
    except ValueError as exc:
        raise_invalid(exc)
    stt, tts, vad = eff.overrides()
    query = VoiceSessionQuery.from_overrides(stt, tts, vad).as_query()
    resolved_voice = await resolve_voice_tts_ws_voice(
        company_id=scope.company_id,
        flow_tts=tts,
    )
    if resolved_voice is not None:
        query["tts_voice"] = str(resolved_voice)
    elif "tts_voice" in query:
        del query["tts_voice"]
    logger.info(
        "flows.voice_session_query",
        flow_id=payload.flow_id,
        branch_id=branch_id,
        flow_tts_voice=tts.voice,
        resolved_tts_voice=resolved_voice,
    )
    return FlowVoiceSessionQueryResponse(query=query)


async def op_flows_preview_share(
    payload: FlowPreviewShareRequest,
    *,
    user: User,
    di: Di,
) -> FlowPreviewShareResponse:
    _ = user
    flow_id = _require_path_id(payload.flow_id, "flow_id")
    scope = await require_share_flow(di, flow_id)
    flow_cfg = await FlowConfig.current_for_flow(flow_id)
    if flow_cfg is None:
        raise_not_found(PlatformNotFoundError(f"Flow '{flow_id}' not found"))
    branch_id = _require_path_id(payload.branch_id, "branch_id")
    if flow_cfg.flow_type == FlowType.EXTERNAL:
        branch_id = "default"
    elif flow_cfg.branches and branch_id not in flow_cfg.branches:
        raise_invalid(ValueError(f"Branch '{branch_id}' not found"))

    flows_base, platform_origin = _preview_share_base_urls()
    assistant_title = flow_cfg.name
    embed_id = f"pshare_{uuid.uuid4().hex}"
    config = EmbedConfig(
        embed_id=embed_id,
        company_id=scope.company_id,
        name=f"[preview] {assistant_title}",
        flow_id=flow_id,
        branch_id=branch_id,
        allowed_origins=[],
        status=EmbedStatus.ACTIVE,
        presentation="page",
        theme="dark",
        position="bottom-right",
        show_launcher=False,
        assistant_title=assistant_title,
        interface_locale="auto",
        voice_enabled=False,
        voice_default_on=False,
        preview_share_link=True,
        guest_max_user_messages=payload.guest_max_user_messages,
        created_by=scope.user_id,
    )
    _ = await EmbedConfig.set(config)

    guest_id = f"flow_preview_{uuid.uuid4().hex}"
    embed_session_id = f"embsess_{uuid.uuid4().hex}"
    expires_at = utcnow() + timedelta(seconds=_FLOW_PREVIEW_SHARE_TTL_SECONDS)
    _ = await ensure_persisted_runtime_user(
        di.authz_service,
        user_id=guest_id,
        company_id=scope.company_id,
        name="Flow Preview Guest",
        roles=["guest"],
        attributes={
            "kind": "embed_session_guest",
            "embed_id": embed_id,
            "embed_flow_id": flow_id,
            "embed_branch_id": branch_id,
            "issued_by": "flows.preview_share",
            "token_expires_at": format_instant(expires_at),
            EMBED_SESSION_ID_METADATA_KEY: embed_session_id,
        },
    )
    token = get_token_service().create_embed_session_token(
        user_id=guest_id,
        company_id=scope.company_id,
        roles=["guest"],
        expires_in=_FLOW_PREVIEW_SHARE_TTL_SECONDS,
        metadata={
            "embed_id": embed_id,
            "embed_flow_id": flow_id,
            "embed_branch_id": branch_id,
            "allowed_origin": "",
            "issued_by": "flows.preview_share",
            EMBED_SESSION_ID_METADATA_KEY: embed_session_id,
        },
    )

    handoff_id = str(uuid.uuid4())
    handoff_payload: JsonObject = {
        "jwt": token,
        "embed_id": embed_id,
        "flow_id": flow_id,
        "branch_id": branch_id,
        "assistant_title": assistant_title,
        "theme": "dark",
        "interface_locale": "auto",
        "flows_base_url": flows_base,
        "platform_ui_origin": platform_origin,
        "company_id": scope.company_id,
    }
    await store_flow_preview_handoff(
        redis=di.redis_client,
        handoff_id=handoff_id,
        payload=handoff_payload,
        ttl_seconds=_FLOW_PREVIEW_SHARE_TTL_SECONDS,
    )
    share_url = await di.short_link_service.mint_flow_preview_embed(handoff_id, expires_at)
    logger.info(
        "flows.preview_share_minted",
        flow_id=flow_id,
        branch_id=branch_id,
        embed_id=embed_id,
        issuer_user_id=scope.user_id,
    )
    return FlowPreviewShareResponse(share_url=share_url)


async def op_flows_nodes_bulk_delete(
    payload: BulkDeleteNodesRequest,
    *,
    user: User,
    di: Di,
) -> BulkDeleteNodesResponse:
    _ = user
    flow_id = _require_path_id(payload.flow_id, "flow_id")
    scope = await require_edit_flow(di, flow_id)
    existing = await FlowConfig.current_for_flow(flow_id)
    if existing is None:
        raise_not_found(PlatformNotFoundError(f"Flow '{flow_id}' not found"))
    nodes = existing.nodes
    if nodes is None:
        raise_invalid(ValueError("flow.nodes is required"))
    target_ids = set(payload.node_ids)
    deleted_ids = [node_id for node_id in nodes if node_id in target_ids]
    kept_nodes = {
        node_id: node_value for node_id, node_value in nodes.items() if node_id not in target_ids
    }
    kept_edges: list[Edge] = []
    deleted_edge_count = 0
    for edge in existing.edges:
        if edge.from_node in target_ids or edge.to_node in target_ids:
            deleted_edge_count += 1
            continue
        kept_edges.append(edge)
    kept_entry = existing.entry if existing.entry not in target_ids else None
    updated = existing.model_copy(
        update={"nodes": kept_nodes, "edges": kept_edges, "entry": kept_entry}
    )
    await persist_flow_with_authz(di, updated, previous=existing)
    await publish_event_to_user(
        user_id=scope.user_id,
        type="flows/flow/updated",
        payload={"flow_id": flow_id, "version": updated.version},
    )
    return BulkDeleteNodesResponse(
        flow_id=flow_id,
        deleted_node_ids=deleted_ids,
        deleted_edge_count=deleted_edge_count,
    )


async def op_flows_metadata_update(
    payload: FlowMetadataRequest,
    *,
    user: User,
    di: Di,
) -> FlowMetadataResponse:
    _ = user
    flow_id = _require_path_id(payload.flow_id, "flow_id")
    scope = await require_edit_flow(di, flow_id)
    existing = await FlowConfig.current_for_flow(flow_id)
    if existing is None:
        raise_not_found(PlatformNotFoundError(f"Flow '{flow_id}' not found"))
    metadata: JsonObject = dict(existing.metadata)
    if payload.sticky_notes is not None:
        metadata["sticky_notes"] = payload.sticky_notes
    # UI-метаданные не являются содержимым графа: обновление in-place в текущей
    # строке без создания версии — черновик редактора не конфликтует по base_version.
    existing.metadata = metadata
    _ = await existing.save(update_fields={"metadata"})
    await publish_event_to_user(
        user_id=scope.user_id,
        type="flows/flow/updated",
        payload={"flow_id": flow_id, "version": existing.version},
    )
    return FlowMetadataResponse(flow_id=flow_id, metadata=metadata)


async def _attach_nested_dataflow_for_editor(
    nodes: dict[str, JsonObject],
    di: Di,
    *,
    seen_flow_ids: set[str],
) -> dict[str, JsonObject]:
    out = copy.deepcopy(nodes)
    for node_id, node in out.items():
        if node.get("node_type") != "flow":
            continue
        nested_flow_id = node.get("flow_id")
        if not isinstance(nested_flow_id, str) or nested_flow_id == "":
            raise_invalid(ValueError(f"nodes.{node_id}.flow_id is required"))
        if nested_flow_id in seen_flow_ids:
            continue
        nested_cfg = await FlowConfig.current_for_flow(nested_flow_id)
        if nested_cfg is None:
            raise_not_found(PlatformNotFoundError(f"Flow '{nested_flow_id}' not found"))
        raw_nested_branch_id = node.get("branch_id")
        if raw_nested_branch_id is None:
            nested_branch_id = "default"
        elif not isinstance(raw_nested_branch_id, str) or raw_nested_branch_id.strip() == "":
            raise_invalid(ValueError(f"nodes.{node_id}.branch_id must be a non-empty string"))
        else:
            nested_branch_id = raw_nested_branch_id
        nested_effective = di.flow_factory.apply_branch(nested_cfg, nested_branch_id)
        nested_graph_nodes = _GRAPH_NODE_MAP_ADAPTER.validate_python(nested_effective["nodes"])
        nested_nodes = graph_nodes_payload(nested_graph_nodes)
        nested_nodes = await inline_tools_in_nodes(copy.deepcopy(nested_nodes), di)
        nested_nodes = await _attach_nested_dataflow_for_editor(
            nested_nodes,
            di,
            seen_flow_ids={*seen_flow_ids, nested_flow_id},
        )
        node["__dataflow_nested"] = inspect_flow_dataflow(
            flow_id=nested_flow_id,
            branch_id=nested_branch_id,
            entry=nested_effective["entry"],
            nodes=_GRAPH_NODE_MAP_ADAPTER.validate_python(nested_nodes),
            edges=nested_effective["edges"],
            variables=flow_variable_models(nested_effective["variables"], "nested.variables"),
            sample_state=None,
            observed_runs={},
        ).model_dump(mode="json")
        out[node_id] = node
    return out


async def op_flows_dataflow_inspect(
    payload: FlowDataflowInspectRequest,
    *,
    user: User,
    di: Di,
) -> DataflowInspectResult:
    _ = user
    nodes = payload.nodes
    edges = payload.edges
    entry = payload.entry
    variables = payload.variables
    triggers = payload.triggers
    interface = payload.interface
    if not nodes:
        if payload.flow_id is None:
            raise_invalid(ValueError("nodes or flow_id is required"))
        _ = await require_view_flow(di, payload.flow_id)
        flow_cfg = await FlowConfig.current_for_flow(payload.flow_id)
        if flow_cfg is None:
            raise_not_found(PlatformNotFoundError(f"Flow '{payload.flow_id}' not found"))
        effective = di.flow_factory.apply_branch(flow_cfg, payload.branch_id)
        nodes = _GRAPH_NODE_MAP_ADAPTER.validate_python(effective["nodes"])
        edges = effective["edges"]
        entry = effective["entry"]
        variables = flow_variable_models(effective["variables"], "flow.variables")
        triggers = flow_cfg.triggers
        if interface is None:
            interface = flow_cfg.interface_for_branch(payload.branch_id)

    node_payloads = graph_nodes_payload(nodes)
    node_payloads = await inline_tools_in_nodes(copy.deepcopy(node_payloads), di)
    node_payloads = await _attach_nested_dataflow_for_editor(
        node_payloads, di, seen_flow_ids=set()
    )
    nodes = _GRAPH_NODE_MAP_ADAPTER.validate_python(node_payloads)
    return inspect_flow_dataflow(
        flow_id=payload.flow_id,
        branch_id=payload.branch_id,
        entry=entry,
        nodes=nodes,
        edges=edges,
        variables=variables,
        sample_state=payload.sample_state,
        observed_runs=payload.observed_runs,
        triggers=triggers,
        interface=interface,
    )


def _datasource_palette_card(spec: DatasourceConnectorSpec) -> FlowNodeTypeCard:
    return FlowNodeTypeCard(
        category="sources",
        node_type=NodeType.DATASOURCE.value,
        name=spec.name,
        icon=spec.icon,
        description=spec.description,
        color="#14b8a6",
        inputs=1,
        outputs=1,
        connector_id=spec.connector_id,
    )


async def op_flows_node_types(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[FlowNodeTypeCard]:
    _ = payload
    _ = user
    _ = await require_company_member(di)
    cards = list(FLOW_NODE_TYPE_CARDS)
    for spec in await di.datasource_service.list_connectors():
        cards.append(_datasource_palette_card(spec))
    return ListResponse(items=cards)


async def op_flows_resource_types(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[FlowResourceTypeCard]:
    _ = payload
    _ = user
    _ = await require_company_member(di)
    return ListResponse(items=list(FLOW_RESOURCE_TYPE_CARDS))


async def op_flows_exception_absorb_allow_names(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[str]:
    _ = payload
    _ = user
    _ = await require_company_member(di)
    return ListResponse(items=list_exception_absorb_allow_values())


async def op_flows_execution_limits(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> FlowExecutionLimits:
    _ = payload
    _ = user
    _ = await require_company_member(di)
    return FlowExecutionLimits(graph_max_iterations=get_graph_max_iterations())

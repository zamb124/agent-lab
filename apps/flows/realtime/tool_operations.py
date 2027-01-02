"""Каталог tools: один `op_*` на verb для REST и WS RPC."""

from __future__ import annotations

from apps.flows.di import Di
from apps.flows.realtime.operations import (
    company_scope,
    inline_program_tools,
    require_company_member,
    require_view_flow,
    require_view_tool,
)
from apps.flows.src.models import FlowConfig, ToolReference, flow_tool_parameters_schema
from apps.flows.src.models.enums import CodeMode, ReactToolRole
from apps.flows.src.models.flow_config import FlowToolPickerItem
from apps.flows.src.models.tool_contracts import ToolDefinition
from apps.flows.src.models.tool_reference import (
    PickerCategory,
    ToolCreateRequest,
    ToolDeletedResponse,
    ToolIndexMcpFilter,
    ToolResponse,
    ToolsListAllPayload,
    ToolsListPayload,
    ToolsTagGroupsPayload,
    ToolsToolIdPayload,
)
from apps.flows.src.models.tool_tag_group import ToolTagGroup
from apps.flows.src.services.tool_definition_builder import build_tool_definition_from_base_tool
from apps.flows.src.services.tool_preview import (
    ToolPreviewRequest,
    ToolPreviewResponse,
    build_tool_preview,
)
from apps.flows.src.tools.base import BaseTool
from apps.flows.src.tools.programs import copy_tool, direct_operation, select_tools
from apps.flows.tools.builtin_catalog import builtin_tools
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.models.identity_models import User
from core.pagination import OffsetPage
from core.types import JsonObject
from core.websocket import (
    raise_conflict,
    raise_invalid,
    raise_not_found,
)


def _require_writable_template_name(tool_id: str, *, action: str) -> None:
    if tool_id in builtin_tool_ids():
        raise_conflict(ValueError(f"Reserved SDK name {tool_id!r} cannot be {action}"))


def _tool_response_from_reference(ref: ToolReference) -> ToolResponse:
    """Derive the review policy from the actual program, including locally renamed forwarding functions."""
    operation = direct_operation(ref.code, ref.language, ref.entrypoint) if ref.code else None
    document = ref.document()
    if operation is not None:
        target = builtin_tools()[operation]
        document["effects"] = list(target.effects)
        document["confirmation_floor"] = target.confirmation_floor
    return ToolResponse.model_validate({"title": ref.title, "description": ref.description, **document})


async def _catalog_tool(tool_id: str) -> ToolReference | None:
    tool = await copy_tool(tool_id)
    if tool is not None and not tool.code and tool.code_mode != CodeMode.MCP_TOOL:
        raise_not_found(LookupError("Tool not found"))
    return tool


async def _require_runnable_tool(di: Di, tool_id: str) -> BaseTool:
    stored = await _catalog_tool(tool_id)
    if stored is None:
        raise_not_found(LookupError(f"Tool '{tool_id}' not found"))
    try:
        return await di.tool_registry.materialize(stored)
    except ValueError as exc:
        raise_invalid(exc)


def _flow_response(flow_row: FlowConfig | FlowToolPickerItem) -> ToolResponse:
    return ToolResponse(
        tool_id=flow_row.flow_id,
        title=flow_row.name,
        description=flow_row.description,
        parameters_schema=flow_tool_parameters_schema(),
        tags=flow_row.tags if len(flow_row.tags) > 0 else ["flow"],
        permission=None,
        item_type="flow",
    )


def _picker_text_match(
    *,
    tool_id: str,
    title: str | None,
    description: str | None,
    needle: str | None,
) -> bool:
    if needle is None:
        return True
    hay = " ".join(part for part in (tool_id, title or "", description or "")).lower()
    return needle in hay


async def _tool_picker_ids(category: PickerCategory, needle: str | None) -> list[str]:
    if category == PickerCategory.FLOW:
        return []
    mcp: ToolIndexMcpFilter = "all"
    if category == PickerCategory.MCP:
        mcp = "only"
    elif category in (PickerCategory.CODE, PickerCategory.DEPENDENCY):
        mcp = "exclude"
    rows = await ToolReference.list_tool_index_items_by_tool_id_asc(mcp=mcp, exclude_tool_ids=builtin_tool_ids())
    ids = [
        row.tool_id for row in rows
        if _picker_text_match(tool_id=row.tool_id, title=row.title, description=row.description, needle=needle)
    ]
    # SDK operations are already in scope when choosing a private dependency.
    if category in (PickerCategory.CODE, PickerCategory.ALL):
        ids.extend(
            name for name, tool in sorted(builtin_tools().items())
            if tool.listed_in_platform_tool_docs
            and _picker_text_match(tool_id=name, title=name, description=tool.description, needle=needle)
        )
    return ids


async def _catalog_page(
    di: Di, *, category: PickerCategory, limit: int, offset: int,
    q: str | None = None, include_flows: bool = False,
) -> OffsetPage[ToolResponse]:
    """Page the lightweight index, then materialize only the selected, authorized programs."""
    scope = company_scope()
    needle = q.strip().lower() if q and q.strip() else None
    items: list[ToolResponse] = []
    flow_count = 0
    if include_flows and category in (PickerCategory.ALL, PickerCategory.FLOW):
        flows = {
            row.flow_id: row for row in await FlowConfig.list_tool_picker_index_by_created_at_desc()
            if _picker_text_match(
                tool_id=row.flow_id, title=row.name, description=row.description, needle=needle,
            )
        }
        flow_count = len(flows)
        visible = await di.flow_access_service.page_viewable_flow_ids(
            list(flows), user_id=scope.user_id, company_id=scope.company_id, offset=0, limit=offset + limit,
        )
        items.extend(_flow_response(flows[name]) for name in visible[offset:])
        tool_offset = max(0, offset - len(visible))
    else:
        tool_offset = offset

    ids = await _tool_picker_ids(category, needle)
    if ids and len(items) < limit:
        page_ids = await di.flow_access_service.page_viewable_tool_ids(
            ids, user_id=scope.user_id, company_id=scope.company_id, offset=tool_offset, limit=limit - len(items),
        )
        selected = await select_tools(page_ids)
        for name in page_ids:
            if name not in selected:
                raise_not_found(LookupError(f"Tool {name!r} is no longer available"))
            items.append(_tool_response_from_reference(selected[name]))
    return OffsetPage[ToolResponse](items=items, total=flow_count + len(ids), limit=limit, offset=offset)


async def op_flows_tools_list(
    payload: ToolsListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[ToolResponse]:
    _ = user
    _ = await require_company_member(di)
    return await _catalog_page(di, category=PickerCategory.ALL, limit=payload.limit, offset=payload.offset)


async def op_flows_tools_list_all(
    payload: ToolsListAllPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[ToolResponse]:
    _ = user
    _ = await require_company_member(di)
    return await _catalog_page(
        di, category=payload.picker_category or PickerCategory.ALL, limit=payload.limit, offset=payload.offset,
        q=payload.q, include_flows=True,
    )


async def op_flows_tools_tag_groups(
    payload: ToolsTagGroupsPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[ToolTagGroup]:
    _ = user
    _ = await require_company_member(di)
    groups = await ToolTagGroup.list_by_tag_asc(
        limit=payload.limit, offset=payload.offset
    )
    items = list(groups)
    page_len = len(items)
    total = payload.offset + page_len if page_len < payload.limit else payload.offset + page_len + 1
    return OffsetPage[ToolTagGroup](
        items=items,
        total=total,
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_flows_tools_preview(
    payload: ToolPreviewRequest,
    *,
    user: User,
    di: Di,
) -> ToolPreviewResponse:
    _ = user
    _ = await require_view_tool(di, payload.tool_id)
    tool = await _require_runnable_tool(di, payload.tool_id)
    return build_tool_preview(
        tool,
        binding_overrides=payload.binding_overrides,
        model_args=payload.model_args,
    )


async def op_flows_tools_contract(
    payload: ToolsToolIdPayload,
    *,
    user: User,
    di: Di,
) -> ToolDefinition:
    _ = user
    _ = await require_view_tool(di, payload.tool_id)
    tool = await _require_runnable_tool(di, payload.tool_id)
    return build_tool_definition_from_base_tool(tool)


async def op_flows_tools_item(
    payload: ToolsToolIdPayload,
    *,
    user: User,
    di: Di,
) -> ToolResponse:
    _ = user
    tool = await _catalog_tool(payload.tool_id)
    if tool is not None:
        _ = await require_view_tool(di, payload.tool_id)
        return _tool_response_from_reference(tool)
    _ = await require_view_flow(di, payload.tool_id)
    flow_cfg = await FlowConfig.current_for_flow(payload.tool_id)
    if flow_cfg is None:
        raise_not_found(LookupError("Tool not found"))
    return _flow_response(flow_cfg)


async def op_flows_tools_create(
    payload: ToolCreateRequest,
    *,
    user: User,
    di: Di,
) -> ToolResponse:
    _ = user
    _require_writable_template_name(payload.tool_id, action="created")
    scope = await require_company_member(di)
    react_role = (
        ReactToolRole(payload.react_role) if payload.react_role is not None else ReactToolRole.STANDARD
    )
    if not payload.code.strip():
        raise_invalid(ValueError("Tool code is required"))
    ps: JsonObject = payload.parameters_schema
    raw_properties = ps.get("properties")
    if ps.get("type") != "object" or not isinstance(raw_properties, dict):
        raise_invalid(
            ValueError(
                "parameters_schema must be a JSON Schema object with type object and properties"
            )
        )
    entrypoint = payload.entrypoint
    if entrypoint is not None:
        stripped = entrypoint.strip()
        entrypoint = stripped if stripped else None
    ref = ToolReference(
        tool_id=payload.tool_id,
        title=payload.title,
        description=payload.description,
        code=payload.code,
        tools=await inline_program_tools(payload.tools, di),
        language=payload.language,
        entrypoint=entrypoint,
        parameters_schema=ps,
        output_schema=payload.output_schema,
        tags=payload.tags,
        react_role=react_role,
    )
    _ = await ToolReference.set(ref)
    await di.flow_access_service.sync_tool_saved(
        ref.tool_id,
        company_id=scope.company_id,
        permission=ref.permission,
    )
    return _tool_response_from_reference(ref)


async def op_flows_tools_remove(
    payload: ToolsToolIdPayload,
    *,
    user: User,
    di: Di,
) -> ToolDeletedResponse:
    _ = user
    _require_writable_template_name(payload.tool_id, action="deleted")
    scope = await require_view_tool(di, payload.tool_id)
    deleted = await ToolReference.delete_by_id(ToolReference.row_id_for_active_company(payload.tool_id))
    if not deleted:
        raise_not_found(LookupError("Tool not found"))
    await di.flow_access_service.sync_tool_deleted(
        payload.tool_id, company_id=scope.company_id
    )
    return ToolDeletedResponse(status="deleted", tool_id=payload.tool_id)

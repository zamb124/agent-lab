"""Каталог tools: один `op_*` на verb для REST и WS RPC."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Literal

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
    ToolListIndexItem,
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
from apps.flows.src.tools.programs import copy_tool, tool_template
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.models.identity_models import User
from core.pagination import OffsetPage
from core.types import JsonObject
from core.websocket import (
    raise_conflict,
    raise_invalid,
    raise_not_found,
)


@dataclass(frozen=True, slots=True)
class _PickerRef:
    item_type: Literal["flow", "tool"]
    object_id: str


def _raise_if_platform_builtin(tool_id: str, *, action: str) -> None:
    if tool_id in builtin_tool_ids():
        raise_conflict(ValueError(f"platform builtin {tool_id!r} cannot be {action}"))


def _tool_response_from_reference(t: ToolReference) -> ToolResponse:
    return ToolResponse.model_validate({"title": t.title, "description": t.description, **t.document()})


def _resolve_registry_tool(di: Di, tool_id: str) -> BaseTool | None:
    registry = di.tool_registry
    registry.register_builtin_tools()
    return registry.get(tool_id)


async def _require_runnable_tool(di: Di, tool_id: str) -> BaseTool:
    stored = await copy_tool(tool_id)
    if stored is None:
        raise_not_found(LookupError(f"Tool '{tool_id}' not found"))
    try:
        return await di.tool_registry.materialize(stored)
    except ValueError as exc:
        raise_invalid(exc)


def _tool_response_from_registry_tool(tool: BaseTool) -> ToolResponse:
    document = tool_template(tool).document()
    return ToolResponse.model_validate({
        **document, "effects": list(tool.effects), "confirmation_floor": tool.confirmation_floor,
    })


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


def _index_row_is_mcp(row: ToolListIndexItem) -> bool:
    if row.code_mode == CodeMode.MCP_TOOL:
        return True
    raw_server_id = row.mcp_server_id
    if raw_server_id is not None and raw_server_id.strip():
        return True
    return row.tool_id.startswith("mcp:")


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


def _picker_builtin_tools(di: Di) -> list[BaseTool]:
    """Agent tools can be attached even when the SDK exposes only their native capability."""
    registry = di.tool_registry
    registry.register_builtin_tools()
    return [
        tool
        for _, tool in sorted(registry.list_all().items(), key=lambda item: item[0])
        if tool.name in builtin_tool_ids() and tool.listed_in_platform_tool_docs
    ]


async def _company_tool_picker_index(
    *,
    mcp: ToolIndexMcpFilter,
) -> list[ToolListIndexItem]:
    return await ToolReference.list_tool_index_items_by_tool_id_asc(
        mcp=mcp,
        exclude_tool_ids=builtin_tool_ids(),
    )


async def _flow_picker_refs(
    *,
    needle: str | None,
) -> list[_PickerRef]:
    refs: list[_PickerRef] = []
    for row in await FlowConfig.list_tool_picker_index_by_created_at_desc():
        if not _picker_text_match(
            tool_id=row.flow_id,
            title=row.name,
            description=row.description,
            needle=needle,
        ):
            continue
        refs.append(_PickerRef(item_type="flow", object_id=row.flow_id))
    return refs


def _tool_picker_mcp_filter(*, include_mcp: bool, mcp_only: bool) -> ToolIndexMcpFilter:
    if mcp_only:
        return "only"
    if not include_mcp:
        return "exclude"
    return "all"


async def _tool_picker_refs(
    di: Di,
    *,
    include_mcp: bool,
    mcp_only: bool,
    needle: str | None,
    include_registry: bool = True,
) -> list[_PickerRef]:
    refs: list[_PickerRef] = []
    mcp_filter = _tool_picker_mcp_filter(include_mcp=include_mcp, mcp_only=mcp_only)
    for row in await _company_tool_picker_index(mcp=mcp_filter):
        is_mcp = _index_row_is_mcp(row)
        if mcp_only and not is_mcp:
            continue
        if not include_mcp and is_mcp:
            continue
        if not _picker_text_match(
            tool_id=row.tool_id,
            title=row.title,
            description=row.description,
            needle=needle,
        ):
            continue
        refs.append(_PickerRef(item_type="tool", object_id=row.tool_id))
    if mcp_only or not include_registry:
        return refs
    for tool in _picker_builtin_tools(di):
        if not _picker_text_match(
            tool_id=tool.name,
            title=tool.name,
            description=tool.description,
            needle=needle,
        ):
            continue
        refs.append(_PickerRef(item_type="tool", object_id=tool.name))
    return refs


async def _page_viewable_picker_refs(
    di: Di,
    catalog: list[_PickerRef],
    *,
    limit: int,
    offset: int,
) -> list[_PickerRef]:
    if offset < 0:
        raise ValueError("offset must be >= 0")
    if not catalog or limit <= 0:
        return []
    needed = offset + limit
    viewable: list[_PickerRef] = []
    pos = 0
    scope = company_scope()
    while pos < len(catalog) and len(viewable) < needed:
        remaining = needed - len(viewable)
        window = catalog[pos : pos + remaining]
        pos += len(window)
        flow_ids = [ref.object_id for ref in window if ref.item_type == "flow"]
        tool_ids = [ref.object_id for ref in window if ref.item_type == "tool"]
        allowed_flows: set[str] = set()
        if flow_ids:
            allowed_flows = set(
                await di.flow_access_service.filter_viewable_flow_ids(
                    flow_ids, user_id=scope.user_id, company_id=scope.company_id
                )
            )
        allowed_tools: set[str] = set()
        if tool_ids:
            allowed_tools = set(
                await di.flow_access_service.filter_viewable_tool_ids(
                    tool_ids, user_id=scope.user_id, company_id=scope.company_id
                )
            )
        for ref in window:
            if ref.item_type == "flow" and ref.object_id in allowed_flows:
                viewable.append(ref)
            elif ref.item_type == "tool" and ref.object_id in allowed_tools:
                viewable.append(ref)
    return viewable[offset : offset + limit]


async def _hydrate_picker_page(
    di: Di,
    page_refs: list[_PickerRef],
) -> list[ToolResponse]:
    flow_ids = [ref.object_id for ref in page_refs if ref.item_type == "flow"]
    tool_ids = [ref.object_id for ref in page_refs if ref.item_type == "tool"]
    platform_ids = builtin_tool_ids()
    company_tool_ids = [tid for tid in tool_ids if tid not in platform_ids]
    flows_by_id = await FlowConfig.found_current_by_flow_ids(flow_ids) if flow_ids else {}
    tools_by_id = (
        await ToolReference.found_unique_by_tool_ids(company_tool_ids) if company_tool_ids else {}
    )
    items: list[ToolResponse] = []
    for ref in page_refs:
        if ref.item_type == "flow":
            flow_row = flows_by_id.get(ref.object_id)
            if flow_row is None:
                raise RuntimeError(
                    f"flow {ref.object_id!r} passed picker Check but is missing from flow_repository"
                )
            items.append(_flow_response(flow_row))
            continue
        if ref.object_id in platform_ids:
            registry_tool = _resolve_registry_tool(di, ref.object_id)
            if registry_tool is None:
                raise RuntimeError(
                    f"platform builtin {ref.object_id!r} is missing from ToolRegistry"
                )
            items.append(_tool_response_from_registry_tool(registry_tool))
            continue
        tool_row = tools_by_id.get(ref.object_id)
        if tool_row is None:
            raise RuntimeError(
                f"tool {ref.object_id!r} passed picker Check but is missing from tool_repository"
            )
        items.append(
            _tool_response_from_reference(tool_row)
        )
    return items


async def _tool_picker_total(
    di: Di,
    *,
    mcp: ToolIndexMcpFilter,
    include_registry: bool,
    needle: str | None,
    catalog: list[_PickerRef],
) -> int:
    if needle is not None:
        return len(catalog)
    total = await ToolReference.count_index(
        mcp=mcp,
        exclude_tool_ids=builtin_tool_ids(),
    )
    if include_registry:
        total += len(_picker_builtin_tools(di))
    return total


async def _list_picker_tools_and_flows(
    di: Di,
    *,
    picker_category: PickerCategory,
    limit: int,
    offset: int,
    q: str | None = None,
) -> OffsetPage[ToolResponse]:
    needle = q.strip().lower() if isinstance(q, str) and q.strip() else None
    scope = company_scope()
    if picker_category == PickerCategory.FLOW:
        catalog = await _flow_picker_refs(needle=needle)
        page_ids = await di.flow_access_service.page_viewable_flow_ids(
            [ref.object_id for ref in catalog],
            user_id=scope.user_id,
            company_id=scope.company_id,
            offset=offset,
            limit=limit,
        )
        page_refs = [_PickerRef(item_type="flow", object_id=flow_id) for flow_id in page_ids]
        total = len(catalog)
    elif picker_category == PickerCategory.MCP:
        catalog = await _tool_picker_refs(
            di, include_mcp=True, mcp_only=True, needle=needle
        )
        page_ids = await di.flow_access_service.page_viewable_tool_ids(
            [ref.object_id for ref in catalog],
            user_id=scope.user_id,
            company_id=scope.company_id,
            offset=offset,
            limit=limit,
        )
        page_refs = [_PickerRef(item_type="tool", object_id=tool_id) for tool_id in page_ids]
        total = await _tool_picker_total(
            di,
            mcp="only",
            include_registry=False,
            needle=needle,
            catalog=catalog,
        )
    elif picker_category in (PickerCategory.CODE, PickerCategory.DEPENDENCY):
        # SDK operations are already in scope. Only other programs need a local copy.
        include_registry = picker_category == PickerCategory.CODE
        catalog = await _tool_picker_refs(
            di, include_mcp=False, mcp_only=False, needle=needle, include_registry=include_registry,
        )
        page_ids = await di.flow_access_service.page_viewable_tool_ids(
            [ref.object_id for ref in catalog],
            user_id=scope.user_id,
            company_id=scope.company_id,
            offset=offset,
            limit=limit,
        )
        page_refs = [_PickerRef(item_type="tool", object_id=tool_id) for tool_id in page_ids]
        total = await _tool_picker_total(
            di,
            mcp="exclude",
            include_registry=include_registry,
            needle=needle,
            catalog=catalog,
        )
    else:
        catalog = [
            *(await _flow_picker_refs(needle=needle)),
            *(await _tool_picker_refs(
                di, include_mcp=True, mcp_only=False, needle=needle
            )),
        ]
        page_refs = await _page_viewable_picker_refs(
            di, catalog, limit=limit, offset=offset
        )
        if needle is not None:
            total = len(catalog)
        else:
            flow_total = len([ref for ref in catalog if ref.item_type == "flow"])
            tool_total = await _tool_picker_total(
                di,
                mcp="all",
                include_registry=True,
                needle=None,
                catalog=[],
            )
            total = flow_total + tool_total
    return OffsetPage[ToolResponse](
        items=await _hydrate_picker_page(di, page_refs),
        total=total,
        limit=limit,
        offset=offset,
    )


async def op_flows_tools_list(
    payload: ToolsListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[ToolResponse]:
    _ = user
    scope = await require_company_member(di)
    tools, total = await asyncio.gather(
        ToolReference.list_by_tool_id_asc(limit=payload.limit, offset=payload.offset),
        ToolReference.count_all(),
    )
    allowed_ids = set(
        await di.flow_access_service.filter_viewable_tool_ids(
            [tool_row.tool_id for tool_row in tools],
            user_id=scope.user_id,
            company_id=scope.company_id,
        )
    )
    tools = [tool_row for tool_row in tools if tool_row.tool_id in allowed_ids]
    response_items: list[ToolResponse] = []
    for tool_row in tools:
        response_items.append(
            _tool_response_from_reference(tool_row)
        )
    return OffsetPage[ToolResponse](
        items=response_items,
        total=total,
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_flows_tools_list_all(
    payload: ToolsListAllPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[ToolResponse]:
    _ = user
    _ = await require_company_member(di)
    return await _list_picker_tools_and_flows(
        di,
        picker_category=payload.picker_category
        if payload.picker_category is not None
        else PickerCategory.ALL,
        limit=payload.limit,
        offset=payload.offset,
        q=payload.q,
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
    registry_tool = _resolve_registry_tool(di, payload.tool_id)
    if registry_tool is not None:
        _ = await require_view_tool(di, payload.tool_id)
        if not registry_tool.listed_in_platform_tool_docs:
            raise_not_found(LookupError("Tool not found"))
        return _tool_response_from_registry_tool(registry_tool)
    tool = await ToolReference.get(ToolReference.row_id_for_active_company(payload.tool_id))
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
    _raise_if_platform_builtin(payload.tool_id, action="created")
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
    _raise_if_platform_builtin(payload.tool_id, action="deleted")
    scope = await require_view_tool(di, payload.tool_id)
    deleted = await ToolReference.delete_by_id(ToolReference.row_id_for_active_company(payload.tool_id))
    if not deleted:
        raise_not_found(LookupError("Tool not found"))
    await di.flow_access_service.sync_tool_deleted(
        payload.tool_id, company_id=scope.company_id
    )
    return ToolDeletedResponse(status="deleted", tool_id=payload.tool_id)

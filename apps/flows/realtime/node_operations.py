"""Каталог NodeConfig: один `op_*` на verb для REST и WS RPC."""

from __future__ import annotations

import asyncio

from apps.flows.di import Di
from apps.flows.realtime.operations import (
    inline_program_tools,
    require_company_member,
    require_view_tool,
)
from apps.flows.src.models.enums import CodeMode
from apps.flows.src.models.node_config import (
    NodeConfig,
    NodeDeletedResponse,
    NodeIdPayload,
    NodeListPayload,
)
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.tools.programs import select_tools
from core.logging import get_logger
from core.models.identity_models import User
from core.pagination import OffsetPage
from core.websocket import (
    raise_conflict,
    raise_invalid,
    raise_not_found,
)

logger = get_logger(__name__)


async def _embed_node_tools(node: NodeConfig, di: Di, *, allow_self: bool = False) -> None:
    """Only unresolved selections consult the library. Node links remain graph edges."""
    pending = [
        ref.tool_id for ref in node.tools
        if isinstance(ref, ToolReference) and ref.code is None and ref.code_mode != CodeMode.MCP_TOOL
    ]
    library = await select_tools(pending) if pending else {}
    for index, ref in enumerate(node.tools):
        if not isinstance(ref, ToolReference) or ref.code_mode == CodeMode.MCP_TOOL:
            continue
        template = library.get(ref.tool_id)
        if ref.code is None:
            if template:
                _ = await require_view_tool(di, ref.tool_id)
            elif (allow_self and ref.tool_id == node.node_id) or await NodeConfig.get(
                NodeConfig.node_row_id_for_active_company(ref.tool_id)
            ):
                continue
            else:
                raise_invalid(ValueError(f"Tool '{ref.tool_id}' not found"))
        try:
            doc = ref.selection_payload()
            if template and ref.code is None:
                doc = template.with_overrides(doc)
            program = ToolReference.model_validate(doc)
            _ = program.effective_parameters_schema()
        except ValueError as exc:
            raise_invalid(exc)
        if program.tools:
            program.tools = await inline_program_tools(program.tools, di)
        node.tools[index] = program


async def op_flows_nodes_catalog_list(
    payload: NodeListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[NodeConfig]:
    _ = user
    _ = await require_company_member(di)
    nodes, total = await asyncio.gather(
        NodeConfig.list(limit=payload.limit, offset=payload.offset),
        NodeConfig.count_all(),
    )
    return OffsetPage[NodeConfig](
        items=nodes,
        total=total,
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_flows_nodes_catalog_item(
    payload: NodeIdPayload,
    *,
    user: User,
    di: Di,
) -> NodeConfig:
    _ = user
    _ = await require_company_member(di)
    node = await NodeConfig.get(NodeConfig.node_row_id_for_active_company(payload.node_id))
    if node is None:
        raise_not_found(LookupError("Node not found"))
    return node


async def op_flows_nodes_catalog_create(
    payload: NodeConfig,
    *,
    user: User,
    di: Di,
) -> NodeConfig:
    _ = user
    _ = await require_company_member(di)
    existing = await NodeConfig.get(NodeConfig.node_row_id_for_active_company(payload.node_id))
    if existing is not None:
        raise_conflict(ValueError(f"Node '{payload.node_id}' already exists"))
    await _embed_node_tools(payload, di)
    _ = await NodeConfig.set(payload)
    logger.info("flows.node.created", node_id=payload.node_id)
    return payload


async def op_flows_nodes_catalog_update(
    payload: NodeConfig,
    *,
    user: User,
    di: Di,
) -> NodeConfig:
    _ = user
    _ = await require_company_member(di)
    existing = await NodeConfig.get(NodeConfig.node_row_id_for_active_company(payload.node_id))
    if existing is None:
        raise_not_found(LookupError("Node not found"))
    await _embed_node_tools(payload, di, allow_self=True)
    _ = await NodeConfig.set(payload)
    logger.info("flows.node.updated", node_id=payload.node_id)
    return payload


async def op_flows_nodes_catalog_remove(
    payload: NodeIdPayload,
    *,
    user: User,
    di: Di,
) -> NodeDeletedResponse:
    _ = user
    _ = await require_company_member(di)
    deleted = await NodeConfig.delete_by_id(NodeConfig.node_row_id_for_active_company(payload.node_id))
    if not deleted:
        raise_not_found(LookupError("Node not found"))
    logger.info("flows.node.deleted", node_id=payload.node_id)
    return NodeDeletedResponse(status="deleted", node_id=payload.node_id)

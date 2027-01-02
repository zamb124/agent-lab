"""Picker category filters for GET /flows/api/v1/tools/all."""

from typing import Any

import pytest

from apps.flows.src.models import Edge, FlowConfig, ToolReference
from core.context import require_active_company
from core.integrations.mcp import mcp_tool_reference_id
from tests.flows._flow_versions import save_accessible_flow
from tests.flows.fixtures.tools import empty_parameters_schema, mcp_tool_reference

_TOOLS_ALL_PAGE = 20
_MCP_OVERFLOW = _TOOLS_ALL_PAGE + 5


def _inline_tool_reference(tool_id: str) -> ToolReference:
    return ToolReference(
        tool_id=tool_id,
        title=tool_id,
        description=f"Inline tool {tool_id}",
        code="async def run(args, state):\n    return args",
        parameters_schema=empty_parameters_schema(),
    )


def _flow_config(flow_id: str) -> FlowConfig:
    return FlowConfig(
        flow_id=flow_id,
        name=f"Flow {flow_id}",
        description=f"Picker flow {flow_id}",
        entry="main",
        nodes={"main": {"node_type": "code", "code": "async def run(args, state):\n    return state"}},
        edges=[Edge(from_node="main", to_node=None)],
    )


async def _persist_tool(di, tool: ToolReference) -> None:
    await ToolReference.set(tool)
    await di.flow_access_service.sync_tool_saved(
        tool.tool_id,
        company_id=require_active_company().company_id,
        permission=[],
    )


async def _get_tools_all(
    client,
    *,
    picker_category: str,
    q: str,
) -> dict[str, Any]:
    path = (
        f"/flows/api/v1/tools/all?limit={_TOOLS_ALL_PAGE}&offset=0"
        f"&picker_category={picker_category}&q={q}"
    )
    response = await client.get(path)
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["items"], list)
    return body


@pytest.mark.asyncio
async def test_tools_all_rejects_limit_above_page_max(client, app):
    response = await client.get("/flows/api/v1/tools/all?limit=21&offset=0")
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_tools_all_q_filters_before_pagination(client, app, unique_id, di):
    tool_id = f"picker_search_{unique_id}"
    await _persist_tool(di, _inline_tool_reference(tool_id))

    body = await _get_tools_all(client, picker_category="code", q=tool_id)
    ids = {item["tool_id"] for item in body["items"]}
    assert tool_id in ids
    assert body["total"] >= 1


@pytest.mark.asyncio
async def test_picker_category_flow_is_not_truncated_by_many_mcp_tools(
    client, app, unique_id, di
):
    """Flows вкладка и picker_category=all сохраняют flow при MCP > page size."""
    flow_id = f"picker_flow_{unique_id}"
    code_tool_id = f"picker_code_{unique_id}"
    server_id = f"picker_mcp_{unique_id}"

    await save_accessible_flow(di, _flow_config(flow_id))
    await _persist_tool(di, _inline_tool_reference(code_tool_id))
    for index in range(_MCP_OVERFLOW):
        await _persist_tool(di, mcp_tool_reference(server_id, f"bulk_tool_{index}"))

    flow_body = await _get_tools_all(client, picker_category="flow", q=flow_id)
    flow_ids = {item["tool_id"] for item in flow_body["items"]}
    assert flow_id in flow_ids
    assert all(item.get("item_type") == "flow" for item in flow_body["items"])

    all_body = await _get_tools_all(client, picker_category="all", q=flow_id)
    all_ids = {item["tool_id"] for item in all_body["items"]}
    assert flow_id in all_ids


@pytest.mark.asyncio
async def test_picker_flow_item_contains_complete_flow_tool_schema(
    client, app, unique_id, di
):
    flow_id = f"picker_contract_{unique_id}"
    await save_accessible_flow(di, _flow_config(flow_id))

    body = await _get_tools_all(client, picker_category="flow", q=flow_id)
    item = next(entry for entry in body["items"] if entry["tool_id"] == flow_id)
    assert item["item_type"] == "flow"
    assert item["parameters_schema"] == {
        "type": "object",
        "properties": {
            "request": {
                "type": "string",
                "description": "Запрос, передаваемый дочернему flow",
            }
        },
        "required": ["request"],
        "additionalProperties": False,
    }


@pytest.mark.asyncio
async def test_picker_category_code_total_ignores_mcp_batch(
    client, app, unique_id, di
):
    """Пачка MCP не увеличивает picker_category=code total и не попадает в items."""
    before = await client.get(
        f"/flows/api/v1/tools/all?limit={_TOOLS_ALL_PAGE}&offset=0&picker_category=code"
    )
    assert before.status_code == 200
    before_total = before.json()["total"]
    assert isinstance(before_total, int)

    server_id = f"picker_mcp_bulk_{unique_id}"
    for index in range(_MCP_OVERFLOW):
        await _persist_tool(di, mcp_tool_reference(server_id, f"bulk_tool_{index}"))

    exclude_ids = {
        row.tool_id
        for row in await ToolReference.list_tool_index_items_by_tool_id_asc(mcp="exclude")
    }
    only_ids = {
        row.tool_id
        for row in await ToolReference.list_tool_index_items_by_tool_id_asc(mcp="only")
    }
    mcp_tool_id = mcp_tool_reference_id(server_id, "bulk_tool_0")
    assert mcp_tool_id in only_ids
    assert mcp_tool_id not in exclude_ids
    assert only_ids.isdisjoint(exclude_ids)

    after = await client.get(
        f"/flows/api/v1/tools/all?limit={_TOOLS_ALL_PAGE}&offset=0&picker_category=code"
    )
    assert after.status_code == 200
    after_body = after.json()
    assert after_body["total"] == before_total
    after_ids = {item["tool_id"] for item in after_body["items"]}
    assert mcp_tool_id not in after_ids
    assert all(not str(item_id).startswith(f"mcp:{server_id}:") for item_id in after_ids)


@pytest.mark.asyncio
async def test_picker_category_filters_code_and_mcp(client, app, unique_id, di):
    """picker_category=code и picker_category=mcp возвращают непересекающиеся наборы."""
    code_tool_id = f"picker_inline_{unique_id}"
    server_id = f"picker_mcp_only_{unique_id}"
    mcp_tool_name = "only_mcp_tool"
    mcp_tool_id = mcp_tool_reference_id(server_id, mcp_tool_name)

    await _persist_tool(di, _inline_tool_reference(code_tool_id))
    await _persist_tool(di, mcp_tool_reference(server_id, mcp_tool_name))

    code_body = await _get_tools_all(client, picker_category="code", q=code_tool_id)
    code_ids = {item["tool_id"] for item in code_body["items"]}
    assert code_tool_id in code_ids
    assert mcp_tool_id not in code_ids
    assert all(item.get("item_type") != "flow" for item in code_body["items"])

    mcp_body = await _get_tools_all(client, picker_category="mcp", q=mcp_tool_id)
    mcp_ids = {item["tool_id"] for item in mcp_body["items"]}
    assert mcp_tool_id in mcp_ids
    assert code_tool_id not in mcp_ids


@pytest.mark.asyncio
async def test_picker_does_not_offer_retired_codeless_templates(client, app, unique_id, di):
    name = f"retired_{unique_id}"
    row = _inline_tool_reference(name)
    row.code = None
    await _persist_tool(di, row)
    for category in ("all", "code", "dependency"):
        body = await _get_tools_all(client, picker_category=category, q=name)
        assert not body["items"] and body["total"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["sandbox_codegen", "load_agent_skill", "read_agent_skill_reference"])
async def test_graph_actions_have_no_public_sdk_program(client, app, di, name):
    body = await _get_tools_all(client, picker_category="code", q=name)
    assert name not in {item["tool_id"] for item in body["items"]}
    action = await di.tool_registry.materialize({"tool_id": name})
    assert action is di.tool_registry.require_builtin(name)
    assert not action.listed_in_platform_tool_docs


@pytest.mark.asyncio
async def test_mixed_picker_offsets_count_flow_and_program_with_the_same_id(client, app, unique_id, di):
    name = f"overlap_{unique_id}"
    tool = _inline_tool_reference(name)
    await _persist_tool(di, tool)
    await save_accessible_flow(di, _flow_config(name))
    items = []
    for offset in range(3):
        response = await client.get(f"/flows/api/v1/tools/all?limit=1&offset={offset}&q={name}")
        assert response.status_code == 200, response.text
        page = response.json()
        assert page["total"] == 2
        assert len(page["items"]) == (1 if offset < 2 else 0)
        items.extend(page["items"])
    assert [(item["item_type"], item["tool_id"]) for item in items] == [("flow", name), ("tool", name)]
    assert items[1]["code"] == tool.code

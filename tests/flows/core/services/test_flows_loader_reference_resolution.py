"""Demand-driven резолв tool refs в FlowsLoader при доминировании MCP-каталога."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Never

import pytest

from apps.flows.di import FlowsDi
from apps.flows.realtime.operations import inline_tools_list
from apps.flows.src.models import FlowConfig, NodeConfig, ToolReference
from apps.flows.src.models.enums import NodeType
from apps.flows.src.resources.merge import branch_nodes
from apps.flows.src.services.flows_loader import FlowsLoader, load_tools_to_db
from apps.flows.src.tools.code_tool import CodeTool
from apps.flows.src.tools.programs import snapshot_tool, tool_source
from core.types import JsonObject, JsonValue, require_json_array, require_json_object
from tests.flows.fixtures.tools import mcp_tool_reference


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


@pytest.mark.asyncio
@pytest.mark.timeout(120)
@pytest.mark.usefixtures("app")
async def test_build_example_react_resolves_calculator_without_bulk_tool_list(
    unique_id: str, monkeypatch: pytest.MonkeyPatch, di: FlowsDi,
) -> None:
    """
    Регрессия prod: сборка bundle не должна вызывать ToolReference.list;
    calculator резолвится через get_many по явным ID.
    """
    _ = await load_tools_to_db(
        flow_access_service=di.flow_access_service,
    )

    calculator = await ToolReference.get(ToolReference.row_id_for_active_company("calculator"))
    assert calculator is not None

    server_id = f"loader_mcp_flood_{unique_id}"
    for index in range(250):
        _ = await ToolReference.set(
            mcp_tool_reference(server_id, f"flood_tool_{index}")
        )

    async def _list_must_not_be_called(*_args: object, **_kwargs: object) -> Never:
        raise AssertionError(
            "FlowsLoader must not bulk-load tools via ToolReference.list; use get_many by ID"
        )

    monkeypatch.setattr(ToolReference, "list", _list_must_not_be_called)

    bundles_dir = _repo_root() / "apps" / "flows" / "bundles"
    registry_path = _repo_root() / "apps" / "flows" / "registry.yaml"
    loader = FlowsLoader(
        bundles_dir=bundles_dir,
        registry_path=registry_path,
        flow_access_service=di.flow_access_service,
    )
    flow_config = await loader.build_flow_bundle_config("example_react")
    assert flow_config is not None
    assert flow_config.nodes is not None

    main_node = flow_config.nodes["main"]
    assert isinstance(main_node, dict)
    tools_raw = main_node.get("tools")
    assert isinstance(tools_raw, list)

    tool_ids = [
        item["tool_id"] for item in tools_raw if isinstance(item, dict) and "tool_id" in item
    ]
    assert "calculator" in tool_ids


@pytest.mark.asyncio
async def test_library_node_has_one_tool_contract_for_bundle_and_editor(
    di: FlowsDi, unique_id: str, tmp_path: Path
) -> None:
    node_id = f"lookup_{unique_id}"
    schema: JsonObject = {
        "type": "object",
        "properties": {"sku": {"type": "string"}},
        "required": ["sku"],
    }
    node = NodeConfig(
        node_id=node_id,
        node_type=NodeType.LLM_NODE,
        description="Lookup by SKU",
        prompt="Find the matching item",
        parameters_schema=schema,
    )
    _ = await NodeConfig.set(node)
    try:
        bundle = [await _import_tool(tmp_path, node_id)]
        editor = await inline_tools_list([node_id], di)
        assert editor == bundle
        assert len(editor) == 1
        tool = editor[0]
        assert isinstance(tool, dict)
        assert tool["tool_id"] == node_id
        assert tool["parameters_schema"] == schema
        assert "company_id" not in tool and "node_row_id" not in tool
    finally:
        _ = await NodeConfig.delete_by_id(node.node_row_id)


@pytest.mark.asyncio
async def test_branch_inherits_tools_unless_explicitly_cleared(tmp_path: Path) -> None:
    patch: JsonObject = {"node_type": "llm_node", "llm": {"reasoning_effort": "none"}}
    flow = await _import_bundle(tmp_path, "read_file", {
        "quick": {"name": "Quick", "nodes_mode": "merge", "nodes": {"main": patch}},
        "clear": {"name": "Clear", "nodes_mode": "merge", "nodes": {"main": {**patch, "tools": []}}},
    })
    inherited = branch_nodes(flow.nodes, flow.branches["quick"])
    [original] = require_json_array(inherited["main"]["tools"])
    assert require_json_object(original)["code"] == tool_source("read_file")
    assert branch_nodes(flow.nodes, flow.branches["clear"])["main"]["tools"] == []


async def _import_bundle(root: Path, tool: JsonValue, branches: JsonObject | None = None) -> FlowConfig:
    directory = root / "example"
    directory.mkdir(exist_ok=True)
    _ = (directory / "flow.json").write_text(json.dumps({
        "flow_id": "example", "name": "Example", "entry": "main", "branches": branches or {},
        "nodes": {"main": {"node_type": "llm_node", "prompt": "Hi", "tools": [tool]}},
        "edges": [{"from_node": "main", "to_node": None}],
    }), encoding="utf-8")
    flow = await FlowsLoader(root).build_flow_bundle_config("example")
    assert flow is not None
    return flow


async def _import_tool(root: Path, tool: JsonValue) -> JsonObject:
    flow = await _import_bundle(root, tool)
    assert flow.nodes is not None
    [stored] = require_json_array(flow.nodes["main"]["tools"])
    return require_json_object(stored)


@pytest.mark.asyncio
async def test_import_keeps_the_selected_ask_user_after_template_replacement(
    di: FlowsDi, tmp_path: Path,
) -> None:
    selection: JsonObject = {"node_type": "code", "tool_id": "ask_user", "input_mapping": {"question": "Original"}}
    original = await _import_tool(tmp_path, selection)
    assert original["code"] == tool_source("ask_user")
    assert original["input_mapping"] == {"question": "Original"}
    assert "question" in require_json_object(require_json_object(original["parameters_schema"])["properties"])

    replacement = "async def run(args, state):\n    return 'new template'\n"
    catalog = {"ask_user": ToolReference(
        tool_id="ask_user", code=replacement, entrypoint="run",
        parameters_schema={"type": "object", "properties": {}},
    )}
    latest = await snapshot_tool(selection, selections=catalog)
    assert latest["code"] == replacement
    assert await snapshot_tool(original, selections=catalog) == original
    assert await _import_tool(tmp_path, latest) == latest
    assert await _import_tool(tmp_path, original) == original
    assert await inline_tools_list([original], di) == [original]
    tool = await di.tool_registry.materialize(original)
    assert isinstance(tool, CodeTool) and tool.direct is di.tool_registry.require_builtin("ask_user")


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["", "  ", "\n\t"])
async def test_empty_source_is_never_replaced_by_a_template(tmp_path: Path, source: str) -> None:
    for kind in (None, "code"):
        with pytest.raises(ValueError, match="empty program"):
            _ = await _import_tool(tmp_path, {"tool_id": "ask_user", "node_type": kind, "code": source})


@pytest.mark.asyncio
async def test_import_expands_nested_dependencies_and_detaches_node_metadata(tmp_path: Path, unique_id: str) -> None:
    schema: JsonObject = {"type": "object", "properties": {}}
    child = ToolReference(
        tool_id=f"price_{unique_id}", language="javascript", entrypoint="priceOf",
        code="async function priceOf(args, state) { return 12; }", parameters_schema=schema,
        program_id="a" * 64,
    )
    parent: JsonObject = {
        "tool_id": "quote", "node_type": "code", "parameters_schema": schema,
        "code": f"async def run(args, state):\n    return await tools.call({child.tool_id!r})\n",
        "tools": [child.tool_id],
    }
    _ = await ToolReference.set(child)
    try:
        saved = await _import_tool(tmp_path, parent)
    finally:
        _ = await ToolReference.delete_by_id(ToolReference.row_id_for_active_company(child.tool_id))
    assert saved["tools"] == [child.document()]
    assert await _import_tool(tmp_path, saved) == saved
    with pytest.raises(ValueError, match=child.tool_id):
        _ = await _import_tool(tmp_path, parent)
    node = NodeConfig(
        node_id="calc", node_type=NodeType.CODE, code="async def run(args, state):\n    return {}\n",
        parameters_schema=schema, prompt="", tools=[child],
    )
    embedded = node.inline_tool()
    assert "prompt" not in embedded and "llm" not in embedded
    assert embedded["tools"] == [child.document()]
    assert ToolReference.model_validate(embedded).tools == [child.document()]


@pytest.mark.asyncio
async def test_import_never_executes_a_pin_from_another_bundle(tmp_path: Path, di: FlowsDi) -> None:
    stale: JsonObject = {"company_id": "foreign", "tool_row_id": "foreign:old", "program_id": "f" * 64}
    schema: JsonObject = {"type": "object", "properties": {"program_id": {"type": "string"}}}
    source = "async def run(args, state):\n    return 17\n"
    child: JsonObject = {
        "tool_id": "local_child", "code": source, "parameters_schema": schema, "params": stale,
    }
    parent: JsonObject = {"tool_id": "ask_user", "code": source, "parameters_schema": schema}
    imported: JsonObject = {**parent, **stale, "tools": [{**child, **stale}]}
    saved = await _import_tool(tmp_path, imported)
    assert saved == {**parent, "tools": [child]}
    assert await inline_tools_list([imported], di) == [await snapshot_tool({
        **parent, "tools": [ToolReference.model_validate(child).document()],
    })]
    condition: JsonObject = {"type": "code", "language": "python", "code": source, "program_id": stale["program_id"]}
    branch: JsonObject = {
        "name": "Local", "entry": "calc",
        "nodes": {"calc": {"node_type": "code", "code": source, "program_id": stale["program_id"]}},
        "edges": [{"from_node": "calc", "to_node": None, "condition": condition}],
    }
    flow = await _import_bundle(tmp_path, imported, {"local": branch})
    local = flow.branches["local"]
    assert local.nodes and local.nodes["calc"] == {"node_type": "code", "code": source}
    assert local.edges and local.edges[0].condition
    assert local.edges[0].condition.model_dump(exclude_none=True) == {
        "type": "code", "language": "python", "code": source,
    }

"""Demand-driven резолв tool refs в FlowsLoader при доминировании MCP-каталога."""

from __future__ import annotations

from pathlib import Path
from typing import Never

import pytest

from apps.flows.di import FlowsDi
from apps.flows.realtime.operations import inline_tools_list
from apps.flows.src.models import BranchConfig, NodeConfig, ToolReference
from apps.flows.src.models.enums import NodeType
from apps.flows.src.resources.merge import branch_nodes
from apps.flows.src.services.flows_loader import FlowsLoader, load_tools_to_db
from core.types import JsonObject
from tests.flows.fixtures.tools import mcp_tool_reference


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_build_example_react_resolves_calculator_without_bulk_tool_list(
    app, unique_id: str, monkeypatch: pytest.MonkeyPatch,
    di,
) -> None:
    """
    Регрессия prod: сборка bundle не должна вызывать ToolReference.list;
    calculator резолвится через get_many по явным ID.
    """
    _ = app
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
    loader._target_company_id = "system"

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
        loader = FlowsLoader(tmp_path)
        await loader._ensure_references_resolved({node_id})
        bundle = loader._inline_tools_recursive([node_id], context="lookup")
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


def test_branch_inherits_tools_unless_explicitly_cleared(tmp_path: Path) -> None:
    loader = FlowsLoader(tmp_path)
    base: dict[str, JsonObject] = {"reader": {"node_type": "llm_node", "tools": ["read_file"]}}
    patch: JsonObject = {"node_type": "llm_node", "llm": {"reasoning_effort": "none"}}
    branches = loader._inline_tools_in_branches({
        "quick": {"nodes": {"reader": patch}},
        "clear": {"nodes": {"reader": {**patch, "tools": []}}},
    })
    for name, expected in (("quick", ["read_file"]), ("clear", [])):
        nodes = branch_nodes(base, BranchConfig.model_validate({"name": name, "nodes_mode": "merge", **branches[name]}))
        assert nodes["reader"]["tools"] == expected

"""Unit-тесты depends_on_flow_ids для platform bundle flows."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig, NodeConfig
from apps.flows.src.services.flows_loader import FlowsLoader, publish_catalog
from apps.flows.src.tools.programs import tool_source
from core.context import require_active_company
from core.types import JsonObject, require_json_array, require_json_object


@pytest.fixture
def bundles_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "apps" / "flows" / "bundles"


@pytest.fixture
def loader(bundles_dir: Path, di) -> FlowsLoader:
    return FlowsLoader(
        bundles_dir=bundles_dir,
        registry_path=bundles_dir.parent / "registry.yaml",
        flow_access_service=di.flow_access_service,
    )


def test_expand_handoff_demo_parent_puts_child_first(loader: FlowsLoader) -> None:
    ordered = list(loader._bundle_dependencies(["handoff_demo_parent"]))
    assert ordered.index("handoff_demo_child") < ordered.index("handoff_demo_parent")


def test_read_depends_on_flow_ids_from_handoff_parent(loader: FlowsLoader, bundles_dir: Path) -> None:
    deps = loader._read_bundle_depends_on_flow_ids(bundles_dir / "handoff_demo_parent")
    assert deps == ["handoff_demo_child"]


def test_expand_detects_cycle(loader: FlowsLoader, tmp_path: Path, di) -> None:
    parent_dir = tmp_path / "cycle_parent"
    child_dir = tmp_path / "cycle_child"
    parent_dir.mkdir()
    child_dir.mkdir()
    (parent_dir / "flow.json").write_text(
        '{"flow_id":"cycle_parent","depends_on_flow_ids":["cycle_child"]}',
        encoding="utf-8",
    )
    (child_dir / "flow.json").write_text(
        '{"flow_id":"cycle_child","depends_on_flow_ids":["cycle_parent"]}',
        encoding="utf-8",
    )
    cycle_loader = FlowsLoader(
        bundles_dir=tmp_path,
        registry_path=tmp_path / "registry.yaml",
        flow_access_service=di.flow_access_service,
    )
    with pytest.raises(ValueError, match="Cycle in depends_on_flow_ids"):
        cycle_loader._bundle_dependencies(["cycle_parent"])


async def test_shared_dependency_publishes_once_without_blocking_unrelated_bundles() -> None:
    started: list[str] = []
    independent = asyncio.Barrier(2)
    complete: set[str] = set()

    async def publish(key: str) -> str:
        started.append(key)
        if key in {"base", "other"}:
            _ = await independent.wait()
        else:
            assert "base" in complete
        complete.add(key)
        return key

    # A chain of waiting children cannot starve the independent publisher.
    graph = {"base": [], **{f"child-{i}": ["base"] for i in range(12)}, "other": []}
    async with asyncio.timeout(5):
        loaded = await publish_catalog(graph, publish)
    assert loaded == list(graph)
    assert sorted(started) == sorted(graph)


async def test_failed_dependency_blocks_its_consumer() -> None:
    started: list[str] = []

    async def fail(key: str) -> str:
        started.append(key)
        raise RuntimeError(key)

    with pytest.RaisesGroup(RuntimeError):
        _ = await publish_catalog({"base": [], "child": ["base"]}, fail)
    assert started == ["base"]


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
async def test_provisioning_preserves_installed_tools_and_only_reload_replaces_the_target(
    tmp_path: Path, di: FlowsDi, unique_id: str,
) -> None:
    parent, child = f"parent_{unique_id}", f"child_{unique_id}"
    company = require_active_company().company_id
    node_id = f"question_{unique_id}"
    row_id = NodeConfig.node_row_id_for_active_company(node_id)
    registry = tmp_path / "registry.yaml"
    _ = registry.write_text(f"flows:\n  - id: {parent}\n    public: true\n", encoding="utf-8")

    def loader() -> FlowsLoader:
        return FlowsLoader(tmp_path, registry, flow_access_service=di.flow_access_service)

    def write(name: str, source: str) -> None:
        directory = tmp_path / name
        directory.mkdir(exist_ok=True)
        tool: JsonObject = {
            "tool_id": "ask_user", "code": source, "entrypoint": "run",
            "parameters_schema": {"type": "object", "properties": {}},
        }
        if name == child:
            _ = (directory / "nodes.json").write_text(json.dumps([{
                "id": node_id, "node_type": "llm_node", "prompt": "Hi", "tools": [tool],
            }]), encoding="utf-8")
        _ = (directory / "flow.json").write_text(json.dumps({
            "flow_id": name, "name": name, "entry": "main", "branches": {},
            "nodes": {"main": {"node_type": "llm_node", "prompt": "Hi", "tools": [tool]}},
            "edges": [{"from_node": "main", "to_node": None}],
            "depends_on_flow_ids": [child] if name == parent else [],
        }), encoding="utf-8")

    async def current(name: str) -> tuple[str, JsonObject]:
        flow = await FlowConfig.current_for_flow(name)
        assert flow is not None and flow.nodes is not None
        [program] = require_json_array(flow.nodes["main"]["tools"])
        return flow.version, require_json_object(program)

    original = tool_source("ask_user")
    replacement = "async def run(args, state):\n    return 'replacement'\n"
    try:
        for name in (child, parent):
            write(name, original)
        assert await loader().build_flow_bundle_config(child) is not None
        assert await NodeConfig.get(row_id) is None
        _ = await loader().load_all_for_company(company)
        installed = await NodeConfig.get(row_id)
        assert installed is not None
        saved = {name: await current(name) for name in (child, parent)}
        for name in saved:
            assert saved[name][1]["code"] == original
            write(name, replacement)

        _ = await loader().load_all_for_company(company)
        assert {name: await current(name) for name in saved} == saved
        assert await loader().reload_flow_bundle(parent) == parent
        assert await current(child) == saved[child]
        assert await loader().build_flow_bundle_config(child) is not None
        assert await NodeConfig.get(row_id) == installed
        reloaded_version, updated = await current(parent)
        assert reloaded_version != saved[parent][0]
        assert updated["code"] == replacement
    finally:
        _ = await NodeConfig.delete_by_id(row_id)
        for name in (parent, child):
            _ = await FlowConfig.delete_by_flow_id(name)
            await di.flow_access_service.sync_flow_deleted(name, company_id=company, branch_ids=[])

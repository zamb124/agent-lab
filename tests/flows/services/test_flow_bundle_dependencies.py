"""Unit-тесты depends_on_flow_ids для platform bundle flows."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from apps.flows.src.services.flows_loader import FlowsLoader, publish_catalog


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

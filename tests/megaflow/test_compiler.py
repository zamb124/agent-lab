"""Контракт графа, который отправляется на живой стенд MegaFlow."""

from __future__ import annotations

import pytest

from tests.megaflow.compiler import Invocation, build_coverage_graph, order_invocations


def test_producer_order_and_terminal_edge_across_batches() -> None:
    create = Invocation("files.create", {}, produces="files.create")
    read = Invocation("files.get_bytes", {"file_id": ("state_ref", "files.create", "file_id")})
    remove = Invocation("files.delete", read.args, destructive=True)
    others = [Invocation(f"example.read_{i}", {}) for i in range(39)]
    ordered = order_invocations([remove, read, *others, create])
    assert ordered == [*others, create, read, remove]
    graph = build_coverage_graph(ordered, language="python")
    assert graph["entry"] == "cov_0"
    assert graph["edges"] == [
        {"from_node": "cov_0", "to_node": "cov_1"},
        {"from_node": "cov_1", "to_node": None},
    ]
    assert "files.create" in graph["nodes"]["cov_0"]["code"]
    assert "files.get_bytes" in graph["nodes"]["cov_1"]["code"]


def test_unresolved_dependencies_never_produce_a_partial_graph() -> None:
    first = Invocation("first", {"id": ("state_ref", "second", "id")})
    second = Invocation("second", {"id": ("state_ref", "first", "id")})
    with pytest.raises(ValueError, match="Unresolved invocation dependencies"):
        order_invocations([first, second])
    with pytest.raises(ValueError, match="Unresolved invocation dependencies"):
        order_invocations([first])
    with pytest.raises(ValueError, match="Unresolved invocation dependencies"):
        order_invocations([Invocation("remove", first.args, destructive=True)])
    with pytest.raises(ValueError, match="at least one node"):
        build_coverage_graph([], language="python")

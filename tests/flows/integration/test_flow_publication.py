"""Параллельная активация графа и отмена неуспешной публикации."""

from __future__ import annotations

import asyncio

import pytest

from apps.flows.src.models.flow_config import FlowConfig
from core.errors.boundary import PlatformConflictError

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


def _graph(flow_id: str, name: str) -> FlowConfig:
    return FlowConfig.model_validate({
        "flow_id": flow_id, "name": name, "entry": "main",
        "nodes": {"main": {"node_type": "code", "language": "python",
                           "code": f"def run(args, state): return {{'name': '{name}'}}" }},
        "edges": [{"from_node": "main", "to_node": None}],
    })


async def test_same_base_has_one_winner(di: object, unique_id: str) -> None:
    """Публикации из одного снимка дают один commit и один конфликт."""
    _ = di
    flow_id = f"publish_{unique_id}"
    base = _graph(flow_id, "initial")
    _ = await FlowConfig.create_version(base)
    try:
        changes = [_graph(flow_id, name) for name in ("first", "second")]
        outcomes = await asyncio.gather(
            *(FlowConfig.create_version(item, base_version=base.version) for item in changes),
            return_exceptions=True,
        )
        assert outcomes.count(True) == 1, outcomes
        failure = outcomes[1 - outcomes.index(True)]
        assert isinstance(failure, PlatformConflictError), failure
        assert failure.error_code == "flow_version_conflict"
        winner = changes[outcomes.index(True)]
        current = await FlowConfig.current_for_flow(flow_id)
        assert current is not None
        assert current.version == winner.version
        assert current.nodes == winner.nodes
        assert await FlowConfig.list_version_strings_by_version_desc(flow_id) == [
            winner.version, base.version,
        ]
        assert await FlowConfig.rollback_to_version(flow_id, base.version)
        restored = await FlowConfig.current_for_flow(flow_id)
        assert restored is not None and restored.nodes == base.nodes
    finally:
        _ = await FlowConfig.delete_by_flow_id(flow_id)


async def test_sync_failure_cannot_remove_newer_publication(di: object, unique_id: str) -> None:
    """Опоздавшая компенсация не снимает активную версию, принятую другим запросом."""
    _ = di
    flow_id = f"sync_{unique_id}"
    first = _graph(flow_id, "one")
    second = _graph(flow_id, "two")
    try:
        with pytest.raises(RuntimeError, match="sync failure"):
            async with FlowConfig.publication(first, previous=None):
                _ = await FlowConfig.create_version(second, base_version=first.version)
                raise RuntimeError("sync failure")
        current = await FlowConfig.current_for_flow(flow_id)
        assert current is not None and current.version == second.version
        with pytest.raises(RuntimeError, match="sync failure"):
            async with FlowConfig.publication(_graph(flow_id, "three"), previous=second):
                raise RuntimeError("sync failure")
        restored = await FlowConfig.current_for_flow(flow_id)
        assert restored is not None and restored.version == second.version
        assert await FlowConfig.list_version_strings_by_version_desc(flow_id) == [
            second.version, first.version,
        ]
    finally:
        _ = await FlowConfig.delete_by_flow_id(flow_id)


async def test_cancelled_publication_restores_previous_version(di: object, unique_id: str) -> None:
    _ = di
    flow_id = f"cancel_{unique_id}"
    base = _graph(flow_id, "initial")
    _ = await FlowConfig.create_version(base)
    try:
        with pytest.raises(asyncio.CancelledError):
            async with FlowConfig.publication(_graph(flow_id, "next"), previous=base):
                task = asyncio.current_task()
                assert task is not None
                _ = task.cancel()
                await asyncio.sleep(0)
        assert await FlowConfig.list_version_strings_by_version_desc(flow_id) == [base.version]
        current = await FlowConfig.current_for_flow(flow_id)
        assert current is not None and current.version == base.version
    finally:
        _ = await FlowConfig.delete_by_flow_id(flow_id)

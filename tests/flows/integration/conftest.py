"""Flows integration fixtures use the Sandbox and TaskIQ processes owned by the stack."""

from __future__ import annotations

import pytest
import pytest_asyncio

from apps.flows.di import FlowsDi
from apps.flows.src.contracts import RuntimeFlowProtocol
from tests.flows.fixtures.mcp_catalog import isolated_mcp_catalog as isolated_mcp_catalog
from tests.flows.fixtures.mcp_catalog import mcp_catalog_pool as mcp_catalog_pool
from tests.flows.fixtures.sandbox import require_sandbox as require_sandbox
from tests.flows.fixtures.taskiq import queued_flows as queued_flows
from tests.flows.integration.notification_server import (  # noqa: F401
    NotificationServer,
    notification_server,
)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """pytestmark в conftest не наследуется модулями — маркируем integration явно."""
    for item in items:
        if item.nodeid.startswith("tests/flows/integration/"):
            if item.get_closest_marker("integration") is None:
                item.add_marker(pytest.mark.integration)


@pytest_asyncio.fixture
async def example_graph(app, di: FlowsDi) -> RuntimeFlowProtocol | None:
    return await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)


@pytest_asyncio.fixture
async def example_react(app, di: FlowsDi) -> RuntimeFlowProtocol | None:
    return await di.flow_factory.get_flow("example_react", tool_registry=di.tool_registry)

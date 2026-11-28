"""Live inventory contract for the MegaFlow matrix."""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from tests.megaflow.matrix import fetch_live_inventory, validate_inventory_contract

pytestmark = [pytest.mark.timeout(60, func_only=True)]


async def test_live_inventory_is_machine_readable_and_complete_shape(
    sandbox_services: Mapping[str, str],
) -> None:
    inventory = await fetch_live_inventory(sandbox_services)
    errors = validate_inventory_contract(inventory)
    assert errors == []
    _ = inventory.summary()
    assert len(inventory.manifest.capabilities) >= 400
    assert len(inventory.platform_names) >= 190
    assert len(inventory.tool_names) >= 243
    assert "flow.ask_user" in inventory.control_flow_names
    assert "tools.ask_user" in inventory.control_flow_names
    assert "tools.hitl_operator_task" in inventory.control_flow_names
    assert "tools.handoff_to_flow" in inventory.control_flow_names
    assert "tools.handback_to_parent" in inventory.control_flow_names

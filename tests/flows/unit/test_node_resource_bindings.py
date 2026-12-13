"""A pin keeps the branch definition and cannot suppress a real catalog reference."""

import pytest

from apps.flows.src.models import BranchConfig, FlowConfig
from apps.flows.src.models.enums import MergeMode
from apps.flows.src.models.resource import ResourceReference, ResourceType
from apps.flows.src.resources.merge import (
    merge_flow_skill_node_resource_maps,
    node_resource_overrides,
)
from apps.flows.src.services.flow_memory_banks import scan_flow_memory_banks


def test_node_binding_selects_branch_resource() -> None:
    files = ResourceReference(resource_type=ResourceType.FILES, config={"bucket": "catalog"})
    pin = ResourceReference(resource_id="catalog")
    merged = merge_flow_skill_node_resource_maps({"catalog": files}, None, {"catalog": pin})
    assert merged == {"catalog": files}
    assert node_resource_overrides({}, {"catalog": pin}) == {"catalog": pin}


def test_node_alias_and_catalog_overrides_stay_explicit() -> None:
    inherited = ResourceReference(resource_id="default")
    other = ResourceReference(resource_id="different")
    patch = ResourceReference(resource_id="catalog", config={"bucket": "invoices"})
    for item in (other, patch):
        merged = merge_flow_skill_node_resource_maps({"catalog": inherited}, None, {"catalog": item})
        assert merged["catalog"] == item


@pytest.mark.asyncio
async def test_chat_uses_branch_graph_and_does_not_resolve_local_pins_in_catalog() -> None:
    def memory(namespace: str) -> ResourceReference:
        return ResourceReference(
            resource_type=ResourceType.AGENT_MEMORY,
            config={"namespace": namespace, "show_in_chat": True},
        )

    flow = FlowConfig(
        flow_id="bank-branch",
        name="Support",
        entry="main",
        resources={"base": memory("base-bank")},
        nodes={"main": {"node_type": "llm_node", "resources": {"base": {"resource_id": "base"}}}},
        branches={
            "sales": BranchConfig(
                name="Sales",
                resources_mode=MergeMode.REPLACE,
                resources={"sales": memory("sales-bank")},
                nodes={"main": {"node_type": "llm_node", "resources": {"sales": {"resource_id": "sales"}}}},
            ),
        },
    )
    assert [bank.namespace for bank in await scan_flow_memory_banks(flow, "default")] == ["base-bank"]
    assert [bank.namespace for bank in await scan_flow_memory_banks(flow, "sales")] == ["sales-bank"]

# -*- coding: utf-8 -*-
import pytest

from apps.flows.src.models.resource import (
    AgentMemoryResourceConfig,
    ResourceType,
    parse_typed_resource_config,
)


def test_agent_memory_resource_config_requires_namespace():
    with pytest.raises(ValueError):
        AgentMemoryResourceConfig.model_validate({"namespace": ""})


def test_parse_agent_memory_resource_config():
    parsed = parse_typed_resource_config(ResourceType.AGENT_MEMORY, {"namespace": "agent-notes"})
    assert isinstance(parsed, AgentMemoryResourceConfig)
    assert parsed.namespace == "agent-notes"


def test_published_memory_cannot_define_local_writes():
    from apps.flows.src.models.resource import PublishedMemoryConfig

    config = parse_typed_resource_config(ResourceType.AGENT_MEMORY, {"publication_id": "handbook"})
    assert isinstance(config, PublishedMemoryConfig)
    assert config.address == "publication:handbook"
    for patch in ({"capture_enabled": True}, {"namespace": "private"}, {"revision": 0}):
        with pytest.raises(ValueError):
            parse_typed_resource_config(
                ResourceType.AGENT_MEMORY, {"publication_id": "handbook", **patch}
            )


@pytest.mark.asyncio
async def test_catalog_and_local_do_not_share_addresses():
    from apps.flows.src.runtime.agent_memory_resource import (
        resolve_agent_memory_settings_for_runtime,
    )

    refs = {
        "local": {"resource_type": "agent_memory", "config": {"namespace": "handbook"}},
        "public": {"resource_type": "agent_memory", "config": {"publication_id": "handbook"}},
    }
    resolved = await resolve_agent_memory_settings_for_runtime(
        flow_resources=refs,
        skill_resources=None,
        node_resources_raw={},
    )
    assert resolved and [bank.address for bank in resolved] == ["handbook", "publication:handbook"]
    with pytest.raises(ValueError, match="Conflicting"):
        await resolve_agent_memory_settings_for_runtime(
            flow_resources=refs,
            skill_resources=None,
            node_resources_raw={
                "other": {
                    "resource_type": "agent_memory",
                    "config": {"publication_id": "handbook", "revision": 2},
                }
            },
        )

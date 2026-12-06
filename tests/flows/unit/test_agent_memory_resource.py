# -*- coding: utf-8 -*-
import pytest

from apps.flows.src.models.resource import AgentMemoryResourceConfig, ResourceType, parse_typed_resource_config


def test_agent_memory_resource_config_requires_namespace():
    with pytest.raises(ValueError):
        AgentMemoryResourceConfig.model_validate({"namespace": ""})


def test_parse_agent_memory_resource_config():
    parsed = parse_typed_resource_config(ResourceType.AGENT_MEMORY, {"namespace": "agent-notes"})
    assert isinstance(parsed, AgentMemoryResourceConfig)
    assert parsed.namespace == "agent-notes"

from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.flows.src.models import Edge, FlowConfig
from apps.flows.src.models.enums import MergeMode
from apps.flows.src.models.flow_config import BranchConfig
from apps.flows.src.models.node_config import GraphNodeConfig
from apps.flows.src.services.code_agent_source_service import _project_node


def test_code_agent_git_url_without_sha_saves() -> None:
    node = GraphNodeConfig.model_validate(
        {
            "node_type": "code_agent",
            "name": "code_agent",
            "language": "python",
            "invoke_kind": "cli",
            "catalog_id": "7fcd19ba590c40fba4e09fc9347a6f5a",
            "git_url": "https://github.com/zub123123123/cheetah-agent.git",
            "source_sha": "",
        }
    )
    assert node.git_url == "https://github.com/zub123123123/cheetah-agent.git"
    assert node.source_sha is None


def test_code_agent_source_sha_requires_git_url() -> None:
    with pytest.raises(ValidationError, match="source_sha requires git_url"):
        GraphNodeConfig.model_validate(
            {
                "node_type": "code_agent",
                "language": "python",
                "source_sha": "70eb6c3c6909d1f975d9c7e6c723bae5db897478",
            }
        )


def test_code_agent_source_sha_must_be_40_hex() -> None:
    with pytest.raises(ValidationError, match="source_sha must be 40 hex"):
        GraphNodeConfig.model_validate(
            {
                "node_type": "code_agent",
                "language": "python",
                "git_url": "https://github.com/zub123123123/cheetah-agent.git",
                "source_sha": "abc123",
            }
        )


def test_project_tool_identity_is_unique_within_effective_branch() -> None:
    flow = FlowConfig(
        flow_id="reports",
        name="Reports",
        entry="main",
        edges=[Edge(from_node="main", to_node=None)],
        nodes={
            "main": {
                "node_type": "llm_node",
                "tools": [{"node_type": "code_agent", "tool_id": "render", "language": "ruby"}],
            },
        },
        branches={
            "draft": BranchConfig(
                name="Draft",
                nodes={"main": {"tools": [{"node_type": "code_agent", "tool_id": "render", "language": "rust"}]}},
            ),
            "conflict": BranchConfig(
                name="Conflict", nodes_mode=MergeMode.MERGE, nodes={"render": {"node_type": "code_agent"}},
            ),
        },
    )
    draft = _project_node(flow, "draft", "render")
    assert draft is not None and draft["language"] == "rust"
    original = _project_node(flow, "default", "render")
    assert original is not None and original["language"] == "ruby"
    assert _project_node(flow, "default", "unsaved") is None
    with pytest.raises(ValueError, match="ambiguous code_agent"):
        _ = _project_node(flow, "conflict", "render")
    with pytest.raises(ValueError, match="expected code_agent"):
        _ = _project_node(flow, "default", "main")

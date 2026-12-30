from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.flows.src.models import FlowToolReference, GraphNodeConfig, NodeConfig, ToolReference
from apps.flows.src.models.enums import NodeToolCallType, NodeType

pytestmark = [pytest.mark.no_test_doubles]


def test_flow_tool_reference_materializes_complete_default_contract() -> None:
    ref = FlowToolReference(tool_id="coach", flow_id="coach")

    assert ref.node_type == NodeType.FLOW
    assert ref.branch_id == "default"
    assert ref.call_type == NodeToolCallType.CALL
    assert ref.name == "coach"
    assert ref.parameters_schema == {
        "type": "object",
        "properties": {
            "request": {
                "type": "string",
                "description": "Запрос, передаваемый дочернему flow",
            }
        },
        "required": ["request"],
        "additionalProperties": False,
    }


@pytest.mark.parametrize("call_type", ["transfer", "delegate", "", True])
def test_flow_tool_reference_rejects_unknown_call_type(call_type: object) -> None:
    with pytest.raises(ValidationError):
        FlowToolReference.model_validate(
            {
                "tool_id": "coach",
                "node_type": "flow",
                "flow_id": "coach",
                "call_type": call_type,
            }
        )


@pytest.mark.parametrize("missing_field", ["tool_id", "flow_id"])
def test_flow_tool_reference_requires_both_identifiers(missing_field: str) -> None:
    payload = {
        "tool_id": "coach",
        "type": "flow",
        "flow_id": "coach",
        "call_type": "handoff",
    }
    del payload[missing_field]

    with pytest.raises(ValidationError):
        FlowToolReference.model_validate(payload)


def test_graph_node_accepts_handoff_only_on_specific_flow_tool() -> None:
    graph_node = GraphNodeConfig.model_validate(
        {
            "node_type": "llm_node",
            "tools": [
                {
                    "tool_id": "coach",
                    "node_type": "flow",
                    "flow_id": "coach",
                    "branch_id": "vip",
                    "call_type": "handoff",
                }
            ],
        }
    )

    tool = graph_node.tools[0]
    assert isinstance(tool, FlowToolReference)
    assert tool.call_type == NodeToolCallType.HANDOFF
    assert tool.branch_id == "vip"


def test_graph_llm_node_rejects_root_call_type() -> None:
    with pytest.raises(ValidationError, match="call_type is only allowed on flow nodes"):
        GraphNodeConfig.model_validate(
            {
                "node_type": "llm_node",
                "call_type": "handoff",
                "tools": [],
            }
        )


def test_graph_flow_node_rejects_hitl_handoff_mode_boolean() -> None:
    with pytest.raises(ValidationError):
        GraphNodeConfig.model_validate(
            {
                "node_type": "flow",
                "flow_id": "coach",
                "handoff_mode": True,
            }
        )


def test_node_as_tool_rejects_handoff_for_non_flow_node() -> None:
    with pytest.raises(ValidationError, match="only allowed for flow node-as-tool"):
        NodeConfig.model_validate(
            {
                "node_id": "nested_llm",
                "node_type": "llm_node",
                "call_type": "handoff",
            }
        )


@pytest.mark.parametrize("enabled", [True, False])
def test_binding_policy_is_independent_of_inner_node_policy(enabled: bool) -> None:
    node = NodeConfig.model_validate({
        "node_type": "llm_node", "node_id": "agent", "name": "Agent",
        "tools": [
            {"tool_id": "calculator"},
            {"tool_id": "coach", "node_type": "flow", "flow_id": "coach",
             "tool_exception_as_response": enabled, "exception_as_response": not enabled},
        ],
    })
    restored = NodeConfig.model_validate_json(node.model_dump_json())
    default, coach = restored.tools
    assert default.tool_exception_as_response is True
    assert isinstance(coach, FlowToolReference)
    assert coach.tool_exception_as_response is enabled
    assert coach.exception_as_response is not enabled


@pytest.mark.parametrize("invalid", [None, "false", 1, 0, []])
def test_tool_policy_rejects_non_boolean_values(invalid: object) -> None:
    with pytest.raises(ValidationError, match="tool_exception_as_response"):
        _ = ToolReference.model_validate({"tool_id": "read_file", "tool_exception_as_response": invalid})
    with pytest.raises(ValidationError, match="tool_exception_as_response"):
        _ = FlowToolReference.model_validate({
            "tool_id": "coach", "flow_id": "coach", "tool_exception_as_response": invalid,
        })

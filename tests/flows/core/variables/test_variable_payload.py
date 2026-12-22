"""Flow and branch variables must survive API and storage round trips."""

import pytest
from pydantic import ValidationError

from apps.flows.src.models.branch_contracts import BranchPayload
from apps.flows.src.models.flow_config import FlowVariableConfig, normalize_flow_variables_map
from core.types import JsonObject
from core.variables.models import VariableEntry


def test_variable_data_preserves_whitespace_across_flow_and_branch() -> None:
    nested: JsonObject = {"lines": ["  indented\n", " ", {"suffix": " end "}]}
    raw: JsonObject = {"suffix": " inherited", "payload": {"value": nested, "title": " Title "}}
    flow = normalize_flow_variables_map(raw)
    branch = BranchPayload.model_validate({"name": "review", "variables": raw})
    assert flow == branch.variables
    assert flow["suffix"].value == " inherited"
    assert flow["payload"].title == "Title"
    assert flow["payload"].value == nested
    restored = FlowVariableConfig.model_validate_json(flow["payload"].model_dump_json())
    assert restored.value == nested


def test_variable_assignment_still_requires_json() -> None:
    entry = VariableEntry(value=None)
    entry.value = "\n"
    assert entry.value == "\n"
    with pytest.raises(ValidationError):
        VariableEntry.model_validate({"value": object()})

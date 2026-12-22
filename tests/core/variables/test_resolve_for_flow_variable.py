"""Контракт VarResolver.resolve_for_flow_variable (flow variables + company map)."""

import pytest

from core.variables import VariableResolutionError, VarResolver


def test_reference_detection_follows_variable_values_only() -> None:
    assert VarResolver.contains_reference("@var:marker")
    assert VarResolver.contains_reference({"items": [False, {"caption": "item-@var:marker.name"}]})
    assert not VarResolver.contains_reference({"@var:key": [None, 0, "plain", "@var:"]})


def test_plain_string_unchanged() -> None:
    assert VarResolver.resolve_for_flow_variable("hello", {}) == "hello"


def test_full_ref_missing_root_is_none() -> None:
    assert VarResolver.resolve_for_flow_variable("@var:missing_root", {}) is None


def test_required_text_rejects_null_but_flow_binding_remains_optional() -> None:
    values = {"profile": {"marker": None}}
    ref = "@var:profile.marker"
    assert VarResolver.resolve_ref(ref, values) is None
    assert VarResolver.resolve_for_flow_variable(f"item-{ref}", values) is None
    with pytest.raises(VariableResolutionError, match="resolves to null"):
        _ = VarResolver.resolve_text(f"item-{ref}", values)
    assert VarResolver.resolve_text("@var:count/@var:enabled", {"count": 0, "enabled": False}) == "0/False"


def test_full_ref_resolves() -> None:
    assert VarResolver.resolve_for_flow_variable("@var:key", {"key": "v"}) == "v"


def test_composite_any_missing_root_entire_string_none() -> None:
    assert VarResolver.resolve_for_flow_variable("Bearer @var:t", {}) is None


def test_composite_resolves() -> None:
    assert VarResolver.resolve_for_flow_variable("Bearer @var:t", {"t": "x"}) == "Bearer x"


def test_invalid_nested_path_returns_none() -> None:
    assert VarResolver.resolve_for_flow_variable("@var:a.b", {"a": {}}) is None

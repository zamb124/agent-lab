import pytest

from apps.flows.realtime.code_operations import parse_function_signature


def test_parse_function_signature_preserves_none_default_for_optional_param():
    result = parse_function_signature(
        "async def execute(url: str, data: dict = None, state: dict = None):\n    return {}\n",
        "execute",
    )

    params = result["parameters"]
    assert params["url"]["required"] is True
    assert params["url"]["has_default"] is False
    assert params["data"]["type"] == "object"
    assert params["data"]["required"] is False
    assert params["data"]["has_default"] is True
    assert params["data"]["default"] is None


def test_parse_function_signature_selects_named_entrypoint():
    result = parse_function_signature(
        "async def helper(value: str):\n    return {}\n\nasync def execute(old: str):\n    return {}\n\nasync def run(current: int, state=None):\n    return {}\n",
        func_name="run",
    )

    assert result["func_name"] == "run"
    assert list(result["parameters"]) == ["current"]


def test_signature_requires_a_unique_entrypoint():
    code = "def _require_string(value): return str(value)\ndef run(args, state): return state"
    with pytest.raises(ValueError, match="несколько функций"):
        _ = parse_function_signature(code)
    with pytest.raises(ValueError):
        _ = parse_function_signature(code, "unknown")
    with pytest.raises(ValueError):
        _ = parse_function_signature(code + "\ndef run(args, state): return args", "run")
    assert parse_function_signature(code, "run")["func_name"] == "run"

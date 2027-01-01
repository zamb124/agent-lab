"""Contract boundaries shared by function execution, code generation and editor runs."""

import hashlib

import pytest
from pydantic import ValidationError

from apps.flows.src.runners.diagnostics import ExecutionDiagnostics
from core.capabilities.diagnostic import CodeDiagnostic, CodeExecutionErrorEnvelope
from core.capabilities.models import CodeExecutionResponse
from core.errors import CodeExecutionRuntimeError

_CODE = "\nasync def run(args, state):\n    return 3 / 0\n"
_SOURCE = {"language": "python", "entrypoint": "run", "revision": "sha256:" + hashlib.sha256(_CODE.encode()).hexdigest()}
_FRAME = {"function": "run", "role": "origin", "scope": "user", "location": {"kind": "point", "start": [3, 12]}}
_DIAGNOSTIC = {"kind": "exception", "source": _SOURCE, "frames": [_FRAME], "causes": [], "truncated": False}


_INVALID_REPORTS: list[dict[str, object]] = [
    {"frames": []},
    {"frames": [_FRAME] * 65},
    {"frames": [_FRAME], "reason": "no_stack"},
    {"frames": [{**_FRAME, "location": {"kind": "point", "start": [0, 1]}}]},
    {"frames": [{**_FRAME, "location": {"kind": "line", "line": True}}]},
    {"frames": [{**_FRAME, "location": {"kind": "range", "start": [3, 12], "end": [3, 12]}}]},
    {"frames": [{**_FRAME, "filename": "/src/user.py"}]},
    {"causes": [{"parent": 0, "exception_type": "Error", "message": "", "frames": []}]},
    {"causes": [{"parent": i - 1 if i else None, "exception_type": "Error", "message": "", "frames": []}
                for i in range(5)]},
    {"source": {**_SOURCE, "revision": "unknown"}},
]


@pytest.mark.parametrize("invalid", _INVALID_REPORTS)
def test_invalid_reports_are_rejected(invalid: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _ = CodeDiagnostic.model_validate({**_DIAGNOSTIC, **invalid})


def test_code_generation_can_only_quote_positions_from_the_attempt() -> None:
    diag = CodeDiagnostic.model_validate(_DIAGNOSTIC)
    assert diag.first_position(_CODE, "python") == "3:12"
    assert diag.first_position(_CODE.strip(), "python") is None
    assert diag.first_position(_CODE, "typescript") is None


def test_only_the_inspector_receives_bounded_diagnostics() -> None:
    diag = CodeDiagnostic.model_validate(_DIAGNOSTIC)
    error = CodeExecutionErrorEnvelope(
        service="sandbox", stage="user", message="×" * 2048, exception_type="ZeroDivisionError", diagnostic=diag,
    )
    exc = CodeExecutionRuntimeError(language="python", envelope=error)
    assert exc.message == error.message
    with pytest.raises(ValidationError):
        _ = CodeExecutionErrorEnvelope.model_validate({**error.model_dump(), "traceback": "raw stack"})
    assert "diagnostic" not in exc.payload and "frames" not in exc.payload
    snapshot = ExecutionDiagnostics()
    for i in reversed(range(100)):
        snapshot.capture(exc, i)
    assert snapshot.count == 100
    assert 0 < len(snapshot.failures) < 16
    assert sum(len(f.model_dump_json().encode()) for f in snapshot.failures) <= 48 * 1024
    indices = [f.item_index for f in snapshot.failures if f.item_index is not None]
    assert indices == sorted(indices)
    with pytest.raises(ValidationError):
        _ = CodeExecutionResponse(status="completed", error=error)
    with pytest.raises(ValidationError):
        _ = CodeExecutionResponse(status="failed")
    with pytest.raises(ValidationError):
        _ = CodeExecutionResponse(status="interrupted")
    for stage in ("timeout", "security", "billing", "infrastructure"):
        with pytest.raises(ValidationError):
            _ = CodeExecutionErrorEnvelope.model_validate({**error.model_dump(), "stage": stage})

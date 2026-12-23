import ast
from pathlib import Path

from scripts.gates.backend.strict_agent_architecture import (
    collect_violations,
    in_process_exec_violations,
    router_turn_violations,
    state_roundtrip_violations,
)


def test_strict_agent_architecture_gates_are_clean() -> None:
    violations = collect_violations()
    assert violations == [], "\n".join(violation.format() for violation in violations)


def test_in_process_exec_detects_builtin_calls_only() -> None:
    """Встроенные eval/exec — нарушение, одноимённый метод клиента (Redis EVAL) — нет."""
    source = "eval('1 + 1')\nexec(code, namespace)\nredis.eval(script, 1, key)\n"
    violations = in_process_exec_violations(Path("apps/flows/src/sample.py"), source)
    assert sorted((violation.lineno, violation.message.split("(")[0]) for violation in violations) == [
        (1, "in-process eval"),
        (2, "in-process exec"),
    ]


def test_state_roundtrip_gate_distinguishes_snapshot_from_clone() -> None:
    tree = ast.parse(
        "ExecutionState.model_validate(state.model_dump())\n"
        "ExecutionState.model_validate_json(state.model_dump_json())\n"
        "ExecutionState.model_validate(event.state)\n"
        "ExecutionState.model_validate_json(payload)\n"
    )
    assert [v.lineno for v in state_roundtrip_violations(Path("sample.py"), tree)] == [1, 2]


def test_router_turn_gate_only_requires_context_on_model_calls() -> None:
    tree = ast.parse(
        "llm.chat(prompt)\n"
        "self.llm_client.stream(messages, flow_turn=None)\n"
        "runtime.client_from_ai_model(model).chat(prompt, **opts)\n"
        "llm.stream(messages, flow_turn=scheduled_turn())\n"
        "transport.stream(request)\n"
    )
    assert [v.lineno for v in router_turn_violations(Path("sample.py"), tree)] == [1, 2, 3]
